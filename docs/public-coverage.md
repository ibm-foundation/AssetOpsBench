# Public coverage and taxonomy

The README graphic and matrix describe pinned public source records. Source-record counts are separate from Harbor package availability and agent performance.

## What is counted

| Benchmark | Selected scope | Unit | Records |
| --- | --- | --- | ---: |
| AssetOpsBench | Six scenario configurations; samples and mirrored FailureSensorIQ files excluded | scenario records | 467 |
| PHMForge | `all` configuration; alternate operator phrasing not counted twice | scenario records | 99 |
| DiagnosticIQ | Kaggle version 4, base `DiagnosticIQ/data.jsonl` only | QA records | 6,690 |
| FailureSensorIQ | `failuresensoriq_standard/all.jsonl` only; other variants excluded | QA records | 2,667 |

The historical AssetOpsBench paper reports 141 curated scenarios (99 single-agent, 42 multi-agent); that paper cohort is different from the current multi-configuration source inventory. The PHMForge source inventory has 99 scenarios, whereas its public Harbor adaptation contains 123 packages because some scenarios have two phrasings. DiagnosticIQ’s paper and dataset revisions also use different source-rule counts; this page counts released question records, not rules.

Each row is scoped independently. QA questions and agent scenarios are different units. There is no summed ecosystem total and no pooled proportional scale.

## Primary task-family crosswalk

| Public source label | Primary task family |
| --- | --- |
| AssetOpsBench IoT; TSFM model-catalog queries 201–215 | Data access and integration |
| AssetOpsBench Workorder | Work-order analytics |
| AssetOpsBench FMSR; FailureSensorIQ base QA | Failure knowledge and sensors |
| Monitoring rules; hydraulic-pump condition scenarios; compressor health assessment/monitoring; PHM Health/Fault Classification; TSFM 222–223 | Condition monitoring and diagnosis |
| PHM RUL; compressor prediction/warning; TSFM forecasting/fine-tuning 216–221 | Prognostics and degradation |
| PHM Safety/Policy and Cost-Benefit; DiagnosticIQ base QA | Maintenance decisions and actions |
| AssetOpsBench base multiagent records | Cross-domain workflows |

One primary family is assigned per source record for this coverage view. This is an organizing crosswalk, not a validated latent capability taxonomy. Coding, file transfer, writes, clarification and verification are separate execution/capability demands; they are not inferred merely from family membership. Safety/policy records are grouped with decisions, without claiming they involve state-changing writes. Cross-domain records retain their own primary family instead of being counted repeatedly in component families.

## Asset matrix

The matrix uses explicit `entity`, `asset_class`, `asset_name` and `asset_type` fields, normalized to broad equipment groups. HVAC/thermal includes AHUs, chillers, boilers, CRACs, cooling towers, heat exchangers, VAVs and PIUs. Other columns distinguish pumps/hydraulics, compressors/fans, motors/generators, engines/turbines, bearings/gearboxes, electrical/facility equipment and battery cells. Records can support more than one group. Generic or missing labels remain unassigned. Matrix cells indicate observed source-label coverage, not counts, task completeness or successful execution. Gray means not established in these fields, not that the benchmark cannot cover it.

## Duplication and lineage

The selected AssetOpsBench files contain 467 records and 440 distinct whitespace/case-normalized question texts. Repeated wording is retained as separate source records because text equality does not establish identical environments, references or task identity. 45 PHMForge question texts match selected AssetOpsBench question texts. These overlapping releases must not be added as independent tasks. IDs are scoped by source file/configuration; a repeated numeric ID in another configuration is not a unique global task ID. No semantic deduplication or cross-benchmark score comparability is claimed.

## Pinned sources

- [AssetOpsBench dataset revision](https://huggingface.co/datasets/ibm-research/AssetOpsBench/tree/5e25bb7f2cd37fb68b9a9e1f99d170ca5be7ce17) — `5e25bb7f2cd37fb68b9a9e1f99d170ca5be7ce17`.
- [PHMForge dataset revision](https://huggingface.co/datasets/ibm-research/PHMForge/tree/7a7e8a5f140d89c562c0b2f870f500e259237b8e) — `7a7e8a5f140d89c562c0b2f870f500e259237b8e`.
- [FailureSensorIQ dataset revision](https://huggingface.co/datasets/ibm-research/FailureSensorIQ/tree/5f9a736201916597345285bb6e712e3b8f4f0cfe) — `5f9a736201916597345285bb6e712e3b8f4f0cfe`.
- [DiagnosticIQ public version 4](https://www.kaggle.com/datasets/devindesilva1710/diagnosticiq-paper-rules/versions/4).
- [AssetOpsBench paper cohort](https://arxiv.org/html/2506.03828v4#S4.SS2).
- [PHMForge release and packaging scope](https://huggingface.co/datasets/ibm-research/PHMForge).

## File checksums

These checksums identify only public source files. No source data or task-level mappings are included in this PR.

| Source cache filename | Records | SHA-256 |
| --- | ---: | --- |
| `AssetOpsBench-data_asset_compressor_utterance.jsonl` | 15 | `3858e35ba9cbd08687ccbd8c7cf04766db30df8c6f9420729d43b72689f54407` |
| `AssetOpsBench-data_asset_hydrolicpump_utterance.jsonl` | 17 | `654ff0181dc3a8ef586585db45da16a6b36c618ac933279c90ec5aa923a0fa30` |
| `AssetOpsBench-data_scenarios_all_utterance.jsonl` | 152 | `1e015de054b6e4f493bbceca2d5ebd7b464c91b7271cb3804679e2d40b56770a` |
| `AssetOpsBench-data_task_failure_mapping_senarios.jsonl` | 88 | `ce2eb5ccc8596dca2efb777621a22be0e8e84101390e2b036d9469dccee0837b` |
| `AssetOpsBench-data_task_phm_utterance.jsonl` | 75 | `bdcb432e45132e8122358cd9d8747c62f76d0560e03f61252b6b682562683123` |
| `AssetOpsBench-data_task_rule_monitoring_scenarios.jsonl` | 120 | `5538767248ef6cce7cf44c095910201bda8680f3d64039f7e962d51449c05ad7` |
| `DiagnosticIQ-data.jsonl` | 6,690 | `88394309603593d2f418390510b3087546a91d083a9aca6315266b5d96b01c3f` |
| `FailureSensorIQ-failuresensoriq_standard_all.jsonl` | 2,667 | `bdc032ab8d73d136372c9ae69276360eb3d85af4d8bfd72ac43bd40d05267898` |
| `PHMForge-data_all.jsonl` | 99 | `f49066732e91bbc47851c5363496af88f31b85d07599ccf9de67bae70a2e6f03` |
