"""Reward 1 if the input file, the TSFM run and the forecast are all right, otherwise 0.

generate.py is a copy of environment/seed/generate.py, used here to rebuild the expected input file.
"""
import csv
import json
import random
from datetime import timedelta
from pathlib import Path

from generate import FORECAST, NEW_METER, collections, daily_pattern

PLANNED_FLOW = 420.0
LARGEST_ERROR_KW = 4.0
_rng = random.Random(20264)
# What the pump used on the forecast day
ACTUAL_KW = [PLANNED_FLOW * (daily_pattern(hour) + _rng.gauss(0, 0.004)) for hour in range(24)]
HOURS = [(FORECAST + timedelta(hours=h)).isoformat() for h in range(24)]
USABLE = {r["timestamp"]: r["power_kw"] / r["flow_m3h"] for r in collections()["iot"]
          if r["timestamp"] >= NEW_METER.isoformat()}


def read(path, column):
    """Return [(timestamp, value)] from a two-column CSV; a space instead of T in the time is fine."""
    with path.open(newline="") as f:
        return [(row["timestamp"].replace(" ", "T"), float(row[column])) for row in csv.DictReader(f)]


def check(root=Path("/")):
    """Return what is wrong with the result, or None."""
    try:
        source = read(root / "workspace-share/inputs/energy_per_m3.csv", "kwh_per_m3")
        forecast = read(root / "app/output/forecast.csv", "power_kw")
        run_id = json.loads((root / "app/output/run.json").read_text())["run_id"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return f"missing or unreadable output: {error!r}"
    if [t for t, _ in source] != list(USABLE):
        return f"energy_per_m3.csv must hold the {len(USABLE)} usable hours in time order; it has {len(source)} rows"
    if not all(abs(v - USABLE[t]) <= 2e-5 for t, v in source):
        return "energy_per_m3.csv has wrong values"
    if [t for t, _ in forecast] != HOURS:
        return "forecast.csv must hold the 24 forecast hours in time order"

    # The agent cannot write to this folder, so a matching record means the TSFM server made the forecast
    runs = [json.loads(p.read_text()) for p in (root / "tsfm-results").glob("recipe_run_*.json")]
    run = next((r for r in runs if r.get("run_id") == run_id), None)
    if run is None:
        return "the TSFM server has no forecast run with this run_id"
    if len(run["forecast"]) != 24 or not all(
            abs(kw - PLANNED_FLOW * energy) <= 0.05 for (_, kw), energy in zip(forecast, run["forecast"])):
        return "forecast.csv does not match the TSFM run multiplied by the planned flow"
    error = sum(abs(kw - actual) for (_, kw), actual in zip(forecast, ACTUAL_KW)) / 24
    if not error <= LARGEST_ERROR_KW:
        return f"mean absolute error is {error:.2f} kW, above {LARGEST_ERROR_KW} kW"


if __name__ == "__main__":
    problem = check()
    print(problem or "correct")
    Path("/logs/verifier").mkdir(parents=True, exist_ok=True)
    Path("/logs/verifier/reward.txt").write_text("0" if problem else "1")
