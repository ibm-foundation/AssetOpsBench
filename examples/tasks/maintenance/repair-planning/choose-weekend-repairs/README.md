# choose-weekend-repairs

**Example only, not a benchmark task.** The answer is public.

Choose the approved fan repairs that cover the most hot-bearing hours within 16 labour hours.

| | |
|---|---|
| **Domain** | maintenance / repair-planning / repair selection under a labour limit |
| **Tags** | `work-orders` `cooling-tower-fan` `sensor-history` `constrained-choice` |
| **MCP servers** | `iot`, `wo` |
| **Agent budget** | 15 minutes |
| **Resources** | 2 CPUs · 2 GB RAM |

See [instruction.md](instruction.md) for the task as the agent receives it, and [task.toml](task.toml) for the full configuration.

## Difficulty

The answer needs two servers. Sensor history from `iot` decides how much each work order from `wo` is worth, and the labour limit decides which ones fit. Taking the hottest fan first is not the best choice. The hottest fan's repair is not approved, another repair is already complete, and some readings are exactly at the 80 °C limit, which does not count. A maintenance supervisor makes this kind of choice when planning a weekend crew. The data is synthetic, and small enough to check every combination.

## Reference solution

Read the approved work orders from `wo`, count each fan's hot hours in the week from `iot`, then try every combination of repairs that fits in 16 labour hours and keep the one that covers the most hot hours.

## Verification

The verifier reads `/app/output/answer.json` and checks the chosen work orders (in any order), the labour total and the hot-hour total exactly. The best set is unique: it covers 86 hot hours, and the next best covers 82.

These wrong answers are rejected: taking the hottest fan first, including unapproved or completed repairs, using the wrong week, counting readings exactly at 80 °C, and ignoring the labour limit.
