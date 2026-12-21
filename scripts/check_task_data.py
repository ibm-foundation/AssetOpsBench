#!/usr/bin/env python3
"""Keep source/task data additions explicit; no runtime or database access."""
import argparse
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--base')
parser.add_argument('--head', default='HEAD')
args = parser.parse_args()
command = ['git', 'diff', '--name-only', '--diff-filter=A']
command += [args.base, args.head] if args.base else ['--cached']
command += ['--', 'src/couchdb', 'tasks', 'examples', 'runtime']
paths = subprocess.check_output(command, text=True).splitlines()
allowed = {line.strip() for line in Path('src/couchdb/.allowed_datafiles').read_text().splitlines() if line.strip() and not line.startswith('#')}
extensions = {'.csv','.tsv','.json','.jsonl','.ndjson','.parquet','.xls','.xlsx','.feather','.h5','.hdf5','.pkl','.pickle','.npy','.npz','.db','.sqlite','.sqlite3','.avro','.orc'}
violations = [p for p in paths if Path(p).suffix.lower() in extensions and p not in allowed]
if violations:
    raise SystemExit('Unapproved data additions; explicitly review and allowlist:\n' + '\n'.join(violations))
print('PASS: no unapproved source/task data additions')
