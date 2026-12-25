#!/usr/bin/env python3
"""Inspect a public Harbor package, optionally run oracle/nop; never invoke a model."""
import argparse
from datetime import datetime
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import time
import tomllib

HARBOR_VERSION = "0.25.0"


class ValidationFailure(ValueError):
    """Machine-readable validation failure; not an agent performance score."""
    def __init__(self, reason, category="infrastructure", stage=None):
        super().__init__(reason)
        self.category, self.stage = category, stage


# Allowlists: a Compose setting nobody has reviewed is rejected rather than silently accepted.
COMPOSE_KEYS = {"name", "version", "services", "networks", "volumes"}
SERVICE_KEYS = {
    "image", "platform", "build", "command", "entrypoint", "environment", "working_dir",
    "user", "hostname", "labels", "init", "tty", "stdin_open", "restart", "stop_signal", "stop_grace_period",
    "depends_on", "healthcheck", "expose", "networks", "network_mode", "volumes", "tmpfs", "shm_size",
    "read_only", "cap_drop", "cap_add", "security_opt", "sysctls", "ulimits", "cpus", "mem_limit", "pids_limit"}
BUILD_KEYS = {"context", "dockerfile", "dockerfile_inline", "args", "target"}
NETWORK_KEYS = {"driver", "internal", "ipam", "enable_ipv6", "labels"}
VOLUME_KEYS = {"driver", "labels"}
# Docker grants these by default, so restoring one after cap_drop adds no privilege.
DEFAULT_CAPABILITIES = {
    "AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE",
    "NET_RAW", "SETFCAP", "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT"}
HARDENING_OPTIONS = {"no-new-privileges", "no-new-privileges:true"}
VOLUME_NAME = re.compile(r"[A-Za-z0-9_-]+")
# Harbor passes its whole environment to Compose, where a contributed file can read any of it as ${VAR}.
HARBOR_ENVIRONMENT = (
    "PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")


def check_settings(settings, allowed, label):
    if not isinstance(settings, dict):
        raise ValueError(f"Malformed Compose {label} definition")
    unknown = [k for k, v in settings.items() if v and k not in allowed and not str(k).startswith("x-")]
    if unknown:
        # Name ordinary setting names only; other contributed text stays out of the uploaded summary.
        names = sorted(k for k in unknown if isinstance(k, str) and re.fullmatch(r"[a-z_]{1,32}", k))
        raise ValueError(f"Compose {label} settings need specialist review: " + (", ".join(names) or "unrecognized"))


def require_literal(value, label):
    # This reads raw YAML, but Compose substitutes ${VAR} later from the host and task environment.
    if "$" in str(value):
        raise ValueError(f"Compose {label} must be literal, without variable interpolation")


def check_compose(file, environment):
    """Reject Compose settings that reach the host, other projects or files outside environment/."""
    import yaml

    compose = yaml.safe_load(file.read_text()) or {}
    check_settings(compose, COMPOSE_KEYS, "top-level")
    networks, volumes = compose.get("networks") or {}, compose.get("volumes") or {}
    require_literal([networks, volumes], "networks and volumes")
    for network in networks.values():
        check_settings(network or {}, NETWORK_KEYS, "network")
        if (network or {}).get("driver", "bridge") != "bridge":
            raise ValueError("Only project-scoped bridge networks are allowed")
    for volume in volumes.values():
        check_settings(volume or {}, VOLUME_KEYS, "volume")
        if (volume or {}).get("driver", "local") != "local":
            raise ValueError("Only project-scoped local volumes are allowed")
    for service in (compose.get("services") or {}).values():
        check_settings(service, SERVICE_KEYS, "service")
        capabilities = {str(c).upper().removeprefix("CAP_") for c in service.get("cap_add") or []}
        if not capabilities <= DEFAULT_CAPABILITIES or not set(service.get("security_opt") or []) <= HARDENING_OPTIONS:
            raise ValueError("Compose privileges beyond Docker's defaults need specialist review")
        mode = service.get("network_mode")
        if mode is not None and not re.fullmatch(r"none|service:[A-Za-z0-9_.-]+", str(mode)):
            raise ValueError("Compose network_mode must be none or a service in this task")
        build = service.get("build")
        if build is not None:
            build = {"context": build} if isinstance(build, str) else build
            check_settings(build, BUILD_KEYS, "build")
            context, dockerfile = build.get("context", "."), build.get("dockerfile", "Dockerfile")
            require_literal([context, dockerfile], "build paths")
            context = (file.parent / context).resolve()
            # The task root is too wide: it would put solution/ and tests/ in the agent's build context.
            if (not context.is_dir() or not context.is_relative_to(environment) or
                    not (context / dockerfile).resolve().is_relative_to(environment)):
                raise ValueError("Compose build context and Dockerfile must stay inside environment/")
        mounts = service.get("volumes") or []
        require_literal(mounts, "mounts")
        for mount in mounts:
            # Named task-owned volumes and anonymous container paths are supported; host binds are not.
            if isinstance(mount, dict):
                allowed = mount.get("type") == "volume" and VOLUME_NAME.fullmatch(mount.get("source") or "anonymous")
            else:
                allowed = ":" not in mount or VOLUME_NAME.fullmatch(mount.split(":", 1)[0])
            if not allowed:
                raise ValueError("Host mounts are not allowed in this lane")


def inspect_task(task_path, proposal, source_root=None):
    from harbor.models.task.task import Task
    from harbor.models.task.config import TaskConfig

    if type(proposal) is not int or proposal < 1:
        raise ValueError("Proposal must be a positive issue number")
    task_path = Path(task_path).absolute()
    if source_root is not None and not task_path.resolve().is_relative_to(Path(source_root).resolve()):
        raise ValueError("Task path escapes its public source checkout")
    if task_path.is_symlink() or any(p.is_symlink() for p in task_path.rglob("*")):
        raise ValueError("Task packages must not contain symlinks")
    required = ("instruction.md", "task.toml", "README.md", "environment/Dockerfile",
                "solution/solve.sh", "tests/Dockerfile", "tests/test.sh")
    if not all((task_path / name).is_file() for name in required):
        raise ValueError("Missing required task/reference/verifier files")
    if importlib.metadata.version("harbor") != HARBOR_VERSION:
        raise ValueError("Use the runtime-pinned Harbor version")
    raw = tomllib.loads((task_path / "task.toml").read_text())
    if set(raw) - set(TaskConfig.model_fields):
        raise ValueError("Unrecognized top-level task.toml fields")
    if raw.get("schema_version") != "1.4":
        raise ValueError("Explicit schema_version 1.4 is required")
    if raw.get("steps"):
        raise ValueError("Multi-step tasks need a separately approved validation lane")
    meta = raw.get("metadata", {})
    if meta.get("access") != "public" or type(meta.get("approval_issue")) is not int or meta["approval_issue"] != proposal:
        raise ValueError("Public access and matching approved-proposal metadata are required")
    for name in ("owner", "task_family", "data_provenance"):
        if not isinstance(meta.get(name), str) or not meta[name].strip():
            raise ValueError("Missing metadata: " + name)
    for name in ("asset_classes", "capabilities"):
        if not isinstance(meta.get(name), list) or not meta[name] or not all(isinstance(x, str) and x.strip() for x in meta[name]):
            raise ValueError("Expected nonempty string list: " + name)
    verifier = raw.get("verifier", {})
    if verifier.get("environment_mode") != "separate":
        raise ValueError("Separate verifier is required")
    # Harbor lets [verifier].network_mode override [verifier.environment] while grading runs.
    if (verifier.get("environment", {}).get("network_mode") != "no-network" or
            verifier.get("network_mode", "no-network") != "no-network"):
        raise ValueError("Verifier must explicitly disable its network")
    # Harbor builds the separate verifier from tests/, including a Compose file placed there.
    if any(p.name.lower() == "docker-compose.yaml" for p in (task_path / "tests").iterdir()):
        raise ValueError("The verifier must use tests/Dockerfile only, without a Compose file")
    artifacts = raw.get("artifacts", [])
    if not artifacts:
        raise ValueError("Declare verification artifacts at top level")
    for entry in artifacts:
        source = entry if isinstance(entry, str) else entry.get("source", "")
        if not isinstance(source, str):
            raise ValueError("Artifact source must be a path string")
        parts = PurePosixPath(source).parts
        if (not source.startswith("/") or ".." in parts or source in {"/", "/app", "/workspace", "/root"} or
                any(p in {"tests", "solution", ".ssh", ".aws", ".git"} for p in parts) or
                (len(parts) > 1 and parts[1] in {"logs", "etc", "usr", "bin", "sbin", "lib", "lib64", "proc", "sys", "dev", "root"}) or
                str(PurePosixPath(source)) != source or "\x00" in source):
            raise ValueError("Artifact scope is unsafe or too broad")
    for label, config in [("agent", raw.get("environment", {})), ("verifier", verifier.get("environment", {}))]:
        for key, maximum in [("cpus", 4), ("memory_mb", 16384)]:
            value = config.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
                raise ValueError(f"{label}: explicit bounded {key} required")
        build_timeout = config.get("build_timeout_sec", 600)
        if type(build_timeout) not in (int, float) or not math.isfinite(build_timeout) or not 0 < build_timeout <= 1200:
            raise ValueError(f"{label}: build timeout exceeds validation lane")
        if config.get("gpus", 0) or config.get("tpu"):
            raise ValueError("GPU/TPU tasks need a separately approved validation lane")
        if config.get("docker_image"):
            raise ValueError(f"{label}: docker_image would replace the reviewed Dockerfile")
        if "${" in str([config.get("env"), config.get("mcp_servers")]):
            raise ValueError(f"{label}: task.toml must not read host environment variables")
    if "${" in str([verifier.get("env"), raw.get("solution", {}).get("env")]):
        raise ValueError("Verifier and solution settings must not read host environment variables")
    for label, config in [("agent", raw.get("agent", {})), ("verifier", verifier)]:
        value = config.get("timeout_sec")
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1800:
            raise ValueError(f"{label}: explicit timeout at most 1800 seconds required")
    build_timeout = raw.get("environment", {}).get("build_timeout_sec")
    if type(build_timeout) not in (int, float) or not math.isfinite(build_timeout) or not 0 < build_timeout <= 1200:
        raise ValueError("Explicit build timeout at most 1200 seconds required")
    forbidden = re.compile(r"(^|[_.-])(answer[_.-]?key|ground[_.-]?truth|oracle|solution|judge|corrections)([_.-]|$)", re.I)
    for file in (task_path / "environment").rglob("*"):
        if any(part in {"tests", "solution", ".git", ".ssh", ".aws"} for part in file.relative_to(task_path).parts) or forbidden.search(file.name):
            raise ValueError("Possible reference/credential material in the agent context")
    environment = (task_path / "environment").resolve()
    for file in environment.glob("*compose*.y*ml", case_sensitive=False):
        check_compose(file, environment)
    # Native loader validates config, artifacts and input/test paths. No task script is executed here.
    task = Task(task_path)
    return {"schema": "aob.scenario-validation.v1", "static": "passed", "proposal": proposal,
            "harbor_version": HARBOR_VERSION, "execution": "not-run",
            "task_name": task.name, "task_checksum": task.checksum,
            "validator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def summarize_trials(job_dir, expected_count, expected_reward, *, agent, task_name, task_checksum):
    # Native layout: <phase>/<job>/<trial>/result.json. Never read artifacts/**/result.json.
    files = sorted(Path(job_dir).glob("*/*/result.json"))
    if len(files) != expected_count:
        raise ValidationFailure("Expected native trial count not observed", stage=agent)
    trials, seen, hashes = [], set(), set()
    for file in files:
        try:
            result = json.loads(file.read_text())
        except (OSError, ValueError):
            raise ValidationFailure("Unreadable native result", stage=agent) from None
        if not isinstance(result, dict):
            raise ValidationFailure("Malformed native result", stage=agent)
        name = result.get("trial_name")
        if not name or name != file.parent.name or name in seen:
            raise ValidationFailure("Invalid or duplicate native trial identity", stage=agent)
        seen.add(name)
        if result.get("exception_info") is not None:
            raise ValidationFailure("Native trial recorded an infrastructure exception", stage=agent)
        try:
            started = datetime.fromisoformat(result["started_at"].replace("Z", "+00:00"))
            finished = datetime.fromisoformat(result["finished_at"].replace("Z", "+00:00"))
            if finished < started: raise ValueError("reversed timestamps")
            config = result["config"]
            if (config["agent"]["name"] != agent or config["agent"].get("model_name") or
                    result["task_name"] != task_name or result["task_checksum"] != task_checksum or
                    result["verifier_environment_mode"] != "separate"):
                raise ValueError("identity mismatch")
        except (KeyError, TypeError, AttributeError, ValueError):
            raise ValidationFailure("Unfinished, stale or mismatched native trial", stage=agent) from None
        verifier_result = result.get("verifier_result")
        rewards = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
        reward = rewards.get("reward") if isinstance(rewards, dict) else None
        if type(reward) not in (int, float) or not math.isfinite(reward) or reward not in (0, 1):
            raise ValidationFailure("Missing or invalid binary reward", stage=agent)
        trials.append(reward)
        hashes.add(hashlib.sha256(file.read_bytes()).hexdigest())
    if len(hashes) != expected_count:
        raise ValidationFailure("Repeated native result evidence", stage=agent)
    report = {"trials": len(trials), "expected_reward": expected_reward,
              "matched": sum(r == expected_reward for r in trials),
              "passed": all(r == expected_reward for r in trials),
              "result_sha256": sorted(hashes)}
    return report


def execute(task_path, proposal, jobs_dir, attempts=3, source_root=None):
    if type(attempts) is not int or not 1 <= attempts <= 3:
        raise ValueError("Oracle attempts must be between one and three")
    report = inspect_task(task_path, proposal, source_root)
    jobs_dir = Path(jobs_dir).absolute()
    jobs_dir.mkdir(parents=True, exist_ok=False)
    deadline = time.monotonic() + 4800
    environment = {name: os.environ[name] for name in HARBOR_ENVIRONMENT if name in os.environ}
    for agent, count, reward in [("oracle", attempts, 1), ("nop", 1, 0)]:
        command = [str(Path(sys.executable).parent / "harbor"), "run",
                   "-p", str(Path(task_path).absolute()), "--agent", agent,
                   "--n-attempts", str(count), "--n-concurrent", "1",
                   "--jobs-dir", str(jobs_dir / agent)]
        try:
            with (jobs_dir / (agent + ".log")).open("w") as log:
                # Harbor also loads .env.local from its working directory, so start it in the new jobs folder.
                subprocess.run(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, check=True,
                               env=environment, cwd=jobs_dir,
                               timeout=max(1, deadline - time.monotonic()))
        except subprocess.SubprocessError:
            raise ValidationFailure("Native CLI failed or exceeded lane wall time", stage=agent) from None
        from harbor.models.task.task import Task
        if Task(Path(task_path)).checksum != report["task_checksum"]:
            raise ValidationFailure("Task files changed during execution", stage=agent)
        report[agent] = summarize_trials(jobs_dir / agent, count, reward, agent=agent,
                                        task_name=report["task_name"], task_checksum=report["task_checksum"])
    report["execution"] = "passed" if report["oracle"]["passed"] and report["nop"]["passed"] else "control-failed"
    report["status"] = report["execution"]

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--proposal", type=int, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--jobs-dir", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    try:
        if args.execute and args.jobs_dir is None:
            raise ValueError("--jobs-dir is required for execution and must not already exist")
        result = execute(args.task, args.proposal, args.jobs_dir, source_root=args.source_root) if args.execute else inspect_task(args.task, args.proposal, args.source_root)
    except Exception as error:
        result = {"schema": "aob.scenario-validation.v1", "status": "failed",
                  "category": getattr(error, "category", "static-or-setup"),
                  "stage": getattr(error, "stage", None), "error_type": type(error).__name__,
                  "detail": str(error) if type(error) is ValueError or isinstance(error, ValidationFailure)
                  else "Native schema, input or setup error; inspect local logs"}
        if args.summary:
            args.summary.parent.mkdir(parents=True, exist_ok=True)
            args.summary.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result))
        raise SystemExit(1)
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))

    if result.get("execution") == "control-failed":
        raise SystemExit(1)
