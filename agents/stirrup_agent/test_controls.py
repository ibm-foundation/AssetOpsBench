from pathlib import Path
import pytest
from agents.stirrup_agent.adapter import StirrupAgent
from agents.stirrup_agent.runner import build_system_prompt, build_full_summary_logger
from agents.stirrup_agent.finish_tool import build_finish_tool, TaskFinishParams


def config(code):
    return dict(
        code_enabled=code, shell_timeout_sec=60, time_budget_sec=120, max_turns=11
    )


def test_tools_only_prompt_does_not_advertise_code():
    prompt = build_system_prompt(config(False))
    assert "Python and common data libraries" not in prompt
    assert "code_exec timeout" not in prompt
    assert "finish.answer" in prompt
    assert "11" in prompt
    assert "read_mcp_artifact" in prompt


def test_scientific_code_prompt_and_budget():
    prompt = build_system_prompt(config(True))
    for module in [
        "numpy",
        "pandas",
        "scipy",
        "sklearn",
        "statsmodels",
        "matplotlib",
        "seaborn",
        "joblib",
        "threadpoolctl",
        "pywt",
    ]:
        assert module in prompt
    assert "/workspace-share/inputs" in prompt


def test_summarization_cutoff_and_temperature():
    agent = StirrupAgent(
        logs_dir=Path("unused"),
        context_window_tokens=100000,
        shell_timeout_sec=60,
        time_budget_sec=120,
        temperature=0.2,
    )
    assert agent.options.context_summarization_cutoff * 100000 == 75000
    assert agent.options.temperature == 0.2


def test_full_summary_is_not_truncated(capsys):
    text = "x" * 1200 + "SUMMARY_END"
    build_full_summary_logger().context_summarization_complete(text, "bridge")
    assert "SUMMARY_END" in capsys.readouterr().out


@pytest.mark.anyio
async def test_finish_captures_direct_answer_without_code(tmp_path):
    target = tmp_path / "answer.txt"
    finish = build_finish_tool(tmp_path, answer_path=str(target))
    result = await finish.executor(TaskFinishParams(answer=" 42 ", reason="done"))
    assert result.success
    assert target.read_text() == "42"
    assert (tmp_path / "final-answer.json").exists()


@pytest.mark.anyio
async def test_finish_does_not_accept_missing_claimed_files(tmp_path):
    result = await build_finish_tool(tmp_path).executor(
        TaskFinishParams(answer="42", paths=["/app/output/does-not-exist-test"])
    )
    assert not result.success


@pytest.mark.anyio
async def test_json_finish_preserves_output_contract(tmp_path):
    target = tmp_path / "answer.json"
    tool = build_finish_tool(tmp_path, answer_path=str(target), answer_format="json")
    assert not (await tool.executor(TaskFinishParams(answer="not JSON"))).success
    assert not target.exists()


@pytest.mark.anyio
async def test_code_workspace_nested_outputs_are_retained(tmp_path):
    from agents.stirrup_agent.runner import TaskCodeExecToolProvider

    provider = TaskCodeExecToolProvider(
        artifact_root=tmp_path / "agent" / "code-workspaces"
    )
    async with provider:
        directory = provider.temp_dir
        (directory / "nested").mkdir()
        (directory / "nested/solver.py").write_text("print(42)\n")
    assert provider.temp_dir is None
    assert (directory / "nested/solver.py").read_text() == "print(42)\n"


def test_retired_nested_docker_option_is_rejected():
    with pytest.raises(ValueError, match="code_backend"):
        StirrupAgent(
            logs_dir=Path("unused"),
            context_window_tokens=100000,
            shell_timeout_sec=60,
            time_budget_sec=120,
            code_backend="docker",
        )


def test_domain_grounding_and_fresh_shell_guidance():
    prompt = build_system_prompt(config(True))
    assert "requested output format" in prompt
    assert "fresh shell" in prompt
    assert "backing databases" in prompt


@pytest.mark.anyio
async def test_finish_accepts_existing_file_in_configured_output_root(tmp_path):
    root = tmp_path / "customer-outputs"
    root.mkdir()
    output = root / "report.txt"
    output.write_text("synthetic output")
    tool = build_finish_tool(output_roots=[str(root)])
    result = await tool.executor(TaskFinishParams(paths=[str(output)]))
    assert result.success


@pytest.mark.anyio
async def test_finish_rejects_existing_file_outside_configured_output_root(tmp_path):
    root = tmp_path / "allowed"
    root.mkdir()
    output = tmp_path / "outside.txt"
    output.write_text("synthetic output")
    tool = build_finish_tool(output_roots=[str(root)])
    assert not (await tool.executor(TaskFinishParams(paths=[str(output)]))).success
    traversal = root / ".." / "outside.txt"
    assert not (await tool.executor(TaskFinishParams(paths=[str(traversal)]))).success
    link = root / "escape.txt"
    link.symlink_to(output)
    assert not (await tool.executor(TaskFinishParams(paths=[str(link)]))).success


@pytest.mark.anyio
async def test_finish_rejects_missing_file_in_configured_output_root(tmp_path):
    tool = build_finish_tool(output_roots=[str(tmp_path)])
    assert not (await tool.executor(TaskFinishParams(paths=[str(tmp_path / 'missing.txt')]))).success


@pytest.mark.parametrize("roots", [[], ["relative"], ["/"], ["/aob-output-root-placeholder/.."]])
def test_invalid_output_roots_fail_configuration(roots):
    with pytest.raises(ValueError, match="output_roots"):
        build_finish_tool(output_roots=roots)
    with pytest.raises(ValueError, match="output_roots"):
        StirrupAgent(
            logs_dir=Path("unused"), context_window_tokens=10000,
            shell_timeout_sec=60, time_budget_sec=120, output_roots=roots,
        )
