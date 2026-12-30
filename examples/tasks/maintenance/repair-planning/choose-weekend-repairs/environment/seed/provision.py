"""Create this trial's databases and its non-admin account, then load the generated records.

Runs once, before the MCP servers start. Every example has an identical copy of this file.
"""
import os

import requests

from couchdb import loader
from generate import collections

EXTRA_DATABASES = os.environ.get("EXTRA_DATABASES", "").split()

url = os.environ["COUCHDB_URL"]
admin = (os.environ["COUCHDB_USERNAME"], os.environ["COUCHDB_PASSWORD"])


def put(path, body=None):
    response = requests.put(f"{url}/{path}", json=body, auth=admin, timeout=15)
    response.raise_for_status()


for name in ["_users", *EXTRA_DATABASES]:
    put(name)
put("_users/org.couchdb.user:runtime", {
    "name": "runtime", "password": os.environ["RUNTIME_PASSWORD"], "roles": [], "type": "user"})
loaded = {}
for name, records in collections().items():
    loaded[name] = loader.load_collection(name, records)[1]
    stored = requests.get(f"{url}/{name}/_all_docs?limit=0", auth=admin, timeout=15).json()["total_rows"]
    if stored < loaded[name]:
        raise SystemExit(f"{name}: only {stored} of {loaded[name]} records were stored")
for name in [*loaded, *EXTRA_DATABASES]:
    put(f"{name}/_security", {
        "admins": {"names": ["admin"], "roles": []}, "members": {"names": ["runtime"], "roles": []}})
print("loaded", loaded)
