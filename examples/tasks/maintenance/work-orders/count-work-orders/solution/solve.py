import json
from collections import Counter

from mcp_client import call

orders = call("wo", "list_workorders", site_id="HARBOUR", page_size=0)["work_orders"]
counts = Counter(
    o["assetnum"] for o in orders
    if o["worktype"] == "CM" and o["status"] != "CAN" and "2026-07-01" <= o["reportdate"][:10] <= "2026-09-30")
answer = {"counts": dict(sorted(counts.items())), "most_repaired": max(counts, key=counts.get)}
with open("/app/output/answer.json", "w") as f:
    json.dump(answer, f, indent=2)
