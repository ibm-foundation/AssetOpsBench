#!/usr/bin/env python3
"""Docker boundary regression. --full adds all built-ins and a synthetic customer MCP."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'runtime/isolation'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--full', action='store_true', help='Requires scientific and synthetic customer images')
args = parser.parse_args()
scopes = {'wo': ['workorder', 'failure_code']}
if args.full:
    scopes.update(iot=['asset', 'iot'], utilities=['catalog'], fmsr=['failure_mode'], vibration=['vibration'],
                  tsfm=['model_catalog', 'feature_catalog', 'tsfm_runs', 'tsfm_plans', 'forecast_result'], customer=['customer_records'])
accounts = {name: {'username': 'runtime' if name == 'wo' else name, 'password': secrets.token_urlsafe(24), 'databases': dbs}
            for name, dbs in scopes.items()}
env = dict(os.environ, AOB_DB_PASSWORD=accounts['wo']['password'], AOB_DB_ADMIN_PASSWORD=secrets.token_urlsafe(24))
for name, account in accounts.items():
    env['AOB_' + name.upper() + '_DB_PASSWORD'] = account['password']
compose = ['docker', 'compose', '-p', 'aob-isolation-' + uuid.uuid4().hex[:10], '-f', str(FIXTURE / 'compose.yaml')]
if args.full:
    compose += ['-f', str(FIXTURE / 'compose.full.yaml')]


def run(command, source=None):
    return subprocess.check_output(command, input=source, text=True, env=env)


def execute(service, source):
    try:
        return run(compose + ['exec', '-T', service, 'python', '-'], source)
    except subprocess.CalledProcessError as error:
        if service == 'main':
            print(error.output, flush=True)
        raise


try:
    config = json.loads(run(compose + ['config', '--format', 'json']))
    services = config['services']
    assert set(services['main']['networks']) == {'agent'}
    assert set(services['couchdb']['networks']) == {'database'}
    for name in scopes:
        service = services[name + '-mcp']
        assert set(service['networks']) == {'agent', 'database'}
        assert service['cap_drop'] == ['ALL'] and not service.get('cap_add')
        assert service['sysctls']['net.ipv4.ip_forward'] == '0'
        assert service['sysctls']['net.ipv6.conf.all.forwarding'] == '0'
        assert service['environment']['COUCHDB_PASSWORD'] == accounts[name]['password']
    for service in services.values():
        assert not service.get('ports') and not service.get('privileged')
        assert service.get('network_mode') != 'host'
    main = services['main']
    assert not main.get('environment') and main['user'] == '1001:1001'
    assert main['cap_drop'] == ['ALL'] and not main.get('cap_add')
    assert [v['source'] for v in main['volumes']] == ['exchange']
    assert all(n['internal'] for n in config['networks'].values())
    run(compose + ['up', '-d', '--wait', '--wait-timeout', '120', 'main', 'couchdb', 'workspace-init'])
    run(compose + ['run', '--rm', '--no-deps', 'workspace-init'])
    # Provision before importing server modules that establish database connections.
    bootstrap = 'ACCOUNTS = ' + repr(accounts) + '\nADMIN_PASSWORD = ' + repr(env['AOB_DB_ADMIN_PASSWORD']) + '\n'
    bootstrap += (FIXTURE / 'bootstrap.py').read_text()
    print(run(compose + ['run', '--rm', '--no-deps', '-T', 'wo-mcp', 'python', '-'], bootstrap), flush=True)
    run(compose + ['up', '-d', '--wait', '--wait-timeout', '180'])
    info = json.loads(run(['docker', 'inspect', run(compose + ['ps', '-q', 'couchdb']).strip()]))[0]
    assert not info['HostConfig'].get('PortBindings')
    addresses = [v['IPAddress'] for v in info['NetworkSettings']['Networks'].values()]
    assert addresses and all(addresses)
    hosts = ['couchdb', '127.0.0.1', 'host.docker.internal'] + addresses
    execute('main', "from pathlib import Path; Path('/workspace-share/agent-output').write_text('agent-to-server')")
    # Verify bidirectional volume exchange and least-privilege credentials in every MCP container.
    for name, account in accounts.items():
        forbidden = [db for owner, dbs in scopes.items() if owner != name for db in dbs] + ['isolation_control']
        source = f'''import os,requests
from pathlib import Path
assert Path('/workspace-share/agent-output').read_text()=='agent-to-server'
Path('/workspace-share/{name}-output').write_text('{name}-to-agent')
base=os.environ['COUCHDB_URL'];auth=(os.environ['COUCHDB_USERNAME'],os.environ['COUCHDB_PASSWORD'])
assert requests.get(base+'/{account['databases'][0]}/_all_docs',auth=auth,timeout=10).status_code==200
for db in {forbidden!r}:
 assert requests.get(base+'/'+db+'/_all_docs',auth=auth,timeout=10).status_code==403,db
'''
        if name in ('iot', 'utilities', 'vibration'):
            source += f"assert requests.put(base+'/{account['databases'][0]}/must-not-write',json={{'value':1}},auth=auth,timeout=10).status_code==403\n"
        execute(name + '-mcp', source)
        print('PASS:', name, 'shared files both ways; own database allowed; all other domain databases denied', flush=True)
    prefix = 'SERVERS = ' + repr(list(scopes)) + '\nHOSTS = ' + repr(hosts) + '\n'
    print(execute('main', prefix + (FIXTURE / 'probe.py').read_text()), flush=True)
    inspect = 'ACCOUNTS = ' + repr(accounts) + '\nADMIN_PASSWORD = ' + repr(env['AOB_DB_ADMIN_PASSWORD']) + '\n'
    print(execute('wo-mcp', inspect + (FIXTURE / 'verify.py').read_text()), flush=True)
finally:
    subprocess.run(compose + ['down', '-v', '--remove-orphans'], env=env, check=True)
