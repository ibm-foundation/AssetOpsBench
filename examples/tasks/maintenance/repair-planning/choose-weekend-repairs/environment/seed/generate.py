"""Invent the fans, their bearing temperatures and their repairs. Same seed, same records, every time.

Preview them with: python3 generate.py
"""
import json
import random
from datetime import datetime, timedelta

SITE = "MILLPOND"
START, WINDOW, END = datetime(2026, 9, 28), datetime(2026, 10, 5), datetime(2026, 10, 12)
# fan: (work order, status, labour hours, hot hours in the week before the window, hot hours in the window)
FANS = {
    "FAN-A": ("7101", "APPR", 10, 12, 60),
    "FAN-B": ("7102", "APPR", 8, 20, 45),
    "FAN-C": ("7103", "APPR", 8, 6, 41),
    "FAN-D": ("7104", "APPR", 5, 50, 22),
    "FAN-E": ("7105", "APPR", 3, 41, 11),
    "FAN-F": ("7106", "WAPPR", 4, 30, 70),  # hottest, but not approved
    "FAN-G": ("7107", "COMP", 2, 90, 15),   # already repaired
}


def collections():
    rng = random.Random(20262)
    assets, orders, readings = [], [], []
    for fan, (wonum, status, hours, hot_before, hot_during) in FANS.items():
        assets.append({
            "assetnum": fan, "siteid": SITE, "assettype": "COOLING TOWER FAN", "status": "OPERATING",
            "description": f"Cooling tower fan {fan[-1]}", "sensors": ["bearing_temp_c", "fan_speed_rpm"]})
        orders.append({
            "wonum": wonum, "siteid": SITE, "assetnum": fan, "worktype": "CM", "status": status, "wopriority": 2,
            "description": "Replace fan bearing", "estlabhrs": float(hours), "reportdate": "2026-10-02T09:00:00+00:00"})
        for start, end, hot in ((START, WINDOW, hot_before), (WINDOW, END, hot_during)):
            n = int((end - start) / timedelta(hours=1))
            hot_hours = set(rng.sample(range(n), hot))
            for i in range(n):
                temperature = rng.uniform(80.5, 93) if i in hot_hours else rng.uniform(62, 79.5)
                if i not in hot_hours and rng.random() < 0.05:
                    temperature = 80.0  # at the limit, not above it
                readings.append({
                    "asset_id": fan, "timestamp": (start + timedelta(hours=i)).isoformat(),
                    "bearing_temp_c": round(temperature, 1), "fan_speed_rpm": round(rng.gauss(290, 4), 1)})
    return {"asset": assets, "workorder": orders, "iot": readings}


if __name__ == "__main__":
    for name, records in collections().items():
        for record in records:
            print(name, json.dumps(record))
