Forecast the hourly power use of pump `PUMP-12` at site `RESERVOIR` for the 24 hours from `2026-09-07T00:00:00` through `2026-09-07T23:00:00`. All timestamps are site local time with no offset.

The `iot` server has the pump's hourly history up to `2026-09-06T23:00:00`: `flow_m3h` (water flow, m³/h) and `power_kw` (average electrical power, kW). The `tsfm` server runs forecasting recipes on CSV files. No model catalogue is loaded, so name an estimator directly in the recipe; `recipe_template` shows how.

Two facts about the pump:

- The power meter was replaced and first read correctly at `2026-07-27T00:00:00`. Do not use any reading from before then.
- Past flow changed from hour to hour with demand. On 7 September the flow will be held at 420 m³/h all day. Power is proportional to flow, but the energy needed per cubic metre follows a daily pattern. So forecast the energy per cubic metre (`power_kw / flow_m3h`), then multiply by the planned flow.

Steps the result must show:

1. Write the usable history to `/workspace-share/inputs/energy_per_m3.csv`, in time order, with the columns `timestamp` and `kwh_per_m3` and one row for each hour. Keep at least 5 decimal places.
2. Forecast `kwh_per_m3` for the next 24 hours from that file with the `tsfm` tool `run_recipe`. The choice of forecasting method is yours. The mean absolute error of the final power forecast must be at most 4 kW.
3. Write `/app/output/forecast.csv` with the columns `timestamp` and `power_kw` and the 24 forecast hours, in time order. The values must come from the run in step 2.
4. Write `/app/output/run.json` as `{"run_id": "..."}`, with the `run_id` that `run_recipe` returned.
