"""Bundled sample evidence pack (``mbscada.evidence/v1``, scenario ``chiller-stale``).

Generated in code so the runtime-only repository carries no data files.
Two TCP segments, four slave units polled with FC3 (4 holding registers each):

- ``seg-a`` / "Chiller segment A": unit 5 ``ok`` (42 °C), unit 6 ``ok`` + active
  ``hihi`` alarm OVERHEAT (150 °C), unit 7 ``silent`` (timeouts, never answered),
- ``seg-b`` / "Chiller segment B": unit 8 ``exception`` (exception 02, illegal
  data address — master register map does not match the device).

The same shape is produced by mbSCADA (``evidence_export`` Tauri command) and by
the headless mbscada-rs generator
(``cargo run -p mb-engine --example evidence_scenario -- --out evidence.json``).
"""

from __future__ import annotations

from typing import Any

SCHEMA = "mbscada.evidence/v1"
SCENARIO = "chiller-stale"
T0 = 1797942302522  # fixed clock: deterministic pack, no wall-clock dependency
AGE_OK_MS = 390
STALE_MS = 3000

_UNIT7_ERR = (
    "Chiller 7 temp: io error: connection attempt failed / no reply within the "
    "request timeout (os error 10060)"
)
_UNIT8_ERR = "Chiller 8 temp: modbus exception: illegal data address"


def _device(
    conn_id: str,
    conn_name: str,
    unit: int,
    state: str,
    quality: str,
    poll_id: int,
    counters: dict[str, Any],
    last_error: str,
    evidence: list[str],
) -> dict[str, Any]:
    fresh = state in ("ok", "degraded")
    return {
        "conn_id": conn_id,
        "conn_name": conn_name,
        "unit": unit,
        "state": state,
        "quality": quality,
        "last_ok_ts": T0 - AGE_OK_MS if fresh else 0,
        "last_good_ts": T0 - AGE_OK_MS if fresh else 0,
        "age_ms": AGE_OK_MS if fresh else T0,
        "stale": not fresh,
        "polls": [poll_id],
        "rows_total": 4 if fresh else 0,
        "rows_good": 4 if fresh else 0,
        "rows_bad": 0,
        "rows_off": 0 if fresh else 4,
        "counters": counters,
        "last_error": last_error,
        "evidence": evidence,
    }


def _rows(unit: int, poll_id: int, poll_name: str, value: float) -> list[dict[str, Any]]:
    out = []
    for addr in range(4):
        alarm = addr == 0 and unit == 6
        out.append(
            {
                "conn_id": "seg-a",
                "conn_name": "Chiller segment A",
                "poll_id": poll_id,
                "poll_name": poll_name,
                "unit": unit,
                "func": 3,
                "addr": addr,
                "disp_addr": str(addr),
                "name": "Temp" if addr == 0 else f"{poll_name}[{addr:04d}]",
                "value": value if addr == 0 else 0.0,
                "display": f"{value:g}" if addr == 0 else "0",
                "unit_label": "°C",
                "quality": "good",
                "alarm_level": "hihi" if alarm else "ok",
                "alarms": [{"level": "hihi", "msg": "OVERHEAT"}] if alarm else [],
                "ts_ms": T0 - AGE_OK_MS,
                "last_good_ts": T0 - AGE_OK_MS,
                "age_ms": AGE_OK_MS,
                "stale": False,
            }
        )
    return out


def _exchange() -> list[dict[str, Any]]:
    """Chronological then reversed (newest first), like the engine log."""
    entries: list[dict[str, Any]] = []

    def add(
        step: int,
        conn: str,
        direction: str,
        unit: int | None,
        ok: bool,
        exception: bool,
        text: str,
    ) -> None:
        entries.append(
            {
                "seq": len(entries) + 1,
                "ts_ms": T0 - 1600 + step,
                "time": "12:25:00",
                "conn": conn,
                "dir": direction,
                "unit": unit,
                "func": 3 if unit is not None else None,
                "ok": ok,
                "exception": exception,
                "text": text,
            }
        )

    add(0, "engine", "SYS", None, True, False, "engine started: 2 connections, 4 polls")
    for cycle in range(3):
        base = 10 + cycle * 400
        for unit, value in ((5, "42"), (6, "150")):
            add(base, "Chiller segment A", "TX", unit, True, False, f"Chiller {unit} temp: FC3 addr 0 qty 4 -> unit {unit}")
            add(base + 10, "Chiller segment A", "RX", unit, True, False, f"Chiller {unit} temp: 4 values ({value} °C), 4.2 ms")
        add(base + 20, "Chiller segment A", "TX", 7, True, False, "Chiller 7 temp: FC3 addr 0 qty 4 -> unit 7")
        add(base + 20, "Chiller segment B", "TX", 8, True, False, "Chiller 8 temp: FC3 addr 0 qty 4 -> unit 8")
        add(base + 130, "Chiller segment A", "ERR", 7, False, False, _UNIT7_ERR)
        add(base + 130, "Chiller segment B", "ERR", 8, False, True, _UNIT8_ERR)
        add(base + 140, "Chiller segment B", "SYS", None, True, False, "connection restored")
    entries.reverse()
    return entries


def sample_evidence() -> dict[str, Any]:
    """Return a fresh copy of the bundled ``chiller-stale`` evidence pack."""
    counters_silent = {
        "ok": 0, "err": 2, "timeouts": 2, "errors": 0, "retries": 0,
        "reconnects": 2, "tx": 6, "rx": 6, "online": True, "last_ms": 0.0441,
        "avg_ms": 9.804658599000003,
    }
    counters_exception = {
        "ok": 0, "err": 2, "timeouts": 0, "errors": 2, "retries": 0,
        "reconnects": 2, "tx": 0, "rx": 0, "online": False, "last_ms": 0.0,
        "avg_ms": 0.0,
    }
    devices = [
        _device(
            "seg-b", "Chiller segment B", 8, "exception", "off", 4,
            counters_exception, _UNIT8_ERR,
            [
                f"last_good_age_ms={T0}",
                f"threshold_ms={STALE_MS}",
                "poll_err=2",
                "reconnects=2",
                f"exception={_UNIT8_ERR}",
            ],
        ),
        _device(
            "seg-a", "Chiller segment A", 5, "ok", "good", 1,
            {**counters_silent, "err": 0, "ok": 3},
            "",
            [
                f"last_good_age_ms={AGE_OK_MS}",
                f"threshold_ms={STALE_MS}",
                "timeouts=2",
                "reconnects=2",
            ],
        ),
        _device(
            "seg-a", "Chiller segment A", 6, "ok", "good", 2,
            {**counters_silent, "err": 0, "ok": 3},
            "",
            [
                f"last_good_age_ms={AGE_OK_MS}",
                f"threshold_ms={STALE_MS}",
                "timeouts=2",
                "reconnects=2",
            ],
        ),
        _device(
            "seg-a", "Chiller segment A", 7, "silent", "off", 3,
            counters_silent, _UNIT7_ERR,
            [
                f"last_good_age_ms={T0}",
                f"threshold_ms={STALE_MS}",
                "timeouts=2",
                "poll_err=2",
                "reconnects=2",
                f"last_error={_UNIT7_ERR}",
            ],
        ),
    ]
    rows = _rows(5, 1, "Chiller 5 temp", 42.0) + _rows(6, 2, "Chiller 6 temp", 150.0)
    alarms = [
        {
            "conn_id": "seg-a",
            "conn_name": "Chiller segment A",
            "poll_id": 2,
            "poll_name": "Chiller 6 temp",
            "unit": 6,
            "addr": 0,
            "name": "Temp",
            "level": "hihi",
            "message": "OVERHEAT",
            "value": 150.0,
            "display": "150",
            "ts_ms": T0 - AGE_OK_MS,
        }
    ]
    poll_stats = [
        {
            "id": 1, "name": "Chiller 5 temp", "conn_id": "seg-a", "unit": 5,
            "func": 3, "start": 0, "qty": 4, "scan_ms": 50,
            "stats": {"ok": 3, "err": 0, "last_ok_ts": T0 - AGE_OK_MS},
        },
        {
            "id": 2, "name": "Chiller 6 temp", "conn_id": "seg-a", "unit": 6,
            "func": 3, "start": 0, "qty": 4, "scan_ms": 50,
            "stats": {"ok": 3, "err": 0, "last_ok_ts": T0 - AGE_OK_MS},
        },
        {
            "id": 3, "name": "Chiller 7 temp", "conn_id": "seg-a", "unit": 7,
            "func": 3, "start": 0, "qty": 4, "scan_ms": 50,
            "stats": {"ok": 0, "err": 2, "last_ok_ts": 0},
        },
        {
            "id": 4, "name": "Chiller 8 temp", "conn_id": "seg-b", "unit": 8,
            "func": 3, "start": 0, "qty": 4, "scan_ms": 50,
            "stats": {"ok": 0, "err": 2, "last_ok_ts": 0},
        },
    ]
    connections = [
        {
            "id": "seg-b", "name": "Chiller segment B", "kind": "tcp",
            "describe": "TCP 127.0.0.1:502 slave 8",
            "stats": {
                "tx": 0, "rx": 0, "errors": 2, "timeouts": 0, "last_ms": 0.0,
                "avg_ms": 0.0, "online": False,
                "last_error": "modbus exception: illegal data address",
                "reconnects": 2, "last_ok_ts": 0, "retries": 0,
            },
        },
        {
            "id": "seg-a", "name": "Chiller segment A", "kind": "tcp",
            "describe": "TCP 127.0.0.1:502 slave 5-7",
            "stats": {
                "tx": 6, "rx": 6, "errors": 0, "timeouts": 2, "last_ms": 0.0441,
                "avg_ms": 9.804658599000003, "online": True, "last_error": "",
                "reconnects": 2, "last_ok_ts": T0 - AGE_OK_MS, "retries": 0,
            },
        },
    ]
    return {
        "schema": SCHEMA,
        "scenario": SCENARIO,
        "generated_at_ms": T0,
        "running": True,
        "devices": devices,
        "rows": rows,
        "alarms": alarms,
        "exchange": _exchange(),
        "stats": {"connections": connections, "polls": poll_stats},
    }
