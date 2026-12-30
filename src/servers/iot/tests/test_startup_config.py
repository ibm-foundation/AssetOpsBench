"""Server startup with and without CouchDB configuration."""

import importlib
import json
import os
import subprocess
import sys
from unittest.mock import patch

import pytest

from servers.db_errors import DATA_UNAVAILABLE

_ENV_KEYS = [
    "COUCHDB_URL",
    "COUCHDB_USERNAME",
    "COUCHDB_PASSWORD",
    "IOT_DBNAME",
    "ASSET_DBNAME",
]


@pytest.fixture
def reload_iot(monkeypatch):
    """Re-import servers.iot.main under a chosen environment, then restore it."""
    import servers.iot.main as iot_main

    def _reload(**env):
        for key in _ENV_KEYS:
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        with patch("dotenv.load_dotenv"):
            return importlib.reload(iot_main)

    yield _reload
    monkeypatch.undo()
    with patch("dotenv.load_dotenv"):
        importlib.reload(iot_main)


@pytest.mark.anyio
async def test_missing_config_keeps_tool_discovery(reload_iot):
    module = reload_iot()

    assert module.iot_db is None
    assert module.asset_db is None
    names = {tool.name for tool in await module.mcp.list_tools()}
    assert {"sites", "asset_ids", "measured_sensors", "history"} <= names


@pytest.mark.anyio
async def test_missing_config_tools_report_unavailable(reload_iot):
    module = reload_iot()

    for tool, args in [
        ("asset_ids", {"site_name": "MAIN"}),
        ("measured_sensors", {"site_name": "MAIN", "asset_id": "Chiller 6"}),
        ("history", {"site_name": "MAIN", "asset_id": "Chiller 6"}),
    ]:
        contents, _ = await module.mcp.call_tool(tool, args)
        assert json.loads(contents[0].text)["error"] == DATA_UNAVAILABLE, tool


@pytest.mark.parametrize("env", [{}, {"COUCHDB_URL": ""}])
def test_missing_config_does_not_construct_a_database(reload_iot, env):
    with patch("couchdb3.Database") as database:
        module = reload_iot(**env)

    database.assert_not_called()
    assert module.iot_db is None
    assert module.asset_db is None


def test_valid_config_connects_both_databases(reload_iot):
    with patch("couchdb3.Database") as database:
        module = reload_iot(
            COUCHDB_URL="http://couch.invalid:5984",
            COUCHDB_USERNAME="user",
            COUCHDB_PASSWORD="pw",
            IOT_DBNAME="iot_x",
            ASSET_DBNAME="asset_x",
        )

    assert module.iot_db is database.return_value
    assert module.asset_db is database.return_value
    assert [call.args[0] for call in database.call_args_list] == ["iot_x", "asset_x"]
    for call in database.call_args_list:
        assert call.kwargs == {
            "url": "http://couch.invalid:5984",
            "user": "user",
            "password": "pw",
        }


def test_failed_connection_leaves_database_unset(reload_iot):
    with patch("couchdb3.Database", side_effect=RuntimeError("boom")):
        module = reload_iot(COUCHDB_URL="http://couch.invalid:5984")

    assert module.iot_db is None
    assert module.asset_db is None


def test_cold_start_has_no_traceback():
    """A real server process with no CouchDB env: discovery works, stderr is clean."""
    requests = "\n".join(
        json.dumps(m)
        for m in [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "t", "version": "0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
    )
    env = {k: v for k, v in os.environ.items() if k not in _ENV_KEYS}
    env["PYTHONPATH"] = os.pathsep.join(sys.path)
    # `python -c` has no __file__, so find_dotenv searches from cwd; cwd="/" keeps
    # it from finding a repo .env.
    result = subprocess.run(
        [sys.executable, "-c", "from servers.iot.main import mcp; mcp.run()"],
        input=requests,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        cwd="/",
        check=False,
    )

    assert "Traceback" not in result.stderr
    assert "AttributeError" not in result.stderr
    assert '"name":"sites"' in result.stdout
