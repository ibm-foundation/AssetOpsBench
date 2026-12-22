"""Read-only Modbus protocol-evidence MCP server.

Serves an ``mbscada.evidence/v1`` evidence pack as five read-only tools for
communication-failure triage: what did the wire actually see (timeouts,
exception responses, stale values) before anyone touches a coil or setpoint.

Data source: ``MODBUS_EVIDENCE_PATH`` (a pack produced by mbSCADA's
``evidence_export`` command or by the headless mbscada-rs generator
``cargo run -p mb-engine --example evidence_scenario``) or, when unset, the
bundled in-code sample (``sample.py``, scenario ``chiller-stale`` — units 5/6
healthy, unit 6 over-temperature alarm, unit 7 silent, unit 8 exception 02).

No CouchDB, no network calls, no writes: every tool only filters the JSON.
The file is re-read on each call, so a live exporter can refresh it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional, Union

from mcp.server.fastmcp import FastMCP

from .sample import sample_evidence

SCHEMA = "mbscada.evidence/v1"
EVIDENCE_ENV = "MODBUS_EVIDENCE_PATH"
EXCHANGE_ORDER = "newest first (as stored by the engine)"
DEFAULT_LAST = 50
MAX_LAST = 500

mcp = FastMCP(
    "modbus",
    instructions=(
        "Read-only Modbus protocol evidence (mbscada.evidence/v1): device state "
        "ok|degraded|silent|exception|off, register rows with quality and "
        "last_good_ts, active alarms, the frame exchange log with an explicit "
        "exception flag, and connection/poll counters. The tools never write "
        "to a device and do not require CouchDB or the network."
    ),
)

ErrorPayload = dict[str, str]


class EvidenceError(Exception):
    """Domain error surfaced as an ``{"error": ...}`` payload."""


def evidence_path() -> str | None:
    """``MODBUS_EVIDENCE_PATH`` when set; ``None`` means use the bundled sample."""
    override = os.environ.get(EVIDENCE_ENV)
    return override if override else None


def load_evidence() -> dict[str, Any]:
    override = evidence_path()
    if override is None:
        return sample_evidence()
    path = Path(override)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EvidenceError(f"cannot read evidence file {path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise EvidenceError(f"evidence file is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        got = data.get("schema") if isinstance(data, dict) else type(data).__name__
        raise EvidenceError(f"unsupported evidence schema {got!r} (expected {SCHEMA})")
    return data


# --- helpers -----------------------------------------------------------------


def _conn_matches(obj: dict[str, Any], conn: Optional[str]) -> bool:
    if conn is None:
        return True
    needle = conn.lower()
    for key in ("conn_id", "conn_name", "conn", "id", "name"):
        value = obj.get(key)
        if isinstance(value, str) and needle in value.lower():
            return True
    return False


def _unit_matches(obj: dict[str, Any], unit: Optional[int]) -> bool:
    return unit is None or obj.get("unit") == unit


def _items(state: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = state.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _envelope(state: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": state.get("schema"),
        "scenario": state.get("scenario"),
        "generated_at_ms": state.get("generated_at_ms"),
        "count": len(items),
        "items": items,
    }


def _unit_error(unit: Optional[int]) -> Optional[ErrorPayload]:
    if unit is not None and not 0 <= unit <= 255:
        return {"error": "argument 'unit' must be between 0 and 255"}
    return None


def _guarded(fn) -> Union[dict[str, Any], ErrorPayload]:
    try:
        return fn()
    except EvidenceError as exc:
        return {"error": str(exc)}


# --- tools -------------------------------------------------------------------


@mcp.tool(title="List Modbus devices")
def modbus_devices(
    conn: Optional[str] = None,
    unit: Optional[int] = None,
    state: Optional[str] = None,
) -> Union[dict[str, Any], ErrorPayload]:
    """List Modbus devices (connection + slave/unit) from the evidence pack.

    Each device carries ``state`` (``ok`` | ``degraded`` | ``silent`` |
    ``exception`` | ``off`` | ``unknown``), a row ``quality`` summary,
    ``last_good_ts`` (epoch ms, 0 = never), ``age_ms``, ``stale``, poll
    ``counters`` and machine-readable ``evidence`` tags. Read-only.

    ``conn`` filters by connection id or name (substring, case-insensitive),
    ``unit`` by slave/unit id, ``state`` by the classified device state.
    """
    error = _unit_error(unit)
    if error:
        return error

    def run() -> dict[str, Any]:
        state_doc = load_evidence()
        items = [
            d
            for d in _items(state_doc, "devices")
            if _conn_matches(d, conn)
            and _unit_matches(d, unit)
            and (state is None or d.get("state") == state)
        ]
        return _envelope(state_doc, items)

    return _guarded(run)


@mcp.tool(title="Snapshot Modbus register rows")
def modbus_snapshot(
    conn: Optional[str] = None,
    unit: Optional[int] = None,
    poll: Optional[int] = None,
    alarms_only: bool = False,
    bad_only: bool = False,
) -> Union[dict[str, Any], ErrorPayload]:
    """List register rows from the evidence pack.

    Rows carry ``addr``, ``name``, ``value``, ``display``, ``unit_label``
    (engineering unit; ``unit`` is the slave id), ``quality`` (``good`` |
    ``bad`` | ``off``), ``alarm_level``, ``alarms``, ``last_good_ts``,
    ``age_ms`` and ``stale``. Read-only.

    ``alarms_only`` keeps rows with an active alarm level or alarm hits;
    ``bad_only`` keeps rows whose quality is not ``good``; ``poll`` filters by
    poll id.
    """
    error = _unit_error(unit)
    if error:
        return error

    def has_alarm(row: dict[str, Any]) -> bool:
        # "ok"/"none"/"" are not alarms; only the four real levels are.
        level = row.get("alarm_level") or ""
        if level in ("hihi", "hi", "lo", "lolo"):
            return True
        hits = row.get("alarms")
        return isinstance(hits, list) and len(hits) > 0

    def run() -> dict[str, Any]:
        state_doc = load_evidence()
        items = [
            row
            for row in _items(state_doc, "rows")
            if _conn_matches(row, conn)
            and _unit_matches(row, unit)
            and (poll is None or row.get("poll_id") == poll)
            and (not alarms_only or has_alarm(row))
            and (not bad_only or row.get("quality") != "good")
        ]
        return _envelope(state_doc, items)

    return _guarded(run)


@mcp.tool(title="List active Modbus alarms")
def modbus_alarms(
    conn: Optional[str] = None,
    unit: Optional[int] = None,
    level: Optional[str] = None,
) -> Union[dict[str, Any], ErrorPayload]:
    """List active alarms (``hihi`` | ``hi`` | ``lo`` | ``lolo``) from the pack.

    Each entry has the unit, poll, register address/name, ``level``,
    ``message``, ``value``, ``display`` and ``ts_ms``. Read-only.
    """
    error = _unit_error(unit)
    if error:
        return error

    def run() -> dict[str, Any]:
        state_doc = load_evidence()
        items = [
            alarm
            for alarm in _items(state_doc, "alarms")
            if _conn_matches(alarm, conn)
            and _unit_matches(alarm, unit)
            and (level is None or alarm.get("level") == level)
        ]
        return _envelope(state_doc, items)

    return _guarded(run)


@mcp.tool(title="Read Modbus exchange log")
def modbus_exchange_log(
    conn: Optional[str] = None,
    unit: Optional[int] = None,
    ok: Optional[bool] = None,
    exceptions_only: bool = False,
    last: int = DEFAULT_LAST,
) -> Union[dict[str, Any], ErrorPayload]:
    """Read the frame exchange log (newest first) from the evidence pack.

    Entries carry ``seq``, ``ts_ms``, ``time``, ``conn`` (connection name),
    ``dir`` (``TX`` | ``RX`` | ``ERR`` | ``SYS``), ``unit``, ``func``, ``ok``,
    ``exception`` (true for Modbus exception responses) and ``text``.

    ``ok=false`` keeps failed exchanges only; ``exceptions_only`` keeps only
    Modbus exception responses; ``last`` returns the newest N matching entries
    (1..500, default 50). Read-only.
    """
    error = _unit_error(unit)
    if error:
        return error
    if not 1 <= last <= MAX_LAST:
        return {"error": f"argument 'last' must be between 1 and {MAX_LAST}"}

    def run() -> dict[str, Any]:
        state_doc = load_evidence()
        matched: list[dict[str, Any]] = []
        for entry in _items(state_doc, "exchange"):
            if not _conn_matches(entry, conn) or not _unit_matches(entry, unit):
                continue
            if ok is not None and entry.get("ok") is not ok:
                continue
            if exceptions_only and entry.get("exception") is not True:
                continue
            matched.append(entry)
            if len(matched) >= last:
                break
        out = _envelope(state_doc, matched)
        out["order"] = EXCHANGE_ORDER
        out["last"] = last
        return out

    return _guarded(run)


@mcp.tool(title="Read Modbus communication statistics")
def modbus_comm_stats(
    conn: Optional[str] = None,
    unit: Optional[int] = None,
) -> Union[dict[str, Any], ErrorPayload]:
    """Read Modbus communication diagnostics from the evidence pack.

    Returns the per-device summary (``state``, ``last_ok_ts``, ``age_ms``,
    ``stale``, ``counters``: ok/err/timeouts/errors/retries/reconnects/tx/rx,
    ``last_error``, ``evidence``) plus the raw connection and poll statistics.
    Read-only.
    """
    error = _unit_error(unit)
    if error:
        return error

    def run() -> dict[str, Any]:
        state_doc = load_evidence()
        devices = []
        for dev in _items(state_doc, "devices"):
            if not _conn_matches(dev, conn) or not _unit_matches(dev, unit):
                continue
            devices.append(
                {
                    "conn_id": dev.get("conn_id"),
                    "conn_name": dev.get("conn_name"),
                    "unit": dev.get("unit"),
                    "state": dev.get("state"),
                    "last_ok_ts": dev.get("last_ok_ts"),
                    "age_ms": dev.get("age_ms"),
                    "stale": dev.get("stale"),
                    "counters": dev.get("counters"),
                    "last_error": dev.get("last_error"),
                    "evidence": dev.get("evidence"),
                }
            )
        raw_stats = state_doc.get("stats")
        raw_stats = raw_stats if isinstance(raw_stats, dict) else {}
        connections = [
            c
            for c in raw_stats.get("connections", [])
            if isinstance(c, dict) and _conn_matches(c, conn)
        ]
        polls = [
            p
            for p in raw_stats.get("polls", [])
            if isinstance(p, dict) and _conn_matches(p, conn) and _unit_matches(p, unit)
        ]
        return {
            "schema": state_doc.get("schema"),
            "scenario": state_doc.get("scenario"),
            "generated_at_ms": state_doc.get("generated_at_ms"),
            "running": state_doc.get("running"),
            "count": len(devices),
            "devices": devices,
            "connections": connections,
            "polls": polls,
        }

    return _guarded(run)


def main():
    # Initialize and run the server
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
