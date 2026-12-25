> Public resource directory: linked releases and projects retain their own runtime and evaluation scope. For current AssetOpsBench execution, see the [Harbor guide](harbor-runtime.md). No external data or project code is bundled by this page.

# External Industrial Dataset Guide

This page helps contributors discover public industrial datasets that may be useful for scenario design and benchmark extensions.

It does **not** change AssetOpsBench scoring or baseline definitions. It is a reference map for dataset discovery and adaptation planning.

## Quick selection criteria

Before using any external dataset:

1. Verify license terms and redistribution constraints.
2. Confirm no sensitive telemetry, secrets, or personally identifying data are included.
3. Keep provenance metadata (`source`, `version/date`, `transform script`) with every derived artifact.
4. Prefer datasets that can be mapped to one or more existing AssetOpsBench domains (`iot`, `wo`, `vibration`, `tsfm`, `fmsr`).

## Starter dataset references

| Dataset / index | Primary focus | AssetOpsBench fit | Notes |
| --- | --- | --- | --- |
| [awesome-industrial-datasets](https://github.com/jonathanwvd/awesome-industrial-datasets/tree/master) | Curated index (multiple domains) | Discovery for all domains | Useful first stop; each linked dataset has its own license and usage terms. |
| [SWaT (Secure Water Treatment)](https://www.kaggle.com/datasets/vishala28/swat-dataset-secure-water-treatment-system) | Water-treatment process telemetry, attack/anomaly traces | `iot`, `tsfm`, anomaly scenarios | Commonly used for anomaly-detection tasks; verify host terms and citation requirements. |
| [NASA C-MAPSS](https://data.nasa.gov/dataset/C-MAPSS-Aircraft-Engine-Simulator-Data/xaut-bemq) | Turbofan degradation / RUL | `tsfm`, prognostics scenarios | Good candidate for PHM and RUL-style benchmark tasks. |
| [Case Western Reserve Bearing Data Center](https://engineering.case.edu/bearingdatacenter/welcome) | Bearing vibration fault data | `vibration` | Strong fit for spectral diagnosis and fault-classification tasks. |
| [Paderborn University Bearing Dataset](https://groups.uni-paderborn.de/kat/BearingDataCenter/) | Rolling-bearing fault experiments | `vibration`, `tsfm` | Useful to cross-check bearing-fault robustness across machines/loads. |

## Mapping checklist to AssetOpsBench schema

When preparing scenarios from an external source, define these fields early:

- `asset_id` and `site_name` strategy (stable IDs, no ambiguous aliases)
- timestamp normalization (timezone, granularity, ISO format)
- sensor naming map (raw column names to scenario-facing names)
- expected outputs in `characteristic_form` that remain auditable from the data
- task-domain classification (`iot`, `wo`, `vibration`, `tsfm`, `fmsr`, multi-step)

## Concrete starter mappings

The mappings below are documentation-only starting points. They do not imply
that the raw datasets are redistributed in this repository or that executable
benchmark scenarios already exist for each source.

### Vibration diagnostics

Public bearing datasets are a strong fit for the existing `vibration` domain.
AssetOpsBench already includes a
[vibration MCP server](mcp-servers.md#vibration--8-tools) with
FFT analysis, envelope analysis, bearing characteristic frequency calculation,
ISO 10816 severity assessment, and full vibration diagnosis capabilities.
Use the [local vibration utterances](../src/scenarios/local/vibration_utterance.json) as examples of how to phrase a task.

| Source | Asset class | Candidate AssetOpsBench domain | Candidate scenario shape | Notes |
| --- | --- | --- | --- | --- |
| [Case Western Reserve Bearing Data Center](https://engineering.case.edu/bearingdatacenter/welcome) | Bearings, rotating machinery, motors | `vibration` | Fault classification from FFT/envelope evidence; bearing-frequency reasoning; maintenance prioritization after suspected bearing fault | Verify dataset terms and citation requirements before deriving fixtures. |
| [Paderborn University Bearing Dataset](https://groups.uni-paderborn.de/kat/BearingDataCenter/) | Rolling bearings under varying operating conditions | `vibration`, optional `tsfm` | Cross-load bearing diagnosis; robustness checks across machine/load conditions; time-series condition comparison | Useful follow-up source once the first bearing mapping is agreed. |

#### Example vibration prompts

- Diagnose whether a motor vibration signal suggests an outer race bearing fault
  using envelope-spectrum evidence.
- Calculate BPFO, BPFI, BSF, and FTF for a bearing geometry and shaft speed,
  then explain which observed peaks match the expected fault frequencies.
- Compare two bearing signals and prioritize maintenance based on spectral
  evidence and severity.
- Explain whether dominant FFT peaks are more consistent with unbalance,
  misalignment, looseness, or a bearing defect.

### SWaT / water-treatment telemetry

SWaT is a useful starting point for water-treatment anomaly scenarios. It maps
most naturally to `iot` for sensor and actuator history, and to `tsfm` for
forecasting or anomaly-detection tasks. More advanced scenarios may combine
sensor lookup, time-series analysis, process-stage interpretation, and operator
recommendations.

| Source | Asset class | Candidate AssetOpsBench domain | Candidate scenario shape | Notes |
| --- | --- | --- | --- | --- |
| [SWaT (Secure Water Treatment)](https://www.kaggle.com/datasets/vishala28/swat-dataset-secure-water-treatment-system) | Water-treatment process, sensors, actuators | `iot`, `tsfm`, multi-step | Retrieve process telemetry for a time window; identify abnormal process state; forecast threshold breach; explain affected treatment stage | Verify source terms before use. Keep raw Kaggle data out of runtime PRs. |

#### Example SWaT prompts

- Retrieve sensor readings for a water-treatment stage over a specific time
  window and summarize abnormal behavior.
- Forecast whether a tank-level, flow, or pressure variable is likely to breach
  an operating threshold in the next window.
- Determine whether anomalous readings are consistent with a process fault or a
  cyber-physical attack pattern.
- Recommend operator checks after an anomaly is detected in a treatment stage,
  citing the sensor evidence used.

## From mapping to executable scenarios

Document how the source data becomes a Harbor task.

1. Confirm license, citation, and redistribution constraints.
2. Supply raw data separately from runtime changes.
3. Define stable `asset_id` and `site_name` values.
4. Normalize timestamps to a documented ISO 8601 convention.
5. Map raw sensor or actuator columns to scenario-facing names.
6. Document the transform script input/output contract and provenance metadata.
7. Draft prompts using the [utterance design guide](guideline/utterance_design_guideline.md).
8. Define [ground-truth criteria](guideline/ground_truth_design_guideline.md) for the requested outcome.
9. Test the [task verifier](harbor-runtime.md#task-verification) with a reference solution and a no-op.

## Suggested ingestion workflow

1. Include data in the separately distributed task package only when its license allows redistribution.
2. Build a deterministic transform script with clear input/output contracts.
3. Document transformed fixtures in the task package.
4. Add unit checks for schema and timestamp consistency before creating scenarios.
5. Include provenance, sample scenario IDs and validation results in the [scenario proposal](../README.md#call-for-scenario-contribution). Follow the [contribution guide](../CONTRIBUTING.md) for runtime changes.

## Privacy and safety guardrails

- Remove direct identifiers, facility names, and any customer-linked metadata.
- Never include production secrets, API keys, or internal endpoint information.
- If uncertainty exists, treat the dataset as restricted until maintainers confirm usage policy.
