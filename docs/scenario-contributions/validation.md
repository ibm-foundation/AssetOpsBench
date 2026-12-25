# Harbor validation pipeline

Two workflows are proposed on this branch:

- **Scenario contribution checks** runs the infrastructure's synthetic unit tests and TOML parsing on ordinary PRs with a read-only token and no repository secrets. It does not fetch or execute contributed task packages.
- **Harbor scenario validation** requires explicit maintainer approval on a PR. The maintainer reviews a public task commit, then applies `scenario-validation-approved` to the validation-request PR. The request supplies its repository, full SHA, `tasks/<family>/<name>` path and an open proposal issue labeled `proposal-approved` in this repository.

The manual workflow confirms through GitHub's unauthenticated public API that the task repository is public and the commit/proposal exist. It checks out that exact SHA without persisted credentials, enforces source-path containment, uses the immutable PR base commit's validation code, installs the pinned Harbor CLI, runs static/schema checks, then runs oracle three times and no-op once through native Harbor/Docker. Only native `<job>/<trial>/result.json` files are read; result-like files inside agent artifacts are ignored. Every expected trial must have matching task name/checksum and agent, separate-verifier mode, coherent completed timestamps, no infrastructure exception, and a binary `reward`: oracle 1, no-op 0. Task files are rehashed after each arm. The report retains the native task checksum, validator source hash and hashes of the consumed trial results. CLI exit status alone is insufficient. Correctly recorded rewards that violate the oracle/no-op controls produce `control-failed`, with both arms reported; malformed/missing results or execution exceptions are infrastructure failures, not agent performance scores.

The source gate also emits a structured summary when blocked: policy rejection is `blocked`, while API/network/setup failure is `failed`; neither is an agent performance score. No checkout outputs are emitted on rejection. Only the sanitized summary is uploaded. Task programs are arbitrary code: use GitHub-hosted ephemeral runners, never self-hosted machines carrying data or credentials. No provider secrets, write token, model trials, `pull_request_target`, privileged publishing job or automatic acceptance are configured. The fresh approval-label event is the maintainer's authorization to execute the pinned public task code. The request is fetched at the event's exact PR-head SHA and parsed only as data; source fields are strictly validated before checkout. A source saying `access = "public"` is not enough: repository visibility and human license review both matter.

## Request an approved validation run

Open a PR containing `.github/scenario-validation-request.toml` with only these public fields:

```toml
repository = "owner/public-task-repository"
sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
task_path = "tasks/family/task-name"
proposal = 123
```

This file is a source pointer, not a task package. Do not add source data, answers or trajectories. A maintainer checks the exact request PR head and referenced source, then applies `scenario-validation-approved`. The workflow listens only to that label event, not `opened` or `synchronize`; an author update requires removing and reapplying the label after review. Unrelated label events do not execute tasks. Use a dedicated request PR and close it after retaining review evidence; it need not be merged into the runtime repository. The workflow must already exist on the PR base before use. No validation request or label is created by this infrastructure change.

## Fork-contributor and reviewer approval

1. The contributor forks the runtime repository, creates a branch and adds only the public `.github/scenario-validation-request.toml` pointer. Open a PR to the maintainer-selected validation base; keep task packages in the separate public task repository. Do not change workflow or review-tool code in a validation-request PR.
2. The reviewer inspects the entire PR diff, fork repository, exact head SHA, referenced task SHA/path and approved proposal. The workflow reads the manifest from the fork at that head SHA, not from the upstream repository. A new contributor must not be asked to grant secrets or a write token.
3. GitHub may first require a maintainer to **Approve and run workflows** for a fork contributor. This is a separate platform gate from `proposal-approved` (scope) and `scenario-validation-approved` (execution). Inspect the full workflow diff before platform approval. Keep fork secrets and write-token access disabled; do not switch to `pull_request_target` to bypass this gate.
4. With the inspected proposal approved, the maintainer applies `scenario-validation-approved` to the request PR. If a platform approval hold exists, clear it explicitly. If the label did not create a run, remove and reapply it after the hold is resolved; do not reuse results from another head.
5. Check source summary identity (`request_repository`, `request_sha`, `proposal_repository`, source SHA/path), native controls and uploaded summaries. Match the reported request to the approved fork head. Changed heads require fresh inspection and a fresh label event, even when the old label remains attached.

An actual fork-head control is tracked by [proposal #859](https://github.com/ibm-foundation/AssetOpsBench/issues/859) and [unmerged test PR #860](https://github.com/ibm-foundation/AssetOpsBench/pull/860), targeting the workflow feature branch rather than main. The signed-in account also has maintainer access: this exercises fork checkout/API/artifact behavior and reviewer-label approval, but does not establish that a first-time account's platform approval hold was exercised.

## Local use

```sh
python3.12 -m venv /tmp/aob-scenario-review-env
/tmp/aob-scenario-review-env/bin/pip install -r runtime/requirements-host.txt PyYAML==6.0.2
/tmp/aob-scenario-review-env/bin/python scripts/scenario_review/validate.py /path/to/public/task --proposal 123
/tmp/aob-scenario-review-env/bin/python scripts/scenario_review/validate.py /path/to/public/task --proposal 123 --execute --jobs-dir /tmp/aob-scenario-jobs
```

`--execute` runs only native `oracle` and `nop`; it does not select a model. Harbor receives only basic system and Docker connection variables, never the rest of your shell environment or a local `.env.local`. Review untrusted packages first. Never execute a contributed task on a workstation carrying production credentials or restricted data merely because static checks passed.

The checker reads the native schema, checks source paths, required metadata, separate-verifier mode, declared artifacts and bounded CPU-only resources. It flags obvious grading-file leaks. Compose files may use only reviewed settings: other service options, host mounts, imports, external networks and privileges beyond Docker's defaults are rejected. Mounts, networks and build paths must be literal, because `${VAR}` is substituted after this check. The verifier cannot have its own Compose file, and multi-step tasks and prebuilt `docker_image` settings are not supported. These checks are not a sandbox or a complete secret/leakage proof. The reviewer must inspect build steps, services, network access, code execution and runtime behavior.

Contributed code executes only in PR cache scope, never through a default-branch manual dispatch. This avoids granting contributed code a writable default-branch cache context even with read-only repository permissions. Action implementations are pinned to immutable commits. Both execution arms share an 80-minute wall budget inside the 90-minute job; a timeout blocks validation and does not establish a task failure.

The standard CPU lane allows up to 4 CPUs / 16 GiB per declared environment, explicit timeouts up to 1800 seconds per agent/verifier phase and builds up to 1200 seconds. These are review-lane budgets, not universal task-quality requirements. GPU, larger or longer tasks need a separately approved execution environment; this workflow rejects them rather than silently upgrading resources. Native Harbor schema 1.4 uses `network_mode = "no-network"` for an offline verifier in the pinned version.

For an infrastructure-only smoke check, generate a disposable arithmetic task outside the checkout:

```sh
python3 scripts/scenario_review/make_smoke_task.py /tmp/aob-synthetic-smoke
/tmp/aob-scenario-review-env/bin/python scripts/scenario_review/validate.py /tmp/aob-synthetic-smoke --proposal 1 --execute --jobs-dir /tmp/aob-smoke-jobs
```

This is synthetic plumbing evidence, not an industrial benchmark task or a model evaluation. It generates all task files at the destination; nothing is committed under `tasks/`.

## Reviewer and model evaluation

When judge execution is explicitly authorized and configured, use `harbor check /path/to/task -r docs/scenario-contributions/implementation-rubric.toml -m <judge-model>` with the pinned CLI. Harbor 0.25 accepts only `pass`, `fail` and `not_applicable` for rubric outcomes. The rubric uses `fail` plus explanation prefix `EVIDENCE_MISSING` for absent evidence; the human review retains that as `unknown` rather than a demonstrated defect. No judge call is part of these workflows. The [reviewer skill](../../.agents/skills/review-harbor-scenario/SKILL.md) requires commit-matched evidence, positive/negative controls and artifact/state inspection before accepting a scenario. Paid trials, adversarial trials and any publication require their own authorization.


## Hosted synthetic integration evidence

An isolated [public smoke-test repository](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke) exercises this workflow without adding tasks to the runtime repository. The [proposal](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke/issues/1), [implementation PR](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke/pull/2) and [source-pointer PR](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke/pull/3) use only generated arithmetic inputs.

- [Approved execution](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke/actions/runs/50975086216): all three oracle rewards were 1; the no-op reward was 0; no infrastructure exceptions were recorded.
- [Unapproved-proposal rejection after the reporting fix](https://github.com/DhavalRepo18/assetopsbench-synthetic-workflow-smoke/actions/runs/50975441818): source summary reports `blocked` / `policy`; task checkout and Harbor execution were skipped. This deliberately failed workflow is a successful negative control.
- Updating the request while its previous approval label remained attached did not create a new validation run. A fresh label event was required for the updated request.

The first rejection test exposed an empty source-summary artifact. The source gate now emits structured policy or infrastructure failure evidence and publishes no checkout outputs on rejection. Regression coverage includes API outages without exposing exception payloads.

These are same-account synthetic integration tests, not independent domain review, fork-contributor coverage, rubric calibration, model evaluation or evidence about industrial task quality. Test PRs remain unmerged; AssetOpsBench main is unchanged.
