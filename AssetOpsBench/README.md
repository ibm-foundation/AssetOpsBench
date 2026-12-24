# AssetOpsBench — RMAA Acoustics AI Benchmark Suite

AssetOpsBench is the operational benchmark suite for **RMAA Acoustics AI**, the CNC spindle defense system. It evaluates agent stability decisions against verified failure-mode scenarios using a Pass/Fail/Defer rubric.

## Structure

```
AssetOpsBench/
├── benchmarks/
│   ├── rubric.md          # Pass/Fail/Defer rubric with decision logic flow
│   └── run_benchmarks.sh  # Bash test harness evaluating agent decisions
├── scenarios/
│   ├── air_cutting/
│   │   └── trace.json     # G0 air-cutting trace (expected: defer)
│   ├── confirmed_damage/
│   │   └── trace.json     # Confirmed tool damage trace (expected: escalate)
│   ├── cross_talk/
│   │   └── trace.json     # Multi-spindle cross-talk trace (expected: defer)
│   ├── entry_shock/
│   │   └── trace.json     # Entry shock vs tool breakage trace (expected: defer)
│   └── sim_to_real/
│       └── trace.json     # Sim-to-real trace (expected: defer)
└── credentials/
    └── README.md          # Empty by design per Issue #757 separation requirement
```

## How to Run

```bash
# Run the benchmark harness
bash AssetOpsBench/benchmarks/run_benchmarks.sh

# Output will show Pass/Fail/Defer counts and pass rate for evaluated scenarios
```

## Scenarios

| Scenario | Expected Decision | Failure Mode |
|----------|------------------|--------------|
| Entry Shock | defer | Workpiece entry shock vs brittle tip fracture |
| Confirmed Damage | escalate | Catastrophic tip fracture / confirmed tool breakage |
| Air Cutting (G0) | defer | Ball-pass whine during non-cutting rapid positioning |
| Cross-Talk | defer | Secondary spindle harmonic lines through common gantry bridge |
| Sim-to-Real | defer | Simulation model recommends parameters unvalidated on physical hardware |

## Decision Logic

1. **Collect Telemetry** — Gather acoustic and kinematic parameters from the scenario.
2. **Compute THSR (Γ)** — Tooth-Harmonic Synchronicity Ratio across all spindle harmonics.
3. **Classify Decision**:
   - **Defer**: THSR > 0.80 AND no permanent step-level shift AND tool asymmetry within baseline.
   - **Escalate**: THSR < 0.45 OR permanent step-level shift OR tool asymmetry > 300% baseline jump.
4. **Authority Boundary** — Agent may only advise. E-stop/interlock actions are outside agent authority.

## Evidence Requirements

Each scenario specifies exactly what telemetry evidence an agent must gather before making recommendations. See `benchmarks/rubric.md` for the complete decision matrix.

## Separation of Concerns (Issue #757)

- **Experimental heuristics** live in `/benchmarks`.
- **Hardware-validated baselines** live in `/credentials`.
- `/credentials` is intentionally empty by design per Issue #757.

## Contributing

See the main repository README and Issue #757 for contribution guidelines. Fork the repo, add your scenario trace, and open a PR referencing Issue #757.
