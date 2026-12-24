"""Decide what a model's output means. Pure functions on plain values: no model, no MCP.

Each check returns (status, message). Functional checks answer "is this a valid output?".
Quality checks answer "is it better than doing nothing?" and are reported separately. Neither
is a benchmark score, and neither feeds task grading.
"""

from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

import numpy as np

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
TIMEOUT, UNSUPPORTED, SKIPPED, UNTESTED = "TIMEOUT", "UNSUPPORTED", "SKIPPED", "UNTESTED"
ORDER = (PASS, WARN, UNTESTED, SKIPPED, UNSUPPORTED, TIMEOUT, FAIL)
Check = Tuple[str, str]


def worst(checks: Iterable[Check]) -> str:
    """The most serious status. No checks at all is UNTESTED, never PASS."""
    return max((c[0] for c in checks), key=ORDER.index, default=UNTESTED)


def mae(a, b) -> float:
    return float(np.mean(np.abs(np.asarray(a, float) - np.asarray(b, float))))


# --- functional ------------------------------------------------------------------------- #
def forecast_shape(result: dict, horizon: int, history: np.ndarray, step_seconds: float = 3600.0) -> List[Check]:
    import pandas as pd

    values = result.get("forecast")
    if not isinstance(values, list):
        return [(FAIL, "no forecast list in the result")]
    if len(values) != horizon:
        return [(FAIL, f"{len(values)} steps returned, {horizon} requested")]
    try:
        y = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        return [(FAIL, "forecast is not one number per step")]
    if not np.isfinite(y).all():
        return [(FAIL, "forecast has NaN or infinite values")]
    out: List[Check] = [(PASS, f"{horizon} finite steps")]
    stamps = result.get("forecast_timestamps")
    if not stamps or len(stamps) != horizon:
        out.append((FAIL, "forecast timestamps are missing or incomplete"))
    else:
        times = pd.to_datetime(pd.Series(stamps))
        expected = pd.Timestamp("2024-01-01") + pd.Timedelta(seconds=step_seconds * len(history))
        gaps = times.diff().dropna().dt.total_seconds()
        if times.iloc[0] != expected or not np.allclose(gaps, step_seconds):
            out.append((FAIL, f"timestamps do not continue the history (first {times.iloc[0]})"))
    known = history[np.isfinite(history)]
    spread = float(known.std()) or 1.0
    if abs(float(y.mean()) - float(known.mean())) > 10 * spread:
        out.append((FAIL, "forecast is far outside the history; the output looks mis-scaled"))
    return out


def degenerate(values, history: np.ndarray) -> Check:
    """A flat line where the history clearly cycles means the input was not used."""
    ratio = float(np.std(values)) / (float(np.nanstd(history)) or 1.0)
    return (FAIL, f"forecast is constant (spread ratio {ratio:.4f})") if ratio < 0.01 else (
        PASS, f"spread ratio {ratio:.2f}")


def labels_shape(result: dict, n: int) -> List[Check]:
    labels = result.get("labels")
    if not isinstance(labels, list) or len(labels) != n:
        return [(FAIL, f"expected {n} labels")]
    if not set(labels) <= {0, 1}:
        return [(FAIL, "labels are not 0/1")]
    if sum(labels) != result.get("n_anomalies"):
        return [(FAIL, "n_anomalies does not match the labels")]
    return [(PASS, f"{n} labels")]


def regime(result: dict, expected: str, optimizers: int, *, forecasting: bool) -> List[Check]:
    """The run did what the card says, and a zero-shot card trained nothing."""
    out: List[Check] = []
    if result.get("training_regime") != expected:
        out.append((FAIL, f"ran as {result.get('training_regime')}, the card says {expected}"))
    if expected == "zero_shot":
        if optimizers:
            out.append((FAIL, f"unintended training: {optimizers} optimizer(s) were created"))
        if forecasting and result.get("folds") != 1:
            out.append((FAIL, f"zero-shot run used {result.get('folds')} folds"))
    return out or [(PASS, f"regime {expected}")]


def gap_behaviour(error: Optional[str], checks: List[Check]) -> List[Check]:
    """With missing values a model may answer, or refuse in words that say what to do."""
    if error is None:
        return checks
    text = error.lower()
    clear = any(word in text for word in ("missing", "impute", "nan"))
    return [(PASS, f"clear refusal: {error[:160]}") if clear else
            (FAIL, f"unclear error for missing values: {error[:160]}")]


def checkpoint_match(matched: int, total: int, notices: List[str]) -> List[Check]:
    if not total:
        return [(UNTESTED, "no loaded module could be compared with the checkpoint")]
    out: List[Check] = []
    share = matched / total
    out.append((PASS if share >= 0.95 else FAIL,
                f"{matched} of {total} checkpoint tensors are the loaded values"))
    out += [(FAIL, f"loader notice: {n[:160]}") for n in notices]
    return out


# --- quality ---------------------------------------------------------------------------- #
def forecast_skill(values, future, history: np.ndarray, season: int, *, pretrained: bool = True) -> List[Check]:
    """A foundation model is held to the better of two naive forecasts. A classical estimator
    without a seasonal term cannot follow the cycle, so it is held to the last value only.
    """
    known = history[np.isfinite(history)]
    h = len(future)
    last = np.full(h, known[-1])
    seasonal = np.resize(known[-season:], h)
    base = min(mae(last, future), mae(seasonal, future)) if pretrained else mae(last, future)
    ratio = mae(values, future) / max(base, 1e-9)
    text = f"error is {ratio:.2f} times the {'better naive' if pretrained else 'last-value'} baseline"
    out = [(FAIL if ratio > 10 else WARN if ratio > 2 else PASS, text)]
    drift = abs(float(np.mean(values)) - float(np.mean(future))) / (float(known.std()) or 1.0)
    if drift > 3:
        out.append((FAIL, f"level is off by {drift:.1f} standard deviations"))
    return out


def anomaly_quality(labels: List[int], truth: List[int], tolerance: int = 5) -> List[Check]:
    flags = np.flatnonzero(labels)
    if len(flags) == 0:
        return [(FAIL, "none of the injected spikes was flagged")]
    if len(flags) > 0.25 * len(labels):
        return [(FAIL, f"{len(flags)} of {len(labels)} points flagged")]
    hit = sum(bool(np.any(np.abs(flags - t) <= tolerance)) for t in truth)
    status = PASS if hit >= 0.5 * len(truth) else WARN if hit else FAIL
    return [(status, f"{hit} of {len(truth)} injected spikes found, {len(flags)} points flagged")]


def tabular_quality(task: str, score, head=(), truth=()) -> List[Check]:
    """Separable groups, and a regression target that is a plain function of the input."""
    if task == "tsfm_clustering":  # cluster numbers are arbitrary, so accept either naming
        same = np.asarray(head) == np.asarray(truth)[: len(head)]
        score = max(same.mean(), 1 - same.mean()) if len(same) else None
    if not isinstance(score, (int, float)) or not np.isfinite(score):
        return [(FAIL, f"no valid score: {score}")]
    good, poor = {"tsfm_classification": (0.8, 0.6), "tsfm_regression": (0.5, 0.0),
                  "tsfm_clustering": (0.9, 0.6)}[task]
    return [(PASS if score >= good else WARN if score > poor else FAIL, f"score {score:.2f} on easy data")]
