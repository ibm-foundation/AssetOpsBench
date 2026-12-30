# Contributing industrial scenarios

Propose → scope approval → build → validate → domain and technical review → release decision.

Open an [industrial scenario proposal](https://github.com/ibm-foundation/AssetOpsBench/issues/new?template=scenario-proposal.yml). The form becomes available when this infrastructure lands on the default branch. State the industrial objective, asset classes, one primary task family, data provenance/license, deliverables, independent reference, MCP requirements and meaningful failure modes. Proposal approval is permission to develop the agreed scope, not a guarantee of inclusion or authorship.

A maintainer records scope approval with the `proposal-approved` label on the issue. This approves the proposal scope only: the label does not approve arbitrary code or automatically bind a later source commit. Before execution, the maintainer checks that the selected repository, SHA and task path implement that proposal; a fresh `scenario-validation-approved` label event on the validation-request PR is the separate authorization to execute that exact code. Create both labels once in repository settings before using validation. Existing proposals can use the same issue after supplying the missing fields. Domain expertise, source rights and conflicts are reviewed by people, not inferred from an LLM verdict.

## Build the task

Use the [authoring guide](authoring.md) and the native [Harbor task format](https://docs.harborframework.com/tasks/overview). Submit task packages to a separately designated public task repository and link its task PR back to the approved proposal. This runtime repository's release guard continues to reject `tasks/` and dataset additions. Until a task repository is designated, contributors can build in their own public repository; do not put task packages into runtime PRs. To see complete tasks first, or to copy one as a starting point, use the [example tasks](../../examples/tasks/README.md). They are the only task packages kept in this repository.

Record the implementation repository, full commit SHA and task path in the proposal when available. The current validation workflow accepts public repositories only. It is not a route for restricted evaluation material. Publication of a task's reference programs or test files is a separate release decision; container isolation alone does not prevent internet discovery of publicly committed answers.

## Review and validation

Reviewers use the [rubric](implementation-rubric.toml) and [reviewer skill](../../.agents/skills/review-harbor-scenario/SKILL.md). Domain review checks industrial validity and references. Technical review checks specification, isolation, verifiers and reproducibility. A release owner resolves remaining findings and makes the final acceptance decision. Mechanical validation is necessary but not sufficient.

After inspecting the source commit, a maintainer applies `scenario-validation-approved` to a PR containing a small public validation-request manifest. The manifest identifies the approved proposal number, public source repository, full commit SHA and task path. **Harbor scenario validation** reads it as data using trusted base-commit tooling; it executes in PR scope, never in default-branch cache scope. A later commit requires removing and reapplying the label after fresh review. It performs native schema/static checks, repeated oracle runs and a no-op run on an ephemeral GitHub runner. It has no model keys and starts no model trials. See [pipeline operation and limits](validation.md).

Model trials and adversarial trials are separate, explicitly budgeted review actions. Record model, harness, task commit, verifier version, repetition count, costs and infrastructure errors. A low pass rate alone establishes neither task validity nor useful difficulty.

## What evidence to submit

Link the source commit and task PR, reference-run results, no-op failure, alternative-valid-output controls, invalid-output controls and an explanation of any infrastructure failures. For writes, include persisted-state checks; for coding, executed input/output checks; for transfers, content and destination checks. Do not attach hidden answers or restricted traces to public issues.

A task repair should reproduce the defect before the fix and demonstrate the corrected behavior afterward, including at least one valid solution that remains accepted. Preserve the original requested objective; identify specification changes explicitly. Revalidate the exact new commit.

Inspired by Terminal-Bench-Science's [contribution process](https://github.com/harbor-framework/terminal-bench-science/blob/main/CONTRIBUTING.md) and [review tooling](https://github.com/harbor-framework/terminal-bench-science/tree/main/.claude/skills), adapted to industrial MCP workflows. These are AssetOpsBench's proposed procedures, not commands already deployed as slash-command automation.
