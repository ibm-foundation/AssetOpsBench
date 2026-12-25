"""Synthetic external customer MCP used only for runtime boundary regression."""
import hashlib
import json
import os
from pathlib import Path

import requests
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

mcp = FastMCP('customer-check', host='0.0.0.0', port=8000,
              transport_security=TransportSecuritySettings(
                  enable_dns_rebinding_protection=True,
                  allowed_hosts=['customer-mcp:8000', 'localhost:8000']))


def database(method, record_id, **kwargs):
    if record_id != 'boundary-check':
        raise ValueError('Only the synthetic check record is supported')
    response = requests.request(method, os.environ['COUCHDB_URL'] + '/customer_records/' + record_id,
                                auth=(os.environ['COUCHDB_USERNAME'], os.environ['COUCHDB_PASSWORD']),
                                timeout=10, **kwargs)
    response.raise_for_status()
    return response.json()


@mcp.tool()
def write_record(value: str) -> dict:
    """Persist a synthetic customer record."""
    database('PUT', 'boundary-check', json={'value': value})
    return {'written': True}


@mcp.tool()
def read_record() -> dict:
    """Read the synthetic customer record."""
    return {'value': database('GET', 'boundary-check')['value']}


@mcp.tool()
def exchange_file(input_path: str) -> dict:
    """Consume a shared JSON result and return an independently written receipt."""
    source = Path(input_path.removeprefix('file://')).resolve()
    if not source.is_relative_to(Path('/workspace-share')):
        raise ValueError('Input must resolve inside /workspace-share')
    payload = source.read_bytes()
    parsed = json.loads(payload)
    receipt = {'sha256': hashlib.sha256(payload).hexdigest(), 'keys': sorted(parsed)}
    output = Path('/workspace-share/customer-receipt')
    output.write_text(json.dumps(receipt))
    return {'receipt_file': str(output), **receipt}


if __name__ == '__main__':
    mcp.run(transport='streamable-http')
