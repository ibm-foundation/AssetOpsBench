# Offline TSFM image

This guide covers the optional image that carries pinned model weights. The existing images are unchanged. Cards are described in [the catalogue guide](tsfm-model-catalogue.md).

> **Verification status.** On 24 December 2026, `core-cpu` and `full-cpu` were built on linux/arm64, and all their models ran offline. The checks and timings are a separate change. `optional-gpu` has a package lock but has never run on a GPU. `source-adapters` and `operator-provided` have not been built. Run Python commands from the repository root with `PYTHONPATH=src:.`.

## Files

| File in `runtime/tsfm/` | Purpose |
| --- | --- |
| `provisioning.json` | Which cards each profile includes, and which licences it accepts |
| `provisioning.lock.json` | Files, sizes and hashes of every pinned revision |
| `provision_models.py` | Plan, lock, download, inventory, and the catalogue of a profile |
| `verify_inventory.py` | Compares the inventory with the files on disk |
| `Dockerfile.extended`, `requirements.extended*` | Isolated runtime for packages that conflict with the scientific image |
| `Dockerfile.preloaded`, `requirements.preloaded.*` | Server image with weights, plus pmdarima for AutoARIMA |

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

Inference speed is the reason for the hardware and size rules (`hardware` and `max_weights_mb` in `provisioning.json`). A model outside them is left out of the image, with the reason in the plan, and keeps its catalogue card. The limits follow file size, which is only a proxy: set them again from timings on your hardware.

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

For `source-adapters`, build the extended image with `--build-arg SOURCE_ADAPTERS="time-rcd"`.

The build downloads each file at its pinned revision, checks it against the lock, and writes `/opt/tsfm/inventory.json` with a SHA-256 for each file. Revisions of one repository share identical files. The weights are read-only, no token is used, and gated repositories are refused. The final image sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`. A card then loads the local snapshot of its exact revision, and a missing one is an error.

Mount the root filesystem read-only in trials, as the [isolation Compose file](../runtime/isolation/compose.yaml) does. File modes alone do not stop a root process. Task data and private resources stay outside the image.

### External weights

Use this for restricted licences, site models and later fine-tuned checkpoints.

1. Mount the directory read-only in the TSFM service, and set `TSFM_WEIGHT_ROOTS` to it for both the loader and the server.
2. In a custom catalogue, set the adapter's path parameter to the absolute path and leave `checkpoint` out.

Such a card has no pinned revision, so nothing verifies its weights. For a public but restricted model, prefer a Hugging Face cache on the volume. This command verifies it against the lock and writes an inventory without a download:

```sh
# Not executed.
python -m runtime.tsfm.provision_models inventory --profile operator-provided \
  --accept-license cc-by-nc-4.0 --hf-home /mnt/models --inventory /mnt/models/inventory.json
```

Then set `HF_HOME` and `TSFM_MODEL_INVENTORY` on the server.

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

[Catalogue guide](tsfm-model-catalogue.md) · [Run with Harbor](harbor-runtime.md) · [Documentation index](README.md)
