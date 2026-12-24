"""Zero-shot forecasters: Chronos-3, Granite PatchTST-FM and Timestral."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
from sktime.forecasting.base import BaseForecaster


class _ZeroShotForecaster(BaseForecaster):
    """Keep the context at fit(); run one univariate point forecast at predict()."""

    _tags = {
        "scitype:y": "univariate",
        "y_inner_mtype": "pd.Series",
        "requires-fh-in-fit": False,
        "capability:insample": False,
        "capability:exogenous": False,
        "capability:missing_values": True,
        "X-y-must-have-same-index": False,
    }

    def _fit(self, y, X=None, fh=None):
        self._context = np.asarray(y, dtype=np.float32)
        self._name = y.name
        self.model_ = self._load()  # fail at fit() when weights or packages are missing
        return self

    def _load(self):
        raise NotImplementedError

    def _forecast(self, context: np.ndarray, horizon: int) -> np.ndarray:
        raise NotImplementedError

    def _predict(self, fh, X=None):
        steps = np.asarray(fh.to_relative(self.cutoff), dtype=int)
        horizon = int(steps.max())
        path = np.asarray(self._forecast(self._context, horizon), dtype=float).reshape(-1)
        if len(path) != horizon:
            raise ValueError(f"{type(self).__name__} returned {len(path)} steps, expected {horizon}")
        return pd.Series(path[steps - 1], index=fh.to_absolute_index(self.cutoff), name=self._name)


@lru_cache(maxsize=2)
def _chronos3(path: str, device: str):
    from chronos import Chronos3Pipeline

    return Chronos3Pipeline.from_pretrained(path, device_map=device)


class Chronos3Forecaster(_ZeroShotForecaster):
    """Amazon Chronos-3 median forecast. Text steering is not exposed: it needs a second model."""

    _tags = {"python_dependencies": ["chronos-forecasting>=3.0", "torch"], "python_version": ">=3.11"}

    def __init__(self, model_path, device="cpu"):
        self.model_path = model_path
        self.device = device
        super().__init__()

    def _load(self):
        return _chronos3(self.model_path, self.device).model

    def _forecast(self, context, horizon):
        quantiles, _ = _chronos3(self.model_path, self.device).predict_quantiles(
            [context], prediction_length=horizon, quantile_levels=[0.5])
        return quantiles[0][0, :, 0].float().cpu().numpy()


@lru_cache(maxsize=2)
def _patchtst_fm(path: str, device: str):
    from tsfm_public.models.patchtst_fm import PatchTSTFMForPrediction

    return PatchTSTFMForPrediction.from_pretrained(path).to(device).eval()


class PatchTSTFMForecaster(_ZeroShotForecaster):
    """IBM Granite PatchTST-FM point forecast (mean of its quantile function)."""

    _tags = {"python_dependencies": ["granite-tsfm>=0.3.9", "torch"], "python_version": ">=3.11"}

    def __init__(self, model_path, device="cpu"):
        self.model_path = model_path
        self.device = device
        super().__init__()

    def _load(self):
        return _patchtst_fm(self.model_path, self.device)

    def _forecast(self, context, horizon):
        import torch

        limit = int(self.model_.config.context_length)
        past = torch.as_tensor(context[-limit:], device=self.device)
        with torch.inference_mode():
            # list input: the model handles lengths shorter than its trained context itself
            out = self.model_(past_values=[past], prediction_length=horizon, return_dict=True)
        return out.prediction_outputs[0].float().cpu().numpy().reshape(-1)


@lru_cache(maxsize=2)
def _timestral(path: str, device: str):
    from timestral import TimestralForecaster as Upstream

    return Upstream.from_pretrained(path, device=device, local_files_only=True)


class TimestralForecaster(_ZeroShotForecaster):
    """Mistral Timestral median forecast. The weights carry a revenue-limited licence."""

    _tags = {"python_dependencies": ["timestral>=1.0", "torch"]}

    def __init__(self, model_path, device="cpu"):
        self.model_path = model_path
        self.device = device
        super().__init__()

    def _load(self):
        return _timestral(self.model_path, self.device).model

    def _forecast(self, context, horizon):
        # upstream clips non-negative histories at zero by default; keep the raw forecast
        out = _timestral(self.model_path, self.device).forecast(
            context, prediction_length=horizon, clip_nonnegative=False)
        return np.asarray(out.median, dtype=float).reshape(-1)
