"""Clustering standardises the features, so one large-valued feature cannot decide the groups."""

import numpy as np
import pytest

from servers.tsfm.engine import composition
from servers.tsfm.engine.composition import run_tabular_recipe

CARD = {"model_id": "km", "sktime_class": "sklearn.cluster.KMeans", "task_ids": ["tsfm_clustering"],
        "training_regime": "fit_on_series", "params": {"n_clusters": 2, "n_init": 10, "random_state": 0}}


@pytest.fixture
def features(monkeypatch):
    """Column 0 separates two groups; column 1 is noise a million times larger."""
    rng = np.random.default_rng(0)
    truth = np.arange(60) % 2
    values = np.column_stack([truth + rng.normal(0, 0.05, 60), 1e6 * rng.normal(size=60), np.ones(60)])
    monkeypatch.setattr(composition, "_tabular_features", lambda *a, **k: (values, ["signal", "noise", "constant"]))
    monkeypatch.setattr(composition, "_resolve_estimator", lambda spec, store: (CARD, _kmeans()))
    monkeypatch.setattr(composition, "_recipe_regime", lambda recipe, store: "fit_on_series")
    return values, truth


def _kmeans():
    from sklearn.cluster import KMeans

    return KMeans(**CARD["params"])


def test_the_largest_feature_does_not_decide_the_clusters(features):
    values, truth = features
    before = values.copy()
    result = run_tabular_recipe(None, np.zeros((60, 1, 8)),
                                {"task": "tsfm_clustering", "estimator": {"model_id": "km"}})
    head = np.asarray(result["predictions_head"])
    share = (head == truth[:10]).mean()
    assert max(share, 1 - share) == 1.0
    assert result["metric"] == "silhouette" and np.isfinite(result["cv_score"])
    assert np.array_equal(values, before)
