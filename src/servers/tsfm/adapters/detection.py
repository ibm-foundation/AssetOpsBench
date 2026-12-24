"""Zero-shot anomaly detector: Time-RCD."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
from sktime.detection.base import BaseDetector


@lru_cache(maxsize=2)
def _time_rcd(path: str, variant: str, device: str):
    from time_rcd import TimeRCDDetector as Upstream

    return Upstream.from_local(path, variant=variant, device=device)


class TimeRCDDetector(BaseDetector):
    """Score each point with Time-RCD and flag scores above a threshold.

    The published model returns scores only. The default threshold of 0.5 is the midpoint of
    its two-class probability, not a calibrated value. Note that the engine passes one target
    channel, so the `multi` checkpoint cannot run through run_recipe.
    """

    _tags = {
        "object_type": "detector",
        "task": "anomaly_detection",
        "learning_type": "unsupervised",
        "capability:multivariate": True,
        "capability:missing_values": False,
        "X_inner_mtype": "pd.DataFrame",
        "fit_is_empty": True,
        "python_dependencies": ["time-rcd", "torch"],
    }

    def __init__(self, checkpoint_path, variant="uni", anomaly_threshold=0.5, device="cpu"):
        self.checkpoint_path = checkpoint_path
        self.variant = variant
        self.anomaly_threshold = anomaly_threshold
        self.device = device
        super().__init__()

    def _predict(self, X):
        values = np.asarray(X, dtype=float)
        if not np.isfinite(values).all():
            raise ValueError("input contains NaN or infinite values")
        self.model_ = _time_rcd(self.checkpoint_path, self.variant, self.device)
        scores = np.asarray(self.model_.predict(values))
        if scores.shape != (len(values),):
            raise ValueError(f"Time-RCD returned shape {scores.shape} for {len(values)} points")
        return pd.Series(np.flatnonzero(scores > self.anomaly_threshold), dtype="int64")
