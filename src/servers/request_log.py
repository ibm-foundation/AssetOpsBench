"""Optional diagnostic log of what clients ask an MCP server for. It never affects a result or a score.

It wraps the server's two request handlers and writes two files next to each other:

  requests_started.jsonl   one line when a request arrives
  requests.jsonl           one line when it ends

A started request with no line in requests.jsonl was interrupted. Order requests by started_ns
(then seq), never by line order: lines are written when a request ends. in_start_order() does both.
kind is "discovery" for tools/list and "call" for tools/call. HTTP headers are not recorded; the
session is stored as a short hash, only to group requests that belong together. Arguments are
cleaned of passwords, keys and tokens first. "items" is the number of list entries in the answer.
Keep the files outside every folder the agent can read.
"""
import hashlib
import itertools
import json
import os
import re
import time
import uuid
from pathlib import Path

SCHEMA = 1
SECRET = re.compile(r"passw|passphrase|\bpwd\b|secret|token|api[-_ ]?key|access[-_ ]?key|private[-_ ]?key|authori[sz]ation|credential|cookie|bearer|session[-_ ]?id|^auth$", re.I)
COUNT = re.compile(r"tokens$|tokeni[sz]er|^n_|_count$", re.I)  # max_tokens=100 is a setting, not a secret
IN_TEXT = [  # secrets inside ordinary text: headers, addresses with a password, well-known key shapes, name=value
    (re.compile(r"\b(bearer|basic)\s+[\w\-.~+/]{6,}=*", re.I), r"\1 [removed]"),
    (re.compile(r"(://[^/\s:@]*):[^/\s@]+@"), r"\1:[removed]@"),
    (re.compile(r"\b(?:sk-|hf_|gh[pousr]_|github_pat_|AKIA|AIza|xox[abprs]-)[\w\-]{8,}"), "[removed]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[removed]"),
    (re.compile(r"""((?:[\w-]*(?:passw(?:or)?d|passphrase|secret|token|api[-_]?key|access[-_]?key|private[-_]?key|authorization|credential|cookie)s?)\\?["']?\s*[:=]\s*)(?!\[removed\])(?:\\?["'][^"']*["']?|[^\s,;&}]+)""", re.I), r"\1[removed]"),
]


def clean(value, name="", depth=0):
    """A copy without secrets. A field with a secret's name loses its whole value, whatever its type."""
    if SECRET.search(str(name)) and value is not None and not (COUNT.search(str(name)) and isinstance(value, (int, float))):
        return "[removed]"
    if depth > 20:
        return "[too deep]"
    if isinstance(value, dict):
        # {"name": "Authorization", "value": "..."}: the name is itself a value here
        pair = any(isinstance(v, str) and str(k).lower() in ("name", "key", "header", "field") and SECRET.search(v) for k, v in value.items())
        return {k: "[removed]" if pair and k.lower() in ("value", "values", "content") else clean(v, k, depth + 1) for k, v in ((str(k), v) for k, v in value.items())}
    if isinstance(value, (list, tuple)):
        if len(value) == 2 and isinstance(value[0], str) and len(value[0]) < 40 and SECRET.search(value[0]):  # ["Authorization", "..."]
            return [value[0], "[removed]"]
        return [clean(v, "", depth + 1) for v in value]
    if isinstance(value, bytes):
        return "[bytes]"
    if isinstance(value, str):
        for pattern, new in IN_TEXT:
            value = pattern.sub(new, value)
    return value


def cleaned(arguments):
    try:
        return clean(arguments)
    except Exception:
        return "[not recorded]"  # never log what could not be checked


def items(result):
    """How many entries the answer's lists hold, or None if it has no list. A size, never the content."""
    data = getattr(result, "structuredContent", None)
    data = data.get("result", data) if isinstance(data, dict) else data
    lists = [data] if isinstance(data, list) else [v for v in data.values() if isinstance(v, list)] if isinstance(data, dict) else []
    return sum(map(len, lists)) if lists else None


def reported_error(result):
    """True if a tool put an error in a normal answer ({"error": "..."}) instead of setting isError."""
    data = getattr(result, "structuredContent", None)
    if data is None and len(result.content) == 1 and len(getattr(result.content[0], "text", "")) < 5000:
        try:  # a tool without an output schema answers in text only
            data = json.loads(result.content[0].text)
        except ValueError:
            return False
    data = data.get("result", data) if isinstance(data, dict) else None
    return bool(isinstance(data, dict) and data.get("error"))


def in_start_order(path):
    """Every request once, in the order the server received them. An unfinished one is "interrupted"."""
    path = Path(path)

    def rows(file):
        return [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []
    found = {r["request_id"]: {**r, "outcome": "interrupted"} for r in rows(path.with_name(path.stem + "_started" + path.suffix))}
    found.update((r["request_id"], r) for r in rows(path))
    return sorted(found.values(), key=lambda r: (r["started_ns"], r["seq"]))


def install(fastmcp, server, path):
    """Start logging. If anything here fails, the server simply runs without this log."""
    try:
        _install(fastmcp, server, Path(path))
    except Exception as exc:
        print(f"request_log: not installed: {type(exc).__name__}", flush=True)


def _install(fastmcp, server, path):
    import mcp.types as t
    from mcp.server.lowlevel.server import request_ctx

    low, tools = fastmcp._mcp_server, fastmcp._tool_manager._tools
    listed, called = low.request_handlers[t.ListToolsRequest], low.request_handlers[t.CallToolRequest]
    started_path = path.with_name(path.stem + "_started" + path.suffix)
    counter = itertools.count(1)
    trial = os.environ.get("AOB_TRIAL_ID") or None

    def write(file, event):
        try:
            line = json.dumps(event, default=str) + "\n"
            fd = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(fd, line.encode())  # one write, so lines of several servers do not mix
            finally:
                os.close(fd)
        except Exception:
            pass  # a diagnostic must never break a call

    def begin(kind, **details):
        event = {"schema": SCHEMA, "request_id": uuid.uuid4().hex, "seq": next(counter), "server": server,
                 "trial_id": trial, "kind": kind, **details}
        try:
            ctx = request_ctx.get()
            event["mcp_request_id"] = ctx.request_id
            info = ctx.session.client_params.clientInfo
            event.update(client=info.name, client_version=info.version)
            session = ctx.request.headers.get("mcp-session-id")
            event["session"] = hashlib.sha256(session.encode()).hexdigest()[:12] if session else None
        except (LookupError, AttributeError):
            pass
        event["started_ns"] = time.time_ns()
        write(started_path, event)
        return event, time.monotonic_ns()

    def end(state, **details):
        event, mono = state
        now = time.time_ns()
        write(path, {**event, "ended_ns": now, "seconds": round((time.monotonic_ns() - mono) / 1e9, 6), **details})

    async def watch(state, handler, request, describe):
        details = {"outcome": "exception"}
        try:
            result = await handler(request)
            details = {"outcome": "returned", "is_error": False}
            try:
                details.update(describe(result.root))
            except Exception:
                pass
            return result
        except BaseException as exc:  # recorded and passed on unchanged
            name = type(exc).__name__
            details = {"outcome": "cancelled" if name == "CancelledError" else "exception", "exception": name}
            raise
        finally:
            end(state, **details)

    def safely(kind, details):
        try:
            return begin(kind, **details())
        except Exception:
            return None

    async def on_list(request):
        if request is None:  # the SDK refreshing its own cache, not a client
            return await listed(request)
        state = safely("discovery", lambda: {"later_page": bool(request.params and request.params.cursor)})
        return await (watch(state, listed, request, lambda r: {}) if state else listed(request))

    async def on_call(request):
        state = safely("call", lambda: {"tool": request.params.name, "known_tool": request.params.name in tools,
                                        "arguments": cleaned(request.params.arguments)})
        described = lambda r: {"is_error": bool(getattr(r, "isError", False)), "reported_error": reported_error(r), "items": items(r)}
        return await (watch(state, called, request, described) if state else called(request))

    low.request_handlers[t.ListToolsRequest] = on_list
    low.request_handlers[t.CallToolRequest] = on_call
