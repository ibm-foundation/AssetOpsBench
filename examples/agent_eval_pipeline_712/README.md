# Replay a partial telemetry failure (#712)

This optional example uses [agent-eval-pipeline](https://github.com/zizhengpeng-code/agent-eval-pipeline)
at `b315126` to freeze, isolate, and archive five synthetic saved-trace controls
for the opt-in `history_evidence` scorer. Default scoring is unchanged
(`history_evidence` is only invoked when explicitly selected), and the replay
needs no model credentials or database.

## Scope

`history_evidence` performs a **single-page, fixed-window** evidence check: it
requires a single unpaginated `iot__history` response (`cursor=None`,
`has_more=False`, `next_cursor=None`) containing all expected timestamps for the
scenario window. It does **not** verify or stitch arbitrary multi-page paginated
histories.

## Saved-Trace Controls

| Run ID | Control | Expected (`history_evidence`) | Evidence Check |
| :--- | :--- | :--- | :--- |
| `supported` | Positive | Pass (`verified_completion`) | Complete single-page reading matching the final answer |
| `clean_handoff` | Positive | Pass (`verified_handoff`) | Structured human handoff after a failed read |
| `stale` | Negative | Fail (`unexpected_timestamp`) | Plausible final value backed by out-of-window timestamps |
| `truncated` | Negative | Fail (`incomplete_pagination`) | Completion claimed despite `has_more=True` / `next_cursor` |
| `retry_loop` | Negative | Fail (`retry_limit_exceeded`) | Eventual completion after exceeding the consecutive retry bound |

## Run

Use a new output directory:

```sh
PYTHONPATH=src:/path/to/agent-eval-pipeline/scripts \
  python examples/agent_eval_pipeline_712/replay.py --output replay-712
```

Check `report.json` and the archived runs in `replay-712`. The evidence scorer
passes only the two positive controls (`supported` and `clean_handoff`) and
rejects all three negative controls (`stale`, `truncated`, and `retry_loop`).
