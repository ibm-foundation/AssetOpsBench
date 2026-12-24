# CWRU Unseen-Bearing Generalization and Acquisition Confound (#750)

Two cases on the CWRU bearing dataset. 40 recordings, 10 physical bearings,
4 motor loads, 395 one-second windows at 12 kHz.

## Case A: acquisition confound (`held_out: motor_load`)

CWRU `.mat` files do not store their sampling rate. Healthy baselines were
recorded at 48 kHz and fault files at 12 kHz, through different anti-alias
filters.

One feature, relative energy above 5.5 kHz, reaches 1.000 balanced accuracy in
every leave-one-load-out fold. It measures the recorder, not the bearing. The
median band-power ratio in that region is 0.093 for healthy recordings and
roughly 500 to 3700 times lower for the three fault classes.

Low-passing at 5 kHz removes the effect. A regression test injects 5.3 kHz and
5.6 kHz tones louder than the signal and asserts that no feature moves by more
than 1 %.

## Case B: unseen bearing (`held_out: physical_bearing`)

Same model, same features, same code. Only the holdout changes.

| held out | macro-F1 | sd |
|---|---|---|
| nothing (random windows) | 1.000 | 0.000 |
| operating condition (load) | 0.994 | 0.011 |
| physical bearing | 0.732 | 0.217 |

Worst-class recall under bearing holdout is 0.467 (outer race). One bearing,
`OR014@6`, scores 0.000. Across ten seeds the bearing-holdout result ranges
0.641 to 0.737, so the fold spread is an order of magnitude larger than the
seed spread.

## Not evaluated against measured zero

The ball-fault class is a measured zero. The geometric check ran on 12 of 12
ball recordings and found the predicted line in none.

The healthy class under `held_out: physical_bearing` was not evaluated. CWRU has
one healthy bearing, so Normal can only be held out by load. Its 1.000 recall is
real but comes from a weaker holdout.

Both appear identically in an aggregate. `held_out` is therefore declared per
class, not only per split.

## Relation to #800

#800 holds out fault severity and checks that acquisition metadata is present.
This scenario holds out the physical bearing and demonstrates what the metadata
check is for. It reuses #800's file layout, `held_out` vocabulary and additive
metadata.

Fixture-derived reference checks and agent-run results are reported separately
throughout.
