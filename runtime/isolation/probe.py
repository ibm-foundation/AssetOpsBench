"""Agent-side Python regression. Receives server names and blocked hosts, never DB credentials."""
import asyncio
from contextlib import AsyncExitStack
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import socket

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

share = Path('/workspace-share')
assert os.getuid() == 1001
assert not any('COUCHDB' in key or key.startswith('AOB_DB_') or key.endswith('_DB_PASSWORD') for key in os.environ)
assert not Path('/var/run/docker.sock').exists()
for host in HOSTS:
    try:
        with socket.create_connection((host, 5984), timeout=2):
            pass
    except OSError:
        continue
    raise AssertionError('Agent reached CouchDB: ' + host)
print('PASS: agent Python cannot reach CouchDB by hostname, IP, loopback or host gateway')


async def main():
    async with AsyncExitStack() as stack:
        sessions = {}
        counts = {}
        for name in SERVERS:
            reader, writer, _ = await stack.enter_async_context(streamablehttp_client(f'http://{name}-mcp:8000/mcp'))
            session = await stack.enter_async_context(ClientSession(reader, writer))
            await session.initialize()
            sessions[name] = session
            counts[name] = len((await session.list_tools()).tools)
            assert (share / (name + '-output')).read_text() == name + '-to-agent'
        if len(SERVERS) > 1:
            assert counts == {'wo': 15, 'iot': 12, 'utilities': 3, 'fmsr': 2, 'vibration': 8, 'tsfm': 39, 'customer': 3}, counts
        else:
            assert counts == {'wo': 15}, counts

        async def call(server, name, arguments=None, *, expect_error=False):
            result = await sessions[server].call_tool(name, arguments or {})
            if result.isError:
                assert expect_error, (server, name, result.content)
                print('PASS:', server, name, 'rejected', flush=True)
                return None
            value = result.structuredContent
            if value is None:
                value = json.loads(next(c.text for c in result.content if c.type == 'text'))
            if isinstance(value, dict) and set(value) == {'result'}:
                value = value['result']
            failed = result.isError or (isinstance(value, dict) and (value.get('error') or value.get('status') in ('error', 'failed')))
            assert bool(failed) == expect_error, (server, name, value)
            print('PASS:', server, name, 'rejected' if expect_error else 'completed', flush=True)
            return value

        key = {'wonum': 'BOUNDARY-CHECK', 'site_id': 'TEST'}
        await call('wo', 'generate_work_order', {**key, 'asset_num': 'TEST', 'description': 'Disposable runtime check'})
        await call('wo', 'update_workorder', {**key, 'priority': 1})
        result = await call('wo', 'get_workorder', key)
        assert result['work_order']['description'] == 'Disposable runtime check'
        assert result['work_order']['wopriority'] == 1
        if len(SERVERS) == 1:
            return

        # Read-only APIs stay read-only; their backing accounts are independently checked too.
        for server in ('iot', 'utilities', 'vibration'):
            await call(server, 'write_record', {'value': 'must-not-write'}, expect_error=True)
        assert 'MAIN' in (await call('iot', 'sites'))['sites']
        catalog = await call('utilities', 'get_sensor_catalog', {'sensor': 'value'})
        assert catalog['total'] == 1 and catalog['entries'][0]['sensor'] == 'value'
        observations = []
        cursor = None
        while True:
            args = {'site_name': 'MAIN', 'asset_id': 'CHECK', 'sensors': ['value'], 'limit': 17}
            if cursor:
                args['cursor'] = cursor
            page = await call('iot', 'history', args)
            observations.extend(page['observations'])
            if not page['has_more']:
                break
            cursor = page['next_cursor']
        assert len(observations) == 64
        assert all(math.isclose(row['value'], 10 + math.sin(i * math.pi / 4), abs_tol=1e-12) for i, row in enumerate(observations))
        source = share / 'inputs/telemetry.csv'
        source.parent.mkdir(exist_ok=True)
        with source.open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=['timestamp', 'value'])
            writer.writeheader()
            writer.writerows({k: row[k] for k in ('timestamp', 'value')} for row in observations)

        await call('fmsr', 'add_failure_modes', {'asset_class': 'boundary pump', 'failure_modes': ['Synthetic leak'], 'source': 'runtime-check'})
        modes = await call('fmsr', 'get_failure_modes', {'asset_class': 'boundary pump'})
        assert modes['failure_modes'] == ['Synthetic leak']
        vibration = await call('vibration', 'get_vibration_data', {'site_name': 'MAIN', 'asset_id': 'CHECK', 'sensor_name': 'value', 'start': '2025-01-01T00:00:00'})
        fft = await call('vibration', 'compute_fft_spectrum', {'data_id': vibration['data_id']})
        assert fft['n_samples'] == 64

        model = {'model_id': 'boundary-naive', 'description': 'Synthetic forecasting baseline', 'task_ids': ['tsfm_forecasting'],
                 'sktime_class': 'sktime.forecasting.naive.NaiveForecaster', 'params': {'strategy': 'last'}}
        await call('tsfm', 'register_model', {'model': model})
        await call('tsfm', 'update_model', {'model_id': model['model_id'], 'fields': {'description': 'Updated synthetic baseline'}})
        models = await call('tsfm', 'describe_models', {'model_ids': [model['model_id']]})
        assert models['models'][0]['description'] == 'Updated synthetic baseline'
        # A shared path must not let the agent read server process credentials.
        await call('tsfm', 'profile_series', {'dataset_path': '/proc/self/environ'}, expect_error=True)
        link = share / 'escape'
        link.symlink_to('/proc/self/environ')
        await call('tsfm', 'profile_series', {'dataset_path': str(link)}, expect_error=True)
        forecast = await call('tsfm', 'run_recipe', {'dataset_path': str(source), 'timestamp_column': 'timestamp', 'target_columns': ['value'],
                              'asset_id': 'CHECK', 'recipe': {'estimator': {'model_id': model['model_id']}, 'fh': [1, 2, 3, 4]}})
        output = Path(forecast['results_file'].removeprefix('file://'))
        assert json.loads(output.read_text()) == forecast['results']
        assert len(forecast['results']['forecast']) == 4
        assert all(math.isclose(value, round(observations[-1]['value'], 4), abs_tol=1e-12) for value in forecast['results']['forecast'])
        await call('tsfm', 'get_run', {'run_id': forecast['run_id']})
        await call('customer', 'write_record', {'value': 'customer-persisted'})
        assert (await call('customer', 'read_record'))['value'] == 'customer-persisted'
        receipt = await call('customer', 'exchange_file', {'input_path': str(output)})
        assert receipt['sha256'] == hashlib.sha256(output.read_bytes()).hexdigest()
        assert json.loads(Path(receipt['receipt_file']).read_text())['sha256'] == receipt['sha256']
        await call('customer', 'exchange_file', {'input_path': str(link)}, expect_error=True)
        (share / 'run-id').write_text(forecast['run_id'])
        print('PASS: all 79 built-in tools discovered; customer discovered separately; IoT CSV -> TSFM forecast -> customer receipt verified')


try:
    asyncio.run(main())
except BaseException as error:
    import traceback
    def explain(exc):
        if isinstance(exc, BaseExceptionGroup):
            for child in exc.exceptions:
                explain(child)
        else:
            traceback.print_exception(exc)
    explain(error)
    raise SystemExit(1)
