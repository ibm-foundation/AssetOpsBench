"""Regression tests for zero and unavailable forecast errors."""

import json
from pathlib import Path
from unittest.mock import Mock

import pandas as pd
import pytest

from ..engine import composition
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


def _forecast(points, quantiles=None):
    model = Mock()
    model.predict.return_value = points
    model.predict_quantiles.side_effect = lambda alpha: pd.DataFrame(
        {("y", level): quantiles for level in alpha}
    )
    return model


def _flat_config():
    return {"name": "flat", "y": [0, 1, 2, 7, 7], "sp": 1, "fh": [1, 2]}


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ([7], None),
        ([7, 7, 7], None),
        ([[7, 7]], None),
        ([7, 7], 0.0),
        ([[7], [7]], 0.0),
    ],
)
def test_only_complete_perfect_forecasts_zero_the_mean(monkeypatch, points, expected):
    monkeypatch.setattr(
        composition,
        "build_forecaster",
        Mock(side_effect=[_forecast(points), _forecast([2, 2])]),
    )
    result = forecast_eval.evaluate_recipe(None, {}, [_flat_config(), _flat_config()])
    first, second = result["per_config"]
    assert first["mase"] == first["norm_mase"] == expected
    assert second["norm_mase"] == 1.0
    assert result["agg"]["geomean_norm_mase"] == (1.0 if expected is None else 0.0)


def test_short_baseline_cannot_broadcast(monkeypatch):
    from sktime.forecasting.naive import NaiveForecaster

    monkeypatch.setattr(NaiveForecaster, "predict", lambda self: [2])
    monkeypatch.setattr(
        composition, "build_forecaster", Mock(return_value=_forecast([7, 7]))
    )
    row = forecast_eval.evaluate_recipe(None, {}, [_flat_config()])["per_config"][0]
    assert row["mase"] == 0.0
    assert row["norm_mase"] is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.anyio
async def test_nonfinite_forecasts_are_null_in_evaluate_and_saved_json(
    tmp_path, monkeypatch, bad
):
    monkeypatch.setattr(refs, "WORKDIR", str(tmp_path))
    perfect, invalid = [16, 17], [16, bad]
    monkeypatch.setattr(
        composition,
        "build_forecaster",
        Mock(side_effect=[_forecast(invalid, perfect), _forecast(perfect, invalid)]),
    )
    result = await call_tool(
        mcp,
        "evaluate",
        {
            "recipe": {"estimator": DRIFT, "conformal": True},
            "configs": [_config(0), _config(0)],
        },
    )
    assert result["status"] == "success", result
    saved = json.loads(Path(refs._path(result["results_file"])).read_text())
    json.dumps([result, saved], allow_nan=False)
    assert saved["per_config"] == result["per_config"]
    assert saved["agg"] == result["agg"]
    first, second = saved["per_config"]
    for key in ("mase", "norm_mase"):
        assert first[key] is None
        assert second[key] == 0.0
    for key in ("crps", "norm_crps"):
        assert first[key] == 0.0
        assert second[key] is None
    assert saved["agg"]["geomean_norm_mase"] == saved["agg"]["geomean_norm_crps"] == 0.0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), -1.0])
def test_invalid_baselines_are_unavailable_even_for_zero_error(bad):
    result = forecast_eval.evaluate_recipe(
        None,
        {"estimator": DRIFT, "conformal": True},
        [_config(0)],
        baselines=[{"mase": bad, "crps": bad}],
    )
    row = result["per_config"][0]
    assert row["mase"] == row["crps"] == 0.0
    assert row["norm_mase"] is row["norm_crps"] is None
    assert (
        result["agg"]["geomean_norm_mase"] is result["agg"]["geomean_norm_crps"] is None
    )
    json.dumps(result, allow_nan=False)


def test_nonfinite_quantile_is_not_a_score():
    quantiles = pd.DataFrame({("y", 0.5): [1, float("nan")]})
    assert forecast_eval._crps_from_quantiles([1, 1], quantiles, [0.5]) is None


def test_normalize_before_rounding(monkeypatch):
    cfg = dict(_flat_config(), y=[0, 1, 2, 2.00014], fh=[1])
    monkeypatch.setattr(
        composition, "build_forecaster", Mock(return_value=_forecast([2.00008]))
    )
    result = forecast_eval.evaluate_recipe(None, {}, [cfg])
    row = result["per_config"][0]
    assert row["mase"] == 0.0001
    assert row["norm_mase"] == result["agg"]["geomean_norm_mase"] == 0.4286


def test_aggregate_uses_unrounded_ratios(monkeypatch):
    monkeypatch.setattr(
        composition,
        "build_forecaster",
        Mock(side_effect=[_forecast([6.9993, 6.9993]), _forecast([2, 2])]),
    )
    result = forecast_eval.evaluate_recipe(None, {}, [_flat_config(), _flat_config()])
    assert result["per_config"][0]["norm_mase"] == 0.0001
    # sqrt(0.00014 * 1), not sqrt(0.0001 * 1).
    assert result["agg"]["geomean_norm_mase"] == 0.0118
