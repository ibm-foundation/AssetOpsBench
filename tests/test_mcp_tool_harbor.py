"""The synthetic task as installed Harbor reads it. Configuration only: no agent, container or model runs.

Needs the Harbor environment (.venv-harbor); skipped elsewhere.
"""
import inspect
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

pytest.importorskip("harbor")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import make_mcp_tool_task as maker  # noqa: E402
from harbor.agents.installed.claude_code import ClaudeCode  # noqa: E402
from harbor.agents.installed.codex import Codex  # noqa: E402
from harbor.agents.installed.gemini_cli import GeminiCli  # noqa: E402
from harbor.models.task.task import Task  # noqa: E402


@pytest.fixture
def task(tmp_path):
    folder = maker.make_task(tmp_path / "task")
    return folder, Task(folder)


def builder(agent, word):
    """Harbor has no public way to ask for the generated settings, so find the method that makes them."""
    for name, method in inspect.getmembers(agent, callable):
        if name.startswith("_build") and word in inspect.getsource(method) and "mcp_servers" in inspect.getsource(method):
            return method
    pytest.fail(f"{type(agent).__name__}: no method found")


def fill(method, *first):
    need = [k for k, p in inspect.signature(method).parameters.items() if p.default is p.empty]
    return method(*first, **{k: None for k in need[len(first):]})


def test_every_client_gets_the_same_servers(task, tmp_path):
    folder, parsed = task
    servers = parsed.config.environment.mcp_servers
    want = {s.name: s.url for s in servers}
    assert set(want) == {"plant", "records"}
    listed = json.loads((folder / "environment/mcp/servers.json").read_text())["mcpServers"]
    assert {n: x["url"] for n, x in listed.items()} == want
    command = ClaudeCode(tmp_path, mcp_servers=servers)._build_register_mcp_servers_command()
    assert {n: x["url"] for n, x in json.loads(re.search(r"\{.*\}", command, re.S)[0])["mcpServers"].items()} == want
    codex = fill(builder(Codex(tmp_path, model_name="x/y", mcp_servers=servers), "config"))
    assert {n: x["url"] for n, x in codex["mcp_servers"].items()} == want
    gemini = fill(builder(GeminiCli(tmp_path, model_name="x/y", mcp_servers=servers), "httpUrl"), "y")
    gemini = gemini[0] if isinstance(gemini, tuple) else gemini
    assert {n: x["httpUrl"] for n, x in gemini["mcpServers"].items()} == want


def test_task_boundaries(task):
    config = task[1].config
    assert config.verifier.environment_mode.value == "separate" and config.agent.user == "1001:1001"
    assert "/app/output/answer.txt" in task[1].instruction and "http" not in task[1].instruction
    services = yaml.safe_load((task[0] / "environment/docker-compose.yaml").read_text())["services"]
    assert services["main"]["volumes"] == ["exchange:/workspace-share"]
    for name in ("plant", "records"):
        service = services[f"{name}-mcp"]
        assert service["user"] == config.agent.user
        assert "image" not in service  # Compose must scope the fixture tags to this trial.
        assert f"{name}-audit:/audit/{name}" in service["volumes"]


def test_terminal_check_imports():
    sys.path.insert(0, str(ROOT / "runtime/mcp_tool"))
    import terminal_check
    assert terminal_check.TerminalCheck.name() == "mcp-tool-terminal-check"
