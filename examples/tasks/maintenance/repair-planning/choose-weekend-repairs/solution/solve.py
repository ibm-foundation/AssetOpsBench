import json
from itertools import combinations

from mcp_client import call

SITE = "MILLPOND"
repairs = []
for order in call("wo", "list_workorders", site_id=SITE, status="APPR", page_size=0)["work_orders"]:
    # One week of hourly readings fits in one page of history
    page = call("iot", "history", site_name=SITE, asset_id=order["assetnum"], sensors=["bearing_temp_c"],
                start="2026-10-05T00:00:00", end="2026-10-12T00:00:00")
    assert not page["has_more"]
    hot = sum(row["bearing_temp_c"] > 80 for row in page["observations"])
    repairs.append((order["wonum"], order["estlabhrs"], hot))

choices = [c for n in range(len(repairs) + 1) for c in combinations(repairs, n) if sum(r[1] for r in c) <= 16]
best = max(choices, key=lambda c: sum(r[2] for r in c))
answer = {"work_orders": [r[0] for r in best], "labour_hours": sum(r[1] for r in best), "hot_hours": sum(r[2] for r in best)}
with open("/app/output/answer.json", "w") as f:
    json.dump(answer, f, indent=2)
