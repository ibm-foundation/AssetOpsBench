# Optional native Stirrup adapter

This adapter implements Harbor's installed-agent interface. It consumes native task MCP declarations and exports Harbor-compatible history, trajectories and usage. Local shell execution is optional.

## Set up the adapter

Follow the [Harbor setup guide](../../docs/harbor-runtime.md) to create `.venv-harbor` and build `assetopsbench/runtime:tsfm` before running these commands from the repository root. The adapter uses Harbor 0.25.0, Stirrup 0.2.1, LiteLLM 1.94.0 and MCP 1.26.0.

```sh
uv pip install --python .venv-harbor/bin/python -r runtime/requirements-host.txt -r agents/stirrup_agent/requirements.txt pytest==9.0.2
docker build -t assetopsbench/agent:stirrup agents/stirrup_agent
PATH="$PWD/.venv-harbor/bin:$PATH" LITELLM_LOCAL_MODEL_COST_MAP=True python -m pytest agents/stirrup_agent -q
```

Configure the task’s main environment to use `assetopsbench/agent:stirrup`. Provide a writable `/work`, agent logs and output paths. The adapter uploads its runner files to `/installed-agent/stirrup`, so that directory must also accept uploads.

## Model and shell access

**Keep the default `code_enabled=false` when using model keys or MCP headers.** In this mode the agent can call declared tools and preview large results. It must supply a nonempty `finish.answer` even when reporting files.

For tasks that require a shell, set `--ak code_enabled=true` and supply a model base URL for a keyless endpoint or a private gateway that holds the credentials outside the task container. The client sends `unused` as a placeholder key. The adapter rejects model keys, MCP headers and agent `extra_env` entries other than `LITELLM_BASE_URL` in this mode. Use plain service URLs without embedded credentials or query strings. Keep secrets out of the task image, environment and mounts. Generated commands share the runner's OS user and can read its files and environment.

## Large responses and output files

The adapter saves responses larger than `mcp_spill_threshold_bytes` (default 100 KiB) under `mcp_artifact_dir` (default `/workspace-share/mcp_results`). Make this directory writable and configure Harbor to collect the files you need. A failed write stops the call. The model receives a file path and checksum. `read_mcp_artifact` checks file integrity and previews up to 8,192 bytes per call. Previews and shell output still count toward the model’s context window.

Caching is off by default. List only safe reads in `cacheable_mcp_tools`, using names such as `iot__sites`. Calls outside that list invalidate cached results.

The adapter saves `final-answer.json` in the agent logs. Set an absolute `answer_path` to also write the direct answer to a task file. This requires `finish.answer` in either shell mode. Set `answer_format=json` to validate the answer before writing it. `finish.reason` is operational metadata.

Set `--ak 'output_roots=["/customer/deliverables"]'` to replace the default output directories (`/app/output`, `/workspace-share`, `/work`). The adapter also accepts files in the retained `code-workspaces` directory under the agent logs. Roots must be non-root absolute directories. Reported files must exist and resolve inside an allowed root. These checks do not replace the task verifier.

## Run with Harbor

Replace the task, model and budget values below. Supply credentials through Harbor’s scoped agent configuration. The options `context_window_tokens`, `shell_timeout_sec` and `time_budget_sec` are required in both modes. `temperature` is optional and `context_summarization_cutoff` defaults to 0.75.

```sh
PYTHONPATH="$PWD" .venv-harbor/bin/harbor run \
  -p /path/to/task -a agents.stirrup_agent.adapter:StirrupAgent \
  -m 'provider/model' --ak context_window_tokens=100000 \
  --ak shell_timeout_sec=60 --ak time_budget_sec=180 \
  --jobs-dir /path/to/jobs
```

The task owns network policy, shared mounts, data/resources, output paths and verification. Do not assume another server's local file pointer is readable unless the task explicitly shares or transfers it. See [data exchange](../../docs/harbor-runtime.md#share-files) and [task verification](../../docs/harbor-runtime.md#task-verification). Context/time guidance does not replace Harbor's task timeout configuration.
