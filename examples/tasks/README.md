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

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Docker, with Docker running.

**1. Get the code and install Harbor.**

```sh
git clone https://github.com/ibm-foundation/AssetOpsBench.git
cd AssetOpsBench
uv venv .venv-harbor --python 3.12
uv pip install --python .venv-harbor/bin/python -r runtime/requirements-host.txt
```

**2. Build the server image and the agent image.**

```sh
docker build -f runtime/base/Dockerfile -t assetopsbench/runtime:base .
docker build -f runtime/mcp_tool/Dockerfile -t assetopsbench/agent:mcp-tool .
```

`forecast-pump-energy` also needs the scientific server, which is a larger build:

```sh
docker build -t assetopsbench/runtime:tsfm runtime/tsfm
docker build -f runtime/tsfm/Dockerfile.server -t assetopsbench/server:tsfm .
```

**3. Check the setup with the reference solution.** This uses no model and should get reward 1.

```sh
.venv-harbor/bin/harbor run -p examples/tasks/maintenance/work-orders/count-work-orders -a oracle --jobs-dir logs/examples
```

**4. Run a real agent.** Set your model provider's API key in the shell, then replace `PROVIDER/MODEL` with a [LiteLLM model name](https://docs.litellm.ai/docs/providers). The provider may charge you for the run.

```sh
.venv-harbor/bin/harbor run -p examples/tasks/maintenance/work-orders/count-work-orders \
  -a terminus-2 -m PROVIDER/MODEL \
  --extra-instruction-path runtime/mcp_tool/environment-note.md --jobs-dir logs/examples
```

Terminus-2 works in a terminal and calls the MCP servers with [`mcp-tool`](../../docs/mcp-tool.md). The extra instruction tells it how. Terminus-2 calls the model from your machine, so your key does not enter the container.

To run another example, change the path after `-p`:

- `examples/tasks/maintenance/repair-planning/choose-weekend-repairs`
- `examples/tasks/condition-monitoring/energy-forecasting/forecast-pump-energy`

Harbor prints the reward and saves each run in `logs/examples/`. To browse the runs, use `.venv-harbor/bin/harbor view logs/examples`.

**Other agents.** The [Stirrup adapter](../../agents/stirrup_agent/README.md) needs its own agent image, so it does not run on these examples as they are. Its guide explains how to build the image and connect a model. Agents that run inside the container, such as Claude Code, need their program in the image and a network route to their model.

**Without Docker.** To see the data, run a task's `environment/seed/generate.py` with Python. To check the answers and graders, run `python3 examples/tasks/test_examples.py` (Python 3.11 or later).

## Make your own

Copy a task folder to your own task repository, then change the question, `generate.py`, the solution and the grader. Follow the [authoring guide](../../docs/scenario-contributions/authoring.md). If you change the MCP servers in `task.toml`, change the list in `environment/Dockerfile` too. In `task.toml`, replace `example = true` with your proposal's `approval_issue`, which the [validator](../../docs/scenario-contributions/validation.md) requires. Submit new tasks through the [contribution process](../../docs/scenario-contributions/README.md), not to this folder.
