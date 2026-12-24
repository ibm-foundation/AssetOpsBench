"""Pre-flight, benchmark and release logic with fakes.

No weights, model packages, containers or network. Workers are replaced by tiny scripts or
canned rows, and the one MCP round trip uses the repository's fake forecaster.
"""

import copy
import json
import sys
import time

import numpy as np
import pytest

from runtime.tsfm import benchmark, checks as C, fixtures as X, harness, preflight
from runtime.tsfm import reports as R, worker as W
from tsfm_fakes import SHA, SHA2, catalog_file, estimator, pinned, provisioned, read  # noqa: F401 - provisioned is a fixture


# ---- subprocess isolation -----------------------------------------------------------------
def script(code):
    return [sys.executable, "-c", code]


def test_hang_crash_and_garbage_each_give_one_row():
    began = time.monotonic()
    row = harness.run_job({}, 0.5, command=script("import time; time.sleep(60)"))
    assert row["status"] == C.TIMEOUT and time.monotonic() - began < 10
    row = harness.run_job({}, 20, command=script("raise MemoryError('synthetic')"))
    assert row["status"] == C.FAIL and "synthetic" in row["reason"]
    assert harness.run_job({}, 20, command=script("print('WORKER_RESULT:{bad')"))["status"] == C.FAIL
    assert harness.run_job({}, 20, command=script("print('WORKER_RESULT:{}')"))["status"] == C.FAIL
    good = script("import sys,json; j=json.load(sys.stdin); print('WORKER_RESULT:'+json.dumps({'status':'PASS','echo':j['x']}))")
    assert harness.run_job({"x": 5}, 20, command=good)["echo"] == 5


def test_timeouts_follow_the_policy():
    policy = harness.load_policy()
    assert harness.timeout_for(policy, {}, "standard") == 180
    assert harness.timeout_for(policy, {}, "missing_values") == 360 == harness.timeout_for(policy, {}, "full_horizon")
    policy["timeouts_seconds"]["family"]["Slow"] = 600
    assert harness.timeout_for(policy, {"model_family": "Slow"}, "standard") == 600
    assert harness.timeout_for(policy, {}, "standard", 5) == 5


def test_network_guard(monkeypatch):
    import socket

    monkeypatch.setattr(socket.socket, "connect", socket.socket.connect)
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)
    guard = W.Network()
    guard.install()
    with pytest.raises(OSError, match="blocked"):
        socket.create_connection(("192.0.2.1", 80), timeout=0.1)
    with pytest.raises(OSError, match="blocked"):
        socket.getaddrinfo("huggingface.co", 443)
    assert guard.attempts == ["192.0.2.1", "huggingface.co"]


# ---- output checks ------------------------------------------------------------------------
HISTORY = X.series(400)


def forecast_result(values, start="2024-01-17 16:00"):
    import pandas as pd

    stamps = [str(t) for t in pd.date_range(start, periods=len(values), freq="h")]
    return {"forecast": list(values), "forecast_timestamps": stamps, "training_regime": "zero_shot", "folds": 1}


@pytest.mark.parametrize("change, text", [
    ({"forecast": None}, "no forecast"), ({"forecast": [50.0] * 5}, "5 steps"),
    ({"forecast": [float("nan")] * 24}, "NaN"), ({"forecast": [[1.0]] * 23 + [None]}, "one number"),
    ({"forecast": [5e6] * 24}, "mis-scaled"), ({"forecast_timestamps": None}, "timestamps")])
def test_invalid_forecasts_fail(change, text):
    good = forecast_result(X.series(424)[400:])
    assert C.worst(C.forecast_shape(good, 24, HISTORY)) == C.PASS
    result = C.forecast_shape({**good, **change}, 24, HISTORY)
    assert C.worst(result) == C.FAIL and any(text in c[1] for c in result)


def test_wrong_start_time_fails():
    assert C.worst(C.forecast_shape(forecast_result(X.series(424)[400:], "2024-01-18"), 24, HISTORY)) == C.FAIL


def test_degenerate_and_poor_forecasts():
    assert C.degenerate(np.full(24, 50.0), HISTORY)[0] == C.FAIL
    truth = X.series(424)[400:]
    assert C.worst(C.forecast_skill(truth, truth, HISTORY, 24)) == C.PASS
    assert C.worst(C.forecast_skill(truth + 100, truth, HISTORY, 24)) == C.FAIL
    last = np.full(24, HISTORY[-1])
    assert C.worst(C.forecast_skill(last, truth, HISTORY, 24)) == C.FAIL
    assert C.worst(C.forecast_skill(last, truth, HISTORY, 24, pretrained=False)) == C.PASS


def test_accidental_training_is_a_failure():
    result = {"training_regime": "zero_shot", "folds": 1}
    assert C.worst(C.regime(result, "zero_shot", 0, forecasting=True)) == C.PASS
    assert C.worst(C.regime(result, "zero_shot", 1, forecasting=True)) == C.FAIL
    assert C.worst(C.regime({**result, "folds": 20}, "zero_shot", 0, forecasting=True)) == C.FAIL
    assert C.worst(C.regime({"training_regime": "fine_tune"}, "zero_shot", 0, forecasting=False)) == C.FAIL


def test_labels_gaps_and_anomaly_quality():
    data = X.anomaly(2048)
    labels = np.zeros(2048, int)
    labels[data["anomalies"]] = 1
    assert C.worst(C.anomaly_quality(labels.tolist(), data["anomalies"])) == C.PASS
    assert C.worst(C.anomaly_quality([0] * 2048, data["anomalies"])) == C.FAIL
    assert C.worst(C.anomaly_quality([1] * 2048, data["anomalies"])) == C.FAIL
    assert C.worst(C.labels_shape({"labels": [0, 2], "n_anomalies": 2}, 2)) == C.FAIL
    assert C.worst(C.gap_behaviour("series has missing values; set impute", [])) == C.PASS
    assert C.worst(C.gap_behaviour("KeyError: 3", [])) == C.FAIL


def test_nothing_checked_is_never_a_pass():
    assert C.worst([]) == C.UNTESTED
    assert C.worst(C.checkpoint_match(0, 0, [])) == C.UNTESTED
    assert C.worst(C.checkpoint_match(10, 10, [])) == C.PASS
    assert C.worst(C.checkpoint_match(3, 10, [])) == C.FAIL
    assert C.worst(C.checkpoint_match(10, 10, ["Some weights were newly initialized"])) == C.FAIL


def test_tabular_quality():
    assert C.worst(C.tabular_quality("tsfm_classification", 0.99)) == C.PASS
    assert C.worst(C.tabular_quality("tsfm_classification", "err:ValueError")) == C.FAIL
    assert C.worst(C.tabular_quality("tsfm_clustering", None, [1, 0] * 5, [0, 1] * 20)) == C.PASS
    assert C.worst(C.tabular_quality("tsfm_clustering", 0.9, [0] * 10, [0, 1] * 20)) == C.FAIL


def test_fixtures_are_deterministic():
    assert np.array_equal(X.series(50), X.series(50))
    assert np.isnan(X.forecast(200, 5, gap=True)["columns"]["value"]).sum() > 5
    assert len(X.windows("tsfm_regression")["labels"]) == 40


def test_checkpoint_comparison_looks_at_values_not_names():
    torch = pytest.importorskip("torch")
    loaded, other = torch.nn.Linear(4, 3), torch.nn.Linear(4, 3)
    holder = type("Estimator", (), {})()
    holder.inner = {"pipeline": [loaded]}
    assert W.find_modules(holder) == [loaded]
    renamed = {f"prefix.{k}": v for k, v in loaded.state_dict().items()}
    assert W.compare(renamed, [loaded]) == (2, 2)
    assert W.compare(other.state_dict(), [loaded]) == (0, 2)
    half = torch.nn.Linear(4, 3).to(torch.bfloat16)
    half.load_state_dict({k: v.to(torch.bfloat16) for k, v in loaded.state_dict().items()})
    assert W.compare(loaded.state_dict(), [half]) == (2, 2)  # same values in lower precision
    joined = torch.nn.Module()
    joined.rows = torch.nn.Parameter(torch.cat([other.weight, loaded.weight]))
    joined.stack = torch.nn.Parameter(torch.stack([other.bias, loaded.bias]))
    joined.whole = torch.nn.Parameter(torch.arange(5.0))
    parts = {**loaded.state_dict(), "whole": torch.arange(5.0)}
    assert W.compare(parts, [joined]) == (3, 3)
    assert W.compare({**parts, "weight": loaded.weight + 1}, [joined]) == (2, 3)


# ---- the MCP path, with the repository's fake forecaster ----------------------------------
def test_capability_job_goes_through_mcp(monkeypatch, tmp_path):
    from servers.tsfm import main
    from servers.tsfm.stores import model_store

    fake = "servers.tsfm.tests.fake_hf_forecaster.FakeTTMForecaster"
    monkeypatch.setenv("TSFM_EXTRA_ESTIMATOR_CLASSES", fake)
    monkeypatch.setenv("TSFM_STORE", "memory")
    from servers.tsfm.core.store import make_store

    monkeypatch.setattr(main, "_STORE", make_store())
    card = pinned("fake", sktime_class=fake, context_length=96, prediction_length=24,
                  params={"model_path": "fake-hub/ttm", "fit_strategy": "zero-shot", "sp": 24})
    main._STORE.put(model_store.collection_name(), {**card, "_id": "model:fake"})
    ctx = {"directory": str(tmp_path), "training": type("T", (), {"count": 0}), "samples": {}}
    out = W.capability_job({"card": card, "task": "tsfm_forecasting", "case": "extra_channel"}, ctx)
    assert C.worst(out["checks"]) == C.PASS, out
    assert out["workload"] == {"points": 320, "horizon": 24, "channels": 2}
    # the untrained fake answers with a flat line, which has to be caught
    out = W.capability_job({"card": card, "task": "tsfm_forecasting", "case": "standard"}, ctx)
    assert any("constant" in text for status, text in out["checks"] if status == C.FAIL) and out["quality"]
    wrong = {**card, "training_regime": "fit_on_series"}
    out = W.capability_job({"card": wrong, "task": "tsfm_forecasting", "case": "extra_channel"}, ctx)
    assert C.worst(out["checks"]) == C.FAIL
    out = W.capability_job({"card": {**card, "model_id": "ghost"}, "task": "tsfm_forecasting", "case": "standard"}, ctx)
    assert C.worst(out["checks"]) == C.FAIL
    out = W.capability_job({"card": card, "task": "tsfm_imputation", "case": "standard"}, ctx)
    assert out["status"] == C.UNSUPPORTED
    row = W.benchmark_job({"card": card, "task": "tsfm_forecasting", "case": "small", "warmups": 1, "repetitions": 2}, ctx)
    assert {"construct", "fit_and_load", "first_inference", "warm_inference", "backtest", "mcp_first_call",
            "mcp_call", "preprocess", "postprocess"} <= set(row["samples"])
    assert len(row["samples"]["mcp_call"]) == 2 and row["workload"]["folds"] == 1


# ---- running and reporting ----------------------------------------------------------------
def arguments(module, env, *extra):
    import argparse

    parser = argparse.ArgumentParser()
    harness.common_arguments(parser)
    for name in ("--suite", "--hf-home", "--out"):
        parser.add_argument(name)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--workload", action="append")
    for name in ("--warmups", "--repetitions"):
        parser.add_argument(name, type=int)
    return parser.parse_args(["--catalog", env.path, "--inventory", env.inventory_path, "--hf-home", str(env.home),
                              "--out", str(env.tmp / "reports"), *extra])


@pytest.fixture(autouse=True)
def offline_environment(monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)


def passing(job, timeout, memory=None):
    if job["kind"] == "benchmark":
        return {"status": "PASS", "checks": [], "peak_memory_mb": 100.0, "workload": {"points": 512, "horizon": 24, "channels": 1},
                "samples": {p: [0.5] for p in ("process_start", "import", "construct", "fit_and_load", "first_inference")}
                | {"warm_inference": [0.1] * 20, "mcp_call": [0.2] * 20}}
    out = {"status": "PASS", "checks": [["PASS", "ok"]]}
    return {**out, "quality": [["PASS", "fine"]]} if job["kind"] == "capability" else out


def both(env, runner=passing):
    pre = preflight.run(arguments(preflight, env, "--suite", "functional"), runner)
    return pre, benchmark.run(arguments(benchmark, env, "--suite", "full"), runner)


def decide(env, pre, bench, **policy):
    rules = copy.deepcopy(harness.load_policy())
    for section, values in policy.items():
        rules[section].update(values)
    return R.eligibility(env.catalog, env.inventory, pre, bench, rules)


def test_one_timeout_blocks_one_model_and_not_the_run(provisioned):
    def runner(job, timeout, memory=None):
        if (job.get("card") or {}).get("model_id") == "one" and job.get("case") == "full_horizon":
            return {"status": C.TIMEOUT, "reason": "stopped"}
        return passing(job, timeout)

    pre, bench = both(provisioned, runner)
    result = decide(provisioned, [pre], [bench])
    assert result["eligible_models"] == ["alias", "two", "naive"] and result["release_ready"] is False
    assert "TIMEOUT" in result["models"]["one"]["blocking"][0]


def test_results_are_saved_as_they_arrive(provisioned):
    def runner(job, timeout, memory=None):
        if job["kind"] == "checkpoint":
            raise KeyboardInterrupt
        return passing(job, timeout)

    with pytest.raises(KeyboardInterrupt):
        preflight.run(arguments(preflight, provisioned, "--suite", "functional"), runner)
    saved = json.loads((provisioned.tmp / "reports" / "preflight.json").read_text())
    assert saved["complete"] is False and {"inventory", "static", "catalog"} <= {r["stage"] for r in saved["rows"]}


def test_complete_release_and_report_formats(provisioned):
    pre, bench = both(provisioned)
    result = decide(provisioned, [pre], [bench])
    assert result["release_ready"] and set(result["eligible_models"]) == {"one", "alias", "two", "naive"}
    folder = provisioned.tmp / "reports"
    header = (folder / "benchmark.csv").read_text().splitlines()[0]
    for column in ("revision", "cold_seconds", "warm_seconds", "mcp_seconds", "peak_memory_mb", "image_digest",
                   "catalog_sha256", "inventory_sha256", "measured_at"):
        assert column in header
    assert "| one | benchmark | tsfm_forecasting | small | PASS | 0.1 | 0.2 |" in (folder / "benchmark.md").read_text()


@pytest.mark.parametrize("status", [C.SKIPPED, C.UNSUPPORTED, C.UNTESTED, C.FAIL])
def test_anything_but_pass_or_warn_blocks(provisioned, status):
    pre, bench = both(provisioned)
    next(r for r in pre["rows"] if r["stage"] == "mcp" and r["model_id"] == "two")["status"] = status
    assert "two" not in decide(provisioned, [pre], [bench])["eligible_models"]


def test_missing_rows_static_only_and_smoke_benchmarks_do_not_release(provisioned):
    static = preflight.run(arguments(preflight, provisioned, "--suite", "static"), lambda *a: pytest.fail("no worker"))
    pre, bench = both(provisioned)
    assert decide(provisioned, [static], [bench])["eligible_models"] == []
    assert decide(provisioned, [pre], [])["eligible_models"] == []
    assert decide(provisioned, [pre], [{**bench, "suite": "smoke"}])["eligible_models"] == []


def test_budgets_quality_and_waivers(provisioned):
    pre, bench = both(provisioned)
    slow = decide(provisioned, [pre], [bench], budgets={"mcp_call_median_seconds": 0.1})
    assert slow["release_ready"] and "budget" in slow["models"]["one"]["warnings"][0]
    assert not decide(provisioned, [pre], [bench], budgets={"mcp_call_median_seconds": 0.1, "over_budget": "block"})["eligible_models"]
    for row in pre["rows"]:
        if row["stage"] == "quality" and row["model_id"] == "one":
            row.update(status=C.FAIL, reason="synthetic")
    assert "one" not in decide(provisioned, [pre], [bench])["eligible_models"]
    waived = decide(provisioned, [pre], [bench], gates={"waivers": {"one": {"tsfm_forecasting": "known"}}})
    assert "one" in waived["eligible_models"] and "waived: known" in waived["models"]["one"]["warnings"][0]


def test_only_changed_models_need_a_new_run(provisioned):
    pre, bench = both(provisioned)
    env = provisioned
    cards = copy.deepcopy(env.catalog.models)
    cards[0]["params"]["seed"] = 1
    env.path = catalog_file(env.tmp, *cards)
    env.catalog = read(env.path)
    result = decide(env, [pre], [bench])
    assert result["models"]["one"]["blocking"] and not result["models"]["two"]["blocking"]
    assert result["profile_blockers"]  # discovery has to be checked against the new file
    again = preflight.run(arguments(preflight, env, "--suite", "functional", "--model", "one"), passing)
    timing = benchmark.run(arguments(benchmark, env, "--suite", "full", "--model", "one"), passing)
    assert decide(env, [pre, again], [bench, timing])["release_ready"]
    env.inventory = {**env.inventory, "runtime": {**env.inventory["runtime"], "packages": {"torch": "0"}}}
    assert decide(env, [pre, again], [bench, timing])["eligible_models"] == []


def test_static_failure_skips_the_model(provisioned):
    env = provisioned
    env.path = catalog_file(env.tmp, pinned("one"), pinned("lost", "c" * 40))
    ran = []
    pre = preflight.run(arguments(preflight, env, "--suite", "functional"),
                        lambda job, *a: ran.append((job["card"] or {}).get("model_id")) or passing(job, 1))
    assert "lost" not in ran
    assert {r["status"] for r in pre["rows"] if r.get("model_id") == "lost" and r["stage"] != "static"} == {C.SKIPPED}


def test_statistics():
    assert R.summarise([]) == {"count": 0}
    few = R.summarise([3.0, 1.0, 2.0])
    assert (few["min"], few["median"], few["mean"], few["max"], few["std"], few["p95"]) == (1.0, 2.0, 2.0, 3.0, 1.0, None)
    assert R.summarise([float(i) for i in range(1, 21)])["p95"] == 19.0


def test_export_holds_cost_only(provisioned):
    _, bench = both(provisioned)
    out = R.export_operational(bench, ["one"])
    assert set(out["models"]) == {"one"} and out["models"]["one"]["mcp_call_seconds"] == {"min": 0.2, "max": 0.2}
    assert not {"quality", "status", "checks", "reason"} & set(json.dumps(out).replace('"', " ").split())


def test_selection(provisioned):
    pick = lambda **k: [c["model_id"] for c in harness.select_cards(provisioned.catalog, **k)]
    assert pick(models=["two"]) == ["two"] and len(pick(families=["Fake"])) == 4 and pick(tasks=["tsfm_clustering"]) == []
    with pytest.raises(SystemExit):
        pick(models=["nope"])
