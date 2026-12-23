"""Optional diagnostic log of what clients ask an MCP server for. It never affects a result or a score.

It wraps the server's two request handlers and writes two files next to each other:

  requests_started.jsonl   one line when a request arrives
  requests.jsonl           one line when it ends

A started request with no line in requests.jsonl was interrupted. Order requests by started_ns
(then seq), never by line order: lines are written when a request ends. in_start_order() does both.
kind is "discovery" for tools/list and "call" for tools/call. HTTP headers are not recorded; the
session is stored as a short hash, only to group requests that belong together. Arguments are
limited in size and scrubbed for common credentials. "items" counts list entries in the answer.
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
# Only a complete field name can stand in for a mapping key in a header pair.
SECRET_FIELD = re.compile(
    r"(?:x[-_])?(?:(?:proxy[-_])?authori[sz]ation|auth|bearer|(?:set[-_])?cookie|passw(?:or)?d|"
    r"passphrase|pwd|(?:client[-_])?secret|credential|(?:api|access|private)[-_ ]?key|session[-_ ]?id|"
    r"(?:(?:access|auth|api|refresh|id)[-_ ]?)?token)s?", re.I
)
# Omit a suspicious string in full, including escaped/embedded data. Search for a fixed
# suffix such as "token=" directly: scanning a variable-length prefix at every offset
# makes a single long word quadratic. Never copy a potentially sensitive prefix.
IN_TEXT = re.compile(
    r"\\|\bbearer\s|\bbasic\s+[\w.~+/=-]{6}|://[^/\s@]*@|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:sk-|hf_|gh[pousr]_|github_pat_|AKIA|AIza|xox[abprs]-)[\w-]{8}|"
    + SECRET_FIELD.pattern + r"(?:[\"']?\s*[:=]|[\"']\s*[,}\]])", re.I
)
REMOVED = "[removed]"
OMITTED = "[not recorded]"


def clean(value):
    """Copy a bounded sample of the arguments without modifying the client's request."""
    remaining_nodes = 256
    remaining_chars = 8192

    def text(s):
        nonlocal remaining_chars
        if len(s) > 4096 or len(s) > remaining_chars:
            return OMITTED
        remaining_chars -= len(s)
        return REMOVED if IN_TEXT.search(s) else s

    def visit(item, name="", depth=0):
        nonlocal remaining_nodes
        remaining_nodes -= 1
        if remaining_nodes < 0:
            raise ValueError("too many arguments")
        if depth > 20:
            return "[too deep]"
        if item is not None and SECRET.search(name) and not (COUNT.search(name) and isinstance(item, (int, float))):
            return REMOVED
        if isinstance(item, (dict, list, tuple)) and len(item) > remaining_nodes:
            return OMITTED
        if isinstance(item, dict):
            if any(not isinstance(k, str) or len(k) > 128 for k in item):
                return OMITTED
            pair = any(k.lower() in ("name", "key", "header", "field") and isinstance(v, str)
                       and SECRET_FIELD.fullmatch(v) for k, v in item.items())
            result = {}
            for k, v in item.items():
                label = text(k)
                if label != k or (pair and k.lower() in ("value", "values", "content")):
                    result[label] = REMOVED
                else:
                    result[label] = visit(v, k, depth + 1)
            return result
        if isinstance(item, (list, tuple)):
            if len(item) == 2 and isinstance(item[0], str) and SECRET_FIELD.fullmatch(item[0]):
                return [text(item[0]), REMOVED]
            return [visit(v, depth=depth + 1) for v in item]
        if isinstance(item, bytes):
            return "[bytes]"
        if isinstance(item, str):
            return text(item)
        return item if item is None or isinstance(item, (int, float, bool)) else OMITTED

    return visit(value)


def cleaned(arguments):
    try:
        return clean(arguments)
    except Exception:
        return OMITTED  # never log what could not be checked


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
            fd = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            try:
                os.fchmod(fd, 0o600)  # also tighten an existing log created by older versions
                os.write(fd, line.encode())  # one write, so lines of several servers do not mix
            finally:
                os.close(fd)
        except Exception:
            pass  # a diagnostic must never break a call

    def begin(kind, details):
        started, mono = time.time_ns(), time.monotonic_ns()
        event = {"schema": SCHEMA, "started_ns": started, "request_id": uuid.uuid4().hex, "seq": next(counter), "server": server,
                 "trial_id": trial, "kind": kind, **details()}
        try:
            ctx = request_ctx.get()
            event["mcp_request_id"] = ctx.request_id
            info = ctx.session.client_params.clientInfo
            event.update(client=info.name, client_version=info.version)
            session = ctx.request.headers.get("mcp-session-id")
            event["session"] = hashlib.sha256(session.encode()).hexdigest()[:12] if session else None
        except (LookupError, AttributeError):
            pass
        write(started_path, event)
        return event, mono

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
            return begin(kind, details)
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
