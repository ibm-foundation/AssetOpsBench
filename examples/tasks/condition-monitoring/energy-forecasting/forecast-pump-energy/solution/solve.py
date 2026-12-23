import csv
import json
from datetime import datetime, timedelta
from pathlib import Path

from mcp_client import call

query = dict(site_name="RESERVOIR", asset_id="PUMP-12", start="2026-07-27T00:00:00", end="2026-09-07T00:00:00")
rows, page = [], {"has_more": True, "next_cursor": None}
while page["has_more"]:
    page = call("iot", "history", **query, **({"cursor": page["next_cursor"]} if page["next_cursor"] else {}))
    rows += page["observations"]

source = Path("/workspace-share/inputs/energy_per_m3.csv")
source.parent.mkdir(exist_ok=True)
with source.open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["timestamp", "kwh_per_m3"])
    writer.writerows([r["timestamp"], f"{r['power_kw'] / r['flow_m3h']:.8f}"] for r in rows)

# The mean of the same hour on past days
run = call("tsfm", "run_recipe", dataset_path=str(source), timestamp_column="timestamp", target_columns=["kwh_per_m3"],
           asset_id="PUMP-12", recipe={
               "estimator": {"sktime_class": "sktime.forecasting.naive.NaiveForecaster",
                             "params": {"strategy": "mean", "sp": 24}},
               "fh": list(range(1, 25))})

with open("/app/output/forecast.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["timestamp", "power_kw"])
    for hour, value in enumerate(run["results"]["forecast"]):
        writer.writerow([(datetime(2026, 9, 7) + timedelta(hours=hour)).isoformat(), round(value * 420, 4)])
Path("/app/output/run.json").write_text(json.dumps({"run_id": run["run_id"]}))
