"""Check the examples without Docker: the stored answers, the graders and the shared files.

Run with: python3 examples/tasks/test_examples.py
"""
import csv
import importlib.util
import json
import sys
import tempfile
import tomllib
import unittest
from collections import Counter
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).parent
TASKS = {p.parent.name: p.parent for p in sorted(HERE.glob("*/*/*/task.toml"))}  # <domain>/<field>/<task>


def load(path):
    """Import a task's file. The graders import their own generate.py by name, so drop any earlier one."""
    sys.modules.pop("generate", None)
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(path.parent))


def generated(task):
    return load(TASKS[task] / "environment/seed/generate.py")


class Examples(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("app/output", "workspace-share/inputs", "tsfm-results"):
            (self.root / name).mkdir(parents=True)

    def problem_with(self, grader, answer):
        (self.root / "app/output/answer.json").write_text(json.dumps(answer))
        return grader.check(self.root)

    def test_shared_files_are_identical(self):
        for name in ("environment/seed/Dockerfile", "environment/seed/provision.py",
                     "solution/mcp_client.py", "solution/solve.sh", "tests/Dockerfile", "tests/test.sh"):
            self.assertEqual(len({(TASKS[t] / name).read_bytes() for t in TASKS}), 1, name)
        pump = TASKS["forecast-pump-energy"]
        self.assertEqual((pump / "tests/generate.py").read_bytes(), (pump / "environment/seed/generate.py").read_bytes())

    def test_agent_image_lists_the_declared_servers(self):
        for task, folder in TASKS.items():
            declared = tomllib.loads((folder / "task.toml").read_text())["environment"]["mcp_servers"]
            listed = (folder / "environment/Dockerfile").read_text().split("servers.json\n")[1].split("\nEOF")[0]
            self.assertEqual(json.loads(listed)["mcpServers"],
                             {s["name"]: {"type": s["transport"], "url": s["url"]} for s in declared}, task)

    def test_no_output_fails(self):
        for task in TASKS:
            self.assertTrue(load(TASKS[task] / "tests/verify.py").check(self.root), task)

    def test_count_work_orders(self):
        grader = load(TASKS["count-work-orders"] / "tests/verify.py")
        orders = generated("count-work-orders").collections()["workorder"]

        def answer(site=True, repairs=True, cancelled=False, first="2026-07-01", last="2026-09-30", day=10):
            counts = Counter(
                o["assetnum"] for o in orders
                if (o["siteid"] == "HARBOUR" or not site) and (o["worktype"] == "CM" or not repairs)
                and (o["status"] != "CAN" or cancelled) and first <= o["reportdate"][:day] <= last)
            return {"counts": dict(counts), "most_repaired": max(counts, key=counts.get)}

        self.assertIsNone(self.problem_with(grader, answer()))
        for mistake in (dict(site=False), dict(repairs=False), dict(cancelled=True), dict(last="2026-12-31"),
                        dict(first="2026-04-01"), dict(day=None)):  # day=None drops 30 September after midnight
            self.assertTrue(self.problem_with(grader, answer(**mistake)), mistake)
        self.assertTrue(self.problem_with(grader, {**answer(), "most_repaired": "BELT-02"}))

    def test_choose_weekend_repairs(self):
        grader = load(TASKS["choose-weekend-repairs"] / "tests/verify.py")
        data = generated("choose-weekend-repairs").collections()

        def hot(fan, start, at_limit):
            return sum(r["bearing_temp_c"] > 80 or (at_limit and r["bearing_temp_c"] == 80) for r in data["iot"]
                       if r["asset_id"] == fan and r["timestamp"] >= start)

        def answers(statuses=("APPR",), start="2026-10-05", at_limit=False, budget=16):
            """Every affordable set of repairs, best first."""
            repairs = [(o["wonum"], o["estlabhrs"], hot(o["assetnum"], start, at_limit))
                       for o in data["workorder"] if o["status"] in statuses]
            sets = [s for n in range(len(repairs) + 1) for s in combinations(repairs, n) if sum(r[1] for r in s) <= budget]
            sets.sort(key=lambda s: -sum(r[2] for r in s))
            return [{"work_orders": [r[0] for r in s], "labour_hours": sum(r[1] for r in s),
                     "hot_hours": sum(r[2] for r in s)} for s in sets]

        best, second = answers()[:2]
        self.assertGreater(best["hot_hours"], second["hot_hours"])  # one best set only
        self.assertIsNone(self.problem_with(grader, best))
        self.assertIsNone(self.problem_with(grader, {**best, "work_orders": best["work_orders"][::-1]}))
        # The second-best set is also what picking the hottest fan first gives
        self.assertTrue(self.problem_with(grader, second))
        for mistake in (dict(statuses=("APPR", "WAPPR")), dict(statuses=("APPR", "WAPPR", "COMP")),
                        dict(start="2026-09-28"), dict(at_limit=True), dict(budget=40)):
            self.assertTrue(self.problem_with(grader, answers(**mistake)[0]), mistake)

    def test_forecast_pump_energy(self):
        grader = load(TASKS["forecast-pump-energy"] / "tests/verify.py")
        records = generated("forecast-pump-energy").collections()["iot"]
        ratio = [(r["timestamp"], r["power_kw"] / r["flow_m3h"]) for r in records]
        usable = [r for r in ratio if r[0] >= "2026-07-27"]

        def same_hour_mean(rows):
            return [sum(v for _, v in rows[h::24]) / len(rows[h::24]) for h in range(24)]

        def problem(rows=usable, forecast=None, run_id="run-1", flow=420, recorded=None):
            forecast = forecast or same_hour_mean(rows)
            for name, column, table in (
                    ("workspace-share/inputs/energy_per_m3.csv", "kwh_per_m3", rows),
                    ("app/output/forecast.csv", "power_kw", list(zip(grader.HOURS, [v * flow for v in forecast])))):
                with (self.root / name).open("w", newline="") as f:
                    csv.writer(f).writerows([("timestamp", column), *table])
            (self.root / "app/output/run.json").write_text(json.dumps({"run_id": run_id}))
            (self.root / "tsfm-results/recipe_run_1.json").write_text(
                json.dumps({"run_id": "run-1", "forecast": recorded or forecast}))
            return grader.check(self.root)

        self.assertIsNone(problem())
        self.assertIsNone(problem(forecast=[v for _, v in usable[-24:]]))  # repeating the last day is also valid
        self.assertIn("usable hours", problem(rows=ratio))  # old meter included
        self.assertIn("usable hours", problem(rows=usable[:1000]))  # first page of history only
        self.assertIn("wrong values", problem(rows=[(t, v * 1.01) for t, v in usable]))
        self.assertIn("absolute error", problem(forecast=[sum(v for _, v in usable) / len(usable)] * 24))
        self.assertIn("absolute error", problem(forecast=same_hour_mean(ratio)))
        self.assertIn("planned flow", problem(flow=300))
        self.assertIn("planned flow", problem(recorded=[0.3] * 24))  # numbers the server never produced
        self.assertIn("run_id", problem(run_id="made-up"))


if __name__ == "__main__":
    unittest.main()
