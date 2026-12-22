# MCP server reference

With work-order writes enabled, the seven servers expose **84 tools** in total. An argument ending in `?` is optional. Use MCP `tools/list` for complete schemas, defaults and descriptions.

Harbor owns service lifecycle and MCP declarations. Use the [runtime guide](harbor-runtime.md) for installation, images and task composition, [file exchange](harbor-runtime.md#share-files) for shared storage, and [task verification](harbor-runtime.md#task-verification) for correctness checks. There is no central MCPHub/ToolUniverse registry.

## Start a server

```sh
uv run aob-mcp-server --server wo
```

This serves streamable HTTP at `http://127.0.0.1:8000/mcp`. The launcher has no client authentication. Anyone who can reach it can invoke its tools, including enabled writes. Keep the loopback default for local use. See the [isolated Compose setup](harbor-runtime.md#isolate-the-agent-from-couchdb) for cross-container access. Existing `<server>-mcp-server` entrypoints remain stdio interfaces for compatible clients.

## Connections and state

| Server | Required backing state | Main configuration |
| --- | --- | --- |
| IoT | Asset registry and telemetry | `ASSET_DBNAME`, `IOT_DBNAME` |
| Utilities | Catalog records | `CATALOG_DBNAME` |
| FMSR | Stored failure modes | `FAILURE_MODE_DBNAME` |
| WO | Work orders and failure-code references | `WO_DBNAME`, `FAILURE_CODE_DBNAME` |
| TSFM | Model and feature catalogs, runs, results, plans and shared files | `MODEL_CATALOG_DBNAME`, `FEATURE_CATALOG_DBNAME`, `TSFM_WORKDIR`, `TSFM_DATA_ROOTS` |
| Vibration | Vibration records and in-process analysis handles | `VIBRATION_DBNAME` |
| Modbus | None — a read-only `mbscada.evidence/v1` pack (bundled sample) | `MODBUS_EVIDENCE_PATH` |

Database-backed tools use `COUCHDB_URL`, `COUCHDB_USERNAME` and `COUCHDB_PASSWORD`. Supply task-scoped credentials and disposable state; startup does not seed data automatically. Missing data is not proof of an empty dataset. Scientific tools require the scientific dependencies or server image. The runtime images exclude the sample data and catalogs in the source checkout.

Modbus needs no database or network: it serves a read-only `mbscada.evidence/v1` pack of Modbus protocol evidence — device states (`ok` / `degraded` / `silent` / `exception` / `off`), register rows with quality and `last_good_ts`, active alarms, the frame exchange log with an explicit `exception` flag, and connection/poll counters. Set `MODBUS_EVIDENCE_PATH` to a pack produced by mbSCADA (`evidence_export` / `cargo run -p mb-engine --example evidence_scenario`); otherwise the bundled in-code sample (scenario `chiller-stale`: units 5/6 healthy, 6 over-temperature `hihi`, 7 silent, 8 exception 02) is served. The file is re-read on every call; the tools never write.

FMSR exposes only stored-mode lookup and persistence. It does not expose failure-mode generation or sensor-mapping tools and requires no LLM credentials. WO exposes nine read tools and six writes; set `AOB_READONLY=1` to omit all six write tools. Completion uses `COMP`; cancellation uses `CAN`.

TSFM treats feature-card code as stored data. It neither runs that code nor exposes `register_feature` or `new_feature_version` over MCP. `register_finetuned` records the location and lineage of an existing checkpoint. `hf_stats` requires network access to the public Hugging Face metadata service. Other model execution depends on the explicitly provisioned resource and task policy.

## iot — 12 tools

Source: [`src/servers/iot/main.py`](../src/servers/iot/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `sites` | — | List sorted site identifiers available in the asset registry. |
| `asset_ids` | `site_name` | List asset identifiers registered at one site. |
| `asset_detail` | `site_name`, `asset_id` | Return registry details for one asset. |
| `measured_sensors` | `site_name`, `asset_id` | List measurement fields observed in an asset's telemetry stream. |
| `installed_sensors` | `site_name`, `asset_id` | List sensor names assigned to an asset in the registry. |
| `assets` | `site_name`, `assettype?` | List assets at one site with compact registry metadata. |
| `find_assets_by_sensors` | `site_name`, `sensors`, `match?`, `substring?`, `source?` | Find site assets by installed or measured sensor names. |
| `stream_extent` | `site_name`, `asset_id`, `sensor?`, `start?`, `end?` | Inspect the size and timestamp span of an asset's telemetry stream. |
| `history` | `site_name`, `asset_id`, `start?`, `end?`, `sensors?`, `limit?`, `cursor?` | Return one chronological page of telemetry observations for an asset. |
| `latest_reading` | `site_name`, `asset_id`, `sensor?` | Return the newest telemetry observation for an asset. |
| `sensor_coverage` | `site_name`, `asset_id` | Summarize non-null observation coverage for every measured sensor. |
| `sensor_stats` | `site_name`, `asset_id`, `sensor?`, `start?`, `end?` | Compute numeric statistics for one or all measured sensors. |

## utilities — 3 tools

Source: [`src/servers/utilities/main.py`](../src/servers/utilities/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `get_sensor_catalog` | `sensor?` | Return cataloged sensor types. |
| `get_asset_catalog` | `asset?`, `category?` | Return cataloged asset classes and categories. |
| `get_failure_mode_catalog` | `failure_mode?`, `category?` | Return cataloged failure modes. |

## fmsr — 2 tools

Source: [`src/servers/fmsr/main.py`](../src/servers/fmsr/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `get_failure_modes` | `asset_class` | READ the known failure modes for an asset class. |
| `add_failure_modes` | `asset_class`, `failure_modes`, `exhaustive?`, `source?` | WRITE failure modes for an asset class to the database. |

## wo — 15 tools

Source: [`src/servers/wo/main.py`](../src/servers/wo/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `list_workorders` | `site_id?`, `status?`, `asset_num?`, `priority?`, `date_from?`, `date_to?`, `page_size?`, `page_num?` | List work orders with optional filters (site, status, asset, priority, dates). |
| `get_workorder` | `wonum`, `site_id` | Get a single work order by number and site. |
| `get_workorder_tasks` | `wonum`, `site_id` | List the child tasks of a parent work order. |
| `get_workorder_costs` | `wonum`, `site_id` | Actual labor/material/service/tool cost breakdown for a work order. |
| `get_workorder_actuals_vs_planned` | `wonum`, `site_id` | Estimated vs actual hours and cost variance for a work order. |
| `get_workorder_kpis` | `site_id`, `period_months?` | Site KPIs: totals, backlog, overdue, avg completion, priority/asset breakdowns. |
| `get_schedule_calendar` | `site_id`, `date_from?`, `date_to?`, `group_by?` | List scheduled, non-terminal work orders, grouped by day by default. |
| `get_my_assigned_workorders` | `labor_code`, `site_id?`, `open_only?` | Work orders assigned to a given technician (labor code). |
| `get_failure_codes` | `code?` | Read the FCC failure-code reference catalog from CouchDB. |
| `generate_work_order` | `description`, `asset_num`, `site_id`, `priority?`, `work_type?`, `reported_by?`, `location?`, `notes?`, `wonum?`, `aob_source?` | Create a work order (status WAPPR). Attach aob_source provenance (agent/trigger/evidence). |
| `update_workorder` | `wonum`, `site_id`, `description?`, `priority?`, `location?`, `asset_num?`, `notes?`, `failure_code?` | Update mutable fields on a work order. |
| `approve_workorder` | `wonum`, `site_id` | Approve a work order (-> APPR). |
| `assign_technician` | `wonum`, `site_id`, `labor_code`, `craft?`, `start_date?`, `hours_planned?` | Assign a technician (adds a wplabor line). |
| `close_workorder` | `wonum`, `site_id`, `actual_hours?`, `failure_code?`, `resolution_notes?` | Close a work order (-> COMP) with actuals and resolution. |
| `cancel_workorder` | `wonum`, `site_id`, `reason?` | Cancel a work order (-> CAN). |

## tsfm — 39 tools

Source: [`src/servers/tsfm/main.py`](../src/servers/tsfm/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `list_tasks` | — | List task definitions, input requirements and evaluation metadata. |
| `profile_series` | `dataset_path`, `timestamp_column?`, `channels?` | Summarize channel counts, missing values, trends and seasonality. |
| `characterize_series` | `dataset_path`, `timestamp_column?`, `channels?`, `groups?`, `group_rules?` | Identify phases in telemetry and describe how channel groups behave in each phase. |
| `data_quality` | `dataset_path`, `timestamp_column?` | Report missing values and write a CSV after removing affected rows or columns. |
| `list_features` | `kind?`, `status?` | List feature cards for scalar extractors and series transforms. |
| `list_models` | `task_id?`, `domain?`, `status?` | List model cards in the catalog, optionally filtered by task / domain. |
| `search_models` | `text`, `tags?`, `status?` | Substring (case-insensitive) search over the model catalog. |
| `find_models` | `task_id`, `min_context_length?`, `prediction_length?`, `domain?`, `top_k?` | Return matching model cards in catalog order, up to `top_k`. |
| `describe_candidates` | `task_id`, `top_k?`, `domain?` | Return a shortlist of candidate models for a task, in catalog order. |
| `describe_models` | `model_ids` | Return a compact record for each of the given model ids. |
| `count_models` | — | Count active models overall and by task. |
| `list_domains` | `task_id?` | List the distinct domains present in the model catalog, with counts. |
| `get_model_lineage` | `model_id` | Return a model card's lineage. |
| `register_model` | `model` | Register a model card in the catalog. |
| `model_template` | — | Return the template for authoring a new model card. |
| `register_finetuned` | `model_id`, `checkpoint_path`, `base_model_id`, `context_length`, `prediction_length`, `description`, `domain?` | Register a fine-tuned model as a card pointing at its checkpoint. |
| `update_model` | `model_id`, `fields` | Patch fields on an existing model card. |
| `deprecate_model` | `model_id`, `reason?` | Retire a model card by setting `status=deprecated`. |
| `new_model_version` | `model_id`, `fields`, `new_model_id?` | Create a successor version of a model card. |
| `resolve_model` | `model_id` | Check the estimator import and declared dependencies without loading weights. |
| `hf_stats` | `model_id?`, `hf_repo?` | Look up HuggingFace popularity for a model card or repo. |
| `count_features` | — | Count active feature cards by kind. |
| `describe_features` | `names` | Describe specific feature catalog cards by name. |
| `extract_features` | `dataset_path`, `extractors`, `target_columns`, `timestamp_column?`, `window?` | Compute scalar feature values over a series with the named extractors, whole or per window. |
| `select_features` | `dataset_path`, `channel`, `extractors`, `timestamp_column?`, `reference_feature?`, `cd_margin?` | Rank extractors on one channel and select those that beat the reference by `cd_margin`. |
| `search_features` | `text?`, `tags?`, `status?` | Search the feature catalog - extractors and transforms - by id, name, description, or tags. |
| `get_feature` | `feature_id` | Return one feature catalog card by feature id. |
| `update_feature` | `feature_id`, `fields` | Patch fields on an existing feature catalog card. |
| `deprecate_feature` | `feature_id`, `reason?` | Mark a feature catalog card as deprecated. |
| `get_feature_lineage` | `feature_id` | Return a feature card’s ancestors, root and direct children. |
| `recipe_template` | — | Return the recipe contract: the shape `run_recipe` and `run_tabular_recipe` require. |
| `run_recipe` | `dataset_path`, `timestamp_column`, `target_columns`, `recipe`, `asset_id?`, `parent_run_id?` | Run a forecasting or anomaly-detection recipe on a target series from a file pointer. |
| `run_tabular_recipe` | `dataset_path`, `recipe`, `label_column?`, `asset_id?` | Run a series-to-tabular recipe over feature values: regression, classification, or clustering. |
| `run_plan` | `plan_spec`, `asset_id?`, `scenario_id?` | Execute a plan: a DAG of recipes chained by file pointers. |
| `evaluate` | `recipe`, `configs` | Evaluate a recipe across several dataset configs, GIFT-Eval style. |
| `get_result` | `task_type`, `result_id` | Fetch one persisted result by task type and result id. |
| `list_results` | `task_type`, `asset_id?`, `scenario_id?` | List persisted results for a task type, optionally narrowed by asset or scenario. |
| `get_run` | `run_id` | Fetch a standalone recipe run by `run_id`. |
| `list_runs` | `asset_id?` | List run records and plans, optionally filtered by asset. |

## vibration — 8 tools

Source: [`src/servers/vibration/main.py`](../src/servers/vibration/main.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `get_vibration_data` | `site_name`, `asset_id`, `sensor_name`, `start`, `final?` | Fetch vibration sensor time-series from CouchDB and load into the analysis store. |
| `list_vibration_sensors` | `site_name`, `asset_id` | List available sensor fields for an asset. |
| `compute_fft_spectrum` | `data_id`, `window?`, `top_n?` | Compute FFT amplitude spectrum of a stored vibration signal. |
| `compute_envelope_spectrum` | `data_id`, `band_low_hz?`, `band_high_hz?`, `top_n?` | Compute the envelope spectrum for bearing fault detection. |
| `assess_vibration_severity` | `rms_velocity_mm_s`, `machine_group?` | Classify vibration severity per ISO 10816. |
| `calculate_bearing_frequencies` | `rpm`, `n_balls`, `ball_diameter_mm`, `pitch_diameter_mm`, `contact_angle_deg?`, `bearing_name?` | Compute bearing characteristic frequencies (BPFO, BPFI, BSF, FTF) from geometry. |
| `list_known_bearings` | — | List all bearings in the built-in database with their geometric parameters. |
| `diagnose_vibration` | `data_id`, `rpm?`, `bearing_designation?`, `bearing_n_balls?`, `bearing_ball_dia_mm?`, `bearing_pitch_dia_mm?`, `bearing_contact_angle_deg?`, `bpfo_hz?`, `bpfi_hz?`, `bsf_hz?`, `ftf_hz?`, `machine_group?`, `machine_description?` | Full automated vibration diagnosis pipeline. |

## modbus — 5 tools

Source: [`src/servers/modbus/main.py`](../src/servers/modbus/main.py). Bundled sample (in code): [`sample.py`](../src/servers/modbus/sample.py).

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `modbus_devices` | `conn?`, `unit?`, `state?` | List devices (connection + slave/unit): `state`, `quality`, `last_good_ts`, `age_ms`, `stale`, `counters`, `evidence`. |
| `modbus_snapshot` | `conn?`, `unit?`, `poll?`, `alarms_only?`, `bad_only?` | List register rows with `value`, `display`, `quality`, `alarm_level`, `last_good_ts`, `stale`. |
| `modbus_alarms` | `conn?`, `unit?`, `level?` | List active alarms (`hihi` / `hi` / `lo` / `lolo`) with message, value and timestamp. |
| `modbus_exchange_log` | `conn?`, `unit?`, `ok?`, `exceptions_only?`, `last?` | Read the frame exchange log (newest first, default 50, max 500) with an explicit `exception` flag. |
| `modbus_comm_stats` | `conn?`, `unit?` | Return per-device counters plus raw connection and poll statistics. |

Missing/broken evidence files, unsupported schemas and out-of-range arguments return a domain payload `{"error": "..."}`; check it before reading `items`. `conn` matches connection id or name (case-insensitive substring).

## File and result contracts

IoT `history` returns pages of observations. Follow the [file exchange steps](harbor-runtime.md#share-files) to create a CSV for TSFM. A nonempty `TSFM_DATA_ROOTS` replaces the default read roots with a list separated by the platform path separator (`:` on Linux). Include `TSFM_WORKDIR` or its parent to read generated files in later steps. Vibration `data_id` handles expire when the server process exits.

| TSFM output | How to retrieve it |
| --- | --- |
| Standalone recipe | Pass the `run_id` from `run_recipe` or `run_tabular_recipe` to `get_run`. Keep the output file referenced by `results_file`. |
| Plan | `run_plan` returns a `plan_id` and per-step output pointers. Find the saved plan in the `plans` field of `list_runs`. `get_run` only reads standalone runs. |
| Indexed result | Use `list_results` with the task type, then pass that type and the `result_id` to `get_result`. Indexing is best effort, so a successful run may lack a result entry. |

MCP tools can return protocol errors or a domain `error` payload; check both before interpreting results. Some structured responses are wrapped in `result`. A successful call or saved file does not by itself establish task success; the task verifier checks the requested outcome.
