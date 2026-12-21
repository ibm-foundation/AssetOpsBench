"""Lossless MCP spill with durable Harbor workspaces and bounded previews.

Only explicitly listed tools can reuse cached artifacts. A failed write stops the call.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from json_schema_to_pydantic import create_model
from pydantic import BaseModel, Field
from stirrup.core.models import Tool, ToolResult, ToolUseCountMetadata
from stirrup.tools.mcp import MCPConfig, MCPToolProvider

DEFAULT_PERSIST_THRESHOLD_BYTES = 100 * 1024
KNOWN_MUTATING_TOOLS = frozenset(
    [
        "fmsr__add_failure_modes",
        "tsfm__deprecate_feature",
        "tsfm__deprecate_model",
        "tsfm__new_feature_version",
        "tsfm__new_model_version",
        "tsfm__register_feature",
        "tsfm__register_finetuned",
        "tsfm__register_model",
        "tsfm__run_plan",
        "tsfm__run_recipe",
        "tsfm__run_tabular_recipe",
        "tsfm__update_feature",
        "tsfm__update_model",
        "wo__approve_workorder",
        "wo__assign_technician",
        "wo__cancel_workorder",
        "wo__close_workorder",
        "wo__generate_work_order",
        "wo__update_workorder",
    ]
)


class MCPArtifactPersistenceError(RuntimeError):
    """Infrastructure failure; never substitute a truncated or inline large result."""


class SharedArtifactStore:
    """Atomic files outside the code provider's temporary-directory lifecycle."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        if not self.root.is_absolute():
            raise ValueError("artifact directory must be absolute")

    def _path(self, path: str) -> Path:
        resolved = Path(path).resolve()
        if (
            not resolved.is_relative_to(self.root.resolve())
            or resolved == self.root.resolve()
        ):
            raise ValueError("artifact path is outside its declared directory")
        return resolved

    async def read_file_bytes(self, path: str) -> bytes:
        return self._path(path).read_bytes()

    async def write_file_bytes(self, path: str, content: bytes) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self._path(path)
        # Generated artifacts are direct children; never create arbitrary paths.
        if target.parent != self.root.resolve():
            raise ValueError("nested artifact paths are not supported")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(content)
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class MCPResultArtifact:
    workspace_file: str
    tool: str
    arguments: dict[str, Any]
    bytes: int
    sha256: str
    serialization: str = "utf8_text"

    def tool_content(self, *, cached: bool = False) -> str:
        arguments = self.arguments
        raw_args = json.dumps(arguments, ensure_ascii=False, sort_keys=True).encode()
        if len(raw_args) > 2048:
            arguments = {
                "omitted_from_handle": True,
                "bytes": len(raw_args),
                "sha256": hashlib.sha256(raw_args).hexdigest(),
            }
        return json.dumps(
            {
                **asdict(self),
                "arguments": arguments,
                "artifact_type": "mcp_result",
                "cached": cached,
                "instruction": "The complete MCP result is in workspace_file. Process it in place with code_exec and print only required fields or aggregates; never dump the entire file. Without code access use read_mcp_artifact for a bounded preview. Shared /workspace-share paths are visible to declared sidecars; no host-path translation is needed.",
            },
            ensure_ascii=False,
            sort_keys=True,
        )


def _query_key(tool_name: str, arguments: dict[str, Any]) -> str:
    normalized = json.dumps(
        arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(f"{tool_name}:{normalized}".encode()).hexdigest()


def _payload(content):
    if isinstance(content, str):
        return content.encode("utf-8"), "utf8_text"
    # Preserve mixed/non-text content losslessly as serialized Stirrup content.
    serialized = (
        [x.model_dump(mode="json") if isinstance(x, BaseModel) else x for x in content]
        if isinstance(content, list)
        else content
    )
    return json.dumps(serialized, ensure_ascii=False, sort_keys=True).encode(
        "utf-8"
    ), "stirrup_content_json"


class PreviewParams(BaseModel):
    workspace_file: str = Field(
        description="Exact workspace_file from an MCP artifact handle."
    )
    offset_bytes: int = Field(default=0, ge=0)
    max_bytes: int = Field(default=4096, ge=1, le=8192)


class WorkspaceBridgedMCPToolProvider(MCPToolProvider):
    def __init__(
        self,
        config: MCPConfig,
        *,
        exec_env=None,
        artifact_dir="/workspace-share/mcp_results",
        persist_threshold_bytes=DEFAULT_PERSIST_THRESHOLD_BYTES,
        cacheable_tools=(),
    ):
        if persist_threshold_bytes <= 0:
            raise ValueError("persist_threshold_bytes must be positive")
        if not Path(artifact_dir).is_absolute():
            raise ValueError("artifact directory must be absolute")
        super().__init__(config=config)
        self._exec_env = exec_env or SharedArtifactStore(artifact_dir)
        self._artifact_dir = artifact_dir
        self._persist_threshold_bytes = persist_threshold_bytes
        self._cacheable_tools = frozenset(cacheable_tools)
        if self._cacheable_tools & KNOWN_MUTATING_TOOLS:
            raise ValueError("known mutating MCP tools cannot be cached")
        self._cache_epoch = 0
        self._active_mutations = 0
        self._artifacts: dict[str, MCPResultArtifact] = {}
        self._known_artifacts: dict[str, MCPResultArtifact] = {}

    async def _artifact_is_intact(self, artifact):
        try:
            payload = await self._exec_env.read_file_bytes(artifact.workspace_file)
            return hashlib.sha256(payload).hexdigest() == artifact.sha256
        except Exception:
            return False

    def get_all_tools(self):
        # Preserve MCP isError, which the Stirrup 0.2.1 provider discards.
        tools = []
        for server, descriptions in self._tools.items():
            for info in descriptions:
                name = info["name"]

                async def executor(params, _server=server, _name=name):
                    response = await self._servers[_server].call_tool(
                        _name, params.model_dump(mode="json")
                    )
                    content = self._convert_mcp_content(response.content)
                    if not response.content and response.structuredContent is not None:
                        content = json.dumps(
                            response.structuredContent, ensure_ascii=False
                        )
                    return ToolResult(
                        content=content,
                        success=not bool(response.isError),
                        metadata=ToolUseCountMetadata(),
                    )

                tools.append(
                    self._wrap_tool(
                        Tool(
                            name=f"{server}__{name}",
                            description=info.get("description") or name,
                            parameters=create_model(info.get("schema", {})),
                            executor=executor,
                        )
                    )
                )
        return tools

    def preview_tool(self):
        async def preview(params):
            artifact = self._known_artifacts.get(params.workspace_file)
            if artifact is None or not await self._artifact_is_intact(artifact):
                return ToolResult(
                    content="Unknown or modified MCP artifact; call the source tool again.",
                    success=False,
                    metadata=ToolUseCountMetadata(),
                )
            payload = await self._exec_env.read_file_bytes(artifact.workspace_file)
            end = min(len(payload), params.offset_bytes + params.max_bytes)
            result = {
                "workspace_file": artifact.workspace_file,
                "offset_bytes": params.offset_bytes,
                "next_offset_bytes": end,
                "total_bytes": len(payload),
                "text": payload[params.offset_bytes : end].decode(
                    "utf-8", errors="replace"
                ),
                "truncated": end < len(payload),
            }
            return ToolResult(
                content=json.dumps(result, ensure_ascii=False),
                metadata=ToolUseCountMetadata(),
            )

        return Tool(
            name="read_mcp_artifact",
            description="Preview up to 8192 bytes of a saved MCP result. Use code for aggregation when enabled.",
            parameters=PreviewParams,
            executor=preview,
        )

    def _wrap_tool(self, tool):
        original_executor = tool.executor

        async def executor(params):
            arguments = params.model_dump(mode="json")
            key = _query_key(tool.name, arguments)
            cacheable = tool.name in self._cacheable_tools
            epoch = self._cache_epoch
            artifact = (
                self._artifacts.get(key)
                if cacheable and not self._active_mutations
                else None
            )
            if (
                artifact is not None
                and await self._artifact_is_intact(artifact)
                and epoch == self._cache_epoch
                and not self._active_mutations
            ):
                return ToolResult(
                    content=artifact.tool_content(cached=True),
                    metadata=ToolUseCountMetadata(),
                )
            # Unknown operations may mutate, including partially failing writes.
            if not cacheable:
                self._active_mutations += 1
                self._cache_epoch += 1
                self._artifacts.clear()
            try:
                result = await original_executor(params)
            finally:
                if not cacheable:
                    self._active_mutations -= 1
                    self._cache_epoch += 1
                    self._artifacts.clear()
            payload, serialization = _payload(result.content)
            if len(payload) <= self._persist_threshold_bytes:
                return result
            content_hash = hashlib.sha256(payload).hexdigest()
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", tool.name)[:96]
            try:
                json.loads(payload)
                extension = "json"
            except (ValueError, UnicodeError):
                extension = "txt"
            path = str(
                Path(self._artifact_dir)
                / f"{safe_name}_{key[:12]}_{content_hash}.{extension}"
            )
            try:
                await self._exec_env.write_file_bytes(path, payload)
                if await self._exec_env.read_file_bytes(path) != payload:
                    raise OSError("persisted artifact differs from MCP result")
            except Exception as exc:
                raise MCPArtifactPersistenceError(
                    f"Could not persist oversized result from {tool.name}; refusing inline fallback"
                ) from exc
            artifact = MCPResultArtifact(
                path, tool.name, arguments, len(payload), content_hash, serialization
            )
            self._known_artifacts[path] = artifact
            if (
                cacheable
                and result.success
                and epoch == self._cache_epoch
                and not self._active_mutations
            ):
                self._artifacts[key] = artifact
            return ToolResult(
                content=artifact.tool_content(),
                success=result.success,
                metadata=result.metadata,
            )

        return Tool(
            name=tool.name,
            description=tool.description,
            parameters=tool.parameters,
            executor=executor,
        )
