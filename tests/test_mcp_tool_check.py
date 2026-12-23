"""The judge of scripts/check_mcp_tool.py, the server list and the synthetic task. Nothing is started."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "runtime/mcp_tool")]
import check_mcp_tool as checker  # noqa: E402
import make_mcp_tool_task as maker  # noqa: E402
import servers_config  # noqa: E402

HASHES = {"a": "1"}


def write(folder, rows, parts=("local",), **changes):
    folder.mkdir()
    run = {"run_id": folder.name, "parts": list(parts), "sources": HASHES, "finished": "now", **changes}
    (folder / "run.json").write_text(json.dumps(run))
    (folder / "evidence.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return folder


def rows(run="r1", checks=None):
    return [{"run_id": run, "check": c, "passed": True, "files": {}} for c in (checks or checker.LOCAL)]


def test_local_run_is_only_partial_and_full_run_passes(tmp_path):
    assert checker.judge(write(tmp_path / "r1", rows()), HASHES) == ("PARTIAL", [])
    assert checker.judge(write(tmp_path / "r2", rows("r2", checker.LOCAL + checker.HARBOR), ("local", "harbor")), HASHES) == ("PASSED", [])


@pytest.mark.parametrize("change,said", [
    (lambda r: r.pop(), "missing"), (lambda r: r.append(dict(r[0])), "recorded 2 times"), (lambda r: r[3].update(passed=False), "failed"),
    (lambda r: r[3].update(passed="yes"), "failed"), (lambda r: r[5].update(run_id="r0"), "another run"), (lambda r: r.append({**r[0], "check": "new"}), "not in the list"),
    (lambda r: r[2].update(files={"gone.txt": "0"}), "missing or changed")])
def test_incomplete_or_mixed_evidence_fails(tmp_path, change, said):
    evidence = rows()
    change(evidence)
    verdict, problems = checker.judge(write(tmp_path / "r1", evidence), HASHES)
    assert verdict == "FAILED" and any(said in p for p in problems)


@pytest.mark.parametrize("changes,said", [({"sources": {"a": "2"}}, "stale"), ({"finished": None}, "did not finish"), ({"run_id": "r0"}, "another run"), ({"parts": ["harbor"]}, "unknown parts")])
def test_stale_or_unfinished_run_fails(tmp_path, changes, said):
    verdict, problems = checker.judge(write(tmp_path / "r1", rows(), **changes), HASHES)
    assert verdict == "FAILED" and any(said in p for p in problems)


def test_no_evidence_fails(tmp_path):
    assert checker.judge(tmp_path, HASHES)[0] == "FAILED"


def test_harbor_part_cannot_be_left_out_silently(tmp_path):
    verdict, problems = checker.judge(write(tmp_path / "r1", rows(), ("local", "harbor")), HASHES)
    assert verdict == "FAILED" and sum("missing" in p for p in problems) == len(checker.HARBOR)


def test_coverage_says_what_was_not_done():
    text = checker.coverage([{"check": "catalogue.wo", "passed": True, "tools": ["list_workorders"]}, {"check": "catalogue.plant", "passed": True, "tools": ["change_setpoint", "read_sensor"]},
                             {"check": "call.plant.change_setpoint", "passed": True}])
    assert "| wo | list_workorders | live | untested | untested | untested | untested |" in text
    assert "| plant | change_setpoint | live | untested | restricted | live | live |" in text
    assert "| plant | read_sensor | live | untested | untested | untested | untested |" in text and "| tsfm | all | skipped" in text


def task(folder, *servers):
    folder.mkdir()
    (folder / "task.toml").write_text("[environment]\n" + "".join("[[environment.mcp_servers]]\n" + "".join(f"{k} = {json.dumps(v)}\n" if not isinstance(v, dict) else f"{k} = {{A = \"b\"}}\n" for k, v in s.items()) for s in servers))
    return folder


GOOD = {"name": "a", "transport": "streamable-http", "url": "http://a:8000/mcp"}


def test_server_list_follows_the_task(tmp_path):
    t = task(tmp_path / "t", GOOD, {**GOOD, "name": "b"})
    servers_config.write(t)
    servers_config.check(t)
    assert json.loads((t / "environment/mcp/servers.json").read_text())["mcpServers"] == {n: {"type": "streamable-http", "url": "http://a:8000/mcp"} for n in "ab"}
    (t / "task.toml").write_text((t / "task.toml").read_text().replace("a:8000", "c:8000"))
    with pytest.raises(SystemExit, match="differs"):
        servers_config.check(t)


@pytest.mark.parametrize("server,said", [({**GOOD, "transport": "sse"}, "not sse"), ({"name": "a", "url": "x"}, "not sse"), ({"name": "a", "transport": "stdio", "command": "x"}, "not stdio"),
                                         ({**GOOD, "headers": {"A": "b"}}, "headers"), ({"name": "a", "transport": "streamable-http"}, "url is missing")])
def test_unsupported_servers_are_named(tmp_path, server, said):
    with pytest.raises(SystemExit, match=said):
        servers_config.expected(task(tmp_path / "t", server))


def test_duplicate_server(tmp_path):
    with pytest.raises(SystemExit, match="declared twice"):
        servers_config.expected(task(tmp_path / "t", GOOD, GOOD))


def test_synthetic_task(tmp_path):
    t = maker.make_task(tmp_path / "t")
    servers_config.check(t)
    import fixture_server
    means = {s: sum(fixture_server.readings(s)) / fixture_server.COUNT for s in fixture_server.SENSORS}
    peaks = {s: max(fixture_server.readings(s)) for s in fixture_server.SENSORS}
    scope = {"__name__": "verify"}
    exec((t / "tests/verify.py").read_text(), scope)
    assert max(means, key=means.get) == scope["EXPECTED"] != max(peaks, key=peaks.get)
    (tmp_path / "app/output").mkdir(parents=True); (tmp_path / "state").mkdir()
    assert scope["reward"](tmp_path) == 0
    (tmp_path / "app/output/answer.txt").write_text(scope["EXPECTED"] + "\n")
    assert scope["reward"](tmp_path) == 0  # the note is missing
    (tmp_path / "state/notes.jsonl").write_text(json.dumps({"id": "inspection", "text": scope["EXPECTED"]}) + "\n")
    assert scope["reward"](tmp_path) == 1
    hidden = "".join(f.read_text() for f in (t / "environment").rglob("*") if f.is_file() and "server" not in f.parts) + (t / "instruction.md").read_text()
    assert scope["EXPECTED"] not in hidden
