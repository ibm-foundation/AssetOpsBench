"""Validate every advertised model of an offline image before it is released.

    python -m runtime.tsfm.preflight --suite static      # no model import, no inference
    python -m runtime.tsfm.preflight --suite smoke       # plus one MCP run per task
    python -m runtime.tsfm.preflight --suite functional  # plus checkpoints and every case

Stages: inventory, static, catalog, checkpoint, mcp (functional) and quality. A quality row is
kept apart from the functional row of the same run. The exit code is 0 only if every row is
PASS or WARN; a skipped, unsupported or untested row is not a pass. This runs once per image,
never inside a trial.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from couchdb import tsfm_adapters as adapters
from couchdb import tsfm_catalog

from . import checks as C
from .harness import common_arguments, conditions, load_inputs, load_policy, run_job, timeout_for
from .reports import CASES, DEFAULT_CASES, OK, Report
from .verify_inventory import environment_problems, verify

TRAINS_BY_DEFAULT = {  # wrappers whose fit() trains unless the card says otherwise
    "sktime.forecasting.ttm.TinyTimeMixerForecaster": ("fit_strategy", "zero-shot"),
    "sktime.forecasting.patch_tst.PatchTSTForecaster": ("fit_strategy", "zero-shot"),
    "sktime.forecasting.momentfm.MomentFMForecaster": ("epochs", 0),
}


def static_checks(card: dict, inventory: Optional[dict]) -> List[C.Check]:
    """Metadata only. The catalogue as a whole was validated before this."""
    out: List[C.Check] = []
    cls = card.get("sktime_class")
    if card.get("checkpoint") and inventory is None:
        out.append((C.UNTESTED, "no inventory was given, so the weights cannot be checked"))
    if inventory is not None:
        out += [(C.FAIL, p) for p in tsfm_catalog.inventory_problems([card], inventory)]
    if cls in TRAINS_BY_DEFAULT and card.get("training_regime") == "zero_shot":
        name, value = TRAINS_BY_DEFAULT[cls]
        if (card.get("params") or {}).get(name) != value:
            out.append((C.FAIL, f"{name} must be {value!r}, or this wrapper fine-tunes on every fit"))
    if (card.get("license") or {}).get("class") in ("conditional", "non_commercial", "unverified"):
        out.append((C.WARN, f"licence {card['license']['id']} needs the operator's acceptance"))
    if cls in adapters.CHECKPOINT_ADAPTERS and not card.get("checkpoint"):
        out.append((C.WARN, "weights are not pinned to a revision"))
    return out or [(C.PASS, "metadata is consistent")]


def run(args, runner=run_job) -> dict:
    catalog, inventory, cards = load_inputs(args)
    policy = load_policy(args.policy)
    report = Report("preflight", args.out, conditions(catalog, inventory), policy, args.suite)

    if inventory is None:
        found = [(C.UNTESTED, "no inventory was given")]
    else:
        problems = environment_problems() + verify(inventory, args.hf_home, hashes=not args.quick)
        found = [(C.FAIL, p) for p in problems] or [(C.PASS, "files match the inventory")]
    report.add({"stage": "inventory", "status": C.worst(found), "checks": found})
    blocked = set()
    for card in cards:
        found = static_checks(card, inventory)
        row = report.add({"stage": "static", "status": C.worst(found), "checks": found}, card)
        if row["status"] == C.FAIL:
            blocked.add(card["model_id"])
    if args.suite == "static":
        return report.finish()

    def job(card, stage, **fields):
        case = fields.get("case", "default")
        if card and card["model_id"] in blocked:
            result = {"status": C.SKIPPED, "reason": "the static stage failed"}
        else:
            result = runner({"kind": {"mcp": "capability"}.get(stage, stage), "catalog": args.catalog,
                             "card": card, **fields},
                            timeout_for(policy, card or {}, case, args.timeout),
                            args.memory_limit_mb or policy["memory_limit_mb"])
        quality = result.pop("quality", None)
        names = {"capability": fields.get("task"), "case": fields.get("case")}
        report.add({"stage": stage, **names, **result}, card)
        if quality:
            report.add({"stage": "quality", **names, "status": C.worst(quality), "checks": quality}, card)

    job(None, "catalog")
    # Zero-shot models first: they are the quickest to fail if weights or packages are wrong.
    for card in sorted(cards, key=lambda c: c.get("training_regime") != "zero_shot"):
        if card.get("checkpoint") and args.suite == "functional":
            job(card, "checkpoint")
        for task in card["task_ids"]:
            if args.task and task not in args.task:
                continue
            cases = CASES.get(task, DEFAULT_CASES)
            for case in cases if args.suite == "functional" else cases[:1]:
                job(card, "mcp", task=task, case=case)
    return report.finish()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common_arguments(parser)
    parser.add_argument("--suite", choices=["static", "smoke", "functional"], default="static")
    parser.add_argument("--hf-home", default=os.environ.get("HF_HOME", "/opt/hf"))
    parser.add_argument("--quick", action="store_true", help="check file sizes, not checksums")
    parser.add_argument("--out", default="reports", help="directory for preflight.json, .csv and .md")
    document = run(parser.parse_args(argv))
    bad = [r for r in document["rows"] if r["status"] not in OK and r["stage"] != "quality"]
    for r in document["rows"]:
        if r["status"] != C.PASS:
            print(f"{r['status']:<11} {r.get('model_id') or '-'} {r['stage']} {r.get('capability') or ''} "
                  f"{r.get('case') or ''} {r.get('reason') or ''}")
    print(f"{len(document['rows'])} rows, {len(bad)} not passed (quality rows are judged by reports.py)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
