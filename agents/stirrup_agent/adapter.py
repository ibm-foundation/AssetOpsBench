"""Run Stirrup inside Harbor 0.25 task containers."""

import json
import shlex
from pathlib import Path

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent, with_prompt_template
from harbor.agents.options import InstalledAgentOptions
from pydantic import Field, PositiveInt, field_validator
from typing import Literal

from agents.stirrup_agent.credentials import validate_code_access
from agents.stirrup_agent.trajectory import to_atif


class StirrupOptions(InstalledAgentOptions):
    context_window_tokens: PositiveInt
    shell_timeout_sec: PositiveInt
    time_budget_sec: PositiveInt
    code_enabled: bool = False
    temperature: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    context_summarization_cutoff: float = Field(default=0.75, gt=0, le=1)
    answer_path: str | None = None
    answer_format: Literal["text", "json"] = "text"
    output_roots: list[str] = Field(
        default_factory=lambda: ["/app/output", "/workspace-share", "/work"],
        description="Absolute directories containing task-owned reported output files",
    )

    mcp_spill_threshold_bytes: PositiveInt = 100 * 1024
    mcp_artifact_dir: str = "/workspace-share/mcp_results"
    cacheable_mcp_tools: list[str] = Field(default_factory=list)
    max_tokens: PositiveInt = 8_192
    max_turns: PositiveInt = 100

    @field_validator("output_roots")
    @classmethod
    def valid_output_roots(cls, roots):
        if not roots or any(
            not Path(root).is_absolute() or Path(root).resolve() == Path("/")
            for root in roots
        ):
            raise ValueError("output_roots must contain non-root absolute directories")
        return roots


class StirrupAgent(BaseInstalledAgent):
    options_model = StirrupOptions
    capabilities = AgentCapabilities(
        base_url=True,
        reasoning_effort=True,
        atif=True,
        mcp_servers=True,
        mcp_http_headers=True,
    )
    MODEL_CONNECTION = ModelConnectionSpec(
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["LITELLM_API_KEY"],
            base_url_candidate_names=["LITELLM_BASE_URL"],
        ),
        api_key_destination_names={"default": "LITELLM_API_KEY"},
        base_url_destination_names={"default": "LITELLM_BASE_URL"},
    )
    VENV = "/installed-agent/stirrup/venv"

    @staticmethod
    def name():
        return "stirrup"

    def get_version_command(self):
        return (
            f"{self.VENV}/bin/python -c "
            "'from importlib.metadata import version; print(version(\"stirrup\"))'"
        )

    async def install(self, environment):
        # Dependencies are baked into the shared task image; setup stays offline.
        check = (
            "from importlib.metadata import version; "
            f"assert version('stirrup') == {self._version or '0.2.1'!r}, "
            "'Rebuild the base image for this Stirrup version'; "
            "assert version('litellm') == '1.101.3'"
        )
        await self.exec_as_agent(
            environment,
            command=f"{self.VENV}/bin/python -c {shlex.quote(check)}",
        )

    @with_prompt_template
    async def run(self, instruction, environment, context):
        servers = [
            server.model_dump(mode="json", exclude={"headers"})
            for server in self.mcp_servers
        ]
        env = {**self.model_connection.env, **self.mcp_header_env.env}
        if self.options.code_enabled:
            # Harbor also projects extra_env into every exec under its original names.
            if self.extra_env.keys() - {"LITELLM_BASE_URL"}:
                raise ValueError(
                    "code_enabled only accepts LITELLM_BASE_URL in agent extra_env."
                )
            validate_code_access(env, servers)

        root = "/installed-agent/stirrup"
        for name in (
            "runner.py",
            "workspace_bridge.py",
            "finish_tool.py",
            "credentials.py",
        ):
            await environment.upload_file(
                Path(__file__).with_name(name), f"{root}/{name}"
            )
        config = self.options.model_dump(
            include={
                "context_window_tokens",
                "max_tokens",
                "max_turns",
                "reasoning_effort",
                "shell_timeout_sec",
                "time_budget_sec",
                "code_enabled",
                "temperature",
                "context_summarization_cutoff",
                "answer_path",
                "answer_format",
                "output_roots",
                "mcp_spill_threshold_bytes",
                "mcp_artifact_dir",
                "cacheable_mcp_tools",
            }
        )
        config.update(
            model=self.model_name,
            instruction=instruction,
            log_dir=str(self.environment_logs_dir),
            mcp_servers=servers,
            mcp_header_refs=self.mcp_header_env.refs,
        )
        log = shlex.quote(str(self.environment_logs_dir / "stirrup.log"))
        python = shlex.quote(self.VENV + "/bin/python")
        await self.exec_as_agent(
            environment,
            command=(
                f"mkdir -p {shlex.quote(str(self.environment_logs_dir))} && "
                f'export PATH={shlex.quote(self.VENV + "/bin")}:"$PATH" && '
                f"{python} {root}/runner.py {shlex.quote(json.dumps(config))} "
                f"2>&1 | {python} {root}/credentials.py | tee {log}"
            ),
            env={**env, "VIRTUAL_ENV": self.VENV},
            cwd="/work",
        )

    def populate_context_post_run(self, context):
        history = self.logs_dir / "stirrup-history.json"
        if history.exists():
            trajectory = to_atif(
                json.loads(history.read_text()),
                self.model_name,
                self.version() or "0.2.1",
            )
            (self.logs_dir / "trajectory.json").write_text(
                trajectory.model_dump_json(indent=2, exclude_none=True),
                encoding="utf-8",
            )
        path = self.logs_dir / "stirrup-usage.json"
        if path.exists():
            usage = json.loads(path.read_text())
            context.n_input_tokens = usage["n_input_tokens"]
            context.n_output_tokens = usage["n_output_tokens"]
            context.cost_usd = usage["cost_usd"]
