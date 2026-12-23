# Authoring a Harbor scenario

Use Python 3.12 and the Harbor version pinned in `runtime/requirements-host.txt`. Keep the question, reference policy and runtime release version traceable. Build in a task repository, not this runtime checkout. The [example tasks](../../examples/tasks/README.md) are complete packages you can copy. They add a field level and an `authoring/` folder, as in Terminal-Bench-Science; both are optional.

```text
tasks/<family>/<task-name>/
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   └── docker-compose.yaml  # only when services are needed
├── solution/solve.sh
├── tests/
│   ├── Dockerfile
│   └── test.sh
└── README.md               # provenance and human review notes
```

## Specify the work

The instruction states the objective, available inputs, output paths/formats, units, relevant time/asset scope, permitted actions and resource limits. State conventions that admit several reasonable interpretations. Allow alternative correct methods. Do not explain hidden answers or prescribe an unnecessary reference tool sequence.

Use metadata like this in `task.toml`, replacing the example values with the approved scope:

```toml
schema_version = "1.4"
artifacts = ["/app/output"]

[metadata]
access = "public"
approval_issue = 123
owner = "contributor-account"
task_family = "Maintenance and work-order analytics"
asset_classes = ["chiller"]
capabilities = ["record-selection", "aggregation", "evidence-verification"]
data_provenance = "Public source URL, revision and license; or synthetic generator description"

[agent]
timeout_sec = 600

[environment]
cpus = 2
memory_mb = 4096
build_timeout_sec = 600

[verifier]
environment_mode = "separate"
timeout_sec = 120

[verifier.environment]
network_mode = "no-network"
cpus = 1
memory_mb = 1024
```

Metadata does not itself prove public release rights or measured capability. The validator compares `approval_issue` with the maintainer's selected proposal.

For the primary task family, use the industrial objective: data access/integration, maintenance/work-order analytics, failure knowledge/sensor reasoning, condition monitoring/diagnosis, prognostics/degradation, maintenance decisions/actions, or cross-domain workflows. Asset classes are a separate dimension. Coding, file transfer, writes, response control and verification are overlapping demands; do not classify them solely by MCP server name. An ambiguous objective remains a review question rather than a forced capability label.

## Isolate grading

The agent image contains inputs and tools only. Keep reference programs, keys and verifier dependencies out of `environment/`; do not mount them into agent or code-execution services. Build the verifier from `tests/`, preinstall its dependencies and copy its checks into `/tests/`. Create artifact parent directories in that image. Declare only the artifact paths grading needs at the top level of `task.toml`. Never collect grader/log/system paths such as `/logs/verifier`, `/tests` or `/usr`. References and grading executables must not live under any declared output path. Named Compose volumes must be project-scoped local volumes: no host-bind driver options, external drivers, reused names or external networks in this lane. Start Compose files from the [isolation topology](../../runtime/isolation/compose.yaml), keep build contexts inside `environment/` and build the verifier from `tests/Dockerfile` alone. Host variables are not passed to the task, so give each Compose variable a disposable literal value or default.

Use a fresh separate verifier. Code submitted by an agent is untrusted even there: if grading executes it, run it in a further constrained process/container without access to reference files or credentials. Compare results in the trusted verifier afterward. A separate container alone does not isolate code from reference files inside that same container.

Tests write Harbor's reward file under `/logs/verifier/`; choose one documented binary `reward` for the mechanical gate. Diagnostic scores and progress evidence are separate. Missing output must fail, and an infrastructure error must not be silently converted into a task failure.

## MCP services and state

Use task-owned sidecars with health checks and pinned dependencies. A customer service can expose the same MCP interface without changes to a central plugin registry. Agents and code execution must not receive CouchDB credentials, direct database-network access, Docker sockets, privileged containers or host data mounts. Test this isolation through execution, not just filenames.

For a required write, reset the task's initial state and verify the persisted change independently. Also check that unrelated state was not changed. For file exchange, check source, bytes/rows, schema, destination and consumption by the next stage. For code execution, verify the specified input was actually used and the submitted program produces correct results on valid held-out inputs where appropriate. Pin service/data revisions and specify teardown; tasks must not depend on another trial's state.

## Capability and progress evidence

In the human-facing README, map each demand to an observable artifact/state assertion and its denominator. Example: eligible required transfers → destination files with matching content and successful downstream consumption. Mere tool invocation is not completion. Record unknown/not-observable separately from incorrect. Process requirements may gate strict success only when they are part of the actual task contract; otherwise keep them diagnostic.

Validate the oracle, no-op, multiple valid solutions and deliberate wrong/incomplete outputs. Include controls for incorrect asset/time scope, wrong units, unsupported claims, partial writes and corrupted transfers when applicable. Evaluate verifier false acceptance and false rejection rather than treating oracle success as sufficient proof.
