"""Tests for the read-only Modbus evidence MCP server (bundled chiller-stale pack)."""

import json

import pytest

from servers.modbus import main as modbus
from servers.modbus.main import mcp
from servers.modbus.sample import sample_evidence
from .conftest import call_tool


@pytest.fixture
def isolated_evidence(monkeypatch, tmp_path):
    """Point the server at a private copy of the sample pack."""

    def make(doc):
        path = tmp_path / "evidence.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        monkeypatch.setenv(modbus.EVIDENCE_ENV, str(path))
        return path

    return make


class TestModbusEvidenceTools:
    @pytest.mark.anyio
    async def test_devices_lists_states_from_sample_pack(self):
        data = await call_tool(mcp, "modbus_devices", {})
        assert data["schema"] == "mbscada.evidence/v1"
        assert data["scenario"] == "chiller-stale"
        assert data["count"] == 4
        states = {d["unit"]: d["state"] for d in data["items"]}
        assert states == {5: "ok", 6: "ok", 7: "silent", 8: "exception"}
        unit6 = next(d for d in data["items"] if d["unit"] == 6)
        assert unit6["quality"] == "good"
        assert unit6["last_good_ts"] > 0
        assert unit6["stale"] is False
        unit7 = next(d for d in data["items"] if d["unit"] == 7)
        assert unit7["last_good_ts"] == 0
        assert unit7["stale"] is True
        assert unit7["evidence"]

    @pytest.mark.anyio
    async def test_devices_filters(self):
        silent = await call_tool(mcp, "modbus_devices", {"state": "silent"})
        assert silent["count"] == 1
        assert silent["items"][0]["unit"] == 7

        exc = await call_tool(mcp, "modbus_devices", {"unit": 8})
        assert exc["count"] == 1
        assert exc["items"][0]["state"] == "exception"

        by_conn = await call_tool(mcp, "modbus_devices", {"conn": "segment b"})
        assert by_conn["count"] == 1
        assert by_conn["items"][0]["unit"] == 8

        none = await call_tool(mcp, "modbus_devices", {"conn": "nope"})
        assert none["count"] == 0

        bad_unit = await call_tool(mcp, "modbus_devices", {"unit": 999})
        assert "error" in bad_unit

    @pytest.mark.anyio
    async def test_snapshot_rows_and_filters(self):
        all_rows = await call_tool(mcp, "modbus_snapshot", {})
        assert all_rows["count"] == 8

        unit6 = await call_tool(mcp, "modbus_snapshot", {"unit": 6})
        assert unit6["count"] == 4
        assert any(r["alarm_level"] == "hihi" for r in unit6["items"])
        assert all(r["quality"] == "good" for r in unit6["items"])
        assert all(r["last_good_ts"] > 0 for r in unit6["items"])

        alarmed = await call_tool(mcp, "modbus_snapshot", {"alarms_only": True})
        assert alarmed["count"] == 1, "only the over-temperature row alarms (level ok is not an alarm)"
        alarm_row = alarmed["items"][0]
        assert alarm_row["unit"] == 6
        assert alarm_row["addr"] == 0
        assert alarm_row["alarm_level"] == "hihi"

        # Silent (7) and exception (8) devices never produced rows, so every
        # recorded row is good; bad_only must not treat "ok" as a bad value.
        bad = await call_tool(mcp, "modbus_snapshot", {"bad_only": True})
        assert bad["count"] == 0

        poll1 = await call_tool(mcp, "modbus_snapshot", {"poll": 1})
        assert poll1["count"] == 4
        assert all(r["poll_id"] == 1 for r in poll1["items"])

    @pytest.mark.anyio
    async def test_alarms(self):
        alarms = await call_tool(mcp, "modbus_alarms", {})
        assert alarms["count"] == 1
        alarm = alarms["items"][0]
        assert alarm["unit"] == 6
        assert alarm["level"] == "hihi"
        assert alarm["message"] == "OVERHEAT"
        assert alarm["value"] == 150.0
        assert alarm["ts_ms"] > 0

        assert (await call_tool(mcp, "modbus_alarms", {"level": "hihi"}))["count"] == 1
        assert (await call_tool(mcp, "modbus_alarms", {"level": "lolo"}))["count"] == 0
        assert (await call_tool(mcp, "modbus_alarms", {"unit": 8}))["count"] == 0

    @pytest.mark.anyio
    async def test_exchange_log_marks_exceptions(self):
        everything = await call_tool(mcp, "modbus_exchange_log", {})
        assert everything["order"].startswith("newest first")
        assert everything["count"] == len(sample_evidence()["exchange"])
        assert everything["count"] > 0
        seqs = [e["seq"] for e in everything["items"]]
        assert seqs == sorted(seqs, reverse=True), "newest first"

        exceptions = await call_tool(mcp, "modbus_exchange_log", {"exceptions_only": True})
        assert exceptions["count"] > 0
        assert all(e["exception"] is True for e in exceptions["items"])
        assert all(e["unit"] == 8 for e in exceptions["items"])
        assert all(e["ok"] is False for e in exceptions["items"])
        assert any("illegal data address" in e["text"].lower() for e in exceptions["items"])

        healthy = await call_tool(mcp, "modbus_exchange_log", {"unit": 6, "ok": True})
        assert healthy["count"] > 0
        assert all(e["unit"] == 6 and e["ok"] is True for e in healthy["items"])

        newest_one = await call_tool(mcp, "modbus_exchange_log", {"last": 1})
        assert newest_one["count"] == 1
        assert newest_one["items"][0]["seq"] == max(seqs)

        over_limit = await call_tool(mcp, "modbus_exchange_log", {"last": 10_000})
        assert "error" in over_limit

    @pytest.mark.anyio
    async def test_comm_stats(self):
        stats = await call_tool(mcp, "modbus_comm_stats", {"unit": 7})
        assert stats["count"] == 1
        dev = stats["devices"][0]
        assert dev["state"] == "silent"
        assert dev["stale"] is True
        assert dev["counters"]["err"] > 0
        assert len(stats["polls"]) == 1
        assert stats["polls"][0]["unit"] == 7
        assert {c["id"] for c in stats["connections"]} >= {"seg-a", "seg-b"}

        all_stats = await call_tool(mcp, "modbus_comm_stats", {})
        assert all_stats["count"] == 4
        assert len(all_stats["connections"]) == 2
        assert len(all_stats["polls"]) == 4

    @pytest.mark.anyio
    async def test_errors_are_domain_payloads(self, monkeypatch, tmp_path):
        monkeypatch.setenv(modbus.EVIDENCE_ENV, str(tmp_path / "missing.json"))
        missing = await call_tool(mcp, "modbus_devices", {})
        assert "error" in missing and "cannot read evidence file" in missing["error"]

        broken = tmp_path / "broken.json"
        broken.write_text("not json", encoding="utf-8")
        monkeypatch.setenv(modbus.EVIDENCE_ENV, str(broken))
        invalid = await call_tool(mcp, "modbus_snapshot", {})
        assert "error" in invalid and "not valid JSON" in invalid["error"]

        wrong = tmp_path / "wrong.json"
        wrong.write_text(json.dumps({"schema": "something/else"}), encoding="utf-8")
        monkeypatch.setenv(modbus.EVIDENCE_ENV, str(wrong))
        schema_err = await call_tool(mcp, "modbus_alarms", {})
        assert "error" in schema_err and "unsupported evidence schema" in schema_err["error"]

    @pytest.mark.anyio
    async def test_custom_pack_is_read_fresh_each_call(self, isolated_evidence):
        doc = {
            "schema": "mbscada.evidence/v1",
            "generated_at_ms": 42,
            "running": True,
            "devices": [
                {
                    "conn_id": "c1",
                    "conn_name": "Line 1",
                    "unit": 9,
                    "state": "degraded",
                    "quality": "mixed",
                    "last_ok_ts": 40,
                    "last_good_ts": 40,
                    "age_ms": 2,
                    "stale": False,
                    "counters": {"ok": 3, "err": 1},
                    "evidence": ["poll_err=1"],
                }
            ],
            "rows": [],
            "alarms": [],
            "exchange": [],
            "stats": {"connections": [], "polls": []},
        }
        path = isolated_evidence(doc)
        first = await call_tool(mcp, "modbus_devices", {})
        assert first["count"] == 1
        assert first["items"][0]["state"] == "degraded"

        doc["devices"][0]["state"] = "ok"
        path.write_text(json.dumps(doc), encoding="utf-8")
        second = await call_tool(mcp, "modbus_devices", {})
        assert second["items"][0]["state"] == "ok"
