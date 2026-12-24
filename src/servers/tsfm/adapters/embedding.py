"""Frozen encoders as panel transforms: TSPulse, MantisV2 and Saturn.

They turn (instances, channels, time) into one feature vector per instance. An embedding is
not a prediction: name the card in recipe["transforms"] and choose a downstream estimator.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from sklearn.base import BaseEstimator, TransformerMixin

from sktime.utils.dependencies import _check_soft_dependencies


def _fit_length(X: np.ndarray, length: int) -> np.ndarray:
    """Linearly resample each channel to the encoder's fixed input length."""
    n, c, t = X.shape
    if t == length:
        return X.astype(np.float32)
    old, new = np.linspace(0.0, 1.0, t), np.linspace(0.0, 1.0, length)
    flat = np.stack([np.interp(new, old, row) for row in X.reshape(n * c, t)])
    return flat.reshape(n, c, length).astype(np.float32)


class _FrozenEmbedding(TransformerMixin, BaseEstimator):
    _length = 512
    _requires: tuple = ()

    def __init__(self, model_path, device="cpu", batch_size=64):
        self.model_path = model_path
        self.device = device
        self.batch_size = batch_size

    @classmethod
    def get_class_tag(cls, name, default=None):
        """The two sktime tags resolve_model reads to check requirements."""
        return list(cls._requires) if name == "python_dependencies" else default

    def fit(self, X, y=None):
        _check_soft_dependencies(*self._requires, obj=self)
        self.model_ = self._load()
        return self

    def transform(self, X):
        X = np.asarray(X, dtype=float)
        if X.ndim != 3:
            raise ValueError(f"expected (instances, channels, time), got shape {X.shape}")
        if not np.isfinite(X).all():
            raise ValueError("input contains NaN or infinite values")
        X = _fit_length(X, self._length)
        parts = [np.asarray(self._encode(X[i:i + self.batch_size]), dtype=float)
                 for i in range(0, len(X), self.batch_size)]
        return np.concatenate(parts).reshape(len(X), -1)


@lru_cache(maxsize=2)
def _tspulse(path: str, device: str, channels: int):
    from tsfm_public.models.tspulse import TSPulseForReconstruction

    return TSPulseForReconstruction.from_pretrained(
        path, num_input_channels=channels, mask_type="user").to(device).eval()


class TSPulseEmbedding(_FrozenEmbedding):
    """Mean over patches of the TSPulse backbone output, per channel.

    This is a plain pooled readout. It is not the TSLens head, which IBM fine-tunes for
    classification, nor the register-token readout used in IBM's search notebooks.
    """

    _requires = ("granite-tsfm>=0.3.5", "torch")

    def _load(self):
        return _tspulse(self.model_path, self.device, 1)

    def _encode(self, X):
        import torch

        n, c, t = X.shape
        with torch.inference_mode():
            out = self.model_(past_values=torch.as_tensor(X.reshape(n * c, t, 1), device=self.device),
                              return_dict=True)
        hidden = out.backbone_hidden_state
        # (n*c, 1, patches..., width) or already flattened after the channel axis
        hidden = hidden.reshape(n * c, -1, self.model_.config.d_model).mean(dim=1)
        return hidden.float().cpu().numpy().reshape(n, -1)


@lru_cache(maxsize=2)
def _mantis(path: str, device: str):
    from mantis.architecture import MantisV2

    # the authors' readout for a frozen encoder: third layer, class and mean tokens together
    network = MantisV2(device=device, return_transf_layer=2, output_token="combined")
    return network.from_pretrained(path).to(device).eval()


class MantisEmbedding(_FrozenEmbedding):
    """MantisV2 third-layer output per channel, concatenated (its authors' zero-shot setting)."""

    _requires = ("mantis-tsfm>=1.0.0", "torch")

    def _load(self):
        return _mantis(self.model_path, self.device)

    def _encode(self, X):
        import torch

        n, c, t = X.shape
        with torch.inference_mode():
            out = self.model_(torch.as_tensor(X.reshape(n * c, 1, t), device=self.device))
        return out.float().cpu().numpy().reshape(n, -1)


@lru_cache(maxsize=2)
def _saturn(path: str, device: str):
    from saturn import load_pretrained

    return load_pretrained(path, device=device)


class SaturnEmbedding(_FrozenEmbedding):
    """Saturn middle-block readout per channel, the one its authors report using.

    Saturn represents the state of a physical system. It does not name faults: labels or a
    clustering step have to come from the downstream estimator. Non-commercial licence.
    """

    _requires = ("saturn", "torch")

    def _load(self):
        return _saturn(self.model_path, self.device)

    def _encode(self, X):
        from saturn import embed

        return np.asarray(embed(self.model_, X.transpose(0, 2, 1), pool="middle"))
