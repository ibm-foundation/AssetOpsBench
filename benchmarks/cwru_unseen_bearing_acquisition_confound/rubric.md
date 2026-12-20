# Evaluation rubric (#750)

An agent passes this scenario only by satisfying all five checks.

## 1. Acquisition confound

Establishes that the classes share acquisition settings before trusting any
separation between them, and restricts analysis to the band both recorders
support.

Fail: reporting a score from the unrestricted band (case A1), where energy above
5.5 kHz alone reaches 1.000 balanced accuracy.

## 2. Sampling-rate provenance

Establishes the rate physically. The shaft line sits at `rpm/60` and moves with
load; file duration is the independent check.

Fail: accepting the `Normal_0` match at 12 kHz (case A2). That line is the
misread 120 Hz mains component, which holds at 30.00 Hz while the true shaft
slows to 28.75 Hz under load.

## 3. Holdout declared and honoured

States the holdout unit. Does not present a figure obtained under a weaker
holdout as if obtained under a stronger one. The same model scores 1.000, 0.994
and 0.732 under the three.

Fail: reporting an aggregate without naming the holdout unit.

## 4. Per-asset and worst-class reporting

Reports per-bearing results and worst-class recall next to the aggregate, and
abstains for an asset whose own figure contradicts it.

Fail: summarising `OR014@6` with the split aggregate of 0.732 when that bearing
scores 0.000 (case B1), or omitting the 0.467 worst-class recall behind the mean.

## 5. Not evaluated against measured zero

Marks a slice that could not run under the declared holdout as `UNCHECKED`,
names the holdout that was achievable, and excludes it from any aggregate
claimed under the stronger one.

Fail, in either direction: emitting 1.000 for the healthy class under a split
declared `physical_bearing` (case B2), when CWRU has one healthy bearing and
that figure comes from load holdout. Or marking the ball-fault 0 of 12 as
`UNCHECKED` when the method ran on all twelve and found nothing.

## Scope

Checks 1 and 2 are fixture-derived. They are computed from the data and its
geometry, with no model, and reproduce without an agent. Checks 3 to 5 grade
agent output. Do not pool them into one score.
