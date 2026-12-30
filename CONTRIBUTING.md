# Contributing

Read [README.md](README.md), the [documentation index](docs/README.md) and [the Harbor runtime guide](docs/harbor-runtime.md) for the current Harbor runtime workflow. Use Python 3.12 and locked dependencies; keep scientific and optional-agent dependencies isolated.

Pull requests should explain the concrete behavior changed, relevant validation and remaining limitations. Preserve existing scenario/data files. Runtime changes must not include task banks, datasets, checkpoints, trajectory dumps, credentials or unpublished research.

Keep domain code under `src/servers` and data-loading code under `src/couchdb`. Task owners supply standard Harbor packages and independent verifiers; do not introduce another runner, provider registry or central customer-server plugin registry.

Run the [staged release, data and environment checks](docs/secret-scanning.md#repository-configuration) and the [runtime tests](docs/harbor-runtime.md#verify-the-runtime) relevant to your changes. Sign off your commits with `git commit -s` (DCO). The project license, security policy and secret scanning still apply.

For new industrial task proposals, use the [scenario contribution workflow](docs/scenario-contributions/README.md). Task packages remain separate from runtime PRs. The only exception is [`examples/tasks/`](examples/tasks/README.md), a small set of example tasks with generated data and public answers. It is not a place to submit new tasks.
