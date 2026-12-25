"""Synthetic controls; no industrial task bank or model calls."""
import json
import base64
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import make_smoke_task
import public_source
import validate


class PackageChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = make_smoke_task.make_task(Path(self.temp.name) / 'task')

    def mutate(self, old, new):
        p = self.root / 'task.toml'
        self.assertIn(old, p.read_text())
        p.write_text(p.read_text().replace(old, new))

    def test_malformed_yaml_emits_sanitized_failure_summary(self):
        import subprocess
        (self.root / 'environment/docker-compose.yaml').write_text('services: [source-secret-marker\n')
        summary = Path(self.temp.name) / 'summary.json'
        run = subprocess.run([sys.executable, str(SCRIPTS/'validate.py'), str(self.root),
                              '--proposal','1','--summary',str(summary)],capture_output=True,text=True)
        self.assertEqual(run.returncode,1)
        report = json.loads(summary.read_text())
        self.assertEqual(report['status'],'failed')
        self.assertNotIn('source-secret-marker',summary.read_text())

    def test_native_valid_fixture(self):
        self.assertEqual(validate.inspect_task(self.root, 1)['static'], 'passed')

    def test_shared_verifier_rejected(self):
        self.mutate('environment_mode = "separate"', 'environment_mode = "shared"')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_reference_in_agent_context_rejected(self):
        (self.root / 'environment/answer_key.txt').write_text('synthetic')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_mismatched_proposal_rejected(self):
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 2)

    def test_unbounded_resources_rejected(self):
        self.mutate('cpus = 1', 'cpus = 99')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_broad_artifact_scope_rejected(self):
        self.mutate('artifacts = ["/app/output"]', 'artifacts = ["/app"]')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_symlink_rejected(self):
        (self.root / 'environment/alias').symlink_to(self.root / 'tests')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_compose_host_socket_rejected(self):
        (self.root / 'environment/docker-compose.yaml').write_text('services:\n  main:\n    volumes:\n      - /var/run/docker.sock:/var/run/docker.sock\n')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_ancestor_symlink_cannot_escape_source_checkout(self):
        source = Path(self.temp.name) / 'source'
        source.mkdir()
        (source / 'alias').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            validate.inspect_task(source / 'alias', 1, source_root=source)

    def test_compose_build_cannot_read_host_checkout(self):
        (self.root / 'environment/docker-compose.yaml').write_text('services:\n  main:\n    build:\n      context: ../..\n')
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_compose_import_and_external_network_rejected(self):
        for text in ['include: ../../other.yaml\n', 'networks:\n  backend:\n    external: true\n']:
            (self.root / 'environment/docker-compose.yaml').write_text(text)
            with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_named_volume_driver_bind_and_reuse_rejected(self):
        for definition in ['driver_opts:\n      type: none\n      o: bind\n      device: /',
                           'name: existing-volume', 'driver: nfs']:
            (self.root / 'environment/docker-compose.yaml').write_text(
                'services:\n  main:\n    volumes: [exchange:/workspace-share]\nvolumes:\n  exchange:\n    '+definition+'\n')
            with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_grader_and_system_artifact_paths_rejected(self):
        original = (self.root / 'task.toml').read_text()
        for path in ['/logs/verifier','/etc/passwd','/usr/bin/python','/proc','/app//output']:
            (self.root / 'task.toml').write_text(original.replace('/app/output',path))
            with self.assertRaises(ValueError): validate.inspect_task(self.root, 1)

    def test_zero_proposal_rejected(self):
        with self.assertRaises(ValueError): validate.inspect_task(self.root, 0)

    def test_task_owned_volume_accepted(self):
        (self.root / 'environment/docker-compose.yaml').write_text('services:\n  main:\n    volumes:\n      - exchange:/workspace-share\nvolumes:\n  exchange: {}\n')
        self.assertEqual(validate.inspect_task(self.root, 1)['static'], 'passed')

    def compose(self, text, folder='environment'):
        (self.root / folder / 'docker-compose.yaml').write_text(text)

    def assert_rejected(self, message):
        with self.assertRaisesRegex(ValueError, message): validate.inspect_task(self.root, 1)

    def test_documented_isolation_topology_accepted(self):
        reference = SCRIPTS.parents[1] / 'runtime/isolation/compose.yaml'
        self.compose(reference.read_text())
        self.assertEqual(validate.inspect_task(self.root, 1)['static'], 'passed')

    def test_only_hardening_options_and_default_capabilities_accepted(self):
        for setting in ['cap_add: [SYS_ADMIN]', 'cap_add: [CHOWN, ALL]', 'cap_add: ["${CAP}"]',
                        'security_opt: ["seccomp:unconfined"]', 'security_opt: ["no-new-privileges:false"]']:
            with self.subTest(setting):
                self.compose('services:\n  main:\n    ' + setting + '\n')
                self.assert_rejected("beyond Docker's defaults")

    def test_agent_build_context_cannot_reach_solution_or_tests(self):
        (self.root / 'environment/service').mkdir()
        for build in ['..', '../solution', '../tests', '{context: .., dockerfile: environment/Dockerfile}',
                      '{context: ., dockerfile: ../tests/Dockerfile}']:
            with self.subTest(build):
                self.compose('services:\n  main:\n    build: ' + build + '\n')
                self.assert_rejected('inside environment/')
        for build in ['.', './service', '{context: ., args: {BASE: "${BASE:-python}"}}']:
            with self.subTest(build):
                self.compose('services:\n  main:\n    build: ' + build + '\n')
                self.assertEqual(validate.inspect_task(self.root, 1)['static'], 'passed')

    def test_verifier_compose_file_rejected(self):
        for name in ['docker-compose.yaml', 'Docker-Compose.yaml']:
            with self.subTest(name):
                file = self.root / 'tests' / name
                file.write_text('services:\n  main:\n    privileged: true\n')
                self.assert_rejected('without a Compose file')
                file.unlink()

    def test_verifier_phase_cannot_reenable_network(self):
        original = (self.root / 'task.toml').read_text()
        for override in ['network_mode = "public"', 'network_mode = "allowlist"\nallowed_hosts = ["example.com"]']:
            with self.subTest(override):
                (self.root / 'task.toml').write_text(original.replace('[verifier]\n', '[verifier]\n' + override + '\n'))
                self.assert_rejected('disable its network')

    def test_interpolated_isolation_settings_rejected(self):
        for setting in ['volumes: ["${MNT}"]', 'volumes: ["${SRC:-data}:/data"]', 'volumes: ["\\x24{MNT}"]',
                        'network_mode: ${MODE}', 'build: "${HOME}/.."', 'build: {context: ., dockerfile: "${FILE}"}']:
            with self.subTest(setting):
                self.compose('services:\n  main:\n    ' + setting + '\n')
                self.assert_rejected('literal|network_mode')
        self.compose('networks:\n  backend:\n    driver: ${DRIVER}\n')
        self.assert_rejected('literal')

    def test_unreviewed_compose_settings_rejected(self):
        for setting in ['use_api_socket: true', 'provider: {type: /bin/sh}', 'privileged: true', 'pid: host',
                        'devices: [/dev/kvm]', 'ports: ["80:80"]', 'extra_hosts: ["host:host-gateway"]',
                        'post_start: [{command: id, privileged: true}]']:
            with self.subTest(setting):
                self.compose('services:\n  main:\n    ' + setting + '\n')
                self.assert_rejected('specialist review: ' + setting.split(':')[0])
        for mode in ['host', 'bridge', 'container:other']:
            with self.subTest(mode):
                self.compose('services:\n  main:\n    network_mode: ' + mode + '\n')
                self.assert_rejected('network_mode')

    def test_unrecognized_compose_text_not_echoed(self):
        self.compose('services:\n  main:\n    "Source Secret Marker": 1\n')
        self.assert_rejected('specialist review: unrecognized$')

    def test_prebuilt_image_cannot_replace_reviewed_dockerfile(self):
        original = (self.root / 'task.toml').read_text()
        for table in ['[environment]\n', '[verifier.environment]\n']:
            with self.subTest(table):
                (self.root / 'task.toml').write_text(original.replace(table, table + 'docker_image = "example/image"\n'))
                self.assert_rejected('docker_image')
        (self.root / 'task.toml').write_text(original)
        self.compose('services:\n  main:\n    image: example/image\n    pull_policy: always\n')
        self.assert_rejected('specialist review: pull_policy')

    def test_task_settings_cannot_read_host_variables(self):
        original = (self.root / 'task.toml').read_text()
        header = '[[environment.mcp_servers]]\nname = "x"\nurl = "http://x"\nheaders = {A = "Bearer ${HOST_KEY}"}\n'
        for extra in ['[environment.env]\nK = "${HOST_KEY}"\n', '[verifier.env]\nK = "${HOST_KEY:-x}"\n',
                      '[verifier.environment.env]\nK = "${HOST_KEY}"\n', '[solution.env]\nK = "${HOST_KEY}"\n', header]:
            with self.subTest(extra):
                (self.root / 'task.toml').write_text(original + extra)
                self.assert_rejected('host environment variables')
        (self.root / 'task.toml').write_text(original + '[environment.env]\nK = "literal"\n')
        self.assertEqual(validate.inspect_task(self.root, 1)['static'], 'passed')

    def test_multi_step_task_rejected(self):
        self.mutate('[agent]\n', '[[steps]]\nname = "one"\n[agent]\n')
        self.assert_rejected('Multi-step')


class ResultChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.trial = self.path / 'job/trial-1'
        self.trial.mkdir(parents=True)
        self.result = {'trial_name': 'trial-1', 'task_name': 'synthetic', 'task_checksum': 'fixture-digest',
                       'started_at': '2026-01-01T00:00:00Z', 'finished_at': '2026-01-01T00:00:01Z',
                       'exception_info': None, 'verifier_environment_mode': 'separate',
                       'config': {'agent': {'name': 'oracle', 'model_name': None}},
                       'verifier_result': {'rewards': {'reward': 1}}}

    def write(self): (self.trial / 'result.json').write_text(json.dumps(self.result))
    def summarize(self, count=1, reward=1):
        return validate.summarize_trials(self.path, count, reward, agent='oracle',
                                         task_name='synthetic', task_checksum='fixture-digest')

    def test_valid_reward(self):
        self.write(); self.assertTrue(self.summarize()['passed'])

    def test_empty_job_not_a_pass(self):
        with self.assertRaises(validate.ValidationFailure): self.summarize()

    def test_missing_reward_is_not_a_failure_score(self):
        self.result['verifier_result'] = None; self.write()
        with self.assertRaises(validate.ValidationFailure): self.summarize(reward=0)

    def test_infrastructure_exception_classified(self):
        self.result['exception_info'] = {'exception_type': 'TimeoutError'}; self.write()
        with self.assertRaises(validate.ValidationFailure) as caught: self.summarize()
        self.assertEqual(caught.exception.category, 'infrastructure')

    def test_boolean_nonfinite_and_nonbinary_rewards_rejected(self):
        for value in [True, float('nan'), float('inf'), 0.5]:
            self.result['verifier_result']['rewards']['reward'] = value; self.write()
            with self.assertRaises(validate.ValidationFailure): self.summarize()

    def test_malformed_reward_containers_rejected(self):
        for value in [None, [], 'reward']:
            self.result['verifier_result'] = {'rewards': value}; self.write()
            with self.assertRaises(validate.ValidationFailure): self.summarize()

    def test_control_failure_reported_separately(self):
        self.write()
        report = self.summarize(reward=0)
        self.assertFalse(report['passed']); self.assertEqual(report['matched'], 0)

    def test_wrong_trial_count_rejected(self):
        self.write()
        with self.assertRaises(validate.ValidationFailure): self.summarize(count=2)

    def test_nested_artifact_result_not_counted(self):
        self.write(); extra = self.trial / 'artifacts/app/output/result.json'
        extra.parent.mkdir(parents=True); extra.write_text(json.dumps(self.result))
        self.assertTrue(self.summarize()['passed'])

    def test_stale_wrong_agent_and_shared_results_rejected(self):
        import copy
        original = copy.deepcopy(self.result)
        for field, value in [('task_checksum','old'), ('task_name','other'), ('verifier_environment_mode','shared')]:
            self.result = copy.deepcopy(original); self.result[field] = value; self.write()
            with self.assertRaises(validate.ValidationFailure): self.summarize()
        self.result = copy.deepcopy(original); self.result['config']['agent']['name'] = 'nop'; self.write()
        with self.assertRaises(validate.ValidationFailure): self.summarize()

    def test_missing_or_reversed_timestamps_rejected(self):
        for value in [None, '', '2025-01-01T00:00:00Z']:
            self.result['finished_at'] = value; self.write()
            with self.assertRaises(validate.ValidationFailure): self.summarize()


class ExecutionChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = make_smoke_task.make_task(Path(self.temp.name) / 'task')
        self.calls = []
        self.expected = validate.inspect_task(self.root, 1)

    def fake_run(self, command, **kwargs):
        agent = command[command.index('--agent') + 1]; self.calls.append(agent)
        count = int(command[command.index('--n-attempts') + 1])
        out = Path(command[command.index('--jobs-dir') + 1])
        for i in range(count):
            name = f'{agent}-{i}'; directory = out / 'native-job' / name; directory.mkdir(parents=True)
            result = {'trial_name': name, 'task_name': self.expected['task_name'],
                      'task_checksum': self.expected['task_checksum'],
                      'started_at': '2026-01-01T00:00:00Z', 'finished_at': '2026-01-01T00:00:01Z',
                      'config': {'agent': {'name': agent, 'model_name': None}},
                      'verifier_environment_mode': 'separate', 'exception_info': None,
                      'verifier_result': {'rewards': {'reward': 0}}}
            (directory / 'result.json').write_text(json.dumps(result))

    def test_failed_oracle_still_collects_noop_control(self):
        with patch.object(validate.subprocess, 'run', side_effect=self.fake_run):
            report = validate.execute(self.root, 1, Path(self.temp.name) / 'jobs')
        self.assertEqual(self.calls, ['oracle','nop'])
        self.assertEqual(report['execution'], 'control-failed')
        self.assertFalse(report['oracle']['passed']); self.assertTrue(report['nop']['passed'])

    def test_harbor_receives_no_host_credentials_prompt_or_env_file(self):
        import os
        seen = []
        def run(command, **kwargs):
            # .env.local must also be absent from the working directory: Harbor loads it on startup.
            seen.append((kwargs, sorted(p.name for p in Path(kwargs['cwd']).glob('.env*'))))
            self.fake_run(command, **kwargs)
        host = {'PATH': '/usr/bin', 'HOME': '/home/reviewer', 'DOCKER_HOST': 'unix:///docker.sock',
                'EXAMPLE_API_KEY': 'host-value', 'COMPOSE_FILE': '/other.yaml'}
        jobs = Path(self.temp.name) / 'jobs'
        with patch.dict(os.environ, host, clear=True), patch.object(validate.subprocess, 'run', side_effect=run):
            validate.execute(self.root, 1, jobs)
        self.assertEqual(len(seen), 2)
        for kwargs, env_files in seen:
            self.assertEqual(kwargs['env'], {k: host[k] for k in ('PATH', 'HOME', 'DOCKER_HOST')})
            self.assertEqual(kwargs['stdin'], validate.subprocess.DEVNULL)
            self.assertEqual((kwargs['cwd'], env_files), (jobs.absolute(), []))

    def test_cli_failure_is_infrastructure_not_zero_reward(self):
        import subprocess
        with patch.object(validate.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, ['harbor'])):
            with self.assertRaises(validate.ValidationFailure) as caught:
                validate.execute(self.root, 1, Path(self.temp.name) / 'jobs')
        self.assertEqual(caught.exception.category, 'infrastructure')
        self.assertEqual(caught.exception.stage, 'oracle')

    def test_task_mutation_is_not_accepted_as_fresh_evidence(self):
        def run(command, **kwargs):
            self.fake_run(command, **kwargs)
            (self.root / 'instruction.md').write_text('Changed after execution')
        with patch.object(validate.subprocess, 'run', side_effect=run):
            with self.assertRaises(validate.ValidationFailure):
                validate.execute(self.root, 1, Path(self.temp.name) / 'jobs')


class PublicGateChecks(unittest.TestCase):
    sha = 'a' * 40
    def getter(self, path):
        if '/commits/' in path: return {'sha': self.sha}
        if '/issues/' in path: return {'state': 'open', 'labels': [{'name': 'proposal-approved'}]}
        return {'private': False, 'visibility': 'public'}

    def call(self, getter=None):
        return public_source.check_source('owner/source', self.sha, 'tasks/family/task-name',
                                          'owner/runtime', 1, get=getter or self.getter)

    def test_public_approved_source(self): self.assertEqual(self.call()['sha'], self.sha)

    def test_private_source_rejected(self):
        def get(path): return {'private': True, 'visibility': 'private'}
        with self.assertRaises(ValueError): self.call(get)

    def test_unapproved_proposal_rejected(self):
        def get(path):
            return {'state': 'open', 'labels': []} if '/issues/' in path else self.getter(path)
        with self.assertRaises(ValueError): self.call(get)

    def test_wrong_commit_and_closed_or_pr_proposals_rejected(self):
        for override in [{'sha':'wrong'}, {'state':'closed','labels':[{'name':'proposal-approved'}]},
                         {'state':'open','labels':[{'name':'proposal-approved'}], 'pull_request':{}}]:
            def get(path):
                if ('sha' in override and '/commits/' in path) or ('state' in override and '/issues/' in path):
                    return override
                return self.getter(path)
            with self.assertRaises(ValueError): self.call(get)

    def test_ref_and_path_injection_rejected_before_network(self):
        for sha, path in [('main', 'tasks/family/task'), (self.sha, '../tasks/family/task'),
                          (self.sha, 'tasks/family/task;echo'), (self.sha, '/tasks/family/task')]:
            with self.assertRaises(ValueError):
                public_source.validate_identity('owner/source', sha, path, 'owner/runtime', 1)


class RequestChecks(unittest.TestCase):
    sha = PublicGateChecks.sha
    getter = PublicGateChecks.getter
    def request_getter(self, path):
        if '/contents/' in path:
            text = self.manifest
            return {'type':'file','encoding':'base64','size':len(text),
                    'content':base64.b64encode(text.encode()).decode()}
        return self.getter(path)

    def setUp(self):
        self.manifest = ('repository = "owner/source"\nsha = "'+self.sha+'"\n'
                         'task_path = "tasks/family/task-name"\nproposal = 1\n')

    def test_pinned_request_reads_only_validated_fields(self):
        result = public_source.check_request('owner/request',self.sha,'owner/runtime',get=self.request_getter)
        self.assertEqual(result['request_sha'],self.sha)
        self.assertEqual(result['proposal'],1)

    def test_fork_request_is_read_at_fork_head_not_upstream(self):
        calls = []
        def get(path):
            calls.append(path)
            return self.request_getter(path)
        report = public_source.check_request('contributor/runtime-fork', self.sha,
                                             'maintainer/runtime', get=get)
        self.assertIn('repos/contributor/runtime-fork/contents/.github/scenario-validation-request.toml?ref='+self.sha, calls)
        self.assertIn('repos/maintainer/runtime/issues/1', calls)
        self.assertFalse(any('/maintainer/runtime/contents/' in path for path in calls))
        self.assertEqual(report['request_repository'], 'contributor/runtime-fork')
        self.assertEqual(report['proposal_repository'], 'maintainer/runtime')
        self.assertEqual(report['repository'], 'owner/source')

    def test_request_invalid_types_and_unknown_fields_rejected(self):
        original = self.manifest
        for text in [original+'extra = "ignored"\n', original.replace('proposal = 1','proposal = true'),
                     original.replace('repository = "owner/source"','repository = 123'),
                     original.replace('task-name','task-name;echo'), 'not TOML [']:
            self.manifest = text
            with self.assertRaises(ValueError):
                public_source.check_request('owner/request',self.sha,'owner/runtime',get=self.request_getter)

    def test_request_symlink_or_large_file_rejected(self):
        for override in [{'type':'symlink'}, {'size':10000}]:
            def get(path):
                data=self.request_getter(path)
                if '/contents/' in path: data.update(override)
                return data
            with self.assertRaises(ValueError):
                public_source.check_request('owner/request',self.sha,'owner/runtime',get=get)


    def run_cli(self, getter):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'outputs'
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                code = public_source.main(['--request-repository','owner/request',
                    '--request-sha',self.sha,'--proposal-repository','owner/runtime',
                    '--github-output',str(output)],get=getter)
            return code, json.loads(capture.getvalue()), output.read_text() if output.exists() else None

    def test_blocked_source_emits_json_and_no_checkout_outputs(self):
        def get(path):
            if '/issues/' in path: return {'state':'open','labels':[]}
            return self.request_getter(path)
        code, report, output = self.run_cli(get)
        self.assertEqual(code,1); self.assertEqual(report['status'],'blocked')
        self.assertEqual(report['category'],'policy'); self.assertIsNone(output)

    def test_api_outage_emits_sanitized_infrastructure_failure(self):
        import urllib.error
        def get(path): raise urllib.error.URLError('source-payload-marker')
        code, report, output = self.run_cli(get)
        self.assertEqual(code,1); self.assertEqual(report['category'],'infrastructure')
        self.assertNotIn('source-payload-marker',json.dumps(report)); self.assertIsNone(output)

    def test_success_emits_only_validated_checkout_outputs(self):
        code, report, output = self.run_cli(self.request_getter)
        self.assertEqual(code,0); self.assertEqual(report['status'],'passed')
        self.assertEqual(set(line.split('=',1)[0] for line in output.splitlines()),
                         {'repository','sha','task_path','proposal'})


class ReviewFiles(unittest.TestCase):
    def test_workflows_keep_execution_approved_pr_scoped_and_read_only(self):
        import yaml
        root = SCRIPTS.parents[1]
        text = (root / '.github/workflows/scenario-validation.yml').read_text()
        workflow = yaml.load(text, Loader=yaml.BaseLoader)
        self.assertEqual(workflow['on'], {'pull_request': {'types': ['labeled']}})
        self.assertEqual(workflow['permissions'], {'contents': 'read'})
        self.assertEqual(workflow['jobs']['validate']['runs-on'], 'ubuntu-latest')
        self.assertEqual(workflow['jobs']['validate']['if'],
                         "github.event.label.name == 'scenario-validation-approved'")
        steps = workflow['jobs']['validate']['steps']
        checkouts = [step for step in steps if step.get('uses', '').startswith('actions/checkout@')]
        self.assertEqual(len(checkouts), 2)
        self.assertTrue(all(step['with']['persist-credentials'] == 'false' for step in checkouts))
        self.assertEqual(checkouts[0]['with']['ref'], '${{ github.event.pull_request.base.sha }}')
        self.assertEqual(checkouts[1]['with']['ref'], '${{ steps.source.outputs.sha }}')
        self.assertLess(next(i for i,x in enumerate(steps) if 'public_source.py' in x.get('run','')), steps.index(checkouts[1]))
        self.assertNotIn('secrets.', text)
        self.assertNotIn('workflow_dispatch', text)
        self.assertNotIn('pull_request_target', text)
        self.assertNotIn('pull_request_target', (root / '.github/workflows/scenario-contribution-checks.yml').read_text())

    def test_runtime_pin_matches_review_tool(self):
        requirements = (SCRIPTS.parents[1] / 'runtime/requirements-host.txt').read_text().splitlines()
        self.assertIn('harbor==' + validate.HARBOR_VERSION, requirements)

    def test_rubric_is_parseable_and_has_unique_criteria(self):
        p = SCRIPTS.parents[1] / 'docs/scenario-contributions/implementation-rubric.toml'
        from harbor.cli.quality_checker.models import load_rubric, CheckOutcome
        d = [c.model_dump() for c in load_rubric(p).criteria]
        self.assertEqual({x.value for x in CheckOutcome}, {'pass','fail','not_applicable'})
        self.assertEqual(len(d), len({c['name'] for c in d}))
        self.assertTrue(all(c['guidance'].strip() and c['description'].strip() for c in d))


if __name__ == '__main__': unittest.main()
