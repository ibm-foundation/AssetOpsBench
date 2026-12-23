# Secret scanning

The repository keeps secret scanning alongside its runtime/data release guards. Existing organization-managed hooks and policies remain authoritative; this guide does not install, replace or disable them.

## Repository configuration

| File | Purpose |
| --- | --- |
| `.pre-commit-config.yaml` | Local Gitleaks/detect-secrets plus data/environment guards |
| `.gitleaks.toml`, `.gitleaksignore` | Existing reviewed Gitleaks configuration and fingerprints |
| `.secrets.baseline` | Existing reviewed detect-secrets baseline |
| `.github/workflows/secret-scan.yml` | Public CI secret scans |
| `scripts/check_env_templates.py` | Checks staged environment templates |
| `scripts/check_task_data.py` | Checks added data under `src/couchdb/`, `tasks/`, `examples/` and `runtime/` against `src/couchdb/.allowed_datafiles` |
| `scripts/check_runtime_release.py` | Rejects task/data/research changes in this runtime-only release, except text and code under `examples/tasks/` |

The files are already at their repository paths; no copy/rename setup is needed. Use a development environment with the required tools and follow your organization's local-hook installation process. Where pre-commit is already configured:

```sh
pre-commit run --all-files
```

For the staged runtime change:

```sh
python scripts/check_env_templates.py
python scripts/check_task_data.py
python scripts/check_runtime_release.py
```

All three checks use the Git index by default. CI passes explicit base and head revisions to the data and release checks. An allowlisted file must still pass the separate runtime release check. See [runtime verification](harbor-runtime.md#verify-the-runtime) for tests and [agent isolation](harbor-runtime.md#isolate-the-agent-from-couchdb) for credential scoping.

## Findings and false positives

Keep actual credentials outside Git and task image builds. If a scanner reports a value, determine whether it is a credential, a public identifier or synthetic metadata without copying its contents into logs or issue text. A genuine exposed credential needs removal and rotation through the owning service's process.

For a verified false positive, use the scanner's supported, narrowly scoped review/ignore mechanism and rerun the normal scanner. Do not regenerate a baseline, exclude a whole file/type, replace managed hooks or disable scanning simply to make a push pass. Existing baseline/ignore files are not permission to commit real credentials. Organization-specific controls and support channels belong to the managed tooling, not new repository bypass scripts.

CI results and branch review requirements remain separate merge gates. No task data or credential values are supplied by this guide.
