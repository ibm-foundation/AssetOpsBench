"""Regression tests for zero and unavailable forecast errors."""

import json
from pathlib import Path

import pandas as pd
import pytest

from ..eval import forecast_eval
from ..io import refs
from ..main import mcp
from .conftest import call_tool

NAIVE = "sktime.forecasting.naive.NaiveForecaster"
DRIFT = {"sktime_class": NAIVE, "params": {"strategy": "drift"}}


def _config(offset):
    # Drift predicts [16, 17]; the seasonal naive point forecast is [15, 15].
    return {
        "name": f"offset-{offset}",
        "y": [*range(16), 16 + offset, 17 + offset],
        "fh": [1, 2],
        "sp": 1,
    }


@pytest.mark.anyio
async def test_evaluate_includes_perfect_forecasts(tmp_path, monkeypatch):
    monkeypatch.setattr(refs, "WORKDIR", str(tmp_path))
    recipe = {"estimator": DRIFT, "conformal": True}
    result = await call_tool(
        mcp, "evaluate", {"recipe": recipe, "configs": [_config(0), _config(2)]}
    )
    assert result["status"] == "success", result
    perfect, other = result["per_config"]
    for metric in ("norm_mase", "norm_crps"):
        assert perfect[metric] == 0.0
        assert other[metric] > 0
        assert result["agg"][f"geomean_{metric}"] == 0.0
    saved = json.loads(Path(refs._path(result["results_file"])).read_text())
    assert saved["per_config"] == result["per_config"]
    assert saved["agg"] == result["agg"]


@pytest.mark.parametrize(
    ("values", "expected"),
    [([0.0], 0.0), ([1.0, 4.0], 2.0), ([None, 4.0], 4.0), ([None], None)],
)
def test_geomean(values, expected):
    assert forecast_eval._geomean(values) == expected


def test_zero_baseline_and_missing_crps_are_not_perfect_scores():
    recipe = {"estimator": {"sktime_class": NAIVE}}
    result = forecast_eval.evaluate_recipe(
        None, recipe, [_config(0)], baselines=[{"mase": 0.0, "crps": 1.0}]
    )
    row = result["per_config"][0]
    assert row["norm_mase"] is None
    assert row["norm_crps"] is None
    assert result["agg"]["geomean_norm_mase"] is None
    assert result["agg"]["geomean_norm_crps"] is None


def test_small_positive_error_does_not_zero_the_aggregate():
    result = forecast_eval.evaluate_recipe(
        None,
        {"estimator": DRIFT},
        [_config(0.00001), _config(2)],
        baselines=[{"mase": 2.0}] * 2,
    )
    assert result["per_config"][0]["norm_mase"] == pytest.approx(0.000005)
    assert result["agg"]["geomean_norm_mase"] == 0.0022


@pytest.mark.parametrize(
    ("predictions", "levels"),
    [([1, 1], [0.1, 0.5]), ([1], [0.5]), ([1, 1], [])],
)
def test_incomplete_quantiles_cannot_produce_a_perfect_crps(predictions, levels):
    quantiles = pd.DataFrame({("y", 0.5): predictions})
    assert forecast_eval._crps_from_quantiles([1, 1], quantiles, levels) is None
