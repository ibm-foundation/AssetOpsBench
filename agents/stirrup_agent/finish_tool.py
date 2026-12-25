"""Structured finish with task-owned files and agent logs."""

import json
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from stirrup.core.models import Tool, ToolResult, ToolUseCountMetadata


class TaskFinishParams(BaseModel):
    answer: str | None = Field(
        default=None,
        description="Provide the user-facing answer here. Required when the shell is disabled or answer_path is set.",
    )
    reason: str = Field(
        default="",
        description="Operational reason for finishing; not a substitute for the answer.",
    )
    paths: list[str] = Field(
        default_factory=list,
        description="Report existing files in the allowed output directories. Use absolute task paths for deliverables.",
    )

    @field_validator("answer")
    @classmethod
    def answer_has_content(cls, value):
        if value is not None and not value.strip():
            raise ValueError("answer must contain non-whitespace content")
        return value


def structured_finish_answer(params):
    value = getattr(params, "answer", None)
    return value.strip() if isinstance(value, str) and value.strip() else None


def build_finish_tool(
    log_dir=None,
    *,
    answer_path=None,
    answer_format: Literal["text", "json"] = "text",
    require_answer=False,
    output_roots=None,
):
    roots = list(output_roots) if output_roots is not None else ["/app/output", "/workspace-share", "/work"]
    if not roots or any(
        not Path(root).is_absolute() or Path(root).resolve() == Path("/")
        for root in roots
    ):
        raise ValueError("output_roots must contain non-root absolute directories")
    if log_dir is not None:
        roots.append(str(Path(log_dir) / "code-workspaces"))

    async def finish(params):
        for name in params.paths:
            p = Path(name)
            if not p.is_absolute():
                from stirrup.core.agent import _SESSION_STATE

                state = _SESSION_STATE.get(None)
                workspace = getattr(getattr(state, "exec_env", None), "temp_dir", None)
                if workspace is not None:
                    p = Path(workspace) / p
            # Resolve each file before checking the task roots and retained code workspace.
            if (
                not p.is_absolute()
                or not any(
                    p.resolve().is_relative_to(Path(root).resolve())
                    for root in roots
                )
                or not p.is_file()
            ):
                return ToolResult(
                    content="Cannot finish: a reported durable output file is missing or outside task output roots.",
                    success=False,
                    metadata=ToolUseCountMetadata(),
                )
        answer = structured_finish_answer(params)
        if require_answer and answer is None:
            return ToolResult(
                content="Cannot finish: a direct answer is required in finish.answer.",
                success=False,
                metadata=ToolUseCountMetadata(),
            )
        if answer_path is not None:
            p = Path(answer_path)
            if not p.is_absolute():
                raise ValueError("configured answer_path must be absolute")
            if answer is None:
                return ToolResult(
                    content="Cannot finish: this configuration requires a structured answer.",
                    success=False,
                    metadata=ToolUseCountMetadata(),
                )
            if answer_format == "json":
                try:
                    json.loads(answer)
                except ValueError:
                    return ToolResult(
                        content="Cannot finish: answer must be valid JSON for this task output.",
                        success=False,
                        metadata=ToolUseCountMetadata(),
                    )
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(answer)
        if log_dir is not None:
            root = Path(log_dir)
            root.mkdir(parents=True, exist_ok=True)
            (root / "final-answer.json").write_text(
                json.dumps(
                    {"answer": answer, "reason": params.reason, "paths": params.paths}
                )
            )
        return ToolResult(
            content=answer if answer is not None else params.reason,
            metadata=ToolUseCountMetadata(),
        )

    return Tool(
        name="finish",
        description="Finish after satisfying the task. Provide answer for a direct response; file-based tasks must have their required files in place. reason is operational metadata.",
        parameters=TaskFinishParams,
        executor=finish,
    )


FINISH_TOOL = build_finish_tool()
