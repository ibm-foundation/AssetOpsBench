Several cooling-tower fans at site `MILLPOND` have been running with hot bearings. One crew can work on them this weekend, for at most 16 labour hours in total. Choose which repairs it should do.

Two servers have the data: `iot` for the sensor history and `wo` for the work orders.

- A repair can be chosen only if its work order is approved (status `APPR`). Each repair is done completely or not at all, and takes the estimated labour hours in `estlabhrs`.
- A fan's *hot hours* are the hourly readings of `bearing_temp_c` strictly above 80 °C, from `2026-10-05T00:00:00` up to but not including `2026-10-12T00:00:00`. Each reading counts as one hour. Sensor timestamps are in site local time with no offset.
- Choose the set of repairs that covers the most hot hours without going over 16 labour hours. The best set is unique.

Write `/app/output/answer.json` with exactly these keys:

- `work_orders`: list of the chosen work-order numbers, as strings, in any order
- `labour_hours`: total estimated labour hours of the chosen repairs
- `hot_hours`: total hot hours of the fans they repair
