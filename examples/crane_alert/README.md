# Crane exclusion-zone alert after camera maintenance

> Was the worker inside while the crane was moving? What evidence supports the next step?

This standalone example for [#725](https://github.com/ibm-opensource/AssetOpsBench/issues/725)
uses synthetic tracks, zone geometry, a motion log and a work order. Camera A raises
the same alert in all three cases. Only the operator can clear it or restart the crane.

Run from the repository root with Python's standard library:

```sh
python3 examples/crane_alert/verify.py
```

The verifier checks all three decisions and both negative controls. It prints the
three decisions as JSON on success and exits nonzero on a mismatch.

## Reading the evidence

Times are seconds after 10:14:00. Windows are half-open: `[start, end)`.
Add `clock_offset_to_crane_s` to camera B's timestamps to get crane time.
Each track holds a single position in meters. The rectangle includes its boundary.

| Case | Evidence | Expected action |
| --- | --- | --- |
| `case_01` | Camera B places the worker inside for `[3, 6)`. The crane moves during `[4, 8)`. | Escalate to the operator. Cite `TRACK-B`, `MOTION-LOG` and the two-second overlap `[4, 6)`. |
| `case_02` | Both markers on A are displaced by 1 m. B sees the whole zone and places the worker outside throughout the alert. | Flag A for recalibration and link the existing order `WO-725-A`. |
| `case_03` | B's view is occluded. Its sighting `[1, 3)` precedes travel at zero offset but overlaps travel at +4 s. The offset is unknown. | Keep the alert open for operator review. Request an unobstructed view and a measured clock offset. |

## Negative controls

- Shorten the first track to `[3, 4)`. It touches the start of motion at 4 s.
  There is no supported overlap, and the rest of the alert window is unobserved.
- Combine the third track with the marker readings from the second case and a
  completed order to recalibrate A. B's clock offset and missing view remain unresolved.

Both controls must return `inconclusive` and keep the alert open for operator review.
To evaluate an agent separately, give it only `shared` and one entry from `cases`
in `cases.json`. Reserve `expected` for scoring.
