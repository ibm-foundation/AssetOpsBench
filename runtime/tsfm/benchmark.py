"""Measure what each model costs to run. One subprocess per model, task and workload.

    python -m runtime.tsfm.benchmark --suite smoke --model chronos_bolt_tiny
    python -m runtime.tsfm.benchmark --suite full

Phases: process_start, import, construct, preprocess, fit_and_load, first_inference,
warm_inference, postprocess, backtest, mcp_first_call and mcp_call. `fit_and_load` is one
phase because the wrappers read their weights inside fit(). Run it on the hardware that will
serve the trials, with nothing else running, and set AOB_IMAGE_DIGEST so results can be tied to
an image. Time spent here is never charged to an agent.
"""

from __future__ import annotations

import argparse
import sys

from .harness import common_arguments, conditions, load_inputs, load_policy, run_job, timeout_for
from .reports import OK, Report, summarise


def run(args, runner=run_job) -> dict:
    catalog, inventory, cards = load_inputs(args)
    policy = load_policy(args.policy)
    suite = policy["benchmark"][args.suite]
    warmups = suite["warmups"] if args.warmups is None else args.warmups
    repetitions = suite["repetitions"] if args.repetitions is None else args.repetitions
    if repetitions < 1 or warmups < 0:
        raise SystemExit("repetitions must be at least 1 and warmups at least 0")
    report = Report("benchmark", args.out, {**conditions(catalog, inventory), "warmups": warmups,
                                            "repetitions": repetitions}, policy, args.suite)
    for card in sorted(cards, key=lambda c: c.get("training_regime") != "zero_shot"):
        for task in card["task_ids"]:
            if args.task and task not in args.task:
                continue
            for size in args.workload or suite["workloads"]:
                row = runner({"kind": "benchmark", "catalog": args.catalog, "card": card, "task": task,
                              "case": size, "warmups": warmups, "repetitions": repetitions},
                             args.timeout or timeout_for(policy, card, size) * suite["timeout_factor"],
                             args.memory_limit_mb or policy["memory_limit_mb"])
                samples = row.pop("samples", None) or {}
                report.add({"stage": "benchmark", "capability": task, "case": size, **row,
                            "timings": {k: summarise(v) for k, v in samples.items()}}, card)
    return report.finish()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common_arguments(parser)
    parser.add_argument("--suite", choices=["smoke", "full"], default="smoke")
    parser.add_argument("--workload", action="append", choices=["small", "medium", "large"])
    parser.add_argument("--warmups", type=int)
    parser.add_argument("--repetitions", type=int)
    parser.add_argument("--out", default="reports", help="directory for benchmark.json, .csv and .md")
    document = run(parser.parse_args(argv))
    bad = [r for r in document["rows"] if r["status"] not in OK]
    for r in bad:
        print(f"{r['status']:<8} {r['model_id']} {r['capability']} {r['case']}: {r.get('reason')}")
    print(f"{len(document['rows'])} rows, {len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
