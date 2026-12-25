"""Trusted independent state verification; not exposed to agent Python."""
import requests

session = requests.Session()
session.auth = ('admin', ADMIN_PASSWORD)


def documents(db):
    response = session.get('http://couchdb:5984/' + db + '/_all_docs', params={'include_docs': 'true'}, timeout=10)
    response.raise_for_status()
    return [row['doc'] for row in response.json()['rows'] if not row['id'].startswith('_design/')]


work = next(doc for doc in documents('workorder') if doc.get('wonum') == 'BOUNDARY-CHECK')
assert work['wopriority'] == 1 and work['description'] == 'Disposable runtime check'
if len(ACCOUNTS) > 1:
    assert any(doc['failure_modes'] == ['Synthetic leak'] for doc in documents('failure_mode'))
    assert any(doc['description'] == 'Updated synthetic baseline' for doc in documents('model_catalog'))
    assert documents('tsfm_runs') and documents('forecast_result')
    assert documents('customer_records')[0]['value'] == 'customer-persisted'
    for db in ('asset', 'iot', 'catalog', 'vibration'):
        assert not any(doc['_id'] == 'must-not-write' for doc in documents(db))
print('PASS: MCP writes independently verified in persistent database state; read-only mutations absent')
