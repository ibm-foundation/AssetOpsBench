"""Corrections for two faults in the pinned sktime 1.2.0. Both are silent: a result comes back,
and it is wrong. resolver applies them when it imports the class; remove one when sktime fixes it.
"""

from __future__ import annotations

import functools


def _keep_loaded_ttm_weights(module) -> None:
    """Keep the loaded normalisation weights of sktime's TinyTimeMixer.

    transformers 5.10.1 initialises every module that is not marked as loaded. The normalisation
    wrapper holds no parameter itself, so it is not marked, and its initialiser resets the loaded
    weights of the layer inside it. Skip a module when all its weights came from the checkpoint;
    new or resized layers are still initialised. Not needed with transformers 5.25.0.
    """
    from sktime.libs.granite_ttm.modeling_tinytimemixer import TinyTimeMixerPreTrainedModel as Model

    original = Model._init_weights
    if getattr(original, "_keeps_loaded", False):
        return

    @functools.wraps(original)
    def init_weights(self, layer):
        parameters = list(layer.parameters())
        if parameters and all(getattr(p, "_is_hf_initialized", False) for p in parameters):
            return None
        return original(self, layer)

    init_weights._keeps_loaded = True
    Model._init_weights = init_weights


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


_FIXES = {
    "sktime.forecasting.ttm": _keep_loaded_ttm_weights,
    "sktime.detection.adapters._pyod": _pyod_positions,
}


def apply(module) -> None:
    fix = _FIXES.get(module.__name__)
    if fix:
        fix(module)
