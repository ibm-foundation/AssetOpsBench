"""Call one MCP tool over HTTP and return its result, or stop on any protocol or tool error."""
import asyncio

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def _call(server, tool, arguments):
    async with streamablehttp_client(f"http://{server}-mcp:8000/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await session.call_tool(tool, arguments)


def call(server, tool, **arguments):
    reply = asyncio.run(_call(server, tool, arguments))
    data = reply.structuredContent or {}
    data = data.get("result", data)
    if reply.isError or not data or data.get("error"):
        raise SystemExit(f"{server}.{tool} failed: {data or reply.content}")
    return data
