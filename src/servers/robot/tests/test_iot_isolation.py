"""Robot simulation documents must stay invisible to the IoT server.

The robot MCP server keeps its seeded documents (asset profiles, robot state,
waypoints) in the same ``iot`` database as telemetry. This test loads those
documents next to real-shaped telemetry in an in-memory Mango store and checks
that no IoT tool returns a robot document, field or id.
"""
import copy
import json
from unittest.mock import patch

import pytest

import servers.iot.main as iot_main
from couchdb import seed_robot_profiles as seed

from servers.iot.tests.conftest import call_tool, requires_couchdb, requires_iot_db

ASSET = "Chiller 6"
SITE = "MAIN"
TELEMETRY = [
    {"_id": f"t{i}", "asset_id": ASSET, "timestamp": f"2020-06-01T00:{i:02d}:00",
     "Chiller 6 Supply Temperature": 40.0 + i, "Chiller 6 Tonnage": 300.0 + i}
    for i in range(5)
]
REGISTRY = [{"_id": "a1", "siteid": SITE, "assetnum": ASSET, "assettype": "Chiller",
             "sensors": ["Chiller 6 Supply Temperature", "Chiller 6 Tonnage"]}]


def _matches(doc, selector):
    for key, cond in selector.items():
        if key == "$and":
            if not all(_matches(doc, sub) for sub in cond):
                return False
            continue
        present = key in doc
        value = doc.get(key)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                ok = {
                    "$exists": lambda: present == arg,
                    "$ne": lambda: value != arg,
                    "$eq": lambda: present and value == arg,
                    "$gt": lambda: present and value is not None and value > arg,
                    "$gte": lambda: present and value is not None and value >= arg,
                    "$lt": lambda: present and value is not None and value < arg,
                    "$lte": lambda: present and value is not None and value <= arg,
                    "$in": lambda: present and value in arg,
                }[op]()
                if not ok:
                    return False
        elif not (present and value == cond):
            return False
    return True


class FakeMangoDB:
    """In-memory stand-in for couchdb3.Database.find with Mango semantics."""

    def __init__(self, docs):
        self.docs = [copy.deepcopy(d) for d in docs]

    def check(self):
        return True

    def find(self, selector, limit=25, sort=None, fields=None, bookmark=None, **_):
        rows = [d for d in self.docs if _matches(d, selector)]
        for spec in reversed(sort or []):
            (field, direction), = spec.items()
            rows.sort(key=lambda d: (d.get(field) is None, d.get(field)), reverse=direction == "desc")
        start = int(bookmark or 0)
        page = rows[start:start + limit]
        if fields is not None:
            page = [{k: d[k] for k in fields if k in d} for d in page]
        return {"docs": copy.deepcopy(page), "bookmark": str(start + len(page))}


IOT_TOOL_CASES = [
    ("sites", {}),
    ("asset_ids", {"site_name": SITE}),
    ("assets", {"site_name": SITE}),
    ("measured_sensors", {"site_name": SITE, "asset_id": ASSET}),
    ("stream_extent", {"site_name": SITE, "asset_id": ASSET}),
    ("history", {"site_name": SITE, "asset_id": ASSET}),
    ("latest_reading", {"site_name": SITE, "asset_id": ASSET}),
    ("sensor_coverage", {"site_name": SITE, "asset_id": ASSET}),
    ("sensor_stats", {"site_name": SITE, "asset_id": ASSET}),
    ("find_assets_by_sensors", {"site_name": SITE, "sensors": ["Tonnage"], "substring": True, "source": "measured"}),
]


def _robot_docs():
    profiles = [{
        "_id": a["profile_id"], "doc_type": "asset_robot_profile",
        "display_name": a["display_name"], "waypoint_id": a["waypoint_id"],
        **seed.PROFILE_DEFAULTS,
        "physical_location": a["physical_location"],
        "gauge_range": a["gauge_range"], "gauge_description": a["gauge_description"],
    } for a in seed.ASSETS]
    return profiles + [seed._nominal_robot_state(), copy.deepcopy(seed.NOMINAL_WAYPOINTS)]


ROBOT_DOCS = _robot_docs()
ROBOT_IDS = {d["_id"] for d in ROBOT_DOCS}
ROBOT_FIELDS = {k for d in ROBOT_DOCS for k in d} - {"_id", "_rev"}


@pytest.fixture
def mixed_iot_db():
    with patch.object(iot_main, "iot_db", FakeMangoDB(TELEMETRY + ROBOT_DOCS)), \
         patch.object(iot_main, "asset_db", FakeMangoDB(REGISTRY)), \
         patch.object(iot_main, "_registry_sites_cache", None), \
         patch.object(iot_main, "_sensor_list_cache", {}):
        yield


def _assert_no_robot_leak(result):
    text = json.dumps(result)
    for doc_id in ROBOT_IDS:
        assert doc_id not in text, f"robot document id {doc_id} leaked: {text[:300]}"
    for field in ROBOT_FIELDS:
        assert f'"{field}"' not in text, f"robot field {field} leaked: {text[:300]}"


def test_seeded_robot_docs_lack_iot_selector_keys():
    for doc in ROBOT_DOCS:
        assert not {"asset_id", "timestamp", "siteid", "assetnum"} & doc.keys(), doc["_id"]


@pytest.mark.anyio
@pytest.mark.parametrize("tool, args", IOT_TOOL_CASES)
async def test_iot_tools_never_return_robot_documents(mixed_iot_db, tool, args):
    result = await call_tool(iot_main.mcp, tool, args)
    assert "error" not in result, result
    _assert_no_robot_leak(result)


@pytest.mark.anyio
async def test_measured_sensors_and_history_match_telemetry_only(mixed_iot_db):
    sensors = await call_tool(iot_main.mcp, "measured_sensors", {"site_name": SITE, "asset_id": ASSET})
    assert sorted(sensors["sensors"]) == ["Chiller 6 Supply Temperature", "Chiller 6 Tonnage"]
    history = await call_tool(iot_main.mcp, "history", {"site_name": SITE, "asset_id": ASSET})
    assert len(history["observations"]) == len(TELEMETRY)


@pytest.mark.anyio
@pytest.mark.parametrize("field", ["battery_charge_pct", "panel_stuck", "waypoints", "power_state"])
async def test_robot_fields_are_not_discoverable_as_sensors(mixed_iot_db, field):
    result = await call_tool(iot_main.mcp, "find_assets_by_sensors",
                             {"site_name": SITE, "sensors": [field], "source": "measured"})
    assert not result.get("assets") and not result.get("matches"), result


# ---------------------------------------------------------------------------
# Integration (live CouchDB required; read-only)
# ---------------------------------------------------------------------------


@requires_couchdb
@requires_iot_db
@pytest.mark.anyio
@pytest.mark.parametrize("tool, args", IOT_TOOL_CASES)
async def test_iot_tools_never_return_robot_documents_integration(tool, args):
    """Live CouchDB: with robot docs seeded in ``iot``, IoT tools never return them.

    Read-only: run ``python -m couchdb.seed_robot_profiles`` first, otherwise
    there is nothing to check and the test skips.
    """
    seeded = [d for d in ROBOT_IDS if iot_main.iot_db.get(d) is not None]
    if not seeded:
        pytest.skip("robot profiles not seeded in the iot database")
    result = await call_tool(iot_main.mcp, tool, args)
    assert "error" not in result, result
    _assert_no_robot_leak(result)
