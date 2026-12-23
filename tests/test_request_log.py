"""servers/request_log.py on an in-process FastMCP object, without a transport."""
import asyncio
import json
import stat
import time
from types import SimpleNamespace as NS

import mcp.types as t
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.lowlevel.server import request_ctx

from servers import request_log as log


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("AOB_TRIAL_ID", "trial-9")
    m = FastMCP("x")

    @m.tool()
    async def slow(n: float = 0.0) -> dict:
        await asyncio.sleep(n)
        return {"n": n}

    @m.tool()
    def soft() -> dict:
        return {"error": "nothing found"}

    @m.tool()
    def bad() -> dict:
        raise RuntimeError("boom")

    log.install(m, "demo", tmp_path / "requests.jsonl")
    m.dir = tmp_path
    return m


def call(m, name, **args):
    return m._mcp_server.request_handlers[t.CallToolRequest](t.CallToolRequest(params=t.CallToolRequestParams(name=name, arguments=args)))


def rows(m, name="requests"):
    f = m.dir / f"{name}.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def as_client(request_id=7, name="mcp-tool"):
    info = NS(clientInfo=NS(name=name, version="2"))
    request_ctx.set(NS(request_id=request_id, session=NS(client_params=info), request=NS(headers={"mcp-session-id": "SESSIONVALUE", "authorization": "Bearer HEADERVALUE"})))


def test_fields_and_no_headers(server):
    async def go():
        as_client()
        await call(server, "slow", n=0.01, api_key="KEYVALUE", nested={"password": "PASSVALUE", "keep": 1})  # pragma: allowlist secret
    asyncio.run(go())
    (s,), (e,) = rows(server, "requests_started"), rows(server)
    assert s["request_id"] == e["request_id"] and "ended_ns" not in s
    assert (e["server"], e["tool"], e["trial_id"], e["mcp_request_id"], e["client"], e["client_version"], e["kind"]) == ("demo", "slow", "trial-9", 7, "mcp-tool", "2", "call")
    assert e["started_ns"] <= e["ended_ns"] and e["seconds"] >= 0.01
    assert e["outcome"] == "returned" and e["known_tool"] and not e["is_error"]
    text = json.dumps([s, e])
    assert not any(x in text for x in ("SESSIONVALUE", "HEADERVALUE", "KEYVALUE", "PASSVALUE")) and '"keep": 1' in text


def test_outcomes(server):
    async def go():
        for n in ("slow", "soft", "bad", "no_such"):
            await call(server, n)
    asyncio.run(go())
    got = {e["tool"]: (e["outcome"], e["is_error"], e["reported_error"], e["known_tool"]) for e in rows(server)}
    assert got == {"slow": ("returned", False, False, True), "soft": ("returned", False, True, True), "bad": ("returned", True, False, True), "no_such": ("returned", True, False, False)}


def test_concurrent_requests_keep_start_order(server):
    async def go():
        first = asyncio.create_task(call(server, "slow", n=0.2)); await asyncio.sleep(0.03)
        await asyncio.gather(first, call(server, "slow", n=0.01))
    asyncio.run(go())
    e = rows(server)
    assert [x["arguments"]["n"] for x in e] == [0.01, 0.2]  # file order is completion order
    e.sort(key=lambda x: (x["started_ns"], x["seq"]))
    assert [x["arguments"]["n"] for x in e] == [0.2, 0.01] and e[1]["started_ns"] < e[0]["ended_ns"]
    assert len({x["request_id"] for x in e}) == 2


def test_cancelled_call_is_recorded_and_passed_on(server):
    async def go():
        task = asyncio.create_task(call(server, "slow", n=30)); await asyncio.sleep(0.05); task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(go())
    assert rows(server)[0]["outcome"] == "cancelled"


def test_discovery_is_separate_and_internal_refresh_is_not_logged(server):
    h = server._mcp_server.request_handlers[t.ListToolsRequest]
    async def go():
        await h(None)
        await h(t.ListToolsRequest())
        await h(t.ListToolsRequest(params=t.PaginatedRequestParams(cursor="2")))
    asyncio.run(go())
    assert [(e["kind"], e["later_page"]) for e in rows(server)] == [("discovery", False), ("discovery", True)]


def test_log_failure_never_changes_an_answer(server, monkeypatch):
    monkeypatch.setattr(log.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert asyncio.run(call(server, "slow")).root.isError is False


def test_failed_install_leaves_the_server_running(capsys):
    log.install(object(), "demo", "/nowhere/requests.jsonl")
    assert "not installed" in capsys.readouterr().out


S = "S3CRETVALUE"


def test_nested_headers_and_escaped_values_are_scrubbed_in_both_logs(server):
    @server.tool()
    def echo(data: dict) -> dict:
        return data

    accept = "Accept: application/json"
    bearer = "Authorization: Bearer " + S
    data = {
        "headers": [[bearer, accept], ["X-Api-Key", S], ["authorization", {"nested": S}]],
        "other": {"name": bearer, "value": accept},
        "escaped": [json.dumps(json.dumps({"password": 'quoted "value" ' + S})), accept],
        "embedded": [json.dumps(["accessToken", S]), json.dumps({"value": S, "name": "Authorization"})],
        "note": r'Authorization\u003a Bearer\u0020' + S,
        "message": 'token="with spaces ' + S + '"',
    }
    answer = asyncio.run(call(server, "echo", data=data))
    assert json.loads(answer.root.content[0].text) == data
    for name in ("requests_started", "requests"):
        (row,) = rows(server, name)
        assert S not in json.dumps(row)
        saved = row["arguments"]["data"]
        assert saved["headers"] == [["[removed]", accept], ["X-Api-Key", "[removed]"], ["authorization", "[removed]"]]
        assert saved["other"] == {"name": "[removed]", "value": accept}
        assert saved["escaped"] == ["[removed]", accept]


@pytest.mark.parametrize("existing", [False, True])
def test_audit_files_are_owner_only_even_on_append(server, existing):
    paths = [server.dir / name for name in ("requests_started.jsonl", "requests.jsonl")]
    if existing:
        for path in paths:
            path.touch()
            path.chmod(0o644)
    asyncio.run(call(server, "slow"))
    for path in paths:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert json.loads(path.read_text())["kind"] == "call"


def test_arrival_and_duration_include_cleaning(server, monkeypatch):
    now = 1_000_000_000

    def delayed_clean(arguments):
        nonlocal now
        now += 250_000_000
        return arguments

    monkeypatch.setattr(log, "time", NS(time_ns=lambda: now, monotonic_ns=lambda: now))
    monkeypatch.setattr(log, "cleaned", delayed_clean)
    asyncio.run(call(server, "slow"))
    (start,), (end,) = rows(server, "requests_started"), rows(server)
    assert start["started_ns"] == end["started_ns"] == 1_000_000_000
    assert end["ended_ns"] == now and end["seconds"] == 0.25


def test_long_arguments_have_bounded_cost_and_storage():
    word = "a" * 4096
    # Use CPU time and a wide margin. The old prefix search took ~590 ms per word.
    start = time.process_time()
    for _ in range(4):
        assert log.cleaned(word) == word
    assert time.process_time() - start < 0.25
    assert log.cleaned([word * 100, "keep"]) == ["[not recorded]", "keep"]
    assert log.cleaned([word] * 3) == [word, word, "[not recorded]"]
    assert log.cleaned([S] * 100_000) == "[not recorded]"


@pytest.mark.parametrize("arguments", [
    {"password": {"value": S}}, {"credentials": [S, {"x": S}]}, {"api_key": 12345678, "x": {"auth": {"user": "a", "pass": S}}},
    {"headers": {"Authorization": "Bearer " + S, "Cookie": [S]}}, {"headers": [{"name": "Authorization", "value": S}]},
    {"headers": [["X-Api-Key", S]]}, {"a": [{"b": [{"client_secret": {"deep": [S]}}]}]}, {"text": "curl -H 'Authorization: Bearer " + S + "'"},
    {"url": "http://admin:" + S + "@db:5984/x"}, {"recipe": json.dumps({"password": S})}, {"recipe": json.dumps(json.dumps({"password": S}))},
    {"note": "api_key=" + S}, {"note": "token: " + S}, {"note": "sk-" + S + "abcdef"}, {"note": "hf_" + S}, {"access-key": S}, {"privateKey": [S]},
    {"k": "-----BEGIN RSA PRIVATE KEY-----\n" + S + "\n-----END RSA PRIVATE KEY-----"}, {"password": (S,)}, {"password": S.encode()}])
def test_secrets_are_removed_at_any_depth(arguments):
    text = json.dumps(log.cleaned(arguments))
    assert S not in text and "12345678" not in text and ("[removed]" in text or "[bytes]" in text)


def test_ordinary_arguments_are_kept_exactly():
    plain = {"wonum": "WO-1", "limit": 5, "max_tokens": 100, "n_tokens": 3, "sensors": ["Speed", "a b"], "start": "2020-01-01T00:00:00",
             "recipe": {"estimator": {"model_id": "x"}, "params": [1.5, None, True]}, "note": "replace key switch; basic check done", "password": None, "url": "http://db:5984/x",
             "pair": ["Speed", "Torque"], "item": {"name": "Speed", "value": 3}}
    assert log.cleaned(plain) == plain


def test_unreadable_arguments_are_not_logged(monkeypatch):
    monkeypatch.setattr(log, "clean", lambda v: 1 / 0)
    assert log.cleaned({"password": S}) == "[not recorded]"
    loop = {}; loop["x"] = loop
    monkeypatch.undo()
    assert "[too deep]" in json.dumps(log.cleaned(loop))


def test_size_of_the_answer_is_logged_not_its_content(server):
    from mcp.types import CallToolResult
    r = lambda x: CallToolResult(content=[], structuredContent=x)
    assert [log.items(r(x)) for x in ({"result": {"rows": [1, 2], "n": 2}}, {"result": {"rows": []}}, {"result": {"n": 1}}, {"result": [1, 2, 3]}, None)] == [2, 0, None, 3, None]
    asyncio.run(call(server, "slow"))
    assert "items" in rows(server)[0]


def test_start_order_includes_interrupted_requests_once(server):
    async def go():
        first = asyncio.create_task(call(server, "slow", n=0.2)); await asyncio.sleep(0.03)
        await call(server, "slow", n=0.0)
        got = log.in_start_order(server.dir / "requests.jsonl")
        assert [(x["arguments"]["n"], x["outcome"]) for x in got] == [(0.2, "interrupted"), (0.0, "returned")]
        await first
    asyncio.run(go())
    assert [x["outcome"] for x in log.in_start_order(server.dir / "requests.jsonl")] == ["returned", "returned"]
