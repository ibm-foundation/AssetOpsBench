"""Invent the work orders for this example. Same seed, same records, every time.

Preview them with: python3 generate.py
"""
import json
import random
from datetime import datetime, timedelta

CONVEYORS = ["BELT-01", "BELT-02", "BELT-03", "BELT-04", "BELT-05"]
FAULTS = ["Belt drifting to one side", "Idler roller seized", "Drive motor tripped", "Belt splice worn", "Scraper blade loose"]
QUARTER_START = datetime(2026, 7, 1)


def collections():
    rng = random.Random(20261)
    records = []

    def add(site, asset, worktype, status, reported):
        records.append({
            "wonum": str(5001 + len(records)), "siteid": site, "assetnum": asset, "worktype": worktype,
            "status": status, "wopriority": rng.randint(1, 4), "reportdate": reported.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "description": rng.choice(FAULTS) if worktype == "CM" else "Scheduled inspection"})

    # 1 April to 31 December, so most records fall outside the quarter
    for _ in range(220):
        add(rng.choices(["HARBOUR", "QUARRY"], [3, 1])[0], rng.choices(CONVEYORS, [4, 5, 3, 4, 2])[0],
            rng.choices(["CM", "PM"], [3, 2])[0], rng.choices(["COMP", "CLOSE", "INPRG", "CAN"], [5, 3, 1, 2])[0],
            datetime(2026, 4, 1) + timedelta(minutes=rng.randrange(275 * 24 * 60)))
    # The edges of the quarter
    add("HARBOUR", "BELT-01", "CM", "COMP", QUARTER_START)
    add("HARBOUR", "BELT-04", "CM", "COMP", QUARTER_START - timedelta(minutes=1))
    add("HARBOUR", "BELT-04", "CM", "INPRG", datetime(2026, 9, 30, 16, 45))
    add("HARBOUR", "BELT-01", "CM", "COMP", datetime(2026, 10, 1))
    return {"workorder": records}


if __name__ == "__main__":
    for record in collections()["workorder"]:
        print(json.dumps(record))
