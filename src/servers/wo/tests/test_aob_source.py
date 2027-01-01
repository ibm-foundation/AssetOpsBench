"""aob_source values are checked before the write, and match the CouchDB validator."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

from servers.wo import main, workorders as wo
from servers.wo.models import ErrorResult

from .test_workorders import FakeCouch

DESIGN_DOC = Path(__file__).parents[3] / "couchdb" / "_design_workorders.json"
AGENTS = ("iot", "fmsr", "tsfm", "wo", "human")
TRIGGERS = (
    "anomaly_detection",
    "forecast",
    "failure_mode",
    "rule_monitoring",
    "inspection",
    "manual",
    "agent",
    "instruction",
)


def _create(db, source):
    return asyncio.run(
        wo.create_workorder(db, "Check pump", "P-1", "MAIN", aob_source=source)
    )


@pytest.mark.parametrize(
    "source",
    [
        None,
        {},
        {"agent": None, "trigger_type": ""},
        {"scenario_id": "S-1"},
        *({"agent": v} for v in AGENTS),
        *({"trigger_type": v} for v in TRIGGERS),
    ],
)
def test_allowed_source_is_written(source):
    result = _create(FakeCouch(), source)
    assert result["success"], result
    assert result["data"].get("aob_source") == (source or None)


@pytest.mark.parametrize(
    "field, value, allowed",
    [
        ("agent", "Claude Code", AGENTS),
        ("agent", ["wo"], AGENTS),
        ("trigger_type", "user request", TRIGGERS),
    ],
)
def test_unlisted_source_names_field_and_values(field, value, allowed):
    db = FakeCouch()
    result = _create(db, {field: value})
    assert not result["success"]
    assert result["error_code"] == "VALIDATION_ERROR"
    assert f"aob_source.{field}" in result["error"]
    assert all(v in result["error"] for v in allowed)
    assert not db.docs, "nothing is written and no work order number is used"


def test_tool_returns_the_error_to_the_agent(monkeypatch):
    monkeypatch.setattr(main, "db", FakeCouch)
    result = asyncio.run(
        main.generate_work_order(
            "Check pump", "P-1", "MAIN", aob_source={"agent": "Claude"}
        )
    )
    assert isinstance(result, ErrorResult)
    assert "aob_source.agent must be one of" in result.error


def test_tool_description_lists_every_value():
    for value in AGENTS + TRIGGERS:
        assert value in main.generate_work_order.__doc__


@pytest.mark.parametrize(
    "name, field, values",
    [("AGENTS", "agent", AGENTS), ("TRIGGERS", "trigger_type", TRIGGERS)],
)
def test_values_match_the_database_validator(name, field, values):
    design = json.loads(DESIGN_DOC.read_text(encoding="utf-8"))
    listed = re.search(rf"var {name} = (\[.*?\]);", design["validate_doc_update"])
    assert tuple(json.loads(listed.group(1))) == values == wo.SOURCE_VALUES[field]
