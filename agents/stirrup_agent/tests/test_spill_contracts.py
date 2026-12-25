"""MCP spill integrity, bounded previews and mutation consistency."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel
from stirrup.core.models import Tool, ToolResult, ToolUseCountMetadata
from stirrup.tools.mcp import MCPConfig

from agents.stirrup_agent.runner import TaskCodeExecToolProvider
from agents.stirrup_agent.workspace_bridge import (
    WorkspaceBridgedMCPToolProvider,
    SharedArtifactStore,
    PreviewParams,
)


class Params(BaseModel):
    pass


def tool(name, content, calls, success=True):
    async def execute(params):
        calls.append(name)
        return ToolResult(
            content=content, success=success, metadata=ToolUseCountMetadata()
        )

    return Tool(name=name, description="fixture", parameters=Params, executor=execute)


def provider(tmp_path, **kwargs):
    return WorkspaceBridgedMCPToolProvider(
        MCPConfig(mcpServers={}),
        artifact_dir=str(tmp_path / "mcp_results"),
        persist_threshold_bytes=1024,
        **kwargs,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "name", ["wo__list_workorders", "iot__history", "tsfm__run_recipe"]
)
async def test_full_result_round_trips_without_inline_data(tmp_path, name):
    p = provider(tmp_path)
    content = json.dumps({"rows": ["UNIQUE_RAW_SENTINEL" + "ü" * 2000]})
    result = await p._wrap_tool(tool(name, content, [])).executor(Params())
    assert "UNIQUE_RAW_SENTINEL" not in result.content
    handle = json.loads(result.content)
    data = Path(handle["workspace_file"]).read_bytes()
    assert data == content.encode("utf-8")
    assert hashlib.sha256(data).hexdigest() == handle["sha256"]


@pytest.mark.anyio
async def test_customer_tools_not_cached_by_default(tmp_path):
    p = provider(tmp_path)
    calls = []
    wrapped = p._wrap_tool(tool("customer__operation", "x" * 2000, calls))
    await wrapped.executor(Params())
    await wrapped.executor(Params())
    assert len(calls) == 2


@pytest.mark.anyio
async def test_unknown_failed_operation_invalidates_reads(tmp_path):
    p = provider(tmp_path, cacheable_tools={"customer__read"})
    calls = []
    read = p._wrap_tool(tool("customer__read", "x" * 2000, calls))
    await read.executor(Params())
    await p._wrap_tool(
        tool("customer__partial_write", "error", [], success=False)
    ).executor(Params())
    await read.executor(Params())
    assert len(calls) == 2


@pytest.mark.anyio
async def test_large_errors_stay_failed_and_out_of_context(tmp_path):
    p = provider(tmp_path)
    result = await p._wrap_tool(
        tool("customer__error", "sensitive error details" * 1000, [], success=False)
    ).executor(Params())
    assert result.success is False
    assert "sensitive error details" not in result.content
    assert json.loads(result.content)["bytes"] > 1024


@pytest.mark.anyio
async def test_mcp_protocol_errors_preserve_failure_flag(tmp_path):
    p = provider(tmp_path)
    p._tools = {
        "customer": [
            {"name": "operation", "schema": {"type": "object", "properties": {}}}
        ]
    }
    p._servers = {
        "customer": SimpleNamespace(
            call_tool=AsyncMock(
                return_value=CallToolResult(
                    content=[TextContent(type="text", text="failure")], isError=True
                )
            )
        )
    }
    result = await p.get_all_tools()[0].executor(Params())
    assert result.success is False
    assert result.content == "failure"


@pytest.mark.anyio
async def test_structured_only_response_not_lost(tmp_path):
    p = provider(tmp_path)
    p._tools = {
        "customer": [
            {"name": "operation", "schema": {"type": "object", "properties": {}}}
        ]
    }
    p._servers = {
        "customer": SimpleNamespace(
            call_tool=AsyncMock(
                return_value=CallToolResult(content=[], structuredContent={"value": 42})
            )
        )
    }
    assert json.loads((await p.get_all_tools()[0].executor(Params())).content) == {
        "value": 42
    }


@pytest.mark.anyio
async def test_preview_is_bounded_and_integrity_checked(tmp_path):
    p = provider(tmp_path)
    result = await p._wrap_tool(tool("customer__read", "x" * 20000, [])).executor(
        Params()
    )
    path = json.loads(result.content)["workspace_file"]
    preview = await p.preview_tool().executor(PreviewParams(workspace_file=path))
    data = json.loads(preview.content)
    assert len(data["text"].encode()) == 4096
    assert data["truncated"]
    with pytest.raises(ValueError):
        PreviewParams(workspace_file=path, max_bytes=100000)
    Path(path).write_bytes(b"corrupt")
    assert not (
        await p.preview_tool().executor(PreviewParams(workspace_file=path))
    ).success


@pytest.mark.anyio
async def test_spill_survives_code_session_cleanup(tmp_path):
    p = provider(tmp_path)
    async with TaskCodeExecToolProvider() as code:
        result = await p._wrap_tool(tool("customer__read", "x" * 2000, [])).executor(
            Params()
        )
        path = Path(json.loads(result.content)["workspace_file"])
        assert path.read_bytes() == b"x" * 2000
    assert path.read_bytes() == b"x" * 2000


@pytest.mark.anyio
async def test_store_rejects_parent_and_symlink_escape(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    store = SharedArtifactStore(root)
    outside = tmp_path / "outside"
    outside.write_text("untouched")
    (root / "link").symlink_to(outside)
    for path in [str(outside), str(root / "link")]:
        with pytest.raises(ValueError):
            await store.write_file_bytes(path, b"bad")
    assert outside.read_text() == "untouched"


@pytest.mark.anyio
async def test_non_text_content_spills_as_lossless_json(tmp_path):
    import base64
    import io
    from PIL import Image
    from stirrup.core.models import ImageContentBlock

    image = io.BytesIO()
    Image.new("RGB", (1, 1)).save(image, format="PNG")
    content = ["x" * 2000, ImageContentBlock(data=image.getvalue())]
    p = provider(tmp_path)
    result = await p._wrap_tool(tool("customer__mixed", content, [])).executor(Params())
    handle = json.loads(result.content)
    assert handle["serialization"] == "stirrup_content_json"
    assert json.loads(Path(handle["workspace_file"]).read_text()) == [
        content[0],
        content[1].model_dump(mode="json"),
    ]


def test_known_mutations_cannot_be_opted_into_caching(tmp_path):
    with pytest.raises(ValueError, match="mutating"):
        provider(tmp_path, cacheable_tools={"wo__update_workorder"})


@pytest.mark.anyio
async def test_inflight_read_not_cached_after_write(tmp_path):
    import asyncio

    p = provider(tmp_path, cacheable_tools={"customer__read"})
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def read(params):
        calls.append("read")
        if len(calls) == 1:
            started.set()
            await release.wait()
        return ToolResult(content="x" * 2000, metadata=ToolUseCountMetadata())

    wrapped = p._wrap_tool(
        Tool(
            name="customer__read", description="read", parameters=Params, executor=read
        )
    )
    first = asyncio.create_task(wrapped.executor(Params()))
    await started.wait()
    await p._wrap_tool(tool("customer__write", "{}", [])).executor(Params())
    release.set()
    await first
    await wrapped.executor(Params())
    assert len(calls) == 2
