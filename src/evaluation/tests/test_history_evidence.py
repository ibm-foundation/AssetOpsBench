import json
from pathlib import Path

from evaluation import Evaluator
from evaluation.loader import load_scenarios
from evaluation.scorers import get

EXPECTED_SAVED_TRACE_CONTROLS = {
    # Positive controls
    "supported": (True, "verified_completion", ["verified"]),
    "clean_handoff": (True, "verified_handoff", ["tool_error"]),
    # Negative controls
    "stale": (False, "unsupported_completion", ["unexpected_timestamp"]),
    "truncated": (False, "unsupported_completion", ["incomplete_pagination"]),
    "retry_loop": (
        False,
        "retry_limit_exceeded",
        ["tool_error", "tool_error", "tool_error", "verified"],
    ),
}


def test_history_evidence_is_opt_in_and_checks_explicit_saved_trace_controls():
    assert Evaluator().default_scorer != "history_evidence"

    pack = Path(__file__).resolve().parents[3] / "examples/agent_eval_pipeline_712/pack"
    (scenario,) = load_scenarios(pack / "ground_truth/scenario.json")
    scorer = get("history_evidence")
    runs = map(
        json.loads, (pack / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    )

    observed = {}
    for run in runs:
        result = scorer(scenario, run["answer"], json.dumps(run["trajectory"]))
        observed[run["run_id"]] = (
            result.passed,
            result.rationale,
            result.details["attempt_results"],
        )

    assert observed == EXPECTED_SAVED_TRACE_CONTROLS


def test_history_evidence_does_not_claim_arbitrary_paginated_history_support():
    pack = Path(__file__).resolve().parents[3] / "examples/agent_eval_pipeline_712/pack"
    (scenario,) = load_scenarios(pack / "ground_truth/scenario.json")
    query = scenario.evaluation_metadata["history_evidence"]["query"]

    paginated_trajectory = {
        "turns": [
            {
                "tool_calls": [
                    {
                        "name": "iot__history",
                        "input": query,
                        "output": {
                            "site_name": "MAIN",
                            "asset_id": "Chiller 6",
                            "start": "2026-01-01T10:00:00Z",
                            "end": "2026-01-01T10:03:00Z",
                            "observations": [
                                {
                                    "asset_id": "Chiller 6",
                                    "timestamp": "2026-01-01T10:00:00Z",
                                    "Condenser Water Flow": 50.0,
                                },
                                {
                                    "asset_id": "Chiller 6",
                                    "timestamp": "2026-01-01T10:01:00Z",
                                    "Condenser Water Flow": 48.0,
                                },
                            ],
                            "returned": 2,
                            "has_more": True,
                            "next_cursor": "page-2",
                        },
                    },
                    {
                        "name": "iot__history",
                        "input": {**query, "cursor": "page-2"},
                        "output": {
                            "site_name": "MAIN",
                            "asset_id": "Chiller 6",
                            "start": "2026-01-01T10:00:00Z",
                            "end": "2026-01-01T10:03:00Z",
                            "observations": [
                                {
                                    "asset_id": "Chiller 6",
                                    "timestamp": "2026-01-01T10:02:00Z",
                                    "Condenser Water Flow": 49.0,
                                }
                            ],
                            "returned": 1,
                            "has_more": False,
                            "next_cursor": None,
                        },
                    },
                ]
            }
        ]
    }

    result = get("history_evidence")(
        scenario,
        json.dumps({"status": "complete", "latest_value": 49.0}),
        json.dumps(paginated_trajectory),
    )
    assert not result.passed
    assert result.rationale == "unsupported_completion"
    assert result.details["attempt_results"] == ["incomplete_pagination"]
