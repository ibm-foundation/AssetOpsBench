"""Correction for a silent fault in the pinned sktime 1.2.0: a result comes back, and it is wrong.
resolver applies it when it imports the class; remove it when sktime fixes it.
"""

from __future__ import annotations

import functools


def _pyod_positions(module) -> None:
    """PyODDetector returns the label 1 for each anomaly where sktime expects its position."""
    import numpy as np
    import pandas as pd

    detector = module.PyODDetector
    original = detector._predict
    if getattr(original, "_returns_positions", False):
        return

    @functools.wraps(original)
    def predict(self, X):
        if self.labels != "indicator":
            return original(self, X)
        values = X.to_numpy()
        values = values.reshape(-1, 1) if values.ndim == 1 else values
        return pd.Series(np.flatnonzero(self.estimator_.predict(values)), dtype="int64")

    predict._returns_positions = True
    detector._predict = predict


def apply(module) -> None:
    if module.__name__ == "sktime.detection.adapters._pyod":
        _pyod_positions(module)
