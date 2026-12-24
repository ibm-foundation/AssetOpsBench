"""Run one job per subprocess, so that a hang or crash costs one row and never the rest."""

from __future__ import annotations

import json
import os
import platform
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from couchdb import tsfm_catalog

from . import checks as C

HERE = Path(__file__).resolve().parent
MARK = "WORKER_RESULT:"
IMAGE_CATALOG = "/opt/tsfm/model_catalog.json"


def load_policy(path=None) -> dict:
    with open(path or HERE / "release_policy.json", encoding="utf-8") as handle:
        return json.load(handle)


def timeout_for(policy: dict, card: dict, case: str, override: Optional[float] = None) -> float:
    if override:
        return override
    limits = policy["timeouts_seconds"]
    base = limits["family"].get(card.get("model_family"), limits["default"])
    return base * limits["case_factor"].get(case, 1)


def run_job(*args, **kwargs) -> dict:
    """Run one job and note how busy the machine was when it started."""
    load = round(os.getloadavg()[0], 2)
    return {**_run_job(*args, **kwargs), "load_average": load}


def _run_job(job: dict, timeout: float, memory_mb: Optional[int] = None,
            command: Optional[List[str]] = None) -> dict:
    """Run runtime.tsfm.worker on one job. Always returns a row with a status."""
    command = command or [sys.executable, "-m", "runtime.tsfm.worker"]
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TSFM_STORE="memory")

    def limit():
        if memory_mb:
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (memory_mb << 20, memory_mb << 20))

    started = time.monotonic()
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, env=env, start_new_session=True, preexec_fn=limit if memory_mb else None)
    try:
        output, _ = process.communicate(json.dumps({**job, "spawned_at": started}), timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process)
        return {"status": C.TIMEOUT, "reason": f"stopped after {timeout:g} s", "timeout_seconds": timeout,
                "seconds": round(time.monotonic() - started, 3)}
    finally:
        _kill(process)  # also ends any child the model left behind
    seconds = round(time.monotonic() - started, 3)
    lines = [line for line in output.splitlines() if line.startswith(MARK)]
    if process.returncode == 0 and lines:
        try:
            result = json.loads(lines[-1][len(MARK):])
            if result.get("status") in C.ORDER:
                return {**result, "seconds": seconds, "timeout_seconds": timeout}
        except ValueError:
            pass
    tail = " | ".join(line for line in output.splitlines()[-6:] if line.strip())[-600:]
    return {"status": C.FAIL, "reason": f"worker ended with code {process.returncode}: {tail}",
            "seconds": seconds, "timeout_seconds": timeout}


def _kill(process) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()
    if process.stdout:
        process.stdout.close()


def select_cards(catalog, *, models=(), families=(), tasks=(), statuses=("active",)) -> List[dict]:
    known = {c["model_id"] for c in catalog.models}
    unknown = sorted(set(models) - known)
    if unknown:
        raise SystemExit(f"unknown model ids: {unknown}")
    out = []
    for card in catalog.models:
        if models and card["model_id"] not in models:
            continue
        if not models and card.get("status", "active") not in statuses:
            continue
        if families and card.get("model_family") not in families:
            continue
        if tasks and not set(tasks) & set(card["task_ids"]):
            continue
        out.append(card)
    return out


def _read(path: str) -> Optional[str]:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def conditions(catalog, inventory: Optional[dict]) -> dict:
    """Everything a reader needs to judge whether two reports are comparable."""
    from .provision_models import installed_packages

    cpu = platform.processor() or platform.machine()
    for line in (_read("/proc/cpuinfo") or "").splitlines():
        if line.lower().startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    limit = _read("/sys/fs/cgroup/memory.max")
    try:
        count = len(os.sched_getaffinity(0))
    except AttributeError:
        count = os.cpu_count()
    return {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "catalog": {"catalog_id": catalog.catalog_id, "version": catalog.catalog_version,
                    "sha256": catalog.sha256},
        "inventory_sha256": (inventory or {}).get("inventory_sha256"),
        "profile": (inventory or {}).get("profile"),
        "runtime": (inventory or {}).get("runtime", {}).get("name"),
        "image_digest": os.environ.get("AOB_IMAGE_DIGEST") or None,
        "cpu": cpu, "machine": platform.machine(), "cpu_count": count,
        "cpu_quota": _read("/sys/fs/cgroup/cpu.max"),
        "memory_limit_mb": int(limit) >> 20 if limit and limit.isdigit() else None,
        "gpu": None, "os": platform.platform(), "python": platform.python_version(),
        "packages": installed_packages(),
    }


def common_arguments(parser) -> None:
    parser.add_argument("--catalog", default=IMAGE_CATALOG if os.path.isfile(IMAGE_CATALOG)
                        else tsfm_catalog.BUNDLED_CATALOG)
    parser.add_argument("--inventory", default=os.environ.get(tsfm_catalog.ENV_INVENTORY))
    parser.add_argument("--policy", help="release policy file (default: release_policy.json)")
    parser.add_argument("--model", action="append", default=[], help="model id; repeatable")
    parser.add_argument("--family", action="append", default=[])
    parser.add_argument("--task", action="append", default=[])
    parser.add_argument("--status", default="active",
                        help="comma-separated card statuses to include (e.g. active,experimental)")
    parser.add_argument("--timeout", type=float, help="seconds per job; overrides the policy")
    parser.add_argument("--memory-limit-mb", type=int)


def load_inputs(args):
    catalog = tsfm_catalog.validate(tsfm_catalog.read(args.catalog))
    inventory = tsfm_catalog.load_inventory(args.inventory) if args.inventory else None
    cards = select_cards(catalog, models=args.model, families=args.family, tasks=args.task,
                         statuses=tuple(args.status.split(",")))
    if not cards:
        raise SystemExit("no model matches the selection")
    return catalog, inventory, cards
