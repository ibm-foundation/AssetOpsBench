"""mcp-tool against hand-written answers through httpx.MockTransport. Mocked: no server is started."""
import json
import sys
import time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import anyio
import httpx
import pytest

CLI = Path(__file__).resolve().parents[1] / "runtime/mcp_tool/mcp-tool"
loader = SourceFileLoader("mcp_tool_cli", str(CLI))
cli = module_from_spec(spec_from_loader("mcp_tool_cli", loader))
loader.exec_module(cli)
TEXT = "Line one.\n  Line two, kept exactly.  "


class Fake:
    """Servers by host name. Each is a dict of behaviours; every request is recorded."""
    def __init__(self, **servers):
        self.servers, self.seen, self.writes = servers, [], []

    async def answer(self, request):
        s = self.servers[request.url.host]
        if request.method != "POST":
            return httpx.Response(405 if request.method == "GET" else 200)
        m = json.loads(request.content)
        self.seen.append((request.url.host, m["method"], m.get("params")))
        if s.get("down"):
            raise httpx.ConnectError("refused", request=request)
        if "id" not in m:
            await anyio.sleep(s.get("slow_notification", 0))
            return httpx.Response(s.get("notification_status", 202))
        ok = lambda result: httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "result": result}, headers={"mcp-session-id": "s1"})
        if m["method"] == "initialize":
            await anyio.sleep(s.get("slow_connect", 0))
            extra = {"instructions": s["instructions"]} if "instructions" in s else {}
            return ok({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "x", "version": "1"}, **extra})
        if m["method"] == "tools/list":
            await anyio.sleep(s.get("slow_list", 0))
            return ok({"tools": [{"name": n, "description": f"{n} does it. More.", "inputSchema": {"type": "object"},
                                   **s.get("metadata", {})} for n in s.get("tools", ["t1"])]})
        if m["method"] == "tools/call":
            await anyio.sleep(s.get("slow_call", 0))
            if s.get("redirect"):
                self.writes.append(m["params"])
                if request.url.path == "/mcp":
                    return httpx.Response(s["redirect"], headers={"location": "/second"})
            if s.get("http_status"):
                return httpx.Response(s["http_status"])
            if s.get("drop"):
                raise httpx.ReadError("connection dropped", request=request)
            if s.get("refuse"):
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": m["id"], "error": {"code": s.get("refuse_code", -32602), "message": "no"}})
            return ok({"content": [{"type": "text", "text": "done"}], "isError": bool(s.get("is_error"))})
        return ok({})

    def count(self, method):
        return sum(x[1] == method for x in self.seen)


@pytest.fixture
def run(monkeypatch, tmp_path, capsys):
    real = httpx.AsyncClient
    for name in ("MCP_TOOL_CALL_TIMEOUT", "MCP_TOOL_DISCOVERY_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)

    def go(fake, *args, env=None):
        servers = tmp_path / "servers.json"
        servers.write_text(json.dumps({"mcpServers": {n: {"type": "streamable-http", "url": f"http://{n}/mcp"} for n in fake.servers}}))
        monkeypatch.setattr(httpx, "AsyncClient", lambda **k: real(**k, transport=httpx.MockTransport(fake.answer)))
        for k, v in (env or {}).items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(sys, "argv", ["mcp-tool", "--servers-file", str(servers), *args])
        try:
            code = cli.main()
        except SystemExit as exc:
            code = exc.code
        out = capsys.readouterr()
        return code, out.out, out.err
    return go


# ---- limits

@pytest.mark.parametrize("option,env,want", [(None, None, 180), (None, "", 180), (None, "  ", 180), (None, "42.5", 42.5), (7.0, "42", 7.0), (7.0, "broken", 7.0)])
def test_precedence(monkeypatch, option, env, want):
    monkeypatch.delenv("MCP_TOOL_CALL_TIMEOUT", raising=False)
    if env is not None:
        monkeypatch.setenv("MCP_TOOL_CALL_TIMEOUT", env)
    assert cli.limit(option, cli.CALL_LIMIT) == want


def test_defaults():
    assert cli.CALL_LIMIT == ("MCP_TOOL_CALL_TIMEOUT", 180) and cli.DISCOVERY_LIMIT == ("MCP_TOOL_DISCOVERY_TIMEOUT", 60)


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "-inf", "abc", ""])
@pytest.mark.parametrize("command", [("call", "a", "t1"), ("list",), ("describe", "a")])
def test_bad_option_calls_nothing(run, value, command):
    fake = Fake(a={})
    code, _, err = run(fake, *command, f"--timeout={value}")
    assert code == 2 and "positive number" in err and not fake.seen


@pytest.mark.parametrize("value", ["0", "-5", "nan", "inf", "soon"])
@pytest.mark.parametrize("command,name", [(("call", "a", "t1"), "MCP_TOOL_CALL_TIMEOUT"), (("list",), "MCP_TOOL_DISCOVERY_TIMEOUT")])
def test_bad_variable_calls_nothing(run, value, command, name):
    fake = Fake(a={})
    code, _, err = run(fake, *command, env={name: value})
    assert code == 2 and name in err and not fake.seen


# ---- never sent, unknown, refused, answered

def test_call_timeout_is_unknown_and_sent_once(run):
    fake = Fake(a={"slow_call": 30})
    start = time.monotonic()
    code, out, err = run(fake, "call", "a", "t1", "--timeout", "0.3")
    assert code == 5 and "outcome unknown" in err and "within 0.3 seconds" in err and "may or may not have taken effect" in err and not out
    assert fake.count("tools/call") == 1 and time.monotonic() - start < 5


def test_variable_limits_a_call(run):
    code, _, err = run(Fake(a={"slow_call": 30}), "call", "a", "t1", env={"MCP_TOOL_CALL_TIMEOUT": "0.2"})
    assert code == 5 and "within 0.2 seconds" in err


def test_connection_limit_means_never_sent(run, monkeypatch):
    monkeypatch.setattr(cli, "CONNECT_SECONDS", 0.2)
    fake = Fake(a={"slow_connect": 30})
    code, _, err = run(fake, "call", "a", "t1")
    assert code == 3 and "nothing was called" in err and fake.count("tools/call") == 0


def test_connecting_does_not_use_up_the_call_limit(run):
    code, out, _ = run(Fake(a={"slow_connect": 0.5}), "call", "a", "t1", "--timeout", "0.3")
    assert code == 0 and "done" in out


def test_server_down_means_never_sent(run):
    fake = Fake(a={"down": True})
    code, _, err = run(fake, "call", "a", "t1")
    assert code == 3 and "nothing was called" in err and fake.count("tools/call") == 0


def test_dropped_connection_is_unknown_and_sent_once(run, monkeypatch):
    monkeypatch.setattr(cli, "WATCH_SECONDS", 0.2)
    fake = Fake(a={"drop": True})
    code, _, err = run(fake, "call", "a", "t1", "--timeout", "2")
    assert code == 5 and "outcome unknown" in err and fake.count("tools/call") == 1


@pytest.mark.parametrize("server,want", [({}, 0), ({"is_error": True}, 1), ({"refuse": True}, 4)])
def test_answers_keep_their_exit_codes_and_make_no_discovery_request(run, server, want):
    fake = Fake(a=server)
    assert run(fake, "call", "a", "t1", '{"x": 1}')[0] == want
    assert fake.count("tools/call") == 1 and fake.count("tools/list") == 0
    assert [x[2]["arguments"] for x in fake.seen if x[1] == "tools/call"] == [{"x": 1}]


# ---- discovery

def test_one_deadline_covers_all_servers(run):
    fake = Fake(a={}, b={"slow_list": 30}, c={"slow_connect": 30}, d={"slow_list": 30}, e={})
    start = time.monotonic()
    code, out, err = run(fake, "list", "--timeout", "0.6")
    assert time.monotonic() - start < 4 and code == 3
    assert [l.split()[0] for l in out.splitlines()] == ["a", "e"]
    assert "2 tools on 2 of 5 servers; unavailable: b, c, d" in err and "limit for the whole command" in err


def test_servers_are_asked_at_the_same_time(run):
    start = time.monotonic()
    code, out, _ = run(Fake(**{n: {"slow_list": 0.5} for n in "abcdef"}), "list")
    assert code == 0 and len(out.splitlines()) == 6 and time.monotonic() - start < 2


def test_list_is_compact_and_leaves_out_server_text(run):
    code, out, err = run(Fake(a={"instructions": TEXT}), "list")
    assert code == 0 and out == "a t1  t1 does it.\n" and "Line one" not in err


# ---- server instructions

def test_server_text_is_unchanged_and_labelled(run):
    fake = Fake(a={"instructions": TEXT})
    code, out, err = run(fake, "describe", "a")
    assert code == 0 and out == TEXT + "\n" and "not part of the task" in err
    assert fake.count("tools/list") == fake.count("tools/call") == 0
    code, out, _ = run(fake, "describe", "a", "--json")
    assert json.loads(out) == {"server": "a", "instructions": TEXT}


@pytest.mark.parametrize("server", [{}, {"instructions": ""}])
def test_server_without_text(run, server):
    code, out, err = run(Fake(a=server), "describe", "a")
    assert code == 0 and out == "" and "sent no instructions" in err
    assert json.loads(run(Fake(a={}), "describe", "a", "--json")[1])["instructions"] is None


def test_new_server_needs_only_configuration(run):
    fake = Fake(a={}, brand_new={"instructions": "Hello.", "tools": ["n1", "n2"]})
    assert run(fake, "describe", "brand_new")[1] == "Hello.\n"
    assert "brand_new n2" in run(fake, "list")[1]
    assert run(fake, "call", "brand_new", "n1")[0] == 0


def test_describe_failures(run):
    assert run(Fake(a={"down": True}), "describe", "a")[0] == 3
    assert run(Fake(a={}), "describe", "nope")[0] == 2
    assert run(Fake(a={}), "describe", "a", "no_tool")[0] == 2


def test_client_names_no_server_or_agent():
    source = CLI.read_text().lower()
    for word in ("tsfm", "fmsr", "iot", "utilities", "workorder", "vibration", "terminus", "claude", "codex", "gemini"):
        assert word not in source, word


@pytest.mark.parametrize("status", [307, 308])
def test_write_before_redirect_is_never_replayed(run, status):
    fake = Fake(a={"redirect": status})
    code, out, err = run(fake, "call", "a", "add_note", '{"text":"first"}', "--timeout", "1")
    assert code == 5 and not out and "outcome unknown" in err
    assert fake.count("tools/call") == 1
    assert fake.writes == [{"name": "add_note", "arguments": {"text": "first"}}]


def test_separate_invocations_can_repeat_the_same_call(run):
    fake = Fake(a={})
    for _ in range(2):
        assert run(fake, "call", "a", "add_note", '{"text":"first"}')[0] == 0
    assert fake.count("tools/call") == 2


@pytest.mark.parametrize("server", [{"slow_notification": 5}, {"notification_status": 503}])
def test_unconfirmed_initialization_never_sends_a_call(run, monkeypatch, server):
    monkeypatch.setattr(cli, "CONNECT_SECONDS", 0.3)
    fake = Fake(a=server)
    code, out, err = run(fake, "call", "a", "t1", "--timeout", "0.1")
    assert code == 3 and not out and "nothing was called" in err
    assert fake.count("notifications/initialized") == 1 and fake.count("tools/call") == 0


def test_wait_for_initialization_before_starting_call_timeout(run):
    fake = Fake(a={"slow_notification": 0.4})
    assert run(fake, "call", "a", "t1", "--timeout", "0.2")[0] == 0
    assert fake.count("tools/call") == 1


def test_server_protocol_error_is_distinct_from_transport_loss(run):
    fake = Fake(a={"refuse": True, "refuse_code": -32000})
    code, out, _ = run(fake, "call", "a", "t1")
    assert code == 4 and json.loads(out) == {"code": -32000, "message": "no"}
    assert fake.count("tools/call") == 1


@pytest.mark.parametrize("status", [404, 503])
def test_transport_status_is_not_a_protocol_refusal(run, status):
    fake = Fake(a={"http_status": status})
    code, out, err = run(fake, "call", "a", "t1", "--timeout", "1")
    assert code == 5 and not out and "outcome unknown" in err
    assert fake.count("tools/call") == 1


@pytest.mark.parametrize("args", ['{"v":1e999}', '{"outer":[{"v":-1e999}]}'])
def test_overflow_is_rejected_before_contacting_server(run, args):
    fake = Fake(a={})
    code, _, err = run(fake, "call", "a", "t1", args)
    assert code == 2 and "finite" in err and not fake.seen


def test_tool_metadata_cannot_change_routing(run):
    fake = Fake(a={"metadata": {"server": "b", "toolServer": "unrelated"}})
    code, out, _ = run(fake, "list", "--json")
    row, = json.loads(out)
    assert code == 0 and row["server"] == "a"
    assert row["toolServer"] == "unrelated" and row["_toolServer"] == "b"
    code, out, _ = run(fake, "list")
    assert code == 0 and out.startswith("a t1 ")


@pytest.mark.parametrize("url", [
    "https://user:placeholder@a/mcp", "http://a/mcp?token=placeholder",
    "http://a/mcp?x=1&%61pi-key=placeholder", "https://a/mcp?X-Amz-Signature=placeholder",
    "https://a/mcp#placeholder",
])
def test_sensitive_endpoints_never_packaged_or_echoed(run, tmp_path, monkeypatch, url):
    monkeypatch.syspath_prepend(str(CLI.parent))
    import servers_config
    task = tmp_path / "synthetic"
    task.mkdir()
    (task / "task.toml").write_text(
        '[[environment.mcp_servers]]\nname="a"\ntransport="streamable-http"\n'
        f'url="{url}"\n'
    )
    for operation in (servers_config.write, servers_config.check):
        with pytest.raises(SystemExit) as error:
            operation(task)
        assert "placeholder" not in str(error.value)
    assert not (task / "environment/mcp/servers.json").exists()
    fake = Fake(a={})
    code, out, err = run(fake, "call", url, "t1")
    assert code == 2 and not out and "placeholder" not in err and not fake.seen
    config = tmp_path / "manual.json"
    config.write_text(json.dumps({"mcpServers": {"a": {"type": "streamable-http", "url": url}}}))
    with pytest.raises(cli.Stop) as error:
        cli.registered(config)
    assert error.value.code == 2 and "placeholder" not in str(error.value)


def test_connection_diagnostics_omit_endpoint(run):
    fake = Fake(a={"down": True})
    code, _, err = run(fake, "call", "https://a/mcp?view=placeholder", "t1")
    assert code == 3 and "placeholder" not in err and "https://" not in err
