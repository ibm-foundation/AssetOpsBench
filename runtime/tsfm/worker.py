"""One pre-flight or benchmark job, read as JSON from stdin. Started by harness.run_job only.

This is the only module here that loads models. It runs in its own process with network
connections blocked, against an in-memory store that holds the selected catalogue.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import resource
import socket
import sys
import tempfile
import time

from . import checks as C
from . import fixtures as X

DOWNSTREAM = {
    "tsfm_classification": {"sktime_class": "sklearn.linear_model.LogisticRegression", "params": {"max_iter": 1000}},
    "tsfm_regression": {"sktime_class": "sklearn.linear_model.Ridge", "params": {"alpha": 1.0}},
    "tsfm_clustering": {"sktime_class": "sklearn.cluster.KMeans",
                        "params": {"n_clusters": 2, "n_init": 10, "random_state": 0}},
}
NOTICES = ("newly initialized", "not initialized from", "size mismatch", "mismatched")


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #
class Network:
    """Refuse and record every connection that leaves this machine."""

    def __init__(self):
        self.attempts = []

    def install(self):
        original, lookup = socket.socket.connect, socket.getaddrinfo

        def connect(sock, address):
            if sock.family == socket.AF_UNIX or address[0] in ("127.0.0.1", "::1", "localhost"):
                return original(sock, address)
            self.attempts.append(str(address[0]))
            raise OSError(f"network access is blocked in validation: {address[0]}")

        def getaddrinfo(host, *args, **kwargs):
            if host in (None, "127.0.0.1", "::1", "localhost"):
                return lookup(host, *args, **kwargs)
            self.attempts.append(str(host))
            raise socket.gaierror(f"network access is blocked in validation: {host}")

        socket.socket.connect, socket.getaddrinfo = connect, getaddrinfo


class Training:
    """Count optimizers: every training loop in these packages has to create one."""

    count = 0

    def install(self):
        try:
            import torch
        except ImportError:
            return
        original = torch.optim.Optimizer.__init__

        def init(optimizer, *args, **kwargs):
            self.count += 1
            return original(optimizer, *args, **kwargs)

        torch.optim.Optimizer.__init__ = init


class Notices(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        text = record.getMessage()
        if any(n in text.lower() for n in NOTICES):
            self.lines.append(" ".join(text.split()))


# --------------------------------------------------------------------------- #
# MCP
# --------------------------------------------------------------------------- #
async def with_session(action):
    """Run `action(call)` through a real MCP client session against the TSFM server."""
    from mcp.shared.memory import create_connected_server_and_client_session
    from servers.tsfm import main

    async with create_connected_server_and_client_session(main.mcp) as session:
        async def call(name, arguments):
            reply = await session.call_tool(name, arguments)
            payload = json.loads(reply.content[0].text)
            if isinstance(payload, dict) and set(payload) == {"result"}:
                payload = payload["result"]
            return payload

        return await action(call, session)


def seed(catalog_path: str):
    from couchdb import tsfm_catalog
    from servers.tsfm import main
    from servers.tsfm.stores import model_store

    for card in tsfm_catalog.read(catalog_path).models:
        main._STORE.put(model_store.collection_name(), {**card, "_id": f"model:{card['model_id']}"})


# --------------------------------------------------------------------------- #
# Workloads
# --------------------------------------------------------------------------- #
def is_embedding(card) -> bool:
    from couchdb.tsfm_adapters import EMBEDDING_CLASSES

    return card.get("sktime_class") in EMBEDDING_CLASSES


def workload(card: dict, task: str, case: str, directory: str) -> dict:
    """Files, tool call and expected answer for one case."""
    path = os.path.join(directory, "input.csv")
    context, limit = card.get("context_length") or 512, card.get("prediction_length") or 96
    sizes = {"small": (min(context, 512), 24), "medium": (min(context, 2048), 96), "large": (min(context, 8192), 336)}
    if task == "tsfm_forecasting":
        n, horizon = sizes.get(case, (max(context, 256) + 64 if context <= 2048 else 2048, 24))
        horizon = limit if case == "full_horizon" else min(horizon, limit)
        if case == "short_context":
            n, horizon = 64, min(12, limit)
        n = max(n, 2 * horizon + 48)
        data = X.forecast(n, horizon, gap=case == "missing_values", channels=2 if case == "extra_channel" else 1)
        recipe = {"estimator": {"model_id": card["model_id"]}, "fh": list(range(1, horizon + 1)),
                  "eval": {"metrics": ["mae"]}}
        X.write_series(path, data["columns"])
        return {"tool": "run_recipe", "arguments": {"dataset_path": path, "timestamp_column": "timestamp",
                "target_columns": list(data["columns"]), "recipe": recipe}, "data": data, "points": n,
                "horizon": horizon, "channels": len(data["columns"]), "units": horizon}
    if task == "tsfm_anomaly_detection":
        n = {"small": 2048, "medium": 4096, "large": 16384}.get(case, 2048)
        data = X.anomaly(n, spikes=0 if case == "clean" else 12, gap=case == "missing_values")
        X.write_series(path, data["columns"])
        return {"tool": "run_recipe", "arguments": {"dataset_path": path, "timestamp_column": "timestamp",
                "target_columns": ["value"], "recipe": {"task": task, "estimator": {"model_id": card["model_id"]}}},
                "data": data, "points": n, "horizon": None, "channels": 1, "units": n}
    if task in DOWNSTREAM:
        rows = {"small": 20, "medium": 100, "large": 400}.get(case, 20)
        data = X.windows(task, per_group=rows)
        label = task != "tsfm_clustering"
        X.write_windows(path, data, label=label)
        own = {"model_id": card["model_id"]}
        recipe = {"task": task, "estimator": DOWNSTREAM[task], "transforms": [own]} if is_embedding(card) else {
            "task": task, "estimator": own}
        return {"tool": "run_tabular_recipe", "arguments": {"dataset_path": path, "recipe": recipe,
                **({"label_column": "label"} if label else {})}, "data": data, "points": data["rows"].shape[1],
                "horizon": None, "channels": 1, "units": len(data["rows"])}
    raise NotImplementedError(task)


def judge(card: dict, task: str, case: str, work: dict, reply: dict, optimizers: int):
    """(functional checks, quality checks) for one tool reply."""
    error, result = reply.get("error"), reply.get("results") or {}
    if error and case != "missing_values":
        return [(C.FAIL, f"{work['tool']} failed: {error[:300]}")], []
    if error:
        return C.gap_behaviour(error, []), []
    if task == "tsfm_forecasting":
        history = work["data"]["columns"]["value"]
        functional = C.forecast_shape(result, work["horizon"], history)
        if functional[0][0] != C.PASS:
            return functional, []
        functional += C.regime(result, card["training_regime"], optimizers, forecasting=True)
        quality = []
        if case in ("standard", "full_horizon"):
            if card.get("training_regime") == "zero_shot":
                functional.append(C.degenerate(result["forecast"], history))
            quality = C.forecast_skill(
                result["forecast"], work["data"]["future"], history, X.SEASON,
                pretrained=card.get("training_regime") != "fit_on_series")
        return functional, quality
    if task == "tsfm_anomaly_detection":
        functional = C.labels_shape(result, work["points"])
        functional += C.regime(result, card["training_regime"], optimizers, forecasting=False)
        quality = C.anomaly_quality(result["labels"], work["data"]["anomalies"]) if (
            case == "standard" and functional[0][0] == C.PASS) else []
        return functional, quality
    functional = [(C.PASS, f"{reply['n_features']} features")] if reply.get("n_features") else [
        (C.FAIL, "no features were produced")]
    if not result.get("predictions_head"):
        functional.append((C.FAIL, "no predictions were returned"))
    if is_embedding(card) and optimizers:
        functional.append((C.FAIL, f"unintended training: {optimizers} optimizer(s) were created"))
    return functional, C.tabular_quality(
        task, reply.get("cv_score"), result.get("predictions_head") or (), work["data"]["labels"])


# --------------------------------------------------------------------------- #
# Checkpoint comparison
# --------------------------------------------------------------------------- #
def find_modules(root, depth: int = 4) -> list:
    """Torch modules reachable from a fitted estimator's attributes."""
    import torch

    found, seen, queue = [], set(), [(root, 0)]
    while queue:
        item, level = queue.pop(0)
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, torch.nn.Module):
            found.append(item)
        elif level < depth:
            children = item.values() if isinstance(item, dict) else item if isinstance(item, (list, tuple)) else (
                vars(item).values() if hasattr(item, "__dict__") and not isinstance(item, type) else ())
            queue += [(c, level + 1) for c in list(children)[:200]]
    return found


def checkpoint_tensors(path: str) -> dict:
    if os.path.isdir(path):
        from safetensors.torch import load_file

        out = {}
        for name in sorted(os.listdir(path)):
            if name.endswith(".safetensors"):
                out.update(load_file(os.path.join(path, name)))
        return out
    import torch

    data = torch.load(path, map_location="cpu", weights_only=True)
    for key in ("model_state_dict", "state_dict", "model"):
        if isinstance(data, dict) and isinstance(data.get(key), dict):
            data = data[key]
            break
    return {k: v for k, v in data.items() if hasattr(v, "shape")}


def compare(tensors: dict, modules: list) -> tuple:
    """(matched, total): checkpoint tensors whose values are in the loaded model.

    Values are compared, not only names, so random initialisation or another checkpoint of
    the same shape is caught. Wrappers may rename a prefix, so shape and content decide. A
    wrapper may also load in lower precision, so the file is cast to the loaded type first.
    A loader may join several tensors into one (TiRex-2 does), so a complete block of rows, or
    one item of a stack, counts too.
    """
    import torch

    def inside(v, t):
        if v.ndim and t.ndim == v.ndim + 1 and t.shape[1:] == v.shape:
            return any(torch.equal(v.to(t.dtype), item) for item in t)
        if v.ndim and t.ndim == v.ndim and t.shape[1:] == v.shape[1:] and len(t) > len(v):
            return any(torch.equal(v.to(t.dtype), t[i:i + len(v)]) for i in range(len(t) - len(v) + 1))
        return False

    missing, loaded = list(tensors.values()), []
    for module in modules:
        have = {}
        for t in module.state_dict().values():
            have.setdefault(tuple(t.shape), []).append(t.detach().cpu())
        left = [v for v in tensors.values()
                if not any(torch.equal(v.to(t.dtype), t) for t in have.get(tuple(v.shape), ()))]
        if len(left) < len(missing):
            missing, loaded = left, [t for same in have.values() for t in same]
    # joined tensors are only looked for in the best match: it is slow, and other modules are not this model
    return len(tensors) - sum(not any(inside(v, t) for t in loaded) for v in missing), len(tensors)


# --------------------------------------------------------------------------- #
# Jobs
# --------------------------------------------------------------------------- #
def catalog_job(job, ctx) -> dict:
    """Discovery tools agree with the catalogue file."""
    from couchdb import tsfm_catalog

    catalog = tsfm_catalog.read(job["catalog"])

    async def action(call, session):
        names = {t.name for t in (await session.list_tools()).tools}
        needed = {"list_models", "find_models", "describe_models", "resolve_model", "run_recipe", "run_tabular_recipe"}
        out = [(C.PASS, f"{len(names)} tools") if needed <= names else (C.FAIL, f"missing tools {needed - names}")]
        listed = await call("list_models", {})
        got, want = {m["model_id"] for m in listed["models"]}, {m["model_id"] for m in catalog.active()}
        out.append((C.PASS, f"{len(got)} active models listed") if got == want else
                   (C.FAIL, f"list_models differs from the catalogue: {sorted(got ^ want)[:10]}"))
        size = len(json.dumps(listed))
        if size > 40_000:
            out.append((C.WARN, f"list_models returns {size} characters; some agents truncate that"))
        for task in sorted({t for m in catalog.active() for t in m["task_ids"]}):
            found = await call("find_models", {"task_id": task, "top_k": 500})
            expect = {m["model_id"] for m in catalog.active() if task in m["task_ids"]}
            if {m["model_id"] for m in found["models"]} != expect:
                out.append((C.FAIL, f"find_models({task}) differs from the catalogue"))
        unknown = await call("resolve_model", {"model_id": "no_such_model"})
        out.append((C.PASS, "unknown ids are reported") if "no_such_model" in (unknown.get("error") or "") else
                   (C.FAIL, "an unknown id gives no useful error"))
        return out

    return {"checks": asyncio.run(with_session(action))}


def checkpoint_job(job, ctx) -> dict:
    """The fitted estimator holds the pinned checkpoint, not a fallback."""
    import numpy as np
    import pandas as pd
    from couchdb.tsfm_adapters import CHECKPOINT_ADAPTERS
    from servers.tsfm.substrate import inventory, resolver

    card = job["card"]
    if inventory.current() is None:
        return {"checks": [(C.UNTESTED, "no inventory: the loaded revision cannot be identified")]}
    bound = inventory.bind(card)
    adapter = CHECKPOINT_ADAPTERS[card["sktime_class"]]
    path = bound["params"][adapter.path_param]
    if not os.path.exists(path):  # hub_ref adapters keep the id; compare with the pinned snapshot
        from couchdb import tsfm_catalog

        path = inventory.snapshot_dir(tsfm_catalog.find_checkpoint(
            inventory.current(), card["checkpoint"]["repo_id"], card["checkpoint"]["revision"]))
    estimator = resolver.resolve(card)
    if is_embedding(card):
        estimator.fit(np.zeros((1, 1, 128)) + X.series(128))
    elif "tsfm_anomaly_detection" in card["task_ids"]:
        y = pd.Series(X.series(2048))
        estimator.fit(y)
        estimator.predict(y)
    else:
        estimator.fit(pd.Series(X.series((card.get("context_length") or 512) if (card.get("context_length") or 0) <= 2048 else 512)),
                      fh=[1, 2, 3])
        estimator.predict()
    modules = find_modules(estimator)
    if not modules:  # adapters and wrappers that cache the model outside the estimator
        modules = [m for name in list(sys.modules) if name.startswith(("sktime.", "servers.tsfm.adapters"))
                   for m in find_modules(vars(sys.modules[name]), depth=3)]
    if not modules:  # or in a cache that no module attribute reaches
        import gc

        import torch

        modules = [o for o in gc.get_objects() if isinstance(o, torch.nn.Module)]
    matched, total = compare(checkpoint_tensors(path), modules) if modules else (0, 0)
    out = C.checkpoint_match(matched, total, ctx["notices"].lines)
    if ctx["training"].count and card["training_regime"] == "zero_shot":
        out.append((C.FAIL, "loading created an optimizer"))
    return {"checks": out}


def capability_job(job, ctx) -> dict:
    """Discover, resolve and run one advertised task through MCP."""
    card, task, case = job["card"], job["task"], job["case"]
    try:
        work = workload(card, task, case, ctx["directory"])
    except NotImplementedError:
        return {"status": C.UNSUPPORTED, "reason": f"no MCP tool executes {task}", "checks": []}

    async def action(call, _):
        described = await call("describe_models", {"model_ids": [card["model_id"]]})
        if described.get("unknown"):
            return {"error": "describe_models does not know the model"}
        resolved = await call("resolve_model", {"model_id": card["model_id"]})
        if not resolved.get("resolvable"):
            return {"error": f"resolve_model: {resolved.get('reason') or resolved.get('error')}"}
        return await call(work["tool"], work["arguments"])

    reply = asyncio.run(with_session(action))
    functional, quality = judge(card, task, case, work, reply, ctx["training"].count)
    return {"checks": functional, "quality": quality,
            "workload": {k: work[k] for k in ("points", "horizon", "channels")}}


def benchmark_job(job, ctx) -> dict:
    """Time the phases of one model and workload. Reports raw samples; reports.py summarises."""
    from servers.tsfm.engine import composition
    from servers.tsfm.io import refs
    from servers.tsfm.substrate import resolver

    card, task, case = job["card"], job["task"], job["case"]
    work = workload(card, task, case, ctx["directory"])
    arguments, clock, samples = work["arguments"], time.perf_counter, dict(ctx["samples"])

    def timed(name, function):
        start = clock()
        value = function()
        samples.setdefault(name, []).append(clock() - start)
        return value

    # Engine-level phases, on the same input the tool gets.
    if work["tool"] == "run_recipe":
        y = timed("preprocess", lambda: refs.load_series(
            arguments["dataset_path"], time_col="timestamp", channels=["value"]))
        estimator = timed("construct", lambda: resolver.resolve(card))
        fit = (lambda: estimator.fit(y, fh=arguments["recipe"]["fh"])) if work["horizon"] else (lambda: estimator.fit(y))
        predict = estimator.predict if work["horizon"] else (lambda: estimator.predict(y))
    else:
        rows = timed("preprocess", lambda: composition._as_panel(work["data"]["rows"]))
        estimator = timed("construct", lambda: resolver.resolve(card))
        if is_embedding(card):
            fit, predict = (lambda: estimator.fit(rows)), (lambda: estimator.transform(rows))
        else:
            flat = composition._lib_features(work["data"]["rows"])[0]
            fit, predict = (lambda: estimator.fit(flat, work["data"]["labels"])), (lambda: estimator.predict(flat))
    timed("fit_and_load", fit)
    timed("first_inference", predict)
    for _ in range(job["warmups"]):
        predict()
    for _ in range(job["repetitions"]):
        last = timed("warm_inference", predict)
    timed("postprocess", lambda: refs.write_json({"values": getattr(last, "tolist", lambda: str(last))()}, name="bench"))

    # The same work as an agent sees it, with the backtest inside it timed separately.
    for name in ("_backtest", "_backtest_zero_shot"):
        original = getattr(composition, name)
        setattr(composition, name, lambda *a, _f=original: timed("backtest", lambda: _f(*a)))
    folds = []

    async def action(call, _):
        for i in range(1 + job["warmups"] + job["repetitions"]):
            start = clock()
            reply = await call(work["tool"], arguments)
            seconds = clock() - start
            if reply.get("error"):
                raise RuntimeError(reply["error"])
            folds.append(reply.get("folds"))
            if i == 0:
                samples["mcp_first_call"] = [seconds]
            elif i > job["warmups"]:
                samples.setdefault("mcp_call", []).append(seconds)

    asyncio.run(with_session(action))
    warm = sorted(samples["warm_inference"])[len(samples["warm_inference"]) // 2]
    return {"checks": [(C.PASS, "completed")], "samples": samples, "gpu": gpu(),
            "workload": {**{k: work[k] for k in ("points", "horizon", "channels")}, "batch_size": 1 if work["horizon"] or task == "tsfm_anomaly_detection" else work["units"],
                         "folds": folds[-1], "training_regime": card.get("training_regime")},
            "throughput_per_second": round(work["units"] / warm, 3) if warm else None}


def gpu() -> dict | None:
    torch = sys.modules.get("torch")
    if torch is None or not torch.cuda.is_available():
        return None
    return {"name": torch.cuda.get_device_name(0),
            "peak_memory_mb": round(torch.cuda.max_memory_allocated() / 2**20, 1)}


JOBS = {"catalog": catalog_job, "checkpoint": checkpoint_job, "capability": capability_job, "benchmark": benchmark_job}


def main() -> None:
    started = time.monotonic()
    job = json.loads(sys.stdin.read())
    network, training, notices = Network(), Training(), Notices()
    network.install()
    with tempfile.TemporaryDirectory() as directory:
        os.environ["TSFM_WORKDIR"] = directory
        begin = time.perf_counter()
        import servers.tsfm.main  # noqa: F401  (timed: this is the server's import cost)

        imported = time.perf_counter() - begin
        logging.getLogger().addHandler(notices)
        for name in ("transformers", "chronos", "tsfm_public"):
            logging.getLogger(name).addHandler(notices)
        if job["kind"] != "benchmark" or job.get("card", {}).get("training_regime") == "zero_shot":
            training.install()
        seed(job["catalog"])
        ctx = {"directory": directory, "training": training, "notices": notices,
               "samples": {"process_start": [started - job["spawned_at"]], "import": [imported]}}
        try:
            row = JOBS[job["kind"]](job, ctx)
        except Exception as exc:  # a model may raise anything; the row must say what
            row = {"checks": [(C.FAIL, f"{type(exc).__name__}: {exc}"[:400])]}
    if network.attempts:
        row["checks"].append((C.FAIL, f"tried to reach the network: {sorted(set(network.attempts))[:5]}"))
        row.pop("status", None)
    row.setdefault("status", C.worst(row["checks"]))
    scale = 2**20 if sys.platform == "darwin" else 2**10
    row["peak_memory_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale, 1)
    from .harness import MARK

    print("\n" + MARK + json.dumps(row, default=float), flush=True)


if __name__ == "__main__":
    main()
