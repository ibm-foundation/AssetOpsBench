#!/usr/bin/env python3
"""Generate a disposable synthetic arithmetic task, never an industrial scenario."""
import argparse
from pathlib import Path


def make_task(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    files = {
        "instruction.md": "Write a JSON object with the key sum and the integer sum of 2 and 4 to /app/output/answer.json.\n",
        "README.md": "# Synthetic plumbing control\nGenerated arithmetic task; not benchmark or model-performance evidence.\n",
        "task.toml": '''schema_version = "1.4"
artifacts = ["/app/output"]
[metadata]
access = "public"
approval_issue = 1
owner = "synthetic-control"
task_family = "Synthetic validation control"
asset_classes = ["not-applicable"]
capabilities = ["artifact-output"]
data_provenance = "Synthetic arithmetic inputs; no external data"
[agent]
timeout_sec = 60
[environment]
cpus = 1
memory_mb = 512
build_timeout_sec = 180
[verifier]
environment_mode = "separate"
timeout_sec = 60
[verifier.environment]
network_mode = "no-network"
cpus = 1
memory_mb = 512
''',
        "environment/Dockerfile": "FROM python:3.12-slim-bookworm\nRUN mkdir -p /app/output\nWORKDIR /app\n",
        "solution/solve.sh": "#!/bin/bash\nset -euo pipefail\nmkdir -p /app/output\npython3 -c 'import json; json.dump({\"sum\": 2+4}, open(\"/app/output/answer.json\", \"w\"))'\n",
        "tests/Dockerfile": "FROM python:3.12-slim-bookworm\nCOPY . /tests/\nRUN mkdir -p /app/output /logs/verifier\n",
        "tests/test.sh": "#!/bin/bash\nset -euo pipefail\npython3 /tests/verify.py\n",
        "tests/verify.py": '''import json
from pathlib import Path
reward = 0
try:
    answer = json.loads(Path('/app/output/answer.json').read_text())
    reward = int(isinstance(answer, dict) and set(answer) == {'sum'} and type(answer['sum']) is int and answer['sum'] == 2 + 4)
except (OSError, ValueError, TypeError):
    pass
Path('/logs/verifier').mkdir(parents=True, exist_ok=True)
Path('/logs/verifier/reward.txt').write_text(str(reward))
''',
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        if path.suffix == ".sh":
            path.chmod(0o755)
    return root


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    make_task(parser.parse_args().destination)
