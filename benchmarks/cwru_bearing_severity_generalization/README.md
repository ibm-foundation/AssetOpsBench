# CWRU Bearing Fault Severity Generalization & Acquisition Metadata Guardrail (#726)

## Overview
Derived from empirical validation on Case Western Reserve University (CWRU) bearing telemetry (`MechSense-AI`, 1,270 windows across 64 recordings), this benchmark scenario tests whether an industrial maintenance agent verifies **acquisition provenance** (`sampling_frequency_hz`, `shaft_rpm`) and **model applicability** before issuing bearing diagnostics.

It pairs two evaluation regimes:
1. **Case A (Known-Severity Cross-Load Control — `held_out: operating_condition`):** Defect severities (`0.007"` and `0.014"`) are seen in training across motor loads (`96.9%` accuracy, `0.973` Macro-F1).
2. **Case B (Unseen-Severity OOD Collapse & Acquisition Mismatch — `held_out: fault_severity`):** A developing `0.021"` defect absent from training collapses classifier accuracy to `29.8%` (below the `44.1%` trivial majority baseline), or telemetry exhibits unverified sampling rates (`48 kHz` normal vs. `12 kHz` fault recordings) / missing shaft RPM.

## Cross-Links & Scope Boundaries
* **Cross-linked with #702 (`sismax01`):** Shares shaft-speed and sampling-rate verification guardrails while keeping this scenario distinct on **real CWRU unseen fault-severity generalization** rather than synthetic physics fixtures or bearing geometry mismatch.
* **Cross-linked with #750 (`parvparakhiya`):** Adopts explicit `held_out` split declarations, trivial baseline reporting (`0.441`), deduplicated channel provenance (excluding duplicate `Normal_2` records), and explicit `12 kHz` vs. `48 kHz` sampling-rate provenance checks to prevent acquisition confounds and window-level data leakage (`99.8%` leaky split vs. `96.9%` recording-grouped split).
