# Optional native Stirrup adapter

This adapter implements Harbor's installed-agent interface. It consumes native task MCP declarations and exports Harbor-compatible history, trajectories and usage. Local shell execution is optional.

## Set up the adapter

Run commands from the repository root. Follow the [Harbor setup guide](../../docs/harbor-runtime.md#install) to create `.venv-harbor`, then install the adapter's locked dependencies. Host CLI and adapter versions are pinned in [runtime/requirements-host.txt](../../runtime/requirements-host.txt) and [requirements.txt](requirements.txt).

```sh
uv pip install --python .venv-harbor/bin/python --override agents/stirrup_agent/overrides.txt -r runtime/requirements-host.txt -r agents/stirrup_agent/requirements.txt
```

The [override](overrides.txt) is required: moviepy, a Stirrup dependency, caps Pillow below the versions that carry its security fixes.

Before running a task, build the [scientific dependency base](../../docs/harbor-runtime.md#build-the-images-you-need), then build the adapter image:

```sh
docker build -t assetopsbench/agent:stirrup agents/stirrup_agent
```

Configure the task’s main environment to use `assetopsbench/agent:stirrup`. Provide a writable `/work`, agent logs and output paths. The adapter uploads its runner files to `/installed-agent/stirrup`, so that directory must also accept uploads.

## Run adapter tests

All adapter tests live in [`tests/`](tests/). They use mocks and a loopback HTTP fixture; no Docker, dataset, model credentials or external model endpoint is needed.

```sh
uv pip install --python .venv-harbor/bin/python pytest==9.0.2
LITELLM_LOCAL_MODEL_COST_MAP=True .venv-harbor/bin/python -m pytest agents/stirrup_agent/tests -q
```

Keep these optional-dependency tests separate from the default domain test suite. They cover execution controls, credentials, network policy, spill/cache behavior, output contracts and trajectory export. Test files are excluded from the installed runtime wheel. Adapter source stays in this directory; setup and data-isolation details belong in the [Harbor guide](../../docs/harbor-runtime.md).

## Model and shell access

**Keep the default `code_enabled=false` when using model keys or MCP headers.** In this mode the agent can call declared tools and preview large results. It must supply a nonempty `finish.answer` even when reporting files.

For tasks that require a shell, set `--ak code_enabled=true` and supply a model base URL for a keyless endpoint or a private gateway that holds the credentials outside the task container. The client sends `unused` as a placeholder key. The adapter rejects model keys, MCP headers and agent `extra_env` entries other than `LITELLM_BASE_URL` in this mode. Use plain service URLs without embedded credentials or query strings. Keep secrets out of the task image, environment and mounts. Generated commands share the runner's OS user and can read its files and environment.

### Example gateway

[`runtime/model_proxy`](../../runtime/model_proxy/) is a small gateway to copy or adapt. It runs in its own container, adds the provider key and forwards chat completions for one model to one OpenAI-compatible provider. It refuses other models, paths and request fields. The agent container needs no other way out.

1. Build the image: `docker build -t assetopsbench/model-proxy:latest runtime/model_proxy`.
2. Merge [`compose.yaml`](../../runtime/model_proxy/compose.yaml) into the task's Compose file. Keep `main` on internal networks only; only the proxy joins `model-out`.
3. Set `MODEL_PROXY_UPSTREAM`, `MODEL_PROXY_MODEL` and `MODEL_PROXY_KEY` in the shell that starts Harbor. Use an `https` address for any provider outside your own network. Unset `LITELLM_API_KEY`, which the adapter rejects in this mode.
4. Add these options to the command under [Run with Harbor](#run-with-harbor):

```sh
-m "openai/$MODEL_PROXY_MODEL" --ae LITELLM_BASE_URL=http://model-proxy:8080/v1 --ak code_enabled=true
```

The proxy logs one line per request, with status, duration and token usage but no message content. Harbor removes the containers after a trial, so save the log by adding this entry to `artifacts` in `task.toml`:

```toml
{ source = "/var/log/model-proxy/requests.jsonl", service = "model-proxy" }
```

Code written by the agent can also call the proxy, so compare that log with `stirrup-usage.json` when token counts matter. The proxy does not limit the number of requests or the spend; set a limit on the provider key. Streaming and providers without an OpenAI-compatible API need changes to the example.

`python3 scripts/check_model_proxy.py --image assetopsbench/agent:stirrup --stirrup` checks this setup in Docker with an invented provider and key.

## Reply length

`max_tokens` limits each model reply and defaults to 8,192. Many providers count reasoning tokens toward it. A reply that reaches the limit ends the run with `OutputTokenLimitError`, so raise it for reasoning models or tasks that write long programs, for example `--ak max_tokens=32000`. Keep it within the provider's own output limit, which some providers enforce by rejecting the request, and below `context_window_tokens`.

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
