"""leaderboard() must rank every recipe in a config on the SAME metric.

Context: when ranking by norm_crps, a recipe without CRPS (a point forecaster, no `conformal`)
used to fall back to its own norm_mase while the probabilistic recipes kept their norm_crps, so
one config's ranking compared CRPS ratios against MASE ratios. Those are different quantities,
and the mixed ordering could rank a worse recipe first.

The fix picks one metric per config: `by` when every recipe has it, else the fallback for all.
Tied recipes share a rank, configs without a usable score are left out, and none of it may depend
on the order the recipes are passed in.
"""

import json
import warnings

warnings.filterwarnings("ignore")

import numpy as np
import pytest

from ..eval import forecast_eval as FE


def _cfg(name):
    return {"name": name, "y": list(range(40)), "fh": [1, 2, 3], "sp": 1}


def _row(cfg, norm_mase, norm_crps):
    return {
        "config": cfg,
        "mase": norm_mase,
        "crps": norm_crps,
        "norm_mase": norm_mase,
        "norm_crps": norm_crps,
    }


@pytest.fixture
def stub_scores(monkeypatch):
    """Stub the scorers so leaderboard()'s ranking logic is tested in isolation.

    Returns a setter: give it {recipe_name: [per-config row, ...]}.
    """
    table = {}
    monkeypatch.setattr(
        FE, "seasonal_naive_scores", lambda y, **kw: {"mase": 1.0, "crps": 1.0}
    )

    def fake_evaluate_recipe(store, recipe, configs, *, baselines=None):
        rows = table[recipe["id"]]
        return {
            "per_config": rows,
            "agg": {
                "geomean_norm_mase": FE._geomean([r["norm_mase"] for r in rows]),
                "geomean_norm_crps": FE._geomean([r["norm_crps"] for r in rows]),
                "n_configs": len(configs),
            },
        }

    monkeypatch.setattr(FE, "evaluate_recipe", fake_evaluate_recipe)
    return table.update


def _mean_ranks(res):
    return {e["recipe"]: e["mean_rank"] for e in res["leaderboard"]}


def _both_orders(recipes, configs, by):
    """Run leaderboard() with the recipes in both orders; the results must be identical."""
    res = FE.leaderboard(None, recipes, configs, by=by)
    flipped = FE.leaderboard(None, dict(reversed(recipes.items())), configs, by=by)
    assert _mean_ranks(res) == _mean_ranks(flipped)
    assert res == flipped
    return res, _mean_ranks(res)


def _board(recipes, configs, by="norm_crps"):
    return _both_orders({n: {"id": n} for n in recipes}, configs, by)


def _metric(cfg, metric, scorable=True):
    return {"config": cfg, "metric": metric, "scorable": scorable}


def _n_ranked(res):
    (n,) = {e["n_ranked_configs"] for e in res["leaderboard"]}
    return n


def test_missing_crps_ranks_everyone_on_mase_not_a_mix(stub_scores):
    # 'prob' is better on MASE (0.4 < 0.6). Under the old per-recipe fallback, prob was ranked
    # by its CRPS (0.9) against point's MASE (0.6) and lost.
    stub_scores(
        {
            "prob": [_row("c1", norm_mase=0.4, norm_crps=0.9)],
            "point": [_row("c1", norm_mase=0.6, norm_crps=None)],
        }
    )
    res, ranks = _board(["prob", "point"], [_cfg("c1")])
    assert ranks == {"prob": 1.0, "point": 2.0}
    assert res["metric_per_config"] == [_metric("c1", "norm_mase")]
    assert res["ranked_by"] == "norm_crps"


def test_uses_requested_metric_when_every_recipe_has_it(stub_scores):
    # Opposite orders on the two metrics, so the assertion shows which one was used.
    stub_scores(
        {
            "a": [_row("c1", norm_mase=0.4, norm_crps=0.9)],
            "b": [_row("c1", norm_mase=0.6, norm_crps=0.7)],
        }
    )
    res, ranks = _board(["a", "b"], [_cfg("c1")])
    assert ranks == {"b": 1.0, "a": 2.0}
    assert res["metric_per_config"] == [_metric("c1", "norm_crps")]


def test_metric_is_chosen_per_config(stub_scores):
    # c1: both have CRPS -> rank on CRPS (b wins). c2: b lacks CRPS -> rank on MASE (a wins).
    stub_scores(
        {
            "a": [
                _row("c1", norm_mase=0.4, norm_crps=0.9),
                _row("c2", norm_mase=0.3, norm_crps=0.95),
            ],
            "b": [
                _row("c1", norm_mase=0.6, norm_crps=0.7),
                _row("c2", norm_mase=0.5, norm_crps=None),
            ],
        }
    )
    res, ranks = _board(["a", "b"], [_cfg("c1"), _cfg("c2")])
    assert res["metric_per_config"] == [
        _metric("c1", "norm_crps"),
        _metric("c2", "norm_mase"),
    ]
    assert ranks == {"a": 1.5, "b": 1.5}


def test_by_norm_mase_is_unaffected_when_mase_is_complete(stub_scores):
    stub_scores(
        {
            "a": [_row("c1", norm_mase=0.4, norm_crps=None)],
            "b": [_row("c1", norm_mase=0.6, norm_crps=0.1)],
        }
    )
    res, ranks = _board(["a", "b"], [_cfg("c1")], by="norm_mase")
    assert ranks == {"a": 1.0, "b": 2.0}
    assert res["metric_per_config"] == [_metric("c1", "norm_mase")]


def test_recipe_with_no_usable_metric_ranks_last(stub_scores):
    stub_scores(
        {
            "a": [_row("c1", norm_mase=0.8, norm_crps=None)],
            "broken": [_row("c1", norm_mase=None, norm_crps=None)],
            "b": [_row("c1", norm_mase=0.5, norm_crps=0.6)],
        }
    )
    _, ranks = _board(["a", "broken", "b"], [_cfg("c1")])
    assert ranks == {"b": 1.0, "a": 2.0, "broken": 3.0}


def test_tied_scores_share_the_average_rank(stub_scores):
    stub_scores(
        {
            "a": [_row("c1", norm_mase=1.0, norm_crps=0.5)],
            "b": [_row("c1", norm_mase=1.0, norm_crps=0.5)],
            "c": [_row("c1", norm_mase=1.0, norm_crps=0.8)],
        }
    )
    _, ranks = _board(["a", "b"], [_cfg("c1")])
    assert ranks == {"a": 1.5, "b": 1.5}
    # The tie spans ranks 1 and 2, so the next recipe is still third.
    _, ranks = _board(["c", "a", "b"], [_cfg("c1")])
    assert ranks == {"a": 1.5, "b": 1.5, "c": 3.0}


def test_missing_scores_share_the_bottom_rank(stub_scores):
    stub_scores(
        {
            "broken1": [_row("c1", norm_mase=None, norm_crps=None)],
            "a": [_row("c1", norm_mase=0.8, norm_crps=None)],
            "broken2": [_row("c1", norm_mase=float("nan"), norm_crps=None)],
        }
    )
    res, ranks = _board(["broken1", "a", "broken2"], [_cfg("c1")])
    assert ranks == {"a": 1.0, "broken1": 2.5, "broken2": 2.5}
    assert res["metric_per_config"] == [_metric("c1", "norm_mase")]


def test_unscorable_configs_do_not_count_towards_mean_ranks(stub_scores):
    # c1: a wins. c2: MASE is undefined for everyone, and only 'a' has CRPS. c3: tie.
    stub_scores(
        {
            "a": [
                _row("c1", norm_mase=0.4, norm_crps=0.6),
                _row("c2", norm_mase=None, norm_crps=0.9),
                _row("c3", norm_mase=1.0, norm_crps=0.9),
            ],
            "b": [
                _row("c1", norm_mase=0.6, norm_crps=None),
                _row("c2", norm_mase=None, norm_crps=None),
                _row("c3", norm_mase=1.0, norm_crps=None),
            ],
        }
    )
    res, ranks = _board(["a", "b"], [_cfg("c1"), _cfg("c2"), _cfg("c3")])
    assert res["status"] == "ranked"
    assert res["metric_per_config"] == [
        _metric("c1", "norm_mase"),
        _metric("c2", "norm_mase", scorable=False),
        _metric("c3", "norm_mase"),
    ]
    assert _n_ranked(res) == 2
    assert ranks == {"a": 1.25, "b": 1.75}


def test_no_scorable_config_is_reported_as_unranked(stub_scores):
    rows = [_row(c, norm_mase=None, norm_crps=None) for c in ("c1", "c2")]
    stub_scores({"a": rows, "b": rows})
    res, ranks = _board(["a", "b"], [_cfg("c1"), _cfg("c2")])
    assert res["status"] == "unranked"
    assert [m["scorable"] for m in res["metric_per_config"]] == [False, False]
    assert _n_ranked(res) == 0
    assert ranks == {"a": None, "b": None}
    json.dumps(res, allow_nan=False)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), -0.1])
def test_invalid_scores_never_win(stub_scores, bad):
    # c1: the invalid CRPS counts as missing, so both recipes are ranked on MASE.
    # c2: no fallback either, so nothing is left to rank on.
    # c3: the invalid score is on the metric being ranked, so it goes last.
    stub_scores(
        {
            "bad": [
                _row("c1", norm_mase=0.6, norm_crps=bad),
                _row("c2", norm_mase=None, norm_crps=bad),
                _row("c3", norm_mase=bad, norm_crps=None),
            ],
            "good": [
                _row("c1", norm_mase=0.4, norm_crps=0.2),
                _row("c2", norm_mase=None, norm_crps=0.2),
                _row("c3", norm_mase=0.4, norm_crps=None),
            ],
        }
    )
    res, ranks = _board(["bad", "good"], [_cfg("c1"), _cfg("c2"), _cfg("c3")])
    assert res["metric_per_config"] == [
        _metric("c1", "norm_mase"),
        _metric("c2", "norm_mase", scorable=False),
        _metric("c3", "norm_mase"),
    ]
    assert ranks == {"good": 1.0, "bad": 2.0}


def test_zero_is_a_usable_score_and_ranks_first(stub_scores):
    # Opposite orders on the two metrics: treating the 0.0 as missing would switch to MASE.
    stub_scores(
        {
            "other": [_row("c1", norm_mase=0.4, norm_crps=0.2)],
            "perfect": [_row("c1", norm_mase=0.6, norm_crps=0.0)],
        }
    )
    res, ranks = _board(["other", "perfect"], [_cfg("c1")])
    assert res["metric_per_config"] == [_metric("c1", "norm_crps")]
    assert ranks == {"perfect": 1.0, "other": 2.0}


# --------------------------------------------------------------------------- #
# End to end through real sktime forecasters: one recipe with conformal intervals (has CRPS),
# one without (no CRPS). Every config must then be ranked on norm_mase, and each recipe's rank
# must agree with ordering by its norm_mase.
NAIVE = "sktime.forecasting.naive.NaiveForecaster"


def _series(seed, n=60, sp=4):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return (
        10 + 3 * np.sin(2 * np.pi * t / sp) + 0.05 * t + rng.normal(0, 0.3, n)
    ).tolist()


def test_end_to_end_mixed_probabilistic_and_point_recipes():
    pytest.importorskip("sktime")
    configs = [
        {"name": f"cfg{i}", "y": _series(i), "fh": [1, 2, 3, 4], "sp": 4}
        for i in range(3)
    ]
    recipes = {
        "mean_conformal": {
            "estimator": {"sktime_class": NAIVE, "params": {"strategy": "mean"}},
            "conformal": True,
        },
        "seasonal_last": {
            "estimator": {
                "sktime_class": NAIVE,
                "params": {"strategy": "last", "sp": 4},
            }
        },
    }
    res, got = _both_orders(recipes, configs, by="norm_crps")

    assert [m["metric"] for m in res["metric_per_config"]] == ["norm_mase"] * 3

    evals = {n: FE.evaluate_recipe(None, r, configs) for n, r in recipes.items()}
    # sanity: the scenario really is mixed (one recipe has CRPS, the other does not)
    assert all(
        r["norm_crps"] is not None for r in evals["mean_conformal"]["per_config"]
    )
    assert all(r["norm_crps"] is None for r in evals["seasonal_last"]["per_config"])

    expected = {n: [] for n in recipes}
    for i in range(len(configs)):
        order = sorted(recipes, key=lambda n: evals[n]["per_config"][i]["norm_mase"])
        for rank, n in enumerate(order, 1):
            expected[n].append(rank)
    assert got == {n: round(float(np.mean(r)), 3) for n, r in expected.items()}


@pytest.mark.parametrize(
    ("held_out", "scorable", "mean_rank"),
    [
        ([[16, 17]], [True], 1.5),
        ([[15, 15]], [False], None),
        ([[16, 17], [15, 15]], [True, False], 1.5),
        ([[15, 15], [16, 17]], [False, True], 1.5),
    ],
)
def test_end_to_end_ties_and_zero_baselines(held_out, scorable, mean_rank):
    # The same forecaster with and without intervals, so norm_crps falls back to norm_mase.
    # [16, 17]: both score 1.0. [15, 15]: the seasonal-naive MASE is 0, so norm_mase is undefined.
    pytest.importorskip("sktime")
    estimator = {"sktime_class": NAIVE, "params": {"strategy": "last"}}
    recipes = {
        "conformal": {"estimator": estimator, "conformal": True},
        "point": {"estimator": estimator},
    }
    configs = [
        {"name": str(y), "y": [*range(16), *y], "fh": [1, 2], "sp": 1} for y in held_out
    ]
    res, ranks = _both_orders(recipes, configs, by="norm_crps")
    assert res["metric_per_config"] == [
        _metric(str(y), "norm_mase", scorable=s) for y, s in zip(held_out, scorable)
    ]
    assert res["status"] == ("ranked" if any(scorable) else "unranked")
    assert _n_ranked(res) == sum(scorable)
    assert ranks == {"conformal": mean_rank, "point": mean_rank}
