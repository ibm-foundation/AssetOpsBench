"""Reports, release eligibility and the operational metadata that agents may see.

    python -m runtime.tsfm.reports eligibility --catalog FILE --inventory FILE \
        --preflight reports/preflight.json --benchmark reports/benchmark.json --out reports/eligibility.json
    python -m runtime.tsfm.reports export --benchmark reports/benchmark.json \
        --eligibility reports/eligibility.json --out operational.json

These files are the operator's. Only the `export` output is meant for agents, and it holds
measured cost with its conditions, never quality results.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Optional

from couchdb import tsfm_catalog

from . import checks as C
from .harness import load_policy
from .provision_models import read_json, write_json

SCHEMA = "1.0"
OK = (C.PASS, C.WARN)
CASES = {
    "tsfm_forecasting": ("standard", "full_horizon", "short_context", "missing_values", "extra_channel"),
    "tsfm_anomaly_detection": ("standard", "clean", "missing_values"),
}
DEFAULT_CASES = ("standard",)
COLUMNS = ("model_id", "revision", "stage", "capability", "case", "status", "reason", "seconds",
           "timeout_seconds", "peak_memory_mb", "load_average")


def summarise(samples: List[float]) -> Dict[str, Optional[float]]:
    """P95 needs at least 20 samples; below that it would only restate the maximum."""
    n = len(samples)
    if not n:
        return {"count": 0}
    ordered = sorted(samples)
    out = {"count": n, "min": ordered[0], "median": statistics.median(ordered), "mean": statistics.fmean(ordered),
           "max": ordered[-1], "std": statistics.stdev(ordered) if n > 1 else None,
           "p95": ordered[math.ceil(0.95 * n) - 1] if n >= 20 else None}
    return {k: round(v, 6) if isinstance(v, float) else v for k, v in out.items()}


def card_digest(card: dict) -> str:
    """Identity of what was tested. Status is left out: promoting a card does not change it."""
    return tsfm_catalog.canonical_sha256({k: v for k, v in card.items() if k not in ("status", "_id")})


class Report:
    """Rows are written to disk as they arrive, so an interrupted run keeps its results."""

    def __init__(self, kind: str, directory, conditions: dict, policy: dict, suite: str):
        self.path = Path(directory) / f"{kind}.json"
        self.document = {"schema_version": SCHEMA, "report_type": kind, "suite": suite, "complete": False,
                         "policy_version": policy["policy_version"], "conditions": conditions, "rows": []}
        self.save()

    def add(self, row: dict, card: Optional[dict] = None) -> dict:
        if card:
            row = {"model_id": card["model_id"], "revision": (card.get("checkpoint") or {}).get("revision"),
                   "card_sha256": card_digest(card), **row}
        if row.get("gpu"):
            self.document["conditions"]["gpu"] = row["gpu"]["name"]
        if not row.get("reason"):
            row["reason"] = "; ".join(c[1] for c in row.get("checks", []) if c[0] == row["status"]) or None
        self.document["rows"].append(row)
        self.save()
        return row

    def finish(self) -> dict:
        self.document["complete"] = True
        self.save()
        return self.document

    def save(self) -> None:
        write_json(self.path, self.document)
        self.path.with_suffix(".csv").write_text(to_csv(self.document), encoding="utf-8")
        self.path.with_suffix(".md").write_text(to_markdown(self.document), encoding="utf-8")


def _identity(conditions: dict) -> dict:
    return {"image_digest": conditions.get("image_digest"), "catalog_sha256": conditions["catalog"]["sha256"],
            "inventory_sha256": conditions.get("inventory_sha256"), "measured_at": conditions["measured_at"],
            "cpu": conditions.get("cpu"), "cpu_count": conditions.get("cpu_count"), "gpu": conditions.get("gpu"),
            "runtime": conditions.get("runtime")}


def _latency(row: dict, phase: str):
    return (row.get("timings", {}).get(phase) or {}).get("median")


def to_csv(document: dict) -> str:
    out, identity = io.StringIO(), _identity(document["conditions"])
    timed = ["cold_seconds", "warm_seconds", "mcp_seconds"]
    writer = csv.DictWriter(out, [*COLUMNS, *timed, *identity], extrasaction="ignore")
    writer.writeheader()
    for row in document["rows"]:
        writer.writerow({**row, **identity, "cold_seconds": cold_seconds(row),
                         "warm_seconds": _latency(row, "warm_inference"), "mcp_seconds": _latency(row, "mcp_call")})
    return out.getvalue()


def cold_seconds(row: dict) -> Optional[float]:
    """Process start to first result: what the first call after a restart costs."""
    parts = [_latency(row, p) for p in ("process_start", "import", "construct", "fit_and_load", "first_inference")]
    return None if None in parts else round(sum(parts), 4)


def to_markdown(document: dict) -> str:
    c = document["conditions"]
    lines = [f"# TSFM {document['report_type']} report ({document['suite']})", "",
             f"- Complete: {'yes' if document['complete'] else 'no, the run is unfinished'}",
             *(f"- {k}: {v}" for k, v in _identity(c).items()), "",
             "| Model | Stage | Capability | Case | Status | Warm (s) | MCP (s) | Memory (MB) | Reason |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in document["rows"]:
        cells = [r.get("model_id"), r["stage"], r.get("capability"), r.get("case"), r["status"],
                 _latency(r, "warm_inference"), _latency(r, "mcp_call"), r.get("peak_memory_mb"), r.get("reason")]
        lines.append("| " + " | ".join("" if v is None else str(v).replace("|", "/").replace("\n", " ") for v in cells) + " |")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Eligibility
# --------------------------------------------------------------------------- #
def required(card: dict, policy: dict) -> List[tuple]:
    """(stage, capability, case) rows that must exist and pass before a model is eligible."""
    out = [("static", None, None)]
    if card.get("checkpoint"):
        out.append(("checkpoint", None, None))
    for task in card["task_ids"]:
        out += [("mcp", task, case) for case in CASES.get(task, DEFAULT_CASES)]
        if policy["gates"]["require_benchmark"]:
            out += [("benchmark", task, size) for size in policy["benchmark"]["full"]["workloads"]]
    return out


def eligibility(catalog, inventory: dict, preflight: List[dict], benchmark: List[dict], policy: dict) -> dict:
    """Decide which models an image may advertise. Anything not proven is not eligible.

    A row counts only if it tested this exact card on this runtime's package versions, so after
    a change it is enough to rerun the affected models and pass the old and new reports together.
    """
    rows, shared, stale = {}, {}, 0
    current = {c["model_id"]: card_digest(c) for c in catalog.models}
    packages = inventory["runtime"].get("packages")
    for document in [*preflight, *benchmark]:
        same_runtime = document["conditions"].get("packages") == packages
        for row in document["rows"]:
            if row.get("model_id") is None:
                if (same_runtime and document["conditions"]["catalog"]["sha256"] == catalog.sha256
                        and document["conditions"].get("inventory_sha256") == inventory["inventory_sha256"]):
                    shared[row["stage"]] = row
                continue
            if not same_runtime or row.get("card_sha256") != current.get(row["model_id"]):
                stale += 1
                continue
            if row["stage"] == "benchmark" and document["suite"] != "full":
                continue
            rows[(row["model_id"], row["stage"], row.get("capability"), row.get("case"))] = row

    blockers = [f"{stage}: {(shared.get(stage) or {}).get('status', C.UNTESTED)}"
                for stage in ("inventory", "catalog") if (shared.get(stage) or {}).get("status") not in OK]
    models = {}
    for card in catalog.models:
        if card.get("status") not in ("active", "experimental"):
            continue
        mid, blocking, warnings = card["model_id"], [], []
        for key in required(card, policy):
            row = rows.get((mid, *key))
            status = row["status"] if row else C.UNTESTED
            name = "/".join(filter(None, key))
            if status not in OK:
                blocking.append(f"{name}: {status}" + (f" ({row['reason']})" if row and row.get("reason") else ""))
            elif status == C.WARN:
                warnings.append(f"{name}: {row.get('reason')}")
            if row and key[0] == "benchmark":
                (blocking if policy["budgets"]["over_budget"] == "block" else warnings).extend(
                    f"{name}: {text}" for text in over_budget(row, policy))
        waivers = policy["gates"]["waivers"].get(mid, {})
        for (owner, stage, task, case), row in rows.items():
            if owner != mid or stage != "quality" or row["status"] == C.PASS:
                continue
            text = f"quality/{task}/{case}: {row['reason']}"
            if card.get("availability") == "negative_control":
                warnings.append(f"{text} (expected: negative control)")
            elif row["status"] == C.FAIL and policy["gates"]["quality_fail_blocks"] and task not in waivers:
                blocking.append(text)
            else:
                warnings.append(text + (f" (waived: {waivers[task]})" if task in waivers else ""))
        models[mid] = {"eligible": not blocking and not blockers, "status": card["status"],
                       "revision": (card.get("checkpoint") or {}).get("revision"),
                       "blocking": blocking, "warnings": warnings}
    active = [m for m, v in models.items() if v["status"] == "active"]
    return {
        "schema_version": SCHEMA, "report_type": "eligibility", "policy_version": policy["policy_version"],
        "catalog_sha256": catalog.sha256, "inventory_sha256": inventory["inventory_sha256"],
        "image_digests": sorted({d["conditions"].get("image_digest") or "unknown" for d in [*preflight, *benchmark]}),
        "profile_blockers": blockers, "stale_rows_ignored": stale,
        "eligible_models": [m for m, v in models.items() if v["eligible"]],
        "release_ready": not blockers and bool(active) and all(models[m]["eligible"] for m in active),
        "models": models,
    }


def over_budget(row: dict, policy: dict) -> List[str]:
    budgets, out = policy["budgets"], []
    seconds, memory = _latency(row, "mcp_call"), row.get("peak_memory_mb")
    if seconds is not None and seconds > budgets["mcp_call_median_seconds"]:
        out.append(f"median call {seconds:.1f} s is over the {budgets['mcp_call_median_seconds']} s budget")
    if memory is not None and memory > budgets["peak_memory_mb"]:
        out.append(f"peak memory {memory:.0f} MB is over the {budgets['peak_memory_mb']} MB budget")
    return out


# --------------------------------------------------------------------------- #
# Agent-facing export
# --------------------------------------------------------------------------- #
def export_operational(benchmark: dict, eligible: List[str]) -> dict:
    """Cost of each eligible model, as ranges over the measured workloads."""
    models: Dict[str, dict] = {}
    for row in benchmark["rows"]:
        seconds = _latency(row, "mcp_call")
        if row["stage"] != "benchmark" or row["status"] not in OK or seconds is None or row["model_id"] not in eligible:
            continue
        m = models.setdefault(row["model_id"], {"revision": row["revision"], "seconds": [], "memory": [],
                                                "points": set(), "horizon": set(), "channels": set(), "tasks": set()})
        w = row["workload"]
        m["seconds"].append(seconds)
        m["memory"].append(row["peak_memory_mb"])
        m["points"].add(w["points"])
        m["horizon"] |= {w["horizon"]} - {None}
        m["channels"].add(w["channels"])
        m["tasks"].add(row["capability"])
    c = benchmark["conditions"]
    return {
        "schema_version": SCHEMA, "report_type": "operational", "catalog": c["catalog"],
        "inventory_sha256": c.get("inventory_sha256"),
        "conditions": {k: c.get(k) for k in ("measured_at", "cpu", "cpu_count", "memory_limit_mb", "gpu", "image_digest")},
        "models": {mid: {
            "revision": m["revision"],
            "mcp_call_seconds": {"min": round(min(m["seconds"]), 3), "max": round(max(m["seconds"]), 3)},
            "peak_memory_mb": round(max(m["memory"])), "accelerator": "gpu" if c.get("gpu") else "cpu",
            "context_points": sorted(m["points"]), "horizon": sorted(m["horizon"]) or None,
            "channels": sorted(m["channels"]), "tasks": sorted(m["tasks"])} for mid, m in models.items()},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["eligibility", "export"])
    parser.add_argument("--catalog")
    parser.add_argument("--inventory")
    parser.add_argument("--policy")
    parser.add_argument("--preflight", action="append", default=[])
    parser.add_argument("--benchmark", action="append", default=[])
    parser.add_argument("--eligibility")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.command == "export":
        if len(args.benchmark) != 1 or not args.eligibility:
            parser.error("export needs one --benchmark and --eligibility")
        write_json(args.out, export_operational(read_json(args.benchmark[0]),
                                                read_json(args.eligibility)["eligible_models"]))
        return 0
    if not (args.catalog and args.inventory):
        parser.error("eligibility needs --catalog and --inventory")
    result = eligibility(tsfm_catalog.validate(tsfm_catalog.read(args.catalog)),
                         tsfm_catalog.load_inventory(args.inventory),
                         [read_json(p) for p in args.preflight], [read_json(p) for p in args.benchmark],
                         load_policy(args.policy))
    write_json(args.out, result)
    for mid, m in result["models"].items():
        print(f"{'ELIGIBLE' if m['eligible'] else 'BLOCKED '} {mid}" + "".join(f"\n    {b}" for b in m["blocking"]))
    print(f"release ready: {result['release_ready']}")
    return 0 if result["release_ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
