#!/usr/bin/env python3
"""Reject task/data/research additions in a runtime-only change set."""
import argparse
from pathlib import PurePosixPath
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--base')
parser.add_argument('--head', default='HEAD')
args = parser.parse_args()
command = ['git', 'diff', '--name-status', '--no-renames']
command += [args.base, args.head] if args.base else ['--cached']
rows = subprocess.check_output(command, text=True).splitlines()
blocked = []
protected = ('src/couchdb/scenarios_data/', 'src/scenarios/', 'tasks/', 'integration/', 'docs/research/', 'notebook/', 'assets/')
data_suffixes = {'.json', '.jsonl', '.ndjson', '.csv', '.tsv', '.parquet', '.pkl', '.pickle', '.safetensors', '.bin', '.pt', '.pth', '.ipynb', '.pdf', '.npy', '.npz', '.zip', '.tar', '.gz', '.xlsx', '.sqlite'}
# The reviewed example tasks: text and code only. Their data is generated, so data files stay blocked.
example_folder, example_suffixes = 'examples/tasks/', {'.md', '.toml', '.yaml', '.py', '.sh'}
for row in rows:
    status, name = row.split('\t', 1)
    if name.startswith(protected):
        blocked.append(name)
    elif name.startswith(example_folder) and (
            PurePosixPath(name).suffix in example_suffixes or PurePosixPath(name).name == 'Dockerfile'):
        continue
    elif status != 'D' and (PurePosixPath(name).suffix.lower() in data_suffixes or name.startswith('examples/')):
        blocked.append(name)
if blocked:
    raise SystemExit('Runtime-only scope violated:\n' + '\n'.join(blocked))
print('PASS: no task/scenario/data/research additions or protected-path changes')
