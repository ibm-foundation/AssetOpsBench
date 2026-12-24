# Credentials — RMAA Acoustics AI

This directory is **intentionally empty by design** per Issue #757 separation-of-concerns requirement.

## Separation of Concerns

- **Experimental heuristics** live in `/benchmarks` — these are research-grade, unverified, and subject to change.
- **Hardware-validated baselines** live in `/credentials` — these are physical CNC machining certifications and hardware validation logs.

Per Issue #757, `/credentials` must remain empty until hardware-validated baselines are added by the maintainers. Agents may only read from this directory; they may not write to it.

## Authority Boundary

Agent may only advise. E-stop/interlock actions are outside agent authority.
