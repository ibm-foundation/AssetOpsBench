# Example tasks

Three small, complete Harbor tasks that show how to connect an agent, the MCP servers, a database and a grader. Copy one to start your own.

**These are only examples, not benchmark tasks.** Their answers are public, so do not report results on them as AssetOpsBench scores. All questions and data were made up for this folder. The data comes from a short script with a fixed seed in each task, so no data files are stored here.

| Task | Domain / field | Servers | Shows |
| --- | --- | --- | --- |
| [count-work-orders](maintenance/work-orders/count-work-orders/README.md) | maintenance / work-orders | `wo` | The smallest complete task |
| [choose-weekend-repairs](maintenance/repair-planning/choose-weekend-repairs/README.md) | maintenance / repair-planning | `iot`, `wo` | Joining two servers to make a decision |
| [forecast-pump-energy](condition-monitoring/energy-forecasting/forecast-pump-energy/README.md) | condition-monitoring / energy-forecasting | `iot`, `tsfm` | Paging, file exchange and a forecast |

## Layout

The folders follow [Terminal-Bench-Science](https://github.com/harbor-framework/terminal-bench-science):

```text
examples/tasks/<domain>/<field>/<task-name>/
├── instruction.md   # the question the agent sees
├── task.toml        # description, limits, MCP servers and the files to grade
├── README.md        # summary table, then Difficulty, Reference solution and Verification
├── environment/     # the agent's image, the services, and seed/generate.py, which makes the data
├── solution/        # the reference solution; it uses only the MCP tools, like an agent
├── tests/           # the grader; it runs in a separate container with no network
└── authoring/       # where the data and ideas came from; never copied into a container
```

Some things differ because these are AssetOpsBench examples:

- The agent has no internet access. It reaches only the MCP servers, as in the [isolation topology](../../runtime/isolation/compose.yaml).
- `[metadata]` also has the fields from the [authoring guide](../../docs/scenario-contributions/authoring.md), such as `asset_classes` and `data_provenance`. Author biography and time-estimate fields are left out.
- The time limits are 10 to 15 minutes, not 8 hours, and the instructions do not repeat them.
- There is no training-data canary or published dataset list, because these tasks are not used for scoring.

## Run one

From the repository root, with Docker running and [Harbor installed](../../docs/harbor-runtime.md#install):

```sh
docker build -f runtime/base/Dockerfile -t assetopsbench/runtime:base .
.venv-harbor/bin/harbor run -p examples/tasks/maintenance/work-orders/count-work-orders -a oracle --jobs-dir /tmp/aob-examples
```

`oracle` runs the reference solution and should get reward 1. `nop` does nothing and should get 0. Neither uses a model.

`forecast-pump-energy` also needs the scientific server:

```sh
docker build -t assetopsbench/runtime:tsfm runtime/tsfm
docker build -f runtime/tsfm/Dockerfile.server -t assetopsbench/server:tsfm .
```

An agent that installs itself or calls a model from inside the container needs its own image and network rule. The examples have been tested only with `oracle` and `nop`, not with a model.

To see the data, run a task's `environment/seed/generate.py` with Python. To check the answers and graders without Docker, run `python3 examples/tasks/test_examples.py`.

## Make your own

Copy a task folder to your own task repository, then change the question, `generate.py`, the solution and the grader. Follow the [authoring guide](../../docs/scenario-contributions/authoring.md). In `task.toml`, replace `example = true` with your proposal's `approval_issue`, which the [validator](../../docs/scenario-contributions/validation.md) requires. Submit new tasks through the [contribution process](../../docs/scenario-contributions/README.md), not to this folder.
