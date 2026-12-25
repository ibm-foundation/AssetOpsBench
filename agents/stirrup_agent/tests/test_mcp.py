"""Native task MCP declarations reach the adapter without embedding credentials."""
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from harbor.models.agent.context import AgentContext
from harbor.models.task.config import MCPServerConfig
from harbor.environments.base import ExecResult
from agents.stirrup_agent.adapter import StirrupAgent
from agents.stirrup_agent.runner import TaskCodeExecToolProvider, run


@pytest.mark.anyio
async def test_declared_mcp_and_secret_refs_are_forwarded():
    with tempfile.TemporaryDirectory() as directory:
        agent = StirrupAgent(
            logs_dir=Path(directory), model_name="openai/local-test",
            output_roots=["/customer/deliverables"],
            context_window_tokens=20000, shell_timeout_sec=60, time_budget_sec=120,
            mcp_servers=[MCPServerConfig(name="customer", transport="streamable-http", url="http://customer:8000/mcp", headers={"Authorization": "Bearer ${CUSTOMER_TOKEN}"})],
            extra_env={"CUSTOMER_TOKEN": "local-header-test", "LITELLM_API_KEY": "local-model-test"},  # pragma: allowlist secret -- synthetic test fixture
        )
        environment = SimpleNamespace(upload_file=AsyncMock(), exec=AsyncMock(return_value=ExecResult(return_code=0, stdout="", stderr="")))
        await agent.run("Keep the original task instruction.", environment, AgentContext())
        call = environment.exec.call_args.kwargs
        assert "customer" in call["command"]
        assert "/customer/deliverables" in call["command"]
        assert "local-header-test" not in call["command"]
        assert "local-model-test" not in call["command"]
        assert "CUSTOMER_TOKEN" not in call["command"]
        assert agent.options.code_enabled is False
        assert any(value == "Bearer local-header-test" for key, value in call["env"].items() if key.startswith("MCP_AUTH_"))
        assert "Keep the original task instruction." in call["command"]


def test_mcp_only_option():
    agent = StirrupAgent(logs_dir=Path("unused"), context_window_tokens=20000, shell_timeout_sec=60, time_budget_sec=120, code_enabled=False)
    assert agent.options.code_enabled is False
    assert agent.capabilities.mcp_servers


@pytest.mark.anyio
@pytest.mark.parametrize("source", ["model", "mcp", "extra_env"])
async def test_code_rejects_credentials_before_upload(tmp_path, source):
    servers = []
    if source == "mcp":
        servers.append(
            MCPServerConfig(
                name="customer",
                transport="streamable-http",
                url="http://customer:8000/mcp",
                headers={"Authorization": "Bearer ${CUSTOMER_TOKEN}"},
            )
        )
    with patch.dict(
        os.environ,
        {
            "LITELLM_API_KEY": "synthetic-model-value" if source == "model" else "",  # pragma: allowlist secret -- synthetic test fixture
            "CUSTOMER_TOKEN": "synthetic-header-value",
        },
        clear=True,
    ):
        agent = StirrupAgent(
            logs_dir=tmp_path,
            model_name="openai/test",
            base_url="http://gateway:8000/v1",
            context_window_tokens=20000,
            shell_timeout_sec=60,
            time_budget_sec=120,
            code_enabled=True,
            mcp_servers=servers,
            extra_env={"OTHER": "synthetic-value"} if source == "extra_env" else {},
        )
        environment = SimpleNamespace(upload_file=AsyncMock(), exec=AsyncMock())
        with pytest.raises(ValueError, match="code_enabled"):
            await agent.run("test", environment, AgentContext())
        environment.upload_file.assert_not_awaited()
        environment.exec.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "env",
    [
        {"LITELLM_API_KEY": "synthetic-value"},  # pragma: allowlist secret -- synthetic test fixture
        {"MCP_AUTH_EXAMPLE": "Bearer synthetic-value"},
        {"OPENAI_API_KEY": "synthetic-value"},  # pragma: allowlist secret -- synthetic test fixture
        {"LITELLM_BASE_URL": "http://user:synthetic-value@gateway/v1"},  # pragma: allowlist secret -- synthetic test fixture
        {"LITELLM_BASE_URL": ""},
    ],
)
async def test_code_rechecks_container_environment(env):
    with patch.dict(
        os.environ, {"LITELLM_BASE_URL": "http://gateway/v1", **env}, clear=True
    ):
        with pytest.raises(ValueError, match="code_enabled"):
            await run({"code_enabled": True})


@pytest.mark.anyio
async def test_shell_rejects_credentials_loaded_after_startup(monkeypatch):
    provider = TaskCodeExecToolProvider()
    async with provider:
        monkeypatch.setenv("MCP_AUTH_LATE", "synthetic-value")
        with pytest.raises(ValueError, match="credential-free"):
            await provider.run_command("touch should-not-run")
        assert not (provider.temp_dir / "should-not-run").exists()
