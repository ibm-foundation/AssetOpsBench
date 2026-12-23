#!/usr/bin/env python3
"""Generate the server list of mcp-tool from a Harbor task, or check that the two agree.

  python runtime/mcp_tool/servers_config.py write TASK_DIR   # task.toml -> environment/mcp/servers.json
  python runtime/mcp_tool/servers_config.py check TASK_DIR   # fail unless they match

[[environment.mcp_servers]] in task.toml is the only place servers are declared. The generated file
holds names, transport and addresses only. Copy it into the agent image, read-only, as
/etc/mcp/servers.json.
"""
import json
import sys
import tomllib
from pathlib import Path


def expected(task):
    out = {}
    for s in tomllib.loads((task / "task.toml").read_text())["environment"].get("mcp_servers", []):
        name = s.get("name", "(no name)")
        # Harbor's own default transport is sse, so a missing transport is also unsupported
        if s.get("transport", "sse") != "streamable-http":
            raise SystemExit(f"{name}: mcp-tool supports streamable-http only, not {s.get('transport', 'sse')}")
        if extra := sorted(set(s) - {"name", "transport", "url"}):
            raise SystemExit(f"{name}: mcp-tool does not support {', '.join(extra)}")
        if not s.get("url"):
            raise SystemExit(f"{name}: url is missing")
        if name in out:
            raise SystemExit(f"{name}: declared twice")
        out[name] = {"type": s["transport"], "url": s["url"]}
    return {"mcpServers": out}


def write(task):
    text = json.dumps(expected(task), indent=2) + "\n"
    (task / "environment/mcp").mkdir(parents=True, exist_ok=True)
    (task / "environment/mcp/servers.json").write_text(text)


def check(task):
    want, file = expected(task), task / "environment/mcp/servers.json"
    if not file.is_file() or json.loads(file.read_text()) != want:
        raise SystemExit(f"{file} differs from task.toml; run write")
    print(f"{task.name}: {len(want['mcpServers'])} servers, configuration matches task.toml")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("write", "check"):
        raise SystemExit(__doc__)
    {"write": write, "check": check}[sys.argv[1]](Path(sys.argv[2]).resolve())
