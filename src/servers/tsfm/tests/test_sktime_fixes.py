"""Results of the pinned sktime that came back wrong without an error."""

import numpy as np
import pandas as pd
import pytest

from ..engine import composition
from ..substrate import resolver


def test_ttm_keeps_every_checkpoint_value(tmp_path):
    """A small random model, saved and loaded through the forecaster, has to come back unchanged."""
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from sktime.libs.granite_ttm import TinyTimeMixerConfig, TinyTimeMixerForPrediction

    model = TinyTimeMixerForPrediction(TinyTimeMixerConfig(
        context_length=32, prediction_length=8, patch_length=8, patch_stride=8,
        d_model=8, num_layers=1, decoder_num_layers=1, decoder_d_model=8))
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.add_(0.5)
    model.save_pretrained(tmp_path)
    saved = model.state_dict()

    forecaster = resolver.resolve({
        "sktime_class": "sktime.forecasting.ttm.TinyTimeMixerForecaster",
        "params": {"model_path": str(tmp_path), "fit_strategy": "zero-shot"}})
    forecaster.fit(pd.Series(np.sin(np.arange(64) / 4)), fh=list(range(1, 9)))
    loaded = next(value for value in vars(forecaster).values()
                  if isinstance(value, TinyTimeMixerForPrediction)).state_dict()
    assert [name for name, value in saved.items() if not torch.equal(value, loaded[name])] == []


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
