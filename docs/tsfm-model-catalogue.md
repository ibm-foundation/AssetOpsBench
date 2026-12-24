# TSFM model catalogue

The TSFM server finds models through one catalogue of cards. The public catalogue is [`model_catalog.json`](../src/couchdb/scenarios_data/shared/tsfm/model_catalog.json), its format is [`model_catalog.schema.json`](../src/couchdb/scenarios_data/shared/tsfm/model_catalog.schema.json), and [`tsfm_catalog.py`](../src/couchdb/tsfm_catalog.py) enforces it. To put model weights in an image and to test them, see [the offline image guide](tsfm-offline-image.md).

> **Verification status.** The cards were written from public repositories, configuration files and licences on 22 December 2026. The 55 models of the `full-cpu` image have passed a functional pre-flight on an arm64 CPU, see [the offline image](tsfm-offline-image.md). The others have not been run, and no timing has been released. Commands below were **not executed** when this page was written unless it says so.

## Three parts with separate versions

| Part | Where | Version | Change it when |
| --- | --- | --- | --- |
| A. Catalogue and capabilities | `model_catalog.json` | `catalog_version`, and `version` on each card | a model, parameter or description changes |
| B. Runtime image: packages, adapters, weights | `runtime/tsfm/` | image digest and inventory checksum | weights, packages or adapter code change |
| C. The catalogue one run uses | a file the operator selects | its SHA-256, recorded at load time | a benchmark or site wants another selection |

Changing A or C needs no image rebuild while the weights, packages and adapters it names are already in B.

## What a card says

- **Identity**: `model_id` is permanent. Never reuse one for other weights. `version` rises with any change.
- **Weights**: `checkpoint` holds the Hugging Face repository and a full commit hash. Branch names can move, so `ref` is only informative.
- **Execution**: `sktime_class` names an adapter from [`tsfm_adapters.py`](../src/couchdb/tsfm_adapters.py), and `params` holds data for its constructor. The catalogue cannot add an adapter, import code, enable remote code or carry a credential. Operators can allow further classes with `TSFM_EXTRA_ESTIMATOR_CLASSES`.
- **`training_regime`**: what `fit()` does. It is mandatory for runnable cards because wrappers differ: sktime's TinyTimeMixer wrapper fine-tunes unless `fit_strategy` is `zero-shot`.
- **`capabilities`**: what the published model can do. `through_mcp` says which part of that the tools expose. `run_recipe` forecasts one target and passes no covariates, so a multivariate model still runs on one channel.
- **`runtime.profile`**: `scientific` (the existing image), `preloaded` (that image plus the few packages `Dockerfile.preloaded` adds), `extended` (an isolated image), `source_adapters` (extended plus packages installed from a source commit) or `operator` (packages this repository does not provide).
- **`license.class`**: `permissive`, `conditional`, `non_commercial` or `unverified`. Read the linked licence; the class is a summary, not advice.

A null length means that the publisher states none. A missing `missing_values` or `parameters` field means that it could not be confirmed.

### Status and availability

`status` controls discovery: tools list `active` cards by default. `availability` explains why a card has its status.

| `availability` | Meaning |
| --- | --- |
| `provisionable` | The scientific runtime has the adapter and packages. |
| `requires_runtime` | Needs the extended image or another package set. |
| `requires_adapter` | No safe adapter exists. Used in `candidates`, which are never loaded. |
| `experimental` | Should run on the scientific runtime, but compatibility is unverified. |
| `restricted` | The licence limits use. Never provisioned by default. |
| `deprecated` | Kept for old results only. |
| `classical` | A statistical or machine-learning estimator without pretrained weights. |
| `negative_control` | Deliberately useless, to show that a check can fail. |

In the public catalogue, `active` cards target the scientific runtime, carry a permissive licence and pin their weights. Everything else is `experimental` until an operator has validated it.

### Coverage

| Family | Cards | Runtime | Status |
| --- | --- | --- | --- |
| Granite TinyTimeMixer R1, R2 | 14, plus the `ttm_96_28` alias | scientific | active |
| Granite TinyTimeMixer R3 | 4 | scientific | experimental |
| Chronos T5, Chronos-Bolt | 8 | scientific | active |
| TimesFM 2.5 | 1 | scientific | active |
| Chronos-2, Chronos-3, FlowState r1.1, PatchTST-FM r2, Toto 2.0, TiRex-2 | 11 | extended | experimental |
| TSPulse r1: anomaly, block embedding, hybrid embedding | 3 | extended | experimental |
| MantisV2 embedding | 1 | extended | experimental |
| Time-RCD univariate | 1 | source adapters | experimental |
| Timestral, Saturn | 4 | source adapters | experimental, restricted licence |
| Moirai 1.0, 1.1, 2.0 | 5 | operator | experimental, non-commercial licence |
| Naive, Theta, Hampel, SubLOF, isolation forest, scikit-learn estimators | 13 active | scientific | active |
| AutoARIMA | 1 | preloaded | active in the preloaded images, experimental elsewhere |

`candidates` in the catalogue lists the models that were assessed but cannot run, with the reason: TSPulse imputation and similarity search, Time-RCD multivariate, NVIDIA Kumo-Anomaly, FISHER, Zeus, Sundial, MOMENT, TimeMoE, TimesFM 3.0, the Granite ensemble and Chronos-3 large. No MCP tool returns imputed values or ranks similar series, so no card claims those tasks.

**Embeddings.** TSPulse, MantisV2 and Saturn cards with `usage_modes: ["embedding_transform"]` turn a series into features. Put them in a tabular recipe's `transforms` and choose a downstream estimator. Saturn describes the state of a physical system. It does not name faults.

```json
{"task": "tsfm_classification",
 "transforms": [{"model_id": "mantis_v2_embedding"}],
 "estimator": {"model_id": "logistic_regression"}}
```

## Use another catalogue

The loader takes exactly one catalogue, in this order:

1. `--model-catalog FILE`
2. `AOB_MODEL_CATALOG`
3. the `model_catalog` entry of the selected manifest
4. the bundled public catalogue, when that entry is `"default"`

```sh
# Not executed. Needs a disposable CouchDB.
uv run python -m couchdb.init_data 3 --reset --model-catalog /path/to/catalogue.json \
  --model-inventory /path/to/inventory.json --provenance-out /path/to/provenance.json
```

- The file replaces the whole catalogue. Nothing is merged, and other collections load as before.
- The file is validated before the first database call. Every problem is listed, and nothing is dropped or written if there is one. A bad or missing override never falls back to the next source.
- Only local files are accepted.
- `AOB_MODEL_CATALOG` applies only to manifests that load a model catalogue, so it can be set for a whole run without adding TSFM data to unrelated scenarios. `--model-catalog` always applies.
- With `--model-inventory` or `TSFM_MODEL_INVENTORY`, each active model must be provisioned.
- `--provenance-out` or `AOB_CATALOG_PROVENANCE` records the catalogue version, SHA-256 and origin, the inventory checksum, and the image digest from `AOB_IMAGE_DIGEST`. It is written to a file for the operator, not to CouchDB.

Give every agent in a comparison the same catalogue file, inventory and operational metadata. An agent can edit cards in its own trial database. It never has the source file.

[`model_catalog.example.json`](../src/couchdb/scenarios_data/shared/tsfm/model_catalog.example.json) is a small synthetic example. To check a file without a database (this command was executed on the bundled catalogue):

```sh
cd src && python3 -c "from couchdb import tsfm_catalog as t; c = t.validate(t.read('/path/to/catalogue.json')); print(len(c.models), c.sha256)"
```

### Which changes need a new image

| Change | New image? |
| --- | --- |
| Choose fewer models, change status, wording, tags or non-weight parameters | No |
| Point a card at another provisioned revision | No |
| Add an estimator that is already on the allowlist | No |
| New weights, or a new revision | Yes, or an external volume |
| New package version, new adapter code, new entry in the allowlist | Yes |

A changed card has to pass the pre-flight again, even if the image is the same.

## Add a foundation model

1. Confirm the repository, commit, licence, context, horizon and input rules from the publisher. Leave unknown fields out.
2. Find an adapter in `tsfm_adapters.py`. If there is none, add one as described below, or record a `candidates` entry with the reason.
3. Add the card with `status: "experimental"`, and raise `catalog_version`.
4. Refresh the lock with `provision_models lock`, which reads public metadata only.
5. Run the [release workflow](tsfm-offline-image.md#release-workflow) before making the card active.

Keep benchmark scores, tuning advice, private paths and answers out of cards. Agents read every field.

## Add an adapter

1. Prefer a class that sktime already ships. Otherwise add one in [`src/servers/tsfm/adapters/`](../src/servers/tsfm/adapters/) that follows sktime's forecaster or detector interface. An embedding needs `fit` and `transform` on `(instances, channels, time)`.
2. Import the model package inside the method that loads it. Accept a local path. Declare packages in `python_dependencies`. Do not train, download or fall back to another model.
3. Register it in `CHECKPOINT_ADAPTERS` with the parameter that takes the weights.
4. Test it with a stand-in package, as in [`test_offline_catalogue.py`](../src/servers/tsfm/tests/test_offline_catalogue.py).
5. If its packages conflict with the scientific image, add them to the extended runtime. Do not upgrade the shared lock for one model.

## Fine-tuned checkpoints

A trial can save a fine-tuned model with `save_to`, and register it with `register_finetuned`. The new card lives in that trial's database and its files in the trial's shared volume. The card records its parent model, the parent's pinned revision and a checksum of the files. Registration refuses paths outside `TSFM_DATA_ROOTS`, `..`, links that lead out, and the id of a public model. Shared weights and the public catalogue are never written.

To offer such a checkpoint to later trials, treat it as a new model: put it on a read-only volume, write a card for it, and release it like any other.

## Reproduce earlier results

The catalogue before schema 1.0 was a bare list, and such files still load unchanged. Its single card, `ttm_96_28`, had three problems: it stated a context of 96 and a horizon of 28 while its repository's main branch is 512 and 96, it pinned no revision, and it left out `fit_strategy`, so the wrapper fine-tuned on every fit. The id is kept with corrected metadata and zero-shot behaviour. To repeat a result made with the old card, take the old file from the release that produced it and pass it with `--model-catalog`.

[Offline image](tsfm-offline-image.md) · [Run with Harbor](harbor-runtime.md) · [MCP tools](mcp-servers.md#tsfm--39-tools)
