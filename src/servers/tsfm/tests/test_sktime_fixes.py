"""A result of the pinned sktime that came back wrong without an error."""

import numpy as np
import pandas as pd
import pytest

from ..engine import composition
from ..substrate import resolver


def test_pyod_detector_flags_the_anomalies():
    pytest.importorskip("pyod")
    y = pd.Series(np.random.default_rng(0).normal(size=300))
    y.iloc[[50, 200]] = 40.0
    detector = resolver.resolve({
        "sktime_class": "sktime.detection.adapters._pyod.PyODDetector",
        "params": {"estimator": {"_target_": "pyod.models.iforest.IForest",
                                 "params": {"random_state": 0, "contamination": 0.01}}}})
    _, found = composition._anomaly_labels(detector.fit(y).predict(y), len(y))
    assert {50, 200} <= set(found) and len(found) < 10
