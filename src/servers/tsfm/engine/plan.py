"""Execute a TSFM recipe plan in dependency order.

The plan is an object with a nonempty ``steps`` list. In a step's ``args``,
``data_ref`` can name a local input file or use ``@step_id`` to read the output
of a step listed in ``dep``. Forecast steps write CSV files. Anomaly and
evaluation steps write JSON files. Evaluation accepts ``configs`` or builds
a configuration from ``data_ref`` and the optional ``fh`` and ``sp`` arguments.

The plan record stores output pointers and summaries in ``tsfm_plans``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Dict, List

import numpy as np
import pandas as pd

from ..io import refs as io_refs
from ..engine import composition as C
from ..eval import forecast_eval as G


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _toposort(steps: List[dict]) -> List[dict]:
    by_id = {s["id"]: s for s in steps}
    seen, order = set(), []
    def visit(s):
        if s["id"] in seen:
            return
        for d in s.get("dep", []):
            visit(by_id[d])
        seen.add(s["id"]); order.append(s)
    for s in steps:
        visit(s)
    return order


def _resolve_arg(v, outputs: Dict[str, dict]):
    """@step_id → that step's output file pointer; otherwise pass through (a file pointer/literal)."""
    if isinstance(v, str) and v.startswith("@"):
        return outputs[v[1:]]["ref"]
    return v


def run_plan(store, plan: dict, *, asset_id: str = "asset", scenario_id: str = None) -> dict:
    """Return the plan ID, ordered step IDs, output file references and summaries."""
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("plan.steps must be a non-empty list")
    supported_tasks = {"forecast", "anomaly", "evaluate"}
    ids = set()
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("each plan step must be an object")
        step_id = step.get("id")
        if not isinstance(step_id, str) or not step_id.strip() or step_id in ids:
            raise ValueError("plan step ids must be non-empty unique strings")
        ids.add(step_id)
        if step.get("task") not in supported_tasks:
            raise ValueError(f"unsupported plan task: {step.get('task')!r}")
    # Reject unsupported steps before any earlier valid step can create files.
    steps = _toposort(steps)
    outputs: Dict[str, dict] = {}
    plan_id = f"plan:{uuid.uuid4().hex[:10]}"

    for s in steps:
        task = s["task"]
        args = {k: _resolve_arg(v, outputs) for k, v in (s.get("args") or {}).items()}

        if task == "forecast":
            y = io_refs.load_series(args["data_ref"], value_col=args.get("value_col"),
                                    time_col=args.get("time_col"), channels=args.get("channels"))
            fc = C.build_forecaster(s["recipe"], store)
            fh = s["recipe"].get("fh", list(range(1, 13)))
            fc.fit(pd.Series(np.asarray(y, float).ravel()), fh=fh)
            pred = fc.predict()
            ref = io_refs.write_series(pred, name=f"forecast_{s['id']}")
            outputs[s["id"]] = {"ref": ref, "task": task,
                                "summary": {"horizon": len(fh), "head": pred.round(4).head(3).values.tolist()}}

        elif task == "anomaly":
            X = io_refs.load_series(args["data_ref"], channels=args.get("channels"))
            from ..substrate import resolver as R
            det = R.resolve(s["recipe"]["estimator"])
            Xf = pd.DataFrame(np.asarray(X, float).reshape(len(X), -1))
            det.fit(Xf)
            try:
                labels = det.predict(Xf)
                n_anom = int(np.asarray(labels).astype(bool).sum())
            except Exception as e:
                labels, n_anom = None, f"err:{type(e).__name__}"
            ref = io_refs.write_json({"labels": np.asarray(labels).tolist() if labels is not None else None}, name=f"anomaly_{s['id']}")
            outputs[s["id"]] = {"ref": ref, "task": task, "summary": {"anomaly_count": n_anom}}

        elif task == "evaluate":
            cfgs = args["configs"] if "configs" in args else [{
                "name": asset_id, "y": np.asarray(io_refs.load_series(args["data_ref"]), float).ravel().tolist(),
                "fh": args.get("fh", list(range(1, 13))), "sp": args.get("sp", 1)}]
            recipes = args.get("recipes") or {s["id"]: s.get("recipe", {})}
            board = G.leaderboard(store, recipes, cfgs, by=args.get("by", "norm_mase"))
            ref = io_refs.write_json(board, name=f"eval_{s['id']}")
            outputs[s["id"]] = {"ref": ref, "task": task, "summary": board["leaderboard"][:3]}

        else:
            raise ValueError(f"unsupported plan task: {task!r}")

    rec = {"_id": plan_id, "plan_id": plan_id, "asset_id": asset_id, "scenario_id": scenario_id,
           "plan": plan, "outputs": {k: {"ref": v["ref"], "summary": v["summary"]} for k, v in outputs.items()},
           "created_at": _now()}
    if store is not None:
        store.put("tsfm_plans", rec)
    return {"plan_id": plan_id, "steps": list(outputs), "outputs": rec["outputs"]}
