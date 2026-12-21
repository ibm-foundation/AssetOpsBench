"""New runtime guarantees independent of historical task answers."""
import json
from pathlib import Path

import pytest

from .conftest import call_tool
from .. import main
from ..io import refs
from ..substrate import resolver


def test_operator_extension_still_requires_estimator_class(monkeypatch):
    monkeypatch.setenv("TSFM_EXTRA_ESTIMATOR_CLASSES", "json.dumps,pathlib.Path")
    for path in ["json.dumps", "pathlib.Path"]:
        with pytest.raises(TypeError, match="estimator class"):
            resolver._import_target(path)


def test_non_string_target_is_rejected():
    with pytest.raises(TypeError):
        resolver._import_target(None)


@pytest.mark.anyio
async def test_forecast_returns_complete_horizon_and_readable_file():
    import numpy as np
    source = refs.materialize_iot(np.arange(80, dtype=float), asset_id="full-horizon")
    result = await call_tool(main.mcp, "run_recipe", {
        "dataset_path": source, "timestamp_column": "timestamp", "target_columns": ["value"],
        "recipe": {"estimator": {"sktime_class": "sktime.forecasting.naive.NaiveForecaster"},
                   "fh": list(range(1, 9))},
    })
    assert result["status"] == "success", result
    assert len(result["results"]["forecast"]) == 8
    assert len(result["results"]["forecast_timestamps"]) == 8
    saved = json.loads(Path(refs._path(result["results_file"])).read_text())
    assert saved["forecast"] == result["results"]["forecast"]
