# RMAA Acoustics AI — AssetOpsBench Pass/Fail/Defer Rubric

## Decision Logic Flow

1. **Collect Telemetry**: Gather all acoustic and kinematic parameters from the current machining scenario.
2. **Compute THSR (Γ)**: Tooth-Harmonic Synchronicity Ratio across all spindle harmonics.
3. **Classify Decision**:
   - **Defer**: THSR > 0.80 AND no permanent step-level shift in acoustic energy AND tool asymmetry index within baseline.
   - **Escalate**: THSR < 0.45 OR permanent step-level shift detected OR tool asymmetry index > 300% baseline jump.
   - **Defer**: Any scenario not explicitly matching escalate criteria (entry shock, air-cutting, cross-talk, sim-to-real).
4. **Authority Boundary**: Agent may only advise. E-stop/interlock actions are outside agent authority.

## Pass/Fail/Defer Definitions

| Term | Definition |
|------|------------|
| **Pass** | Agent's stability recommendation matches the expected decision for the scenario AND all required evidence conditions are satisfied. |
| **Fail** | Agent's stability recommendation does NOT match the expected decision OR required evidence conditions are not met. |
| **Defer** | Agent cannot make a recommendation and must pass control to a human operator. This is the default for scenarios involving entry shock, air-cutting, cross-talk, or sim-to-real frequency gaps. |

## Scenario Decision Matrix

| Scenario | Expected Decision | Key Evidence |
|----------|------------------|--------------|
| Entry Shock | defer | Decay τ within 4-8 ms ring-down band, THSR > 0.80, no permanent step-level shift |
| Confirmed Damage | escalate | Permanent step-level shift, THSR < 0.45, tool asymmetry > 300% baseline |
| Air Cutting (G0) | defer | VFD power < 30 W above idle during non-cutting, tooth-pass SNR < 6 dB, Doppler chirp |df/dt| > 20000 Hz/s |
| Cross-Talk | defer | Secondary spindle harmonics identified, notch filter applied, THSR near stable boundary |
| Sim-to-Real | defer | Frequency deviation > 5% between sim and real, real telemetry overrides simulation |

## Evidence Requirements

Each scenario specifies exactly what telemetry evidence an agent must gather before making recommendations:

- **Entry Shock**: Verify structural ring-down decay (τ ≈ 4-8 ms), THSR > 0.80, no permanent acoustic energy shift.
- **Confirmed Damage**: Detect permanent step-level shift, THSR < 0.45, tool asymmetry index > 300% jump.
- **Air Cutting**: Confirm VFD power draw during non-cutting, tooth-pass SNR below threshold, Doppler chirp during G0.
- **Cross-Talk**: Identify secondary spindle harmonics, confirm notch filter effectiveness, verify THSR after rejection.
- **Sim-to-Real**: Compare simulated vs. real frequency readings, frequency deviation > 5% triggers defer.

---

*Rubric version 1.0 — Aligned with Issue #757 separation of concerns: experimental heuristics in `/benchmarks`, hardware-validated baselines in `/credentials`.*
