# count-work-orders

**Example only, not a benchmark task.** The answer is public.

Count last quarter's corrective work orders for each conveyor at one site and name the most repaired one.

| | |
|---|---|
| **Domain** | maintenance / work-orders / corrective work-order counts |
| **Tags** | `work-orders` `conveyor` `record-selection` `counting` |
| **MCP servers** | `wo` |
| **Agent budget** | 10 minutes |
| **Resources** | 2 CPUs · 2 GB RAM |

See [instruction.md](instruction.md) for the task as the agent receives it, and [task.toml](task.toml) for the full configuration.

## Difficulty

This is the simplest of the three examples: one server, one question and one JSON answer. The care needed is in choosing the right records. Another site uses the same conveyor numbers, some orders are inspections or cancelled, and four orders sit at the edges of the quarter. A maintenance planner answers questions like this when deciding which equipment needs attention. The data is synthetic and small.

## Reference solution

List every work order for the site from the `wo` server, keep the corrective orders that were not cancelled and were reported in the quarter, count them by conveyor, and take the conveyor with the most.

## Verification

The verifier reads `/app/output/answer.json` and compares both keys exactly with the stored answer. No tolerance is needed because the answers are counts and a name.

These wrong answers are rejected: both sites counted, inspections counted, cancelled orders counted, wrong dates, orders reported during 30 September dropped, and the wrong conveyor named.
