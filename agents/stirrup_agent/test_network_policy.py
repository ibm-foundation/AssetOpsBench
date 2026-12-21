"""Check Harbor 0.25 phase isolation without Docker or external inference."""

import logging
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

from harbor.models.task.config import NetworkMode, TaskConfig
from harbor.models.trial.config import AgentConfig, EnvironmentConfig, VerifierConfig
from harbor.trial.network_policy import inference_endpoint_host, resolve_trial_network_plan
from harbor.trial.trial import Trial

from agents.stirrup_agent.adapter import StirrupAgent


ROOT = Path(__file__).resolve().parents[1]


class NetworkPolicyTests(unittest.TestCase):
    def setUp(self):
        self.raw = {"schema_version": "1.4", "task": {"name": "assetopsbench/network-fixture"}, "environment": {"network_mode": "no-network"}, "agent": {"network_mode": "no-network"}, "verifier": {"environment_mode": "separate", "network_mode": "no-network"}}
        self.task = TaskConfig.model_validate(self.raw)

    def plan(self, agent=None, setup_hosts=None):
        return resolve_trial_network_plan(
            self.task,
            agent or AgentConfig(),
            EnvironmentConfig(extra_allowed_hosts=setup_hosts or []),
            VerifierConfig(),
            None,
            verifier_mode=self.task.verifier.environment_mode,
        )

    def test_offline_fixture_setup_and_phases(self):
        plan = self.plan()
        for policy in (plan.agent_env_baseline, plan.agent_phase, plan.verifier_env_baseline, plan.verifier_phase):
            self.assertEqual(policy.network_mode, NetworkMode.NO_NETWORK)
            self.assertEqual(policy.allowed_hosts, [])

    def test_setup_exceptions_do_not_propagate_into_execution_or_verification(self):
        plan = self.plan(setup_hosts=["packages.example"])
        self.assertEqual(plan.agent_env_baseline.network_mode, NetworkMode.ALLOWLIST)
        self.assertEqual(plan.agent_env_baseline.allowed_hosts, ["packages.example"])
        self.assertEqual(plan.agent_phase.network_mode, NetworkMode.NO_NETWORK)
        self.assertEqual(plan.verifier_phase.network_mode, NetworkMode.NO_NETWORK)
        self.assertEqual(plan.agent_phase.allowed_hosts, [])
        self.assertEqual(plan.verifier_phase.allowed_hosts, [])

    def test_explicit_agent_exception_stays_out_of_separate_verifier(self):
        plan = self.plan(AgentConfig(extra_allowed_hosts=["gateway.example"]))
        self.assertEqual(plan.agent_phase.network_mode, NetworkMode.ALLOWLIST)
        self.assertEqual(plan.agent_phase.allowed_hosts, ["gateway.example"])
        self.assertEqual(plan.verifier_env_baseline.network_mode, NetworkMode.NO_NETWORK)
        self.assertEqual(plan.verifier_phase.network_mode, NetworkMode.NO_NETWORK)

    def test_stirrup_inference_host_is_added_only_to_agent_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = StirrupAgent(
                logs_dir=Path(directory), environment_logs_dir=Path(directory),
                model_name="openai/local-test", base_url="https://gateway.example:8443/v1",
                extra_env={"LITELLM_API_KEY": "local-test-only"}, context_window_tokens=20_000, shell_timeout_sec=60, time_budget_sec=120,
            )
            context = SimpleNamespace(
                task=SimpleNamespace(config=self.task),
                config=SimpleNamespace(
                    agent=AgentConfig(), environment=EnvironmentConfig(), verifier=VerifierConfig(),
                    install_only=False, is_regrade=False,
                ),
                agent=agent, user_agent=None, logger=logging.getLogger(__name__),
                _warned_inference_agents=set(),
            )
            plan = Trial._network_plan(context, dynamic_network_policy=True)
            self.assertEqual(plan.agent_env_baseline.network_mode, NetworkMode.NO_NETWORK)
            self.assertEqual(plan.agent_phase.network_mode, NetworkMode.ALLOWLIST)
            self.assertEqual(plan.agent_phase.allowed_hosts, ["gateway.example"])
            self.assertEqual(plan.verifier_env_baseline.network_mode, NetworkMode.NO_NETWORK)
            self.assertEqual(plan.verifier_phase.network_mode, NetworkMode.NO_NETWORK)
            self.assertEqual(self.task.model_dump(), TaskConfig.model_validate(self.raw).model_dump())

            context.config.agent = AgentConfig(extra_allowed_hosts=["explicit.example"])
            overridden = Trial._network_plan(context, dynamic_network_policy=True)
            self.assertEqual(overridden.agent_phase.allowed_hosts, ["explicit.example"])
            self.assertEqual(overridden.verifier_phase.network_mode, NetworkMode.NO_NETWORK)

    def test_host_side_agents_do_not_open_sandbox_egress(self):
        context = SimpleNamespace(
            task=SimpleNamespace(config=self.task),
            config=SimpleNamespace(
                agent=AgentConfig(), environment=EnvironmentConfig(), verifier=VerifierConfig(),
                install_only=False, is_regrade=False,
            ),
            agent=object(), user_agent=None, logger=logging.getLogger(__name__),
            _warned_inference_agents=set(),
        )
        plan = Trial._network_plan(context, dynamic_network_policy=True)
        self.assertEqual(plan.agent_phase.network_mode, NetworkMode.NO_NETWORK)
        self.assertEqual(plan.verifier_phase.network_mode, NetworkMode.NO_NETWORK)

    def test_endpoint_discovery_rejects_wildcards_and_non_http_urls(self):
        self.assertEqual(inference_endpoint_host("https://gateway.example:8443/v1"), "gateway.example")
        for endpoint in (None, "", "https://*.example/v1", "file:///tmp/model", "https://gateway.example:bad/v1"):
            with self.subTest(endpoint=endpoint):
                self.assertIsNone(inference_endpoint_host(endpoint))


if __name__ == "__main__":
    unittest.main()
