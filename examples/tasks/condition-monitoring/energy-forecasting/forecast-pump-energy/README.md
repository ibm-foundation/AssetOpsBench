# forecast-pump-energy

**Example only, not a benchmark task.** The answer is public.

Clean a pump's hourly history and forecast its power use for the next day with the forecasting server.

| | |
|---|---|
| **Domain** | condition-monitoring / energy-forecasting / pump energy use |
| **Tags** | `forecasting` `pump` `sensor-history` `file-exchange` |
| **MCP servers** | `iot`, `tsfm` |
| **Agent budget** | 15 minutes |
| **Resources** | 2 CPUs · 4 GB RAM |

See [instruction.md](instruction.md) for the task as the agent receives it, and [task.toml](task.toml) for the full configuration.

## Difficulty

The work passes through two servers and a shared folder: page through sensor history from `iot`, write a CSV to `/workspace-share`, and have `tsfm` forecast from it. The readings from before the meter was replaced are wrong, and the 1,008 usable ones are more than one page of history. Past flow varied but the planned flow is fixed, so the energy per cubic metre has to be forecast instead of the power. An energy engineer does this when planning a pumping day. The data is synthetic. The task needs no model weights, but it does need the scientific server image.

## Reference solution

Read all pages of history after the meter change, write the energy per cubic metre for each hour, run a seasonal forecasting recipe on that file with the `tsfm` server, and multiply the result by the planned flow.

## Verification

The verifier checks four things: `energy_per_m3.csv` holds the 1,008 expected hours and values; the server's own record of the submitted `run_id`, kept in a folder the agent cannot write to, exists; that record multiplied by the planned flow matches `forecast.csv`; and the mean absolute error is at most 4 kW against the pump's invented use on that day.

The error limit does not depend on one method. The mean of the same hour on past days and a repeat of the last day both pass. A flat average, a forecast that includes the old meter's readings, and numbers the server did not produce all fail.

One thing is not checked. The server's record does not name its input file, so the verifier cannot prove that the forecast was made from `energy_per_m3.csv`.
