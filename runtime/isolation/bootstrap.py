"""Trusted disposable setup. Controller supplies ACCOUNTS and ADMIN_PASSWORD via stdin."""
import math
from datetime import datetime, timedelta

import requests

base = 'http://couchdb:5984'
session = requests.Session()
session.auth = ('admin', ADMIN_PASSWORD)


def request(method, path, **kwargs):
    response = session.request(method, base + '/' + path, timeout=15, **kwargs)
    response.raise_for_status()
    return response.json()


for db in ['_users', '_replicator', '_global_changes', 'isolation_control'] + [db for account in ACCOUNTS.values() for db in account['databases']]:
    response = session.put(base + '/' + db, timeout=15)
    assert response.status_code in (201, 202, 412), response.status_code
request('PUT', 'isolation_control/_security', json={
    'admins': {'names': ['admin'], 'roles': []},
    'members': {'names': ['admin'], 'roles': []}})
for name, account in ACCOUNTS.items():
    roles = ['reader'] if name in ('iot', 'utilities', 'vibration') else []
    request('PUT', '_users/org.couchdb.user:' + account['username'], json={
        'name': account['username'], 'password': account['password'], 'roles': roles, 'type': 'user'})
    for db in account['databases']:
        request('PUT', db + '/_security', json={
            'admins': {'names': ['admin'], 'roles': []},
            'members': {'names': [account['username']], 'roles': []}})
        if roles:
            request('PUT', db + '/_design/read_only', json={'validate_doc_update':
                "function(n,o,u){if(u.roles.indexOf('reader')!==-1){throw({forbidden:'read-only runtime account'});}}"})
if 'iot' in ACCOUNTS:
    request('PUT', 'asset/check', json={'assetnum': 'CHECK', 'asset_id': 'CHECK', 'siteid': 'MAIN', 'sensors': ['value']})
    records = [{'_id': str(i), 'asset_id': 'CHECK',
                'timestamp': (datetime(2025, 1, 1) + timedelta(seconds=i)).isoformat(),
                'value': 10 + math.sin(i * math.pi / 4)} for i in range(64)]
    for db in ('iot', 'vibration'):
        replies = request('POST', db + '/_bulk_docs', json={'docs': records})
        assert all('error' not in row for row in replies), replies
        request('POST', db + '/_index', json={'index': {'fields': ['asset_id', 'timestamp']}, 'name': 'asset-time', 'type': 'json'})
    request('PUT', 'catalog/check', json={'sensor': 'value', 'description': 'Synthetic sensor'})
print('PASS: empty scoped databases and generated telemetry provisioned; no host data used')
