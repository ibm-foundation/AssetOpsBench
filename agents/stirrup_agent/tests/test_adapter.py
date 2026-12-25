"""Test the adapter and real LiteLLM/code_exec path without paid inference."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from harbor.agents.installed.base import (
    AgentAuthenticationError,
    ModelNotFoundError,
    UnsupportedModelParametersError,
)
from harbor.environments.base import ExecResult
from harbor.models.agent.context import AgentContext
from harbor.models.job.config import RetryConfig
from harbor.models.trajectories import Trajectory
from harbor.utils.trajectory_validator import TrajectoryValidator
from litellm import ModelResponse

from agents.stirrup_agent import credentials
from agents.stirrup_agent.adapter import StirrupAgent
from agents.stirrup_agent.runner import TaskCodeExecToolProvider, run


def tool_call_response(call_id, name, args):
    """A chat completion with one tool call, 10 prompt and 2 completion tokens."""
    return (
        ModelResponse(
            model="test",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "tool_calls",
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(args),
                                },
                            }
                        ],
                    },
                }
            ],
            usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        )
        .model_dump_json()
        .encode()
    )


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def test_execution_budgets_are_required(self):
        with self.assertRaises(ValueError) as caught:
            StirrupAgent(
                logs_dir=Path("unused"),
                model_name="openai/test",
                context_window_tokens=20_000,
            )
        message = str(caught.exception)
        self.assertIn("shell_timeout_sec", message)
        self.assertIn("time_budget_sec", message)

    async def test_install_check_matches_locked_versions(self):
        agent = StirrupAgent(
            logs_dir=Path("unused"),
            model_name="openai/test",
            context_window_tokens=20_000,
            shell_timeout_sec=1,
            time_budget_sec=1,
            max_turns=1,
        )
        with patch.object(agent, "exec_as_agent", new=AsyncMock()) as execute:
            await agent.install(None)
        command = execute.await_args.kwargs["command"]
        lock = Path(__file__).parents[1].joinpath("requirements.txt").read_text()
        for package in ("stirrup", "litellm"):
            pin = next(
                line for line in lock.splitlines() if line.startswith(f"{package}==")
            )
            self.assertIn(pin.removeprefix(f"{package}=="), command)

    async def test_provider_failures_remain_classified_and_redacted(self):
        cases = (
            ("litellm.AuthenticationError: Invalid API key", AgentAuthenticationError),
            ("litellm.NotFoundError: model unavailable", ModelNotFoundError),
            ("litellm.UnsupportedParamsError: reasoning_effort", UnsupportedModelParametersError),
        )
        for message, error in cases:
            with self.subTest(error=error.__name__), tempfile.TemporaryDirectory(prefix="adapter failure ") as directory:
                path = Path(directory)
                key = "local-test-key-[.+/secret]"
                runner = path / "failing_runner.py"
                runner.write_text(
                    "import os, sys\n"
                    "print('started', flush=True)\n"
                    f"print({message!r} + ': ' + os.environ['LITELLM_API_KEY'], file=sys.stderr)\n"
                    "sys.exit(7)\n"
                )
                agent = StirrupAgent(
                    logs_dir=path, environment_logs_dir=path,
                    model_name="openai/test", context_window_tokens=20_000,
                    shell_timeout_sec=600, time_budget_sec=3_600,
                    extra_env={"LITELLM_API_KEY": key},
                )
                agent.VENV = sys.prefix

                async def execute(command, **kwargs):
                    command = command.replace("/installed-agent/stirrup/runner.py", shlex.quote(str(runner)))
                    command = command.replace(
                        "/installed-agent/stirrup/credentials.py",
                        shlex.quote(str(Path(credentials.__file__))),
                    )
                    result = subprocess.run(
                        ["bash", "-c", command], env={**os.environ, **kwargs["env"]},
                        cwd=directory, capture_output=True, text=True, timeout=10,
                    )
                    return ExecResult(return_code=result.returncode, stdout=result.stdout, stderr=result.stderr)

                environment = SimpleNamespace(upload_file=AsyncMock(), exec=execute)
                with self.assertRaises(error) as caught:
                    await agent.run("test", environment, AgentContext())
                self.assertIn("exit 7", str(caught.exception))
                self.assertIn(error.__name__, RetryConfig().exclude_exceptions)
                for output in (str(caught.exception), (path / "stirrup.log").read_text()):
                    self.assertIn(message, output)
                    self.assertIn("started", output)
                    self.assertIn("[REDACTED]", output)
                    self.assertNotIn(key, output)

    def test_scoped_credentials_override_ambient_credentials(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "ambient"}):  # pragma: allowlist secret -- synthetic test fixture
            agent = StirrupAgent(
                logs_dir=Path("unused"),
                model_name="anthropic/test",
                context_window_tokens=20_000,
                shell_timeout_sec=600,
                time_budget_sec=3_600,
                extra_env={"ANTHROPIC_API_KEY": "scoped"},  # pragma: allowlist secret -- synthetic test fixture
                base_url="http://gateway.example/v1",
            )
            self.assertEqual(
                agent.model_connection.env,
                {
                    "LITELLM_API_KEY": "scoped",  # pragma: allowlist secret -- synthetic test fixture
                    "LITELLM_BASE_URL": "http://gateway.example/v1",
                },
            )

    async def test_authenticated_runner_omits_shell_and_redacts_history(self):
        model_key = "synthetic-model-value"
        mcp_token = "synthetic-header-value"
        response = ModelResponse.model_validate_json(
            tool_call_response("1", "finish", {"answer": "42"})
        )
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(
                os.environ,
                {
                    "LITELLM_API_KEY": model_key,
                    "MCP_AUTH_TEST": f"Bearer {mcp_token}",
                },
            ),
            patch(
                "stirrup.clients.litellm_client.acompletion", new_callable=AsyncMock
            ) as complete,
        ):
            complete.return_value = response
            await run(
                {
                    "model": "openai/test",
                    "context_window_tokens": 10_000,
                    "max_tokens": 1_024,
                    "max_turns": 2,
                    "shell_timeout_sec": 60,
                    "time_budget_sec": 120,
                    "reasoning_effort": None,
                    "instruction": f"Simulate echoed credentials {model_key} and {mcp_token}",
                    "log_dir": directory,
                }
            )
            call = complete.call_args.kwargs
            self.assertEqual(call["api_key"], model_key)
            self.assertEqual(
                [tool["function"]["name"] for tool in call["tools"]], ["finish"]
            )
            agent = StirrupAgent(
                logs_dir=Path(directory),
                model_name="openai/test",
                context_window_tokens=10_000,
                shell_timeout_sec=60,
                time_budget_sec=120,
            )
            agent.populate_context_post_run(AgentContext())
            for name in ("stirrup-history.json", "trajectory.json"):
                content = (Path(directory) / name).read_text()
                self.assertIn("[REDACTED]", content)
                self.assertNotIn(model_key, content)
                self.assertNotIn(mcp_token, content)

    async def test_litellm_code_exec_and_harbor_usage_totals(self):
        requests = []
        shell_timeouts = []

        class RecordingTaskCodeExecToolProvider(TaskCodeExecToolProvider):
            def __init__(self, *args, **kwargs):
                shell_timeouts.append(kwargs.get("shell_timeout"))
                super().__init__(*args, **kwargs)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers["Authorization"], body))
                name, args = (
                    ("code_exec", {"cmd": code_command})
                    if len(requests) == 1
                    # Finish must honor the configured customer output root.
                    else (
                        "finish",
                        {
                            "reason": "Done",
                            "paths": [str(custom_output)],
                        },
                    )
                )
                response = tool_call_response(str(len(requests)), name, args)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response)))
                # A LiteLLM proxy reports each call's cost in this header.
                self.send_header("x-litellm-response-cost", "0.125")
                self.end_headers()
                self.wfile.write(response)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with (
                tempfile.TemporaryDirectory() as directory,
                patch.dict(
                    os.environ,
                    {
                        # code_exec runs `python`; resolve it to the test interpreter.
                        "PATH": os.pathsep.join(
                            (str(Path(sys.executable).parent), os.environ["PATH"])
                        ),
                        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
                        "LITELLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                    },
                    clear=True,
                ),
                patch(
                    "agents.stirrup_agent.runner.TaskCodeExecToolProvider",
                    RecordingTaskCodeExecToolProvider,
                ),
            ):
                custom_output = Path(directory) / "customer-deliverables" / "report.txt"
                # The requested file can be produced by another tool/service.
                # Keep host-side code_exec in its local workspace; this test
                # exercises forwarding and validation of that durable artifact.
                custom_output.parent.mkdir()
                custom_output.write_text("42")
                code_command = (
                    "python -c 'import os; assert not any(k == \"LITELLM_API_KEY\" or "
                    "k.startswith(\"MCP_AUTH_\") for k in os.environ); print(6 * 7)'"
                )
                await run(
                    {
                        "code_enabled": True,
                        "model": "openai/test",
                        "context_window_tokens": 10_000,
                        "max_tokens": 1_024,
                        "max_turns": 3,
                        "shell_timeout_sec": 90,
                        "time_budget_sec": 120,
                        "reasoning_effort": None,
                        "instruction": "Calculate six times seven.",
                        "log_dir": directory,
                        "output_roots": [str(custom_output.parent)],
                    }
                )
                agent = StirrupAgent(
                    logs_dir=Path(directory),
                    model_name="openai/test",
                    context_window_tokens=10_000,
                    shell_timeout_sec=600,
                    time_budget_sec=120,
                )
                self.assertEqual(custom_output.read_text(), "42")
                finish_record = json.loads((Path(directory) / "final-answer.json").read_text())
                self.assertEqual(finish_record["paths"], [str(custom_output)])
                context = AgentContext()
                agent.populate_context_post_run(context)
                self.assertEqual(
                    (context.n_input_tokens, context.n_output_tokens, context.cost_usd),
                    (20, 4, 0.25),
                )
                path = Path(directory) / "trajectory.json"
                validator = TrajectoryValidator()
                self.assertTrue(validator.validate(str(path)), validator.get_errors())
                trajectory = Trajectory.model_validate_json(path.read_text())
                self.assertTrue(agent.capabilities.atif)
                self.assertEqual(trajectory.agent.model_name, "openai/test")
                self.assertEqual(trajectory.final_metrics.total_prompt_tokens, 20)
                self.assertEqual(trajectory.final_metrics.total_completion_tokens, 4)
                self.assertIn("Python and common data libraries are already installed", trajectory.steps[0].message)
                agent_steps = [s for s in trajectory.steps if s.source == "agent"]
                self.assertEqual(
                    [s.tool_calls[0].function_name for s in agent_steps],
                    ["code_exec", "finish"],
                )
                for step in agent_steps:
                    self.assertEqual(
                        step.observation.results[0].source_call_id,
                        step.tool_calls[0].tool_call_id,
                    )
                self.assertIn("42", agent_steps[0].observation.results[0].content)
                self.assertEqual(agent_steps[1].observation.results[0].content, "Done")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(len(requests), 2)
        self.assertEqual(shell_timeouts, [90])
        for request in requests:
            messages = json.dumps(request[2]["messages"])
            self.assertEqual(messages.count("approximately 2 minutes remaining"), 1)
            self.assertIn(
                "- Maximum agent wall-clock budget: 120 seconds (2 minutes)", messages
            )
            self.assertIn(
                "- Maximum code_exec timeout: 90 seconds (2 minutes)", messages
            )
            self.assertIn(
                "Follow the task's required output paths and formats.",
                messages,
            )
        self.assertEqual(
            requests[0][:2], ("/v1/chat/completions", "Bearer unused")
        )
        self.assertEqual(requests[0][2]["model"], "test")
        tools = {tool["function"]["name"]: tool for tool in requests[0][2]["tools"]}
        self.assertEqual(set(tools), {"code_exec", "finish"})
        self.assertEqual(
            set(tools["finish"]["function"]["parameters"]["properties"]), {"answer", "reason", "paths"}
        )
        observations = [m for m in requests[1][2]["messages"] if m["role"] == "tool"]
        self.assertIn("<exit_code>0</exit_code>", json.dumps(observations))
        self.assertIn("42", json.dumps(observations))

    async def test_usage_totals_survive_a_failed_call(self):
        # Each listed call succeeds with that cost header (None: no header, so
        # LiteLLM has no price for the test model); the next call fails.
        for costs, expected in (
            (["0.5", "0.25"], (20, 4, 0.75)),
            (["0.5", None], (20, 4, None)),
        ):
            with self.subTest(costs=costs):

                class Handler(BaseHTTPRequestHandler):
                    calls = 0

                    def log_message(self, *args):
                        pass

                    def do_POST(self):
                        self.rfile.read(int(self.headers["Content-Length"]))
                        Handler.calls += 1
                        if Handler.calls > len(costs):
                            status, cost = 400, None
                            response = b'{"error": {"message": "rejected"}}'
                        else:
                            status, cost = 200, costs[Handler.calls - 1]
                            response = tool_call_response(
                                str(Handler.calls), "finish", {"reason": "missing required answer"}
                            )
                        self.send_response(status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(response)))
                        if cost is not None:
                            self.send_header("x-litellm-response-cost", cost)
                        self.end_headers()
                        self.wfile.write(response)

                server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    with (
                        tempfile.TemporaryDirectory() as directory,
                        patch.dict(
                            os.environ,
                            {
                                "LITELLM_API_KEY": "local-test-key",  # pragma: allowlist secret -- synthetic test fixture
                                "LITELLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                            },
                        ),
                    ):
                        with self.assertRaisesRegex(Exception, "rejected"):
                            await run(
                                {
                                    "model": "openai/test",
                                    "context_window_tokens": 10_000,
                                    "max_tokens": 1_024,
                                    "max_turns": 5,
                                    "shell_timeout_sec": 600,
                                    "time_budget_sec": 3_600,
                                    "reasoning_effort": None,
                                    "instruction": "Run true.",
                                    "log_dir": directory,
                                }
                            )
                        context = AgentContext()
                        StirrupAgent(
                            logs_dir=Path(directory),
                            model_name="openai/test",
                            context_window_tokens=10_000,
                            shell_timeout_sec=600,
                            time_budget_sec=3_600,
                        ).populate_context_post_run(context)
                        self.assertEqual(
                            (
                                context.n_input_tokens,
                                context.n_output_tokens,
                                context.cost_usd,
                            ),
                            expected,
                        )
                finally:
                    server.shutdown()
                    server.server_close()
                self.assertEqual(Handler.calls, len(costs) + 1)


if __name__ == "__main__":
    unittest.main()
