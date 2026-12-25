"""Exercise the scientific server layer over MCP, without tasks, data or weights."""
import asyncio
import os
import socket
import subprocess
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def check():
    environment = dict(os.environ, COUCHDB_URL="http://127.0.0.1:5984")
    process = subprocess.Popen(
        [sys.executable, "-m", "servers.http", "--server", "tsfm", "--host", "127.0.0.1"],
        env=environment,
    )
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError("TSFM server exited before readiness")
            try:
                with socket.create_connection(("127.0.0.1", 8000), timeout=0.2):
                    break
            except OSError:
                await asyncio.sleep(0.25)
        else:
            raise TimeoutError("TSFM server did not start")
        async with streamablehttp_client("http://127.0.0.1:8000/mcp") as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert "run_recipe" in {tool.name for tool in tools.tools}
                print(f"PASS: scientific server initialized over MCP; {len(tools.tools)} tools discovered")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == "__main__":
    asyncio.run(check())
