"""Synthetic MCP servers for checking mcp-tool. Invented data, no database, not a benchmark task.

  python fixture_server.py {plant,records,fault} [--host H] [--port N] [--allowed-host NAME:PORT]

plant    reads: a catalogue in pages of two, a large answer, a file export and a refused request
records  writes: notes are appended to notes.jsonl, so every write that happened can be counted
fault    a slow tool, and a write whose answer is lost because the server stops

Environment: FIXTURE_STATE (folder of notes.jsonl), FIXTURE_SHARE (folder shared with the client),
FIXTURE_LOG (request log file, optional).
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

import anyio
import mcp.types as t
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

STATE = Path(os.environ.get("FIXTURE_STATE", "/state"))
SHARE = Path(os.environ.get("FIXTURE_SHARE", "/workspace-share"))
PAGE = 2
COUNT = 4000
# name: (mean, swing). The highest peak and the highest mean belong to different sensors.
SENSORS = {"P1-FLOW": (3.0, 0.4), "P1-IN-PRES": (4.1, 0.2), "P1-MOTOR-TEMP": (6.2, 0.3), "P1-OUT-PRES": (5.0, 3.5), "P1-VIB": (2.2, 1.0)}


def readings(sensor):
    if sensor not in SENSORS:
        raise ValueError(f"no sensor named {sensor!r}")
    mean, swing = SENSORS[sensor]
    return [round(mean + swing * math.sin(i / 7), 4) for i in range(COUNT)]


def shared(path):
    full = (SHARE / path).resolve()
    if not full.is_relative_to(SHARE.resolve()):
        raise PermissionError("the path must stay inside the shared folder")
    return full


def notes():
    file = STATE / "notes.jsonl"
    return [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []


def append(note_id, text):
    with (STATE / "notes.jsonl").open("a") as f:
        f.write(json.dumps({"id": note_id, "text": text}) + "\n")


def plant(m):
    @m.tool()
    def list_sensors() -> dict[str, Any]:
        """List the sensors of pump P1. The pump is invented."""
        return {"sensors": sorted(SENSORS)}

    @m.tool()
    def read_sensor(sensor: str) -> dict[str, Any]:
        """Return every reading of one sensor. The answer is large."""
        return {"sensor": sensor, "readings": readings(sensor)}

    @m.tool()
    def export_sensor(sensor: str, path: str) -> dict[str, Any]:
        """Write one sensor's readings to a CSV file, given relative to the shared folder."""
        text = "value\n" + "".join(f"{x}\n" for x in readings(sensor))
        shared(path).write_text(text)
        return {"rows": COUNT, "sha256": hashlib.sha256(text.encode()).hexdigest()}

    @m.tool()
    def change_setpoint(sensor: str, value: float) -> dict[str, Any]:
        """Change a setpoint. Always refused: this server is read-only."""
        raise PermissionError("setpoints are read-only here")

    async def one_page(request):  # FastMCP sends its whole catalogue at once; this fixture sends pages
        tools = await m.list_tools()
        start = int(request.params.cursor) if request and request.params and request.params.cursor else 0
        end = start + PAGE
        return t.ServerResult(t.ListToolsResult(tools=tools[start:end], nextCursor=str(end) if end < len(tools) else None))
    m._mcp_server.request_handlers[t.ListToolsRequest] = one_page


def records(m):
    @m.tool()
    def add_note(note_id: str, text: str) -> dict[str, Any]:
        """Store a note. Every call stores one more entry."""
        append(note_id, text)
        return {"stored": note_id, "text": text}

    @m.tool()
    def get_notes(note_id: str) -> dict:  # a plain dict: the SDK answers in text only, without structuredContent
        """Return every entry stored under one note id, oldest first."""
        return {"texts": [x["text"] for x in notes() if x["id"] == note_id]}

    @m.tool()
    def file_digest(path: str) -> dict[str, Any]:
        """Return the size and SHA-256 of a file, given relative to the shared folder."""
        data = shared(path).read_bytes()
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def fault(m):
    @m.tool()
    async def slow(seconds: float, label: str = "") -> dict[str, Any]:
        """Answer after a delay."""
        await anyio.sleep(seconds)
        return {"label": label}

    @m.tool()
    async def write_and_stop(note_id: str) -> dict[str, Any]:
        """Store a note, then stop the server before it can answer."""
        append(note_id, "written before the server stopped")
        os._exit(1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("role", choices=("plant", "records", "fault"))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--allowed-host", action="append", default=[])
    a = p.parse_args()
    text = f"Synthetic {a.role} server.\n  All data is invented."
    m = FastMCP(a.role, instructions=text, host=a.host, port=a.port, transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=[f"localhost:{a.port}", f"127.0.0.1:{a.port}", *a.allowed_host]))
    {"plant": plant, "records": records, "fault": fault}[a.role](m)
    if os.environ.get("FIXTURE_LOG"):
        from servers import request_log
        request_log.install(m, a.role, os.environ["FIXTURE_LOG"])
    m.run(transport="streamable-http")


if __name__ == "__main__":
    main()
