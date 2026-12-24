"""Deterministic synthetic inputs. They come from no benchmark scenario or customer asset."""

from __future__ import annotations

from typing import Dict, List

import numpy as np

SEASON = 24
SEED = 20260101


def series(n: int, *, seed: int = SEED, noise: float = 0.3) -> np.ndarray:
    """A daily cycle on an hourly grid, with a slow trend and small noise."""
    t = np.arange(n)
    rng = np.random.default_rng(seed)
    return 50 + 10 * np.sin(2 * np.pi * t / SEASON) + 0.002 * t + rng.normal(0, noise, n)


def forecast(n: int, horizon: int, *, gap: bool = False, channels: int = 1) -> dict:
    """History plus the values that follow it. `gap` removes a block and scattered points."""
    full = series(n + horizon)
    values = full[:n].copy()
    if gap:
        values[n // 2:n // 2 + 6] = np.nan
        values[::97] = np.nan
    columns = {"value": values}
    for c in range(1, channels):
        columns[f"other_{c}"] = series(n, seed=SEED + c)
    return {"columns": columns, "future": full[n:]}


def anomaly(n: int, *, spikes: int = 12, gap: bool = False) -> dict:
    """Isolated spikes of six standard deviations at known positions."""
    values = series(n)
    where = np.linspace(n * 0.1, n * 0.95, spikes).astype(int) if spikes else np.array([], int)
    values[where] += 6 * values.std() * np.where(np.arange(len(where)) % 2, -1, 1)
    if gap:
        values[n // 2:n // 2 + 6] = np.nan
    return {"columns": {"value": values}, "anomalies": where.tolist()}


def windows(task: str, *, per_group: int = 20, length: int = 128) -> dict:
    """One window per row. The groups differ in frequency, and the regression target is a frequency too:
    encoders that standardise each window cannot see its amplitude."""
    rng = np.random.default_rng(SEED)
    rows: List[np.ndarray] = []
    labels: List[float] = []
    t = np.arange(length)
    for i in range(2 * per_group):
        group = i % 2
        cycles = 4 + 20 * i / (2 * per_group) if task == "tsfm_regression" else (8, 25.6)[group]
        rows.append(3.0 * np.sin(2 * np.pi * t * cycles / length + rng.uniform(0, 6)) + rng.normal(0, 0.1, length))
        labels.append(cycles if task == "tsfm_regression" else group)
    order = rng.permutation(len(rows))  # the server's folds follow file order
    return {"rows": np.array(rows)[order], "labels": np.array(labels)[order]}


def write_series(path: str, columns: Dict[str, np.ndarray]) -> str:
    import pandas as pd

    n = len(next(iter(columns.values())))
    frame = pd.DataFrame({"timestamp": pd.date_range("2024-01-01", periods=n, freq="h"), **columns})
    frame.to_csv(path, index=False)
    return path


def write_windows(path: str, data: dict, *, label: bool) -> str:
    import pandas as pd

    frame = pd.DataFrame(data["rows"], columns=[f"t{i}" for i in range(data["rows"].shape[1])])
    if label:
        labels = data["labels"]
        frame["label"] = labels.astype(int) if np.all(labels == labels.astype(int)) else labels
    frame.to_csv(path, index=False)
    return path
