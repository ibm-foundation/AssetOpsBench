#!/usr/bin/env python3
"""Check mcp-tool against real MCP servers, without a model.

  uv run python scripts/check_mcp_tool.py --dry-run            print the plan, start nothing
  uv run python scripts/check_mcp_tool.py                      local part: servers and client on this machine
  uv run python scripts/check_mcp_tool.py --harbor HARBOR      also build images and run three Harbor trials
  uv run python scripts/check_mcp_tool.py --judge FOLDER       judge an earlier run again

The list of checks is fixed below, before a run starts. Every row of evidence carries the run id, and
the run records hashes of the client, servers, task and configuration. A run passes only if every
expected check is there exactly once, belongs to that run, passed, and the hashes still match the
files on disk. Without --harbor the best possible verdict is PARTIAL.

Evidence goes to logs/mcp-tool/RUN_ID, which git ignores.
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]
from make_mcp_tool_task import make_task  # noqa: E402

RUNS = ROOT / "logs/mcp-tool"
CLI = ROOT / "runtime/mcp_tool/mcp-tool"
SOURCES = ["runtime/mcp_tool", "src/servers/request_log.py", "src/servers/http.py", "scripts/make_mcp_tool_task.py", "scripts/check_mcp_tool.py",
           "runtime/base/requirements.lock", "runtime/base/Dockerfile"]

# ---- the fixed list of checks

TOOLS = {"plant": {"list_sensors": "ok", "read_sensor": "ok", "export_sensor": "ok", "change_setpoint": "restricted"},
         "records": {"add_note": "ok", "get_notes": "ok", "file_digest": "ok"},
         "fault": {"slow": "ok", "write_and_stop": "fault"}}
BUILT_IN = ["iot", "utilities", "fmsr", "wo", "vibration"]  # catalogues only: their tools need a database
BEHAVIOUR = ["pages", "large_answer", "file_exchange", "server_text", "unknown_tool", "bad_json", "unknown_server", "one_server_down",
             "slow_call", "slow_discovery", "lost_answer", "server_never_there", "overlapping_calls", "interrupted_call", "log_has_no_secret", "added_server"]
LOCAL = ([f"catalogue.{s}" for s in [*TOOLS, *BUILT_IN]] + [f"schema.{s}" for s in [*TOOLS, *BUILT_IN]]
         + [f"call.{s}.{t}" for s in TOOLS for t in TOOLS[s] if TOOLS[s][t] != "fault"] + [f"behaviour.{b}" for b in BEHAVIOUR])
AGENTS = {"oracle": ("oracle", 1), "nop": ("nop", 0), "terminal": ("terminal_check:TerminalCheck", 1)}
# built under their own names, so that a check never replaces an image that is in use
IMAGES = [("assetopsbench/runtime:base", "assetopsbench/runtime:mcp-tool-check", "runtime/base/Dockerfile"),
          ("assetopsbench/agent:mcp-tool", "assetopsbench/agent:mcp-tool-check", "runtime/mcp_tool/Dockerfile")]
HARBOR = ["harbor.images"] + [f"harbor.{a}" for a in AGENTS]


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def source_hashes():
    files = sorted(f for s in SOURCES for f in ([ROOT / s] if (ROOT / s).is_file() else (ROOT / s).rglob("*")) if f.is_file() and "__pycache__" not in f.parts)
    return {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def task_hashes(task):
    return {str(f.relative_to(task)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(task.rglob("*")) if f.is_file()}


# ---- judging: reads files only

def judge(folder, hashes=None):
    """(verdict, problems). verdict is PASSED, PARTIAL or FAILED."""
    folder, problems = Path(folder), []
    try:
        run = json.loads((folder / "run.json").read_text())
        rows = [json.loads(x) for x in (folder / "evidence.jsonl").read_text().splitlines()]
    except (OSError, ValueError) as exc:
        return "FAILED", [f"unreadable evidence: {exc}"]
    parts = run.get("parts", [])
    if parts not in (["local"], ["local", "harbor"]):
        return "FAILED", [f"unknown parts {parts}"]
    if run["run_id"] != folder.name:
        problems.append("run.json belongs to another run")
    if not run.get("finished"):
        problems.append("the run did not finish")
    if run["sources"] != (hashes or source_hashes()):
        problems.append("stale: the source changed after this run")
    if (folder / "task").is_dir() and task_hashes(folder / "task") != run.get("task"):
        problems.append("the generated task changed after this run")
    want, seen = LOCAL + (HARBOR if "harbor" in parts else []), {}
    for r in rows:
        if r.get("run_id") != run["run_id"]:
            problems.append(f"{r.get('check')}: evidence of another run")
        seen.setdefault(r.get("check"), []).append(r)
    for check in want:
        got = seen.pop(check, [])
        if len(got) != 1:
            problems.append(f"{check}: {'missing' if not got else f'recorded {len(got)} times'}")
        elif got[0].get("passed") is not True:
            problems.append(f"{check}: failed: {got[0].get('detail')}")
        else:
            for name, digest in got[0].get("files", {}).items():
                f = folder / name
                if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != digest:
                    problems.append(f"{check}: {name} is missing or changed")
    problems += [f"{check}: not in the list of checks" for check in seen]
    return ("FAILED" if problems else "PASSED" if "harbor" in parts else "PARTIAL"), problems


def coverage(rows):
    """One line per tool. A cell says what was really done, never what is assumed."""
    done = {r["check"]: r for r in rows}
    state = lambda check: "untested" if check not in done else "live" if done[check]["passed"] else "failed"
    lines = ["| Server | Tool | Discovery | Schema equal to SDK | Successful call | Error handling | Result equal to SDK |", "|---|---|---|---|---|---|---|"]
    for s in [*TOOLS, *BUILT_IN]:
        for tool in done.get(f"catalogue.{s}", {}).get("tools", []):
            kind, called = TOOLS.get(s, {}).get(tool), state(f"call.{s}.{tool}")
            cells = {"ok": (called, "untested", called), "restricted": ("restricted", called, called),
                     "fault": ("not possible", state("behaviour.lost_answer"), "not possible")}.get(kind, ("untested",) * 3)
            lines.append(f"| {s} | {tool} | {state(f'catalogue.{s}')} | {state(f'schema.{s}')} | " + " | ".join(cells) + " |")
    lines.append("| tsfm | all | skipped | skipped | skipped | skipped | skipped |")
    return "\n".join(lines) + "\n\nTools of the built-in servers need a database and are not called here. tsfm needs the scientific image (issue 875).\nChecks that need a model are pending.\n"


# ---- running

class Run:
    def __init__(self, parts):
        self.id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
        self.folder = RUNS / self.id
        self.folder.mkdir(parents=True)
        from importlib.metadata import version
        self.info = {"run_id": self.id, "parts": parts, "started": now(), "sources": source_hashes(), "sdk": version("mcp"),
                     "client": subprocess.check_output(["grep", "-m1", "^VERSION", str(CLI)], text=True).split('"')[1]}
        make_task(self.folder / "task", [x[:2] for x in IMAGES])
        self.info["task"] = task_hashes(self.folder / "task")
        self.save()

    def save(self):
        (self.folder / "run.json").write_text(json.dumps(self.info, indent=1))

    def record(self, check, passed, detail="", files=(), **more):
        files = {str(f.relative_to(self.folder)): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}  # the judge compares them again
        with (self.folder / "evidence.jsonl").open("a") as f:
            f.write(json.dumps({"run_id": self.id, "check": check, "passed": bool(passed), "detail": str(detail)[:600], "files": files, "time": now(), **more}) + "\n")
        print("ok  " if passed else "FAIL", check, "" if passed else detail, flush=True)

    @contextlib.contextmanager
    def check(self, name):
        """Record exactly one row: failed if the block raises, else passed."""
        note = {}
        try:
            yield note
        except Exception as exc:
            self.record(name, False, f"{type(exc).__name__}: {exc}", **note)
        else:
            self.record(name, True, **note)


def need(condition, message):
    if not condition:
        raise AssertionError(message)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Servers:
    """MCP servers on this machine, on loopback only."""
    def __init__(self, folder):
        self.folder, self.running, self.ports = folder, {}, {}
        for d in ("state", "share", "logs"):
            (folder / d).mkdir()

    def start(self, name, command, wait=60):
        port = self.ports.setdefault(name, free_port())
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "FIXTURE_STATE": str(self.folder / "state"), "FIXTURE_SHARE": str(self.folder / "share"),
               "FIXTURE_LOG": str(self.log(name))}
        with (self.folder / f"logs/{name}.txt").open("a") as out:
            self.running[name] = subprocess.Popen([sys.executable, *command, "--port", str(port)], env=env, stdout=out, stderr=out, cwd=self.folder)
        end = time.monotonic() + wait
        while time.monotonic() < end and self.running[name].poll() is None:
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 1):
                return
            time.sleep(0.1)
        raise RuntimeError(f"server {name} did not start; see logs/{name}.txt")

    def fixture(self, name, role=None):
        self.start(name, [str(ROOT / "runtime/mcp_tool/fixture_server.py"), role or name])

    def built_in(self, name):
        self.start(name, ["-m", "servers.http", "--server", name, "--request-log", str(self.log(name))])

    def log(self, name):
        return self.folder / f"logs/{name}.jsonl"

    def requests(self, name, kind="call"):
        from servers import request_log
        return [r for r in request_log.in_start_order(self.log(name)) if r["kind"] == kind]

    def url(self, name):
        return f"http://127.0.0.1:{self.ports[name]}/mcp"

    def config(self, *names):
        file = self.folder / f"servers-{uuid.uuid4().hex[:6]}.json"
        file.write_text(json.dumps({"mcpServers": {n: {"type": "streamable-http", "url": self.url(n)} for n in names}}))
        return file

    def stop(self):
        for p in self.running.values():
            p.terminate()
        for p in self.running.values():
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(5)
            p.kill()


def tool(config, *args, stdin=None, start=False):
    command = [sys.executable, "-I", str(CLI), "--servers-file", str(config), *map(str, args)]
    if start:
        return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=120)


def sdk(url, work):
    """The same question asked with the SDK's own client, for comparison."""
    import anyio
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def go():
        async with streamable_http_client(url) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                return await work(session)
    return anyio.run(go)


async def all_tools(session):
    import mcp.types as t
    tools, cursor = [], None
    while True:
        page = await session.list_tools(params=t.PaginatedRequestParams(cursor=cursor) if cursor else None)
        tools += page.tools
        cursor = page.nextCursor
        if not cursor:
            return sorted((x.model_dump(mode="json", by_alias=True, exclude_unset=True) for x in tools), key=lambda x: x["name"])


def run_local(run):
    with tempfile.TemporaryDirectory(prefix="mcp-tool-") as tmp:
        s = Servers(Path(tmp))
        try:
            local_checks(run, s)
        finally:
            s.stop()
            kept = run.folder / "local"
            kept.mkdir()
            for f in (Path(tmp) / "logs").iterdir():
                (kept / f.name).write_bytes(f.read_bytes())


def local_checks(run, s):
    for name in TOOLS:
        s.fixture(name)
    for name in BUILT_IN:
        s.built_in(name)
    c = s.config(*TOOLS, *BUILT_IN)

    for name in [*TOOLS, *BUILT_IN]:
        direct = sdk(s.url(name), all_tools)
        got = tool(c, "list", name, "--json")
        listed = json.loads(got.stdout or "[]")
        with run.check(f"catalogue.{name}") as note:
            note["tools"] = [x["name"] for x in listed]
            need(got.returncode == 0 and note["tools"] == [x["name"] for x in direct] != [], got.stderr)
            need(name not in TOOLS or set(note["tools"]) == set(TOOLS[name]), "not the expected tools")
        with run.check(f"schema.{name}"):
            need([{k: v for k, v in x.items() if k != "server"} for x in listed] == direct != [], "a tool definition differs from the SDK's")

    calls = {("plant", "list_sensors"): {}, ("plant", "read_sensor"): {"sensor": "P1-VIB"}, ("plant", "export_sensor"): {"sensor": "P1-VIB", "path": "vib.csv"},
             ("plant", "change_setpoint"): {"sensor": "P1-VIB", "value": 1.5}, ("records", "add_note"): {"note_id": "a", "text": "Grüße\n\"x\""},
             ("records", "get_notes"): {"note_id": "none"}, ("records", "file_digest"): {"path": "vib.csv"}, ("fault", "slow"): {"seconds": 0.01, "label": "x"}}
    for (server, name), args in calls.items():
        with run.check(f"call.{server}.{name}"):
            async def work(session):
                return await session.call_tool(name, args)
            direct = sdk(s.url(server), work).model_dump(mode="json", by_alias=True, exclude_unset=True)
            before = len(s.requests(server))
            got = tool(c, "call", server, name, json.dumps(args))
            need(json.loads(got.stdout) == direct, "the result differs from the SDK's")
            restricted = TOOLS[server][name] == "restricted"
            need(got.returncode == int(restricted) and bool(direct.get("isError")) == restricted, f"exit {got.returncode}")
            need(len(s.requests(server)) == before + 1, "not exactly one request")
    behaviour_checks(run, s, c)


def behaviour_checks(run, s, c):
    check = lambda name: run.check(f"behaviour.{name}")
    notes = lambda: (s.folder / "state/notes.jsonl").read_text().splitlines()

    with check("pages"):
        before = len(s.requests("plant", "discovery"))
        need(len(json.loads(tool(c, "list", "plant", "--json").stdout)) == 4, "tools missing")
        need([r["later_page"] for r in s.requests("plant", "discovery")[before:]] == [False, True], "expected a first and one later page")
    with check("large_answer"):
        got = tool(c, "call", "plant", "read_sensor", '{"sensor": "P1-FLOW"}')
        need(len(json.loads(got.stdout)["structuredContent"]["readings"]) == 4000 and len(got.stdout) > 30000 and got.stderr == "", "incomplete answer")
    with check("file_exchange"):
        out = json.loads(tool(c, "call", "plant", "export_sensor", '{"sensor": "P1-FLOW", "path": "flow.csv"}').stdout)["structuredContent"]
        data = (s.folder / "share/flow.csv").read_bytes()
        (s.folder / "share/back.csv").write_bytes(data + b"1.0\n")  # the client adds a line and another server reads it
        args = s.folder / "args.json"
        args.write_text('{"path": "back.csv"}')
        read = json.loads(tool(c, "call", "records", "file_digest", f"@{args}").stdout)["structuredContent"]
        need(hashlib.sha256(data).hexdigest() == out["sha256"] and read["sha256"] == hashlib.sha256(data + b"1.0\n").hexdigest(), "contents differ")
        need(tool(c, "call", "records", "file_digest", '{"path": "../state/notes.jsonl"}').returncode == 1, "a path outside the shared folder was accepted")
    with check("server_text"):
        got = tool(c, "describe", "plant")
        need(got.stdout == "Synthetic plant server.\n  All data is invented.\n" and "not part of the task" in got.stderr, got.stdout)
    with check("unknown_tool"):
        before = notes()
        need(tool(c, "call", "records", "add_notes", '{"note_id": "a", "text": "b"}').returncode == 1 and notes() == before, "a wrong name must fail and change nothing")
        need(tool(c, "describe", "records", "add_notes").returncode == 2, "describe must fail")
    with check("bad_json"):
        before = len(s.requests("records"))
        codes = [tool(c, "call", "records", "add_note", "-", stdin=x).returncode for x in ("{", "[1]", '{"a":1,"a":2}', '{"a":NaN}')]
        need(codes == [2] * 4 and len(s.requests("records")) == before, f"{codes}")
    with check("unknown_server"):
        need(tool(c, "call", "nowhere", "x").returncode == 2, "exit code")
    s.ports["absent"] = free_port()
    with check("one_server_down"):
        got = tool(s.config("plant", "records", "absent"), "list")
        need(got.returncode == 3 and len(got.stdout.splitlines()) == 7 and "unavailable: absent" in got.stderr, got.stderr)
    with check("server_never_there"):
        got = tool(s.config("absent"), "call", "absent", "x")
        need(got.returncode == 3 and "nothing was called" in got.stderr, got.stderr)
    with check("slow_call"):
        before, start = len(s.requests("fault")), time.monotonic()
        got = tool(c, "call", "fault", "slow", '{"seconds": 5, "label": "late"}', "--timeout", "0.7")
        need(got.returncode == 5 and "outcome unknown" in got.stderr and time.monotonic() - start < 5, got.stderr)
        need(len(s.requests("fault")) == before + 1, "not exactly one call")
    with check("slow_discovery"):
        quiet = socket.socket()  # accepts a connection and never answers
        try:
            quiet.bind(("127.0.0.1", 0)); quiet.listen()
            s.ports["quiet"] = quiet.getsockname()[1]
            start = time.monotonic()
            got = tool(s.config("plant", "quiet"), "list", "--timeout", "2")
            need(got.returncode == 3 and len(got.stdout.splitlines()) == 4 and time.monotonic() - start < 8, got.stderr)
        finally:
            quiet.close()
    with check("overlapping_calls"):
        first = tool(c, "call", "fault", "slow", '{"seconds": 4, "label": "first"}', start=True)
        end = time.monotonic() + 20
        while not any((r["arguments"] or {}).get("label") == "first" for r in s.requests("fault")) and time.monotonic() < end:
            time.sleep(0.05)
        need(tool(c, "call", "fault", "slow", '{"seconds": 0, "label": "second"}').returncode == 0, "second call failed")
        need(first.poll() is None, "the calls did not overlap")
        first.communicate(timeout=30)
        rows = [r for r in s.requests("fault") if r["arguments"].get("label") in ("first", "second")]
        need([r["arguments"]["label"] for r in rows] == ["first", "second"], "start order is wrong")
        need(rows[1]["ended_ns"] < rows[0]["ended_ns"] and len({r["request_id"] for r in rows}) == 2, "expected the reverse finishing order")
    with check("log_has_no_secret"):
        secret = "v" + uuid.uuid4().hex
        tool(c, "call", "records", "get_notes", json.dumps({"note_id": f"password={secret}", "api_key": secret}))
        text = "".join(f.read_text() for f in (s.folder / "logs").glob("records*.jsonl"))
        need(secret not in text and "[removed]" in text, "a secret reached the log")
    with check("lost_answer"):
        before, calls = len(notes()), len(s.requests("fault"))
        got = tool(c, "call", "fault", "write_and_stop", '{"note_id": "lost"}', "--timeout", "30")
        need(got.returncode == 5 and "may or may not have taken effect" in got.stderr, got.stderr)
        need(len(notes()) == before + 1 and len(s.requests("fault")) == calls + 1, "the write must have happened exactly once")
    with check("interrupted_call"):
        last = s.requests("fault")[-1]
        need(last["tool"] == "write_and_stop" and last["outcome"] == "interrupted" and "ended_ns" not in last, last)
    with check("added_server"):
        s.fixture("brand_new", "records")
        got = tool(s.config("plant", "brand_new"), "call", "brand_new", "get_notes", '{"note_id": "none"}')
        need(got.returncode == 0, got.stderr)


def image(name):
    text = subprocess.check_output(["docker", "image", "inspect", name], text=True)
    return {"id": json.loads(text)[0]["Id"], "layers": json.loads(text)[0]["RootFS"]["Layers"]}


def run_harbor(run, harbor):
    names = {name: dockerfile for _, name, dockerfile in IMAGES}
    log = run.folder / "build.log"
    with log.open("w") as out:
        for name, dockerfile in names.items():
            subprocess.run(["docker", "build", "-f", dockerfile, "-t", name, "."], cwd=ROOT, stdout=out, stderr=out, check=True)
    before = {n: image(n) for n in names}
    run.info["images"] = before
    # no model is used, so provider keys are not passed on
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_AUTH_TOKEN"))} | {"PYTHONPATH": str(ROOT / "runtime/mcp_tool")}
    for agent, (option, reward) in AGENTS.items():  # one after another: Harbor builds each trial's images under the same names
        with run.check(f"harbor.{agent}") as note:
            with (run.folder / f"harbor-{agent}.log").open("w") as out:
                code = subprocess.run([harbor, "run", "-p", str(run.folder / "task"), "-a", option, "--jobs-dir", str(run.folder / "jobs"), "--job-name", agent,
                                       "--extra-instruction-path", str(ROOT / "runtime/mcp_tool/environment-note.md"),
                                       "--n-concurrent", "1", "--n-attempts", "1", "--max-retries", "0"], env=env, stdout=out, stderr=out).returncode
            found = list((run.folder / "jobs" / agent).glob("*__*/result.json"))
            need(code == 0 and len(found) == 1, f"exit {code}, {len(found)} trials")
            note.update(trial_checks(found[0].parent, agent, reward))
    with run.check("harbor.images"):
        need({n: image(n) for n in names} == before, "an image changed during the run")


def trial_checks(trial, agent, reward):
    result = json.loads((trial / "result.json").read_text())
    need(result["exception_info"] is None, result["exception_info"])
    got = (result["verifier_result"] or {}).get("rewards", {}).get("reward")
    need(got == reward, f"reward {got}, expected {reward}")
    files = [trial / "result.json", trial / "verifier/reward.txt"]
    from servers import request_log
    # diagnostics, reported next to the reward and never part of it
    logs = {x: request_log.in_start_order(trial / f"artifacts/audit/{x}/requests.jsonl") for x in ("plant", "records")}
    calls = {x: sum(r["kind"] == "call" for r in rows) for x, rows in logs.items()}
    if agent == "nop":
        need(not any(calls.values()), f"a no-op made calls {calls}")
    else:
        need(calls["plant"] >= 6 and calls["records"] >= 1, f"calls {calls}")
        files += [trial / "artifacts/app/output/answer.txt", trial / "artifacts/state/notes.jsonl"]
        need(all(r["client"] == "mcp-tool" for rows in logs.values() for r in rows), "another client was used")
    if agent == "terminal":
        shown = (trial / "agent/terminal.txt").read_text()
        need("finished-42" in shown and "1001" in shown and "exit 1" in shown, "the terminal output is incomplete")
        files.append(trial / "agent/terminal.txt")
    need(all(f.is_file() for f in files), f"missing: {[f.name for f in files if not f.is_file()]}")
    return {"reward": got, "calls": calls, "files": files}


def report(folder):
    verdict, problems = judge(folder)
    rows = [json.loads(x) for x in (Path(folder) / "evidence.jsonl").read_text().splitlines()] if (Path(folder) / "evidence.jsonl").exists() else []
    print(f"\n{verdict}: {sum(r['passed'] for r in rows)} of {len(rows)} recorded checks passed. Evidence: {folder}")
    for p in problems:
        print(" -", p)
    if verdict == "PARTIAL":
        print("Only the local part ran. The image and the Harbor trials are untested in this run.")
    return verdict, rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--harbor", metavar="HARBOR", help="path of the harbor command; builds images and starts containers")
    p.add_argument("--judge", type=Path, metavar="FOLDER")
    a = p.parse_args(argv)
    if a.judge:
        return int(report(a.judge.resolve())[0] == "FAILED")
    parts = ["local"] + (["harbor"] if a.harbor else [])
    if a.dry_run:
        print(json.dumps({"parts": parts, "checks": LOCAL + (HARBOR if a.harbor else []), "sources": source_hashes()}, indent=1))
        print("\nNothing was started.", file=sys.stderr)
        return 0
    run = Run(parts)
    run_local(run)
    if a.harbor:
        run_harbor(run, str(Path(a.harbor).resolve()))
    run.info["finished"] = now()
    run.save()
    verdict, rows = report(run.folder)
    (run.folder / "coverage.md").write_text(coverage(rows))
    (run.folder / "verdict.json").write_text(json.dumps({"verdict": verdict}))
    return int(verdict == "FAILED")


if __name__ == "__main__":
    sys.exit(main())
