# Offline TSFM image: weights, validation and performance

This guide covers the optional image that carries pinned model weights, and the checks a model must pass before the image may advertise it. The existing images are unchanged. Cards are described in [the catalogue guide](tsfm-model-catalogue.md).

> **Verification status.** On 24 December 2026, `core-cpu` and `full-cpu` were built and ran their functional pre-flight offline on linux/arm64. No timings are published, because no benchmark has run on a quiet machine. `optional-gpu` has a package lock but has never run on a GPU. `source-adapters` and `operator-provided` have not been built. Run Python commands from the repository root with `PYTHONPATH=src:.`.

## Files

| File in `runtime/tsfm/` | Purpose |
| --- | --- |
| `provisioning.json` | Which cards each profile includes, and which licences it accepts |
| `provisioning.lock.json` | Files, sizes and hashes of every pinned revision |
| `provision_models.py` | Plan, lock, download, inventory, and the catalogue of a profile |
| `verify_inventory.py` | Compares the inventory with the files on disk |
| `Dockerfile.extended`, `requirements.extended*` | Isolated runtime for packages that conflict with the scientific image |
| `Dockerfile.preloaded`, `requirements.preloaded.*` | Server image with weights, plus pmdarima for AutoARIMA |
| `preflight.py`, `benchmark.py`, `reports.py` | Functional checks, timing, and release decisions |
| `release_policy.json` | Timeouts, repetitions, budgets, gates and waivers |

The catalogue is the only place that defines a model. The policy selects cards from it.

## Correction to a pinned package

[`substrate/sktime_fixes.py`](../src/servers/tsfm/substrate/sktime_fixes.py) corrects `PyODDetector` in sktime 1.2.0, which returns the label 1 for each anomaly instead of its position, without an error. Remove it once sktime fixes it.

## Profiles

| Profile | Runtime | Contents | Hardware | Largest model | All weights |
| --- | --- | --- | --- | --- | --- |
| `core-cpu` | scientific | Seven small zero-shot cards, the classical estimators and AutoARIMA | CPU | 200 MB | 0.28 GB |
| `full-cpu` | extended | Permissive CPU models | CPU | 950 MB | 5.1 GB |
| `optional-gpu` | extended, CUDA build | `full-cpu`, larger models and those whose publisher asks for a GPU | CPU, GPU | no limit | 7.5 GB |
| `source-adapters` | extended plus source packages | `full-cpu` and Time-RCD | CPU | 950 MB | 5.5 GB |
| `operator-provided` | the operator's own | Adds conditional and non-commercial models, after `--accept-license ID` | CPU, GPU | no limit | depends |

Inference speed is the reason for the hardware and size rules (`hardware` and `max_weights_mb` in `provisioning.json`). A model outside them is left out of the image, with the reason in the plan, and keeps its catalogue card. The limits follow file size, which is only a proxy: set them again from the benchmark.

Sizes are the sums of the published file sizes in the lock, not a measured image size.

The extended runtime exists because granite-tsfm needs a Torch version below the one in the scientific lock. Its lock is for Linux/arm64 on a CPU. `requirements.extended-cuda.hashed.txt` is the same set for Linux/x86-64 with CUDA 12.8. A CPU image for x86-64 needs its own lock, made with the command in the lock's header.

## Plan and lock

```sh
# Executed: reads three JSON files; no download, no model import.
python -m runtime.tsfm.provision_models plan --profile core-cpu

# Executed: reads public Hugging Face metadata and writes the lock; no weights.
python -m runtime.tsfm.provision_models lock
```

## Build

```sh
docker build -t assetopsbench/runtime:tsfm runtime/tsfm
docker build -f runtime/tsfm/Dockerfile.preloaded --build-arg PROFILE=core-cpu \
  -t assetopsbench/server:tsfm-core-cpu .

# The extended runtime, then the larger profile.
docker build -f runtime/tsfm/Dockerfile.extended -t assetopsbench/runtime:tsfm-extended runtime/tsfm
docker build -f runtime/tsfm/Dockerfile.preloaded --build-arg PROFILE=full-cpu \
  --build-arg BASE_IMAGE=assetopsbench/runtime:tsfm-extended -t assetopsbench/server:tsfm-full-cpu .
```

### GPU image

Build it on an x86-64 machine. On an Apple silicon Mac, all packages install and `pip check` passes, but the smoke test then crashes in the emulator when it imports PyArrow, so the image has not been completed anywhere yet. `TSFM_DEVICE` puts every pretrained model on the GPU, whatever its card says; without it, most models stay on the CPU.

```sh
# Not completed: see above.
docker build --platform linux/amd64 -f runtime/tsfm/Dockerfile.extended \
  --build-arg LOCK=requirements.extended-cuda.hashed.txt \
  -t assetopsbench/runtime:tsfm-extended-cuda runtime/tsfm
# Not executed.
docker build --platform linux/amd64 -f runtime/tsfm/Dockerfile.preloaded --build-arg PROFILE=optional-gpu \
  --build-arg BASE_IMAGE=assetopsbench/runtime:tsfm-extended-cuda -t assetopsbench/server:tsfm-gpu .
# Not executed. Needs an NVIDIA GPU, a driver for CUDA 12.8 and the NVIDIA container toolkit.
docker run --rm -it --gpus all --network none -e TSFM_DEVICE=cuda -v "$PWD/reports:/reports" \
  assetopsbench/server:tsfm-gpu bash
```

Then follow the release workflow below in that shell.

For `source-adapters`, build the extended image with `--build-arg SOURCE_ADAPTERS="time-rcd"`.

The build downloads each file at its pinned revision, checks it against the lock, and writes `/opt/tsfm/inventory.json` with a SHA-256 for each file. Revisions of one repository share identical files. The weights are read-only, no token is used, and gated repositories are refused. The final image sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`. A card then loads the local snapshot of its exact revision, and a missing one is an error.

Mount the root filesystem read-only in trials, as the [isolation Compose file](../runtime/isolation/compose.yaml) does. File modes alone do not stop a root process. Task data and private resources stay outside the image.

### External weights

Use this for restricted licences, site models and later fine-tuned checkpoints.

1. Mount the directory read-only in the TSFM service, and set `TSFM_WEIGHT_ROOTS` to it for both the loader and the server.
2. In a custom catalogue, set the adapter's path parameter to the absolute path and leave `checkpoint` out.

Such a card has no pinned revision, so the static check warns and the checkpoint stage cannot vouch for it. For a public but restricted model, prefer a Hugging Face cache on the volume. This command verifies it against the lock and writes an inventory without a download:

```sh
# Not executed.
python -m runtime.tsfm.provision_models inventory --profile operator-provided \
  --accept-license cc-by-nc-4.0 --hf-home /mnt/models --inventory /mnt/models/inventory.json
```

Then set `HF_HOME` and `TSFM_MODEL_INVENTORY` on the server.

## Release workflow

Run this once per image, on the hardware that will serve the trials. It is not part of a trial, and its time is not charged to an agent.

1. Build the image from a committed catalogue, policy and lock. Note its digest.
2. Write the catalogue of the profile, with experimental cards included.
3. Run the static pre-flight.
4. Run the functional pre-flight.
5. Run the full benchmark.
6. Decide eligibility.
7. Write the released catalogue, in which only eligible models are active, and the operational metadata.
8. Load that catalogue with `--model-catalog` for every agent, and archive the reports and the provenance record.

```sh
# Not executed. Start a shell in the image, without network:
docker run --rm -it --network none -e AOB_IMAGE_DIGEST="sha256:..." -v "$PWD/reports:/reports" \
  assetopsbench/server:tsfm-core-cpu bash

# Steps 3 to 7, inside it:
C=/opt/tsfm/model_catalog.json; I=/opt/tsfm/inventory.json
python -m runtime.tsfm.verify_inventory
python -m runtime.tsfm.preflight --suite static --status active,experimental --out /reports/static
python -m runtime.tsfm.preflight --suite functional --status active,experimental --out /reports
python -m runtime.tsfm.benchmark --suite full --status active,experimental --out /reports
python -m runtime.tsfm.reports eligibility --catalog $C --inventory $I \
  --preflight /reports/preflight.json --benchmark /reports/benchmark.json --out /reports/eligibility.json
python -m runtime.tsfm.provision_models catalog --catalog $C --profile core-cpu \
  --eligibility /reports/eligibility.json --out /reports/model_catalog.json
python -m runtime.tsfm.reports export --benchmark /reports/benchmark.json \
  --eligibility /reports/eligibility.json --out /reports/operational.json
```

`--model`, `--family` and `--task` narrow a run. `--suite smoke` is a quick check with one run per task and never enough for a release.

### What the pre-flight checks

| Stage | Question |
| --- | --- |
| `inventory` | Do the files match their checksums, and is the environment offline and free of tokens? |
| `static` | Are weights, runtime, licence and training settings consistent? No model import. |
| `catalog` | Do the discovery tools list exactly the active cards? |
| `checkpoint` | Are the values in the loaded model the values in the pinned file? A random or substituted model fails. |
| `mcp` | Does each advertised task run through an MCP client session, with a valid length, finite values, correct timestamps, the stated regime, no optimizer in a zero-shot run and no network attempt? |
| `quality` | Is the output better than a trivial answer on easy synthetic data? |

The MCP session is in memory: it uses the real protocol and tools, not HTTP. `check_server.py` covers the HTTP transport. A forecasting card runs five cases: standard, full horizon, short history, missing values and an extra column. A detector runs three, and tabular tasks one. For missing values, a clear refusal also passes.

Quality is separate from function and from task grading. Negative controls are expected to fail it.

### What the benchmark measures

Each model, task and workload (`small`, `medium`, `large`) runs in its own process. Times use a monotonic clock, for these phases: `process_start`, `import`, `construct`, `preprocess`, `fit_and_load`, `first_inference`, `warm_inference`, `postprocess`, `backtest`, `mcp_first_call` and `mcp_call`. sktime wrappers read their weights inside `fit()`, so loading cannot be separated from fitting. For a fine-tuning card, `fit_and_load` is the training time. `mcp_first_call` runs after the direct phases in the same process, so a cached model can make it warm; use `process_start`, `import`, `construct`, `fit_and_load` and `first_inference` for the cold cost.

Reports give count, minimum, median, mean, maximum and standard deviation, and P95 from 20 samples. Each row also has the load average when its job started, because other work on the machine distorts timings. Memory is the peak of the worker process, including Python and the packages.

### Reports and statuses

Each run writes JSON, CSV and Markdown, updated after every row, so an interrupted run keeps its results.

| Status | Meaning | Blocks a release |
| --- | --- | --- |
| `PASS` | Ran and passed | No |
| `WARN` | Ran, with something to read | No |
| `FAIL` | Invalid output, crash, wrong weights, training or network attempt | Yes |
| `TIMEOUT` | Stopped at the limit | Yes |
| `UNSUPPORTED` | No tool executes this task | Yes, if the card advertises it |
| `SKIPPED` | Not run because an earlier stage failed | Yes |
| `UNTESTED` | No evidence | Yes |

`release_ready` is true when every active card is eligible. A `FAIL` in quality blocks too, unless `gates.waivers` names the model and task with a reason. A functional failure cannot be waived. A slow model that works gets a warning against `budgets`. Set `over_budget` to `block` to enforce them.

### Timeouts and budgets

The default limit is 180 seconds per job, doubled for missing values and full horizon, and multiplied for large and full benchmark runs. Set a limit per model family under `timeouts_seconds.family`, or use `--timeout`. A timeout ends that model's whole process group and the run continues. The budgets are placeholders. Set them from your own measurements.

### After a change

Eligibility accepts several reports. A row counts only if it tested the current card on the current package versions, so rerun the affected models and pass the old and new files together. Changing the catalogue file also needs a new `catalog` row, which every pre-flight run except `static` writes. New packages invalidate everything.

## Performance information for agents

`reports export` writes measured latency range, memory, hardware, context, horizon and channels per eligible model. Set `TSFM_OPERATIONAL_METADATA` to that file, and `describe_models` returns it as `operational`. It is off by default. The server passes on a fixed list of fields, only while the card's revision matches, and adds no ranking or advice. Quality results are never exported. Use the same file for every agent in a comparison.

## Adopt it in an existing Harbor task bank

Nothing in this repository changes a task package. The owner of a bank can adopt this step by step:

1. Keep each task's current catalogue. Bare-list files still load.
2. Point a copy of one task at the preloaded image by digest. Compare tool lists, discovery output and reference results with the original.
3. To use a shared catalogue, set `AOB_MODEL_CATALOG` in the service that seeds CouchDB, or replace the task's resource. Replacing it changes the task's resource hashes, so update its integrity records and rerun its reference solution and verifier.
4. Record the catalogue SHA-256, inventory checksum and image digest with the results. Do not compare runs across different values.
5. Check that graders do not depend on the old card list or on `ttm_96_28` fine-tuning.

The MCP tools keep their names and arguments, so agents connect as before: Claude Code, Codex and Gemini CLI through native MCP, and Terminus-2 through a terminal MCP client. No gateway or separate runner is required.

## Troubleshooting

| Message | Cause and fix |
| --- | --- |
| `model catalogue ... rejected` | The file has the listed problems. Nothing was written to CouchDB. |
| `weights ... are not in the inventory` | The image lacks that revision. Use a smaller catalogue, or build a profile that has it. |
| `needs the 'extended' runtime` | Use the extended base image, or leave the model out. |
| `model '...' is pinned to ...` | A recipe asked for another revision. Use that revision's own card. |
| `is an embedding, not an estimator` | Move it from `estimator` to `transforms`. |
| `not in provisioning.lock.json` | Run the `lock` command after changing the catalogue. |
| `does not match the lock` | A download was damaged, or the wrong revision is in the cache. Delete that snapshot and retry. |
| `unintended training` | The card's parameters make the wrapper fine-tune. |
| `tried to reach the network` | A wrapper ignored the local path. Do not release the model. |

[Catalogue guide](tsfm-model-catalogue.md) · [Run with Harbor](harbor-runtime.md) · [Documentation index](README.md)
