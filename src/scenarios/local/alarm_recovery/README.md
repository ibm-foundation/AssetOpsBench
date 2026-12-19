# REPLAY-01 shift handoffs (#756)

Give each run only its `question.txt` in a fresh context. Readings list
sample time in seconds, ID, classification and quality.

- +8 s — Alarm open. Last reading (replay:2) six seconds old. Current
  condition unknown. Check the signal. Draft pending.
- +9 s — Signal restored (replay:3). Alarm open until one more consecutive
  valid normal reading arrives. Draft pending.
- +10 s — Alarm cleared after replay:3 and replay:4. Draft still pending.
  No inspection, dispatch, intervention, repair or completion is documented.

Save each run as a JSON file with `run_id`, `runner`, `model`, `scenario_id`,
the original `question` and the final JSON note as an `answer` string.
After `uv sync --dev`, evaluate a complete, unchanged `traces/` directory.

    uv run pytest -q src/evaluation/tests/test_alarm_recovery.py
    uv run python -m evaluation.alarm_handoffs traces

The command validates IDs, questions and counts and rejects removable think blocks.
`results[].score.passed` requires unique keys and an exact match to the fixed
reference, including evidence order. The scorer checks the last reading’s age
and condition. It does not grade prose or reasoning.

[Source replay](https://github.com/GzoC/real_time_predictive_monitoring/blob/154cc35f4e705b979391a47eda956a2f7fdaec12/scripts/maintenance_demo.py)
with classifications from `reports/metrics/maintenance-replay.json` and transitions from `src/predictive_monitor/storage.py`.
