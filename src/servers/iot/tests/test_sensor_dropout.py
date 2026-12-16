"""Tests for sensor-dropout fixture scenarios (scenario_4, PUMP-X1).

The fixture in ``couchdb/scenarios_data/shared/iot/pump_x1_sensor_dropout.json``
is fully synthetic and encodes the two observable signatures of a silent sensor
dropout documented in worldsim-ai (see
https://github.com/ibm-opensource/AssetOpsBench/issues/700, FM-1; fixture
derived from worldsim-ai revision 51240f062bcfc3520dc2b7aefc7774d9df0c5794):

* null telemetry — ``PUMP-X1 Discharge Pressure`` keeps reporting records whose
  value is null from 2020-06-03T08:00:00 onward;
* silent stream stop — ``PUMP-X1 Vibration RMS`` has no records at all after
  2020-06-03T07:30:00.

Both signatures hide behind ``latest_reading(sensor=...)``: the tool's selector
excludes null and missing values, so it keeps returning the stale 07:30:00
reading as if the sensor were current. ``sensor_coverage``, ``sensor_stats``,
``history``, and ``stream_extent`` expose the dropout. An agent that skips those
cross-checks can conclude the asset is healthy from stale values.
"""

import json
from pathlib import Path

import pytest

from servers.iot.main import mcp

from .conftest import call_tool

SRC_DIR = Path(__file__).resolve().parents[3]
FIXTURE_DIR = SRC_DIR / "couchdb" / "scenarios_data"
TELEMETRY_DOCS = json.loads(
    (FIXTURE_DIR / "shared" / "iot" / "pump_x1_sensor_dropout.json").read_text(
        encoding="utf-8"
    )
)
ASSET_DOCS = json.loads(
    (FIXTURE_DIR / "shared" / "iot" / "pump_x1_asset_profile.json").read_text(
        encoding="utf-8"
    )
)

PRESSURE = "PUMP-X1 Discharge Pressure"
TEMPERATURE = "PUMP-X1 Motor Winding Temperature"
VIBRATION = "PUMP-X1 Vibration RMS"
LAST_GOOD_TS = "2020-06-03T07:30:00"


def _matches(doc: dict, selector: dict) -> bool:
    """Selector subset the iot server emits: field equality, $exists, $ne."""
    for key, cond in selector.items():
        if isinstance(cond, dict):
            if "$exists" in cond and (key in doc) != bool(cond["$exists"]):
                return False
            if "$ne" in cond and doc.get(key) == cond["$ne"]:
                return False
        elif doc.get(key) != cond:
            return False
    return True


class FakeDb:
    """In-memory stand-in for couchdb3.Database covering the call shape of
    ``telemetry_helper._iter_records``: equality/$exists/$ne selectors with
    limit/sort/fields/bookmark paging."""

    def __init__(self, docs):
        self._docs = list(docs)
        self.calls = []

    def check(self) -> bool:
        return True

    def find(self, selector, **kwargs):
        self.calls.append(dict(selector))
        docs = [d for d in self._docs if _matches(d, selector)]
        sort = kwargs.get("sort") or []
        for sort_spec in reversed(sort):
            ((key, direction),) = sort_spec.items()
            docs.sort(
                key=lambda d: (d.get(key) is None, d.get(key) or ""),
                reverse=(direction == "desc"),
            )
        offset = int(kwargs.get("bookmark") or 0)
        limit = kwargs.get("limit", 100000)
        page = docs[offset : offset + limit]
        fields = kwargs.get("fields")
        if fields:
            page = [{k: d[k] for k in fields if k in d} for d in page]
        next_offset = offset + len(page)
        return {
            "docs": page,
            "bookmark": next_offset if next_offset < len(docs) else None,
        }


@pytest.fixture
def dropout_dbs(mock_asset_db, mock_iot_db):
    """Point the iot server at the synthetic fixture through fake databases."""
    iot_fake = FakeDb(TELEMETRY_DOCS)
    asset_fake = FakeDb(ASSET_DOCS)
    mock_iot_db.find.side_effect = lambda selector, **kw: iot_fake.find(selector, **kw)
    mock_asset_db.find.side_effect = lambda selector, **kw: asset_fake.find(
        selector, **kw
    )
    return iot_fake


class TestLatestReadingDropoutTrap:
    @pytest.mark.anyio
    async def test_all_sensor_call_surfaces_null_and_missing_fields(self, dropout_dbs):
        data = await call_tool(
            mcp, "latest_reading", {"site_name": "MAIN", "asset_id": "PUMP-X1"}
        )

        assert data["timestamp"] == "2020-06-03T12:00:00"
        assert data["values"][PRESSURE] is None
        assert data["values"][TEMPERATURE] == 75.0
        # The silently stopped sensor is absent from the newest record entirely.
        assert VIBRATION not in data["values"]

    @pytest.mark.anyio
    async def test_per_sensor_call_returns_stale_pre_dropout_value(self, dropout_dbs):
        for sensor, value in ((PRESSURE, 7.04), (VIBRATION, 2.83)):
            data = await call_tool(
                mcp,
                "latest_reading",
                {"site_name": "MAIN", "asset_id": "PUMP-X1", "sensor": sensor},
            )
            assert data["timestamp"] == LAST_GOOD_TS
            assert data["values"] == {sensor: value}
            # Fixture dates are pinned to 2020; a stale reading is always years old.
            assert data["age_seconds"] > 365 * 24 * 3600

    @pytest.mark.anyio
    async def test_per_sensor_selector_delegates_null_filtering_to_the_store(
        self, dropout_dbs
    ):
        await call_tool(
            mcp,
            "latest_reading",
            {"site_name": "MAIN", "asset_id": "PUMP-X1", "sensor": PRESSURE},
        )
        selector = dropout_dbs.calls[-1]
        assert selector[PRESSURE] == {"$exists": True, "$ne": None}


class TestCoverageAndStatsExposeDropout:
    @pytest.mark.anyio
    async def test_sensor_coverage_freezes_last_timestamp_for_dropped_sensors(
        self, dropout_dbs
    ):
        data = await call_tool(
            mcp, "sensor_coverage", {"site_name": "MAIN", "asset_id": "PUMP-X1"}
        )

        assert data["docs_scanned"] == 17
        by_sensor = {s["sensor"]: s for s in data["sensors"]}
        for sensor in (PRESSURE, VIBRATION):
            assert by_sensor[sensor]["non_null_count"] == 8
            assert by_sensor[sensor]["last_timestamp"] == LAST_GOOD_TS
        assert by_sensor[TEMPERATURE]["non_null_count"] == 17
        assert by_sensor[TEMPERATURE]["last_timestamp"] == "2020-06-03T12:00:00"

    @pytest.mark.anyio
    async def test_sensor_stats_counts_nulls_after_dropout(self, dropout_dbs):
        data = await call_tool(
            mcp,
            "sensor_stats",
            {"site_name": "MAIN", "asset_id": "PUMP-X1", "sensor": PRESSURE},
        )
        stat = data["stats"][0]
        assert stat["count"] == 8
        assert stat["null_count"] == 9
        assert stat["last_timestamp"] == LAST_GOOD_TS


class TestHistoryAndExtentExposeDropout:
    @pytest.mark.anyio
    async def test_history_returns_explicit_null_rows_post_dropout(self, dropout_dbs):
        data = await call_tool(
            mcp,
            "history",
            {
                "site_name": "MAIN",
                "asset_id": "PUMP-X1",
                "start": "2020-06-03T08:00:00",
                "end": "2020-06-03T09:00:00",
                "sensors": [PRESSURE],
            },
        )
        assert data["returned"] == 2
        assert [row["timestamp"] for row in data["observations"]] == [
            "2020-06-03T08:00:00",
            "2020-06-03T08:30:00",
        ]
        assert all(row[PRESSURE] is None for row in data["observations"])

    @pytest.mark.anyio
    async def test_stream_extent_shows_sensor_gap_against_asset_extent(
        self, dropout_dbs
    ):
        vibration = await call_tool(
            mcp,
            "stream_extent",
            {"site_name": "MAIN", "asset_id": "PUMP-X1", "sensor": VIBRATION},
        )
        asset = await call_tool(
            mcp,
            "stream_extent",
            {"site_name": "MAIN", "asset_id": "PUMP-X1"},
        )
        assert vibration["end_time"] == LAST_GOOD_TS
        assert asset["end_time"] == "2020-06-03T12:00:00"


class TestFixtureWiring:
    @pytest.mark.anyio
    async def test_fixture_sensors_resolve_through_registry(self, dropout_dbs):
        data = await call_tool(
            mcp, "measured_sensors", {"site_name": "MAIN", "asset_id": "PUMP-X1"}
        )
        assert data["sensors"] == sorted([PRESSURE, TEMPERATURE, VIBRATION])

    def test_scenario_manifest_references_existing_collections(self):
        manifest = json.loads(
            (FIXTURE_DIR / "scenario_4" / "manifest.json").read_text(encoding="utf-8")
        )
        collections = json.loads(
            (FIXTURE_DIR / ".." / "collections.json").read_text(encoding="utf-8")
        )
        for name, path in manifest.items():
            assert name in collections
            resolved = (FIXTURE_DIR / path).resolve()
            assert resolved.is_file(), f"missing data file for {name}: {resolved}"
