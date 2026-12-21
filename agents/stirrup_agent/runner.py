"""Container-side runner; receives JSON configuration from the Harbor adapter."""

import asyncio
import json
import math
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

import stirrup.clients.litellm_client as litellm_client
import stirrup.prompts as stirrup_prompts
from pydantic import BaseModel, Field
from stirrup import Agent
from stirrup.clients.litellm_client import LiteLLMClient
from stirrup.core.models import (
    Tool,
    ToolResult,
    ToolUseCountMetadata,
    TurnWarningMessage,
)
from stirrup.tools.code_backends.base import CodeExecutionParams
from stirrup.tools.code_backends.local import LocalCodeExecToolProvider
from stirrup.tools.finish import SIMPLE_FINISH_TOOL
from stirrup.tools.mcp import (
    MCPConfig,
    SseServerConfig,
    StreamableHttpServerConfig,
    StdioServerConfig,
)
from stirrup.utils.logging import AgentLogger

try:
    from . import credentials
    from .workspace_bridge import WorkspaceBridgedMCPToolProvider
except ImportError:  # uploaded script runs directly inside the task container
    import credentials
    from workspace_bridge import WorkspaceBridgedMCPToolProvider


class TaskCommand(CodeExecutionParams):
    # Relative files stay in the logged code workspace. Use shared paths for other services.
    cmd: str = Field(
        description="Shell command inside the task container. Follow task output paths. Use /workspace-share/inputs for files consumed by sidecars and exact paths from MCP artifact handles."
    )


class TaskCodeExecToolProvider(LocalCodeExecToolProvider):
    def __init__(self, *, artifact_root=None, **kwargs):
        self._artifact_root = Path(artifact_root) if artifact_root is not None else None
        if self._artifact_root is not None:
            kwargs["temp_base_dir"] = self._artifact_root
        super().__init__(**kwargs)

    async def __aenter__(self):
        tool = await super().__aenter__()
        return tool.model_copy(update={"parameters": TaskCommand})

    async def run_command(self, cmd, *, timeout=None):
        # Recheck at launch in case a client loaded credentials during the session.
        credentials.reject_shell_credentials(os.environ)
        return await super().run_command(cmd, timeout=timeout)

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._artifact_root is None:
            return await super().__aexit__(exc_type, exc_val, exc_tb)
        # Harbor already collects this agent-log path, even after interruption.
        # Retain relative code/scripts in place; never follow or copy symlinks.
        self._temp_dir = None
        return None


try:
    from .finish_tool import FINISH_TOOL, TaskFinishParams, build_finish_tool
except ImportError:
    from finish_tool import FINISH_TOOL, TaskFinishParams, build_finish_tool


INDUSTRIAL_SYSTEM_PROMPT = "Complete the user task using its declared tools and resources. Follow the requested output format exactly and do not invent missing evidence."


def build_system_prompt(config):
    parts = [
        INDUSTRIAL_SYSTEM_PROMPT,
        "Use the declared MCP tools for industrial data and operations.",
    ]
    if config.get("code_enabled") is True:
        parts.append(
            "Python and common data libraries are already installed: numpy, pandas, scipy, sklearn, statsmodels, matplotlib, seaborn, joblib, threadpoolctl and pywt. Check imports before use; do not install packages unless task policy explicitly allows it. Code runs inside the task container. Files persist between calls; each command starts a fresh shell, so cwd and environment changes do not persist. Do not query backing databases directly or bypass an available MCP tool. Write cross-service files under /workspace-share/inputs; spilled MCP results have durable shared paths. Print only required fields or aggregates."
        )
        parts.append(
            f"- Maximum code_exec timeout: {config['shell_timeout_sec']} seconds ({math.ceil(config['shell_timeout_sec'] / 60)} minutes)."
        )
    else:
        parts.append(
            "Use read_mcp_artifact for bounded previews of spilled responses. Provide your final response through finish.answer."
        )
    parts += [
        f"- Maximum agent wall-clock budget: {config['time_budget_sec']} seconds ({math.ceil(config['time_budget_sec'] / 60)} minutes).",
        f"Maximum model turns: {config['max_turns']}.",
        "Follow the task's required output paths and formats. Provide direct answers in finish.answer; reason is operational metadata. Do not assume an answer filename.",
    ]
    return "\n".join(parts)


def build_full_summary_logger():
    from rich.text import Text
    from stirrup.utils.logging import console

    class FullSummaryLogger(AgentLogger):
        def context_summarization_complete(self, summary, bridge):
            console.print(Text("Summary generated"), markup=False)
            console.print(Text(summary), markup=False, soft_wrap=True)
            if bridge:
                console.print(Text(bridge), markup=False, soft_wrap=True)

    return FullSummaryLogger(show_spinner=False)


@contextmanager
def time_remaining_warnings(client, budget_seconds):
    """Add an ephemeral wall-time warning to every model request."""
    deadline = monotonic() + budget_seconds
    generate = client.generate

    async def warned(messages, tools):
        remaining_seconds = max(0.0, deadline - monotonic())
        remaining_minutes = max(1, math.ceil(remaining_seconds / 60))
        warning = TurnWarningMessage(
            content=(
                f"You have approximately {remaining_minutes} minutes remaining "
                "to complete the task. Leave enough time to write and verify all "
                "required artifacts."
            )
        )
        return await generate([*messages, warning], tools)

    client.generate = warned
    try:
        yield
    finally:
        client.generate = generate


@contextmanager
def record_usage(path):
    """Total the tokens and cost of every model call, rewriting path after each call.

    LiteLLMClient discards the LiteLLM response after reading its token counts, and
    Stirrup's history omits context-summary calls, so this wraps the acompletion
    function that the client calls. Rewriting the file after each call keeps the
    totals of a trial stopped by an error or the agent timeout.
    """
    usage = {"n_input_tokens": 0, "n_output_tokens": 0, "cost_usd": 0.0}
    acompletion = litellm_client.acompletion
    temporary = path.with_name(path.name + ".tmp")

    async def recorded(*args, **kwargs):
        response = await acompletion(*args, **kwargs)
        usage["n_input_tokens"] += response.usage.prompt_tokens
        usage["n_output_tokens"] += response.usage.completion_tokens
        # LiteLLM takes the cost from a LiteLLM proxy's x-litellm-response-cost
        # header or computes it from its price list. Without a price for one call,
        # the total is unknown.
        cost = response._hidden_params.get("response_cost")
        if cost is None or usage["cost_usd"] is None:
            usage["cost_usd"] = None
        else:
            usage["cost_usd"] += cost
        temporary.write_text(json.dumps(usage))
        temporary.replace(path)
        return response

    litellm_client.acompletion = recorded
    try:
        yield
    finally:
        litellm_client.acompletion = acompletion


async def run(config):
    code_enabled = config.get("code_enabled") is True
    if code_enabled:
        # Check again inside the container for credentials supplied by the task.
        credentials.validate_code_access(os.environ, config.get("mcp_servers", []))
    secrets = credentials.secret_values(os.environ)
    # Customize the built-in opening; system_prompt only appends instructions.
    stirrup_prompts.BASE_SYSTEM_PROMPT_TEMPLATE = (
        stirrup_prompts.BASE_SYSTEM_PROMPT_TEMPLATE.replace(
            "You are an AI agent that will be given a specific task.",
            "You are an AI agent completing an industrial asset operations task.",
            1,
        )
    )
    shell_timeout_seconds = config["shell_timeout_sec"]
    time_budget_seconds = config["time_budget_sec"]
    client_kwargs = (
        {"api_base": os.environ["LITELLM_BASE_URL"]}
        if os.environ.get("LITELLM_BASE_URL")
        else {}
    )
    if config.get("temperature") is not None:
        client_kwargs["temperature"] = config["temperature"]
    client = LiteLLMClient(
        model=config["model"],
        max_tokens=config["max_tokens"],
        context_window_tokens=config["context_window_tokens"],
        reasoning_effort=config["reasoning_effort"],
        # OpenAI-compatible clients require a nonempty value even for a keyless proxy.
        api_key="unused" if code_enabled else os.environ.get("LITELLM_API_KEY"),
        kwargs=client_kwargs,
    )
    providers = []
    servers = {}
    for server in config.get("mcp_servers", []):
        name = server["name"]
        if server["transport"] == "stdio":
            servers[name] = StdioServerConfig(
                command=server["command"], args=server.get("args", [])
            )
        else:
            headers = {
                key: os.environ[var]
                for key, var in config.get("mcp_header_refs", {}).get(name, {}).items()
            }
            cls = (
                StreamableHttpServerConfig
                if server["transport"] == "streamable-http"
                else SseServerConfig
            )
            servers[name] = cls(url=server["url"], headers=headers or None)
    if servers:
        bridge = WorkspaceBridgedMCPToolProvider(
            config=MCPConfig(mcpServers=servers),
            artifact_dir=config.get("mcp_artifact_dir", "/workspace-share/mcp_results"),
            persist_threshold_bytes=config.get("mcp_spill_threshold_bytes", 100 * 1024),
            cacheable_tools=config.get("cacheable_mcp_tools", ()),
        )
        providers.extend([bridge, bridge.preview_tool()])
    if code_enabled:
        providers.append(
            TaskCodeExecToolProvider(
                shell_timeout=shell_timeout_seconds,
                artifact_root=Path(config["log_dir"]) / "code-workspaces",
            )
        )
    agent = Agent(
        client=client,
        name="stirrup",
        max_turns=config["max_turns"],
        tools=providers,
        finish_tool=build_finish_tool(
            config["log_dir"],
            answer_path=config.get("answer_path"),
            answer_format=config.get("answer_format", "text"),
            require_answer=not code_enabled,
            output_roots=config.get("output_roots"),
        ),
        context_summarization_cutoff=config.get("context_summarization_cutoff", 0.75),
        logger=build_full_summary_logger(),
        system_prompt=build_system_prompt(config),
    )
    instruction = config["instruction"]
    if code_enabled:
        instruction += "\n\ncode_exec starts in a private workspace retained in agent artifacts. It is not shared with sidecars. Use absolute task paths; the task instruction defines required deliverables."
    log_dir = Path(config["log_dir"])
    with (
        record_usage(log_dir / "stirrup-usage.json"),
        time_remaining_warnings(client, time_budget_seconds),
    ):
        async with agent.session(cache_on_interrupt=False) as session:
            _, history, _ = await session.run(instruction)
    history_path = log_dir / "stirrup-history.json.tmp"
    history_path.write_text(
        json.dumps(
            [
                [
                    credentials.redact(message.model_dump(mode="json"), secrets)
                    for message in group
                ]
                for group in history
            ]
        ),
        encoding="utf-8",
    )
    history_path.replace(history_path.with_suffix(""))


if __name__ == "__main__":
    asyncio.run(run(json.loads(sys.argv[1])))
