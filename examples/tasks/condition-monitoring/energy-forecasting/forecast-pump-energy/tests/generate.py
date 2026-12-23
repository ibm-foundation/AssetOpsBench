"""Invent the pump's flow and power history. Same seed, same records, every time.

Preview it with: python3 generate.py
"""
import json
import math
import random
from datetime import datetime, timedelta

SITE, PUMP = "RESERVOIR", "PUMP-12"
START, NEW_METER, FORECAST = datetime(2026, 7, 6), datetime(2026, 7, 27), datetime(2026, 9, 7)


def daily_pattern(hour):
    """Energy per cubic metre (kWh/m³) at one hour of the day, without noise."""
    return 0.30 + 0.045 * math.sin(2 * math.pi * (hour - 7) / 24)


def _history():
    rng = random.Random(20263)
    flow = 300.0
    for i in range(int((FORECAST - START) / timedelta(hours=1))):
        time = START + timedelta(hours=i)
        flow = min(380.0, max(220.0, flow + rng.gauss(0, 18)))
        power = flow * (daily_pattern(time.hour) + rng.gauss(0, 0.004))
        if time < NEW_METER:  # the old meter read low and jumped about
            power *= rng.uniform(0.3, 0.9)
        yield time, round(flow, 1), round(power, 2)


def collections():
    return {
        "asset": [{
            "assetnum": PUMP, "siteid": SITE, "assettype": "PUMP", "status": "OPERATING",
            "description": "Transfer pump 12", "sensors": ["flow_m3h", "power_kw"]}],
        "iot": [{"asset_id": PUMP, "timestamp": time.isoformat(), "flow_m3h": flow, "power_kw": power}
                for time, flow, power in _history()]}


if __name__ == "__main__":
    for name, records in collections().items():
        for record in records:
            print(name, json.dumps(record))
