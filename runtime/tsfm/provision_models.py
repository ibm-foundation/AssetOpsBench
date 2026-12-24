"""Plan, lock and provision the weights of an offline TSFM image.

    python -m runtime.tsfm.provision_models plan --profile core-cpu      # metadata only
    python -m runtime.tsfm.provision_models lock                         # hub metadata only
    python -m runtime.tsfm.provision_models download --profile core-cpu --hf-home /opt/hf \
        --inventory /opt/tsfm/inventory.json                             # image build only
    python -m runtime.tsfm.provision_models inventory ...                # existing cache, no network
    python -m runtime.tsfm.provision_models catalog --profile core-cpu --out FILE

The model catalogue is the only model definition. provisioning.json selects cards from it and
provisioning.lock.json records the files, sizes and hashes of each pinned revision. `plan`
opens those three files and nothing else. Only `download` fetches weights.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from couchdb import tsfm_adapters as adapters
from couchdb import tsfm_catalog

HERE = Path(__file__).resolve().parent
POLICY, LOCK = HERE / "provisioning.json", HERE / "provisioning.lock.json"
INVENTORY_SCHEMA = "1.0"
PACKAGES = ("torch", "transformers", "sktime", "numpy", "pandas", "scikit-learn", "pmdarima",
            "huggingface-hub", "chronos-forecasting", "granite-tsfm", "toto-2", "tirex-2",
            "mantis-tsfm", "timestral", "saturn", "time-rcd", "uni2ts")


class ProvisionError(RuntimeError):
    pass


def read_json(path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------- #
# Plan (pure)
# --------------------------------------------------------------------------- #
def weights_mb(card: dict, lock: dict) -> Optional[float]:
    """Size of the weight files this card loads, from the lock. None when it is not locked."""
    pin = card["checkpoint"]
    locked = lock.get("checkpoints", {}).get(f"{pin['repo_id']}@{pin['revision']}")
    if locked is None:
        return None
    return sum(f["size"] for f in locked["files"] if f["path"] == pin.get("file") or (
        not pin.get("file") and f["path"].endswith(".safetensors"))) / 1e6


def exclusion(card: dict, profile: dict, provides: Iterable[str], accepted: Iterable[str],
              lock: dict) -> Optional[str]:
    """Why this profile leaves the card out, or None."""
    if card.get("status") in ("deprecated", "superseded"):
        return f"status is {card['status']}"
    needs = (card.get("runtime") or {}).get("profile", "scientific")
    if needs not in provides:
        return f"needs the '{needs}' runtime"
    if card.get("checkpoint") is None:
        return None if profile.get("include_estimators") else "estimators are not included"
    if "models" in profile and card["model_id"] not in profile["models"]:
        return "not selected by this profile"
    hardware = (card.get("runtime") or {}).get("hardware", "cpu")
    if hardware not in profile.get("hardware", ["cpu"]):
        return f"needs {hardware}"
    limit, size = profile.get("max_weights_mb"), weights_mb(card, lock)
    if limit and size and size > limit:
        return f"{size:.0f} MB of weights; this profile allows {limit}"
    lic = card.get("license") or {}
    if lic.get("class") not in profile["license_classes"]:
        return f"licence {lic.get('id')} is {lic.get('class')}"
    if (profile.get("require_license_acceptance") and lic["class"] != "permissive"
            and lic["id"] not in accepted):
        return f"licence '{lic['id']}' was not accepted (--accept-license)"
    return None


def make_plan(catalog, policy: dict, lock: dict, profile_name: str, accepted=()) -> dict:
    """Checkpoints to provision for one profile. One entry per repository revision."""
    if profile_name not in policy["profiles"]:
        raise ProvisionError(f"unknown profile '{profile_name}'; choose from {sorted(policy['profiles'])}")
    profile = policy["profiles"][profile_name]
    runtime = policy["runtimes"][profile["runtime"]]
    known = {c["model_id"] for c in catalog.models}
    absent = sorted(set(profile.get("models", [])) - known)
    if absent:
        raise ProvisionError(f"profile '{profile_name}' names models that are not in the catalogue: {absent}")

    checkpoints: Dict[tuple, dict] = {}
    models, excluded, refs = [], [], {}
    for card in catalog.models:
        reason = exclusion(card, profile, runtime["provides"], accepted, lock)
        if reason:
            excluded.append({"model_id": card["model_id"], "reason": reason})
            continue
        models.append(card["model_id"])
        pin = card.get("checkpoint")
        if not pin:
            continue
        key = (pin["repo_id"], pin["revision"])
        entry = checkpoints.setdefault(key, {
            "repo_id": pin["repo_id"], "revision": pin["revision"], "refs": [], "models": [],
            "license": card["license"]["id"], "files": []})
        entry["models"].append(card["model_id"])
        adapter = adapters.CHECKPOINT_ADAPTERS[card["sktime_class"]]
        wanted = {pin.get("ref")} | ({"main"} if adapter.binding == adapters.HUB_REF else set())
        for ref in sorted(filter(None, wanted)):
            if refs.setdefault((pin["repo_id"], ref), pin["revision"]) != pin["revision"]:
                raise ProvisionError(f"{pin['repo_id']}: two revisions claim the ref '{ref}'")
            if ref not in entry["refs"]:
                entry["refs"].append(ref)
        locked = lock.get("checkpoints", {}).get(f"{pin['repo_id']}@{pin['revision']}")
        if locked is None:
            entry["unlocked"] = True
            continue
        names = {f["path"] for f in entry["files"]}
        for item in locked["files"]:
            single = adapter.binding == adapters.FILE
            weights = item["path"].endswith((".safetensors", ".pth"))
            if single and weights and item["path"] != pin["file"]:
                continue
            if not single and item["path"].endswith(".pth"):
                continue
            if item["path"] not in names:
                entry["files"].append(item)
    out = sorted(checkpoints.values(), key=lambda e: (e["repo_id"], e["revision"]))
    blobs = {(e["repo_id"], f.get("sha256") or f.get("git_oid")): f["size"] for e in out for f in e["files"]}
    return {"profile": profile_name, "runtime": profile["runtime"], "provides": runtime["provides"],
            "policy_version": policy["policy_version"],
            "catalog": {"catalog_id": catalog.catalog_id, "version": catalog.catalog_version,
                        "sha256": catalog.sha256},
            "models": models, "checkpoints": out, "excluded": excluded,
            "total_bytes": sum(blobs.values())}


def require_locked(plan: dict) -> None:
    missing = [f"{c['repo_id']}@{c['revision'][:12]}" for c in plan["checkpoints"] if c.get("unlocked")]
    if missing:
        raise ProvisionError(f"not in {LOCK.name}, run the lock command first: {missing}")


# --------------------------------------------------------------------------- #
# Lock (hub metadata only)
# --------------------------------------------------------------------------- #
def _hub_metadata(repo_id: str, revision: str) -> dict:
    import requests

    response = requests.get(f"https://huggingface.co/api/models/{repo_id}/revision/{revision}",
                            params={"blobs": "true"}, timeout=60,
                            headers={"User-Agent": "model-metadata-lock/1.0"})
    response.raise_for_status()
    return response.json()


def make_lock(catalog, policy: dict, fetch: Callable[[str, str], dict] = _hub_metadata) -> dict:
    """File list, sizes and hashes of every pinned revision. No file is downloaded."""
    wanted: Dict[tuple, set] = {}
    for card in catalog.models:
        pin = card.get("checkpoint")
        if pin:
            wanted.setdefault((pin["repo_id"], pin["revision"]), set()).add(pin.get("file"))
    entries = {}
    for (repo_id, revision), named in sorted(wanted.items()):
        info = fetch(repo_id, revision)
        if info.get("sha") != revision:
            raise ProvisionError(f"{repo_id}: the hub returned {info.get('sha')}, expected {revision}")
        if info.get("gated"):
            raise ProvisionError(f"{repo_id} is gated; provide it as an operator volume instead")
        files = []
        for item in info["siblings"]:
            name = item["rfilename"]
            if name not in named and not any(fnmatch.fnmatch(name, p) for p in policy["file_patterns"]):
                continue
            lfs = item.get("lfs")
            files.append({"path": name, "size": item["size"],
                          **({"sha256": lfs["sha256"]} if lfs else {"git_oid": item["blobId"]})})
        found = {f["path"] for f in files}
        if not any(f["path"].endswith((".safetensors", ".pth")) for f in files) or (named - {None}) - found:
            raise ProvisionError(f"{repo_id}@{revision[:12]}: no usable weight file")
        entries[f"{repo_id}@{revision}"] = {"files": sorted(files, key=lambda f: f["path"])}
    return {"lock_version": "1.0", "catalog_version": catalog.catalog_version, "checkpoints": entries}


# --------------------------------------------------------------------------- #
# Download and inventory
# --------------------------------------------------------------------------- #
def repo_dir(hf_home, repo_id: str) -> Path:
    return Path(hf_home) / "hub" / ("models--" + repo_id.replace("/", "--"))


def hash_file(path) -> Dict[str, str]:
    """sha256, and the git blob id that the hub publishes for small files."""
    size = os.path.getsize(path)
    sha, git = hashlib.sha256(), hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            sha.update(chunk)
            git.update(chunk)
    return {"sha256": sha.hexdigest(), "git_oid": git.hexdigest()}


def _snapshot_download(repo_id: str, revision: str, files: List[str], hf_home: str) -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(repo_id, revision=revision, allow_patterns=files, token=False,
                      cache_dir=str(Path(hf_home) / "hub"))


def download(plan: dict, hf_home: str, fetch: Callable = _snapshot_download) -> None:
    require_locked(plan)
    for item in plan["checkpoints"]:
        fetch(item["repo_id"], item["revision"], [f["path"] for f in item["files"]], hf_home)
        refs = repo_dir(hf_home, item["repo_id"]) / "refs"
        for ref in item["refs"]:
            refs.mkdir(parents=True, exist_ok=True)
            (refs / ref).write_text(item["revision"])


def installed_packages() -> Dict[str, str]:
    from importlib import metadata

    out = {}
    for name in PACKAGES:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return out


def build_inventory(plan: dict, hf_home: str) -> dict:
    """Check every planned file against the lock, then describe what is present."""
    require_locked(plan)
    problems, checkpoints = [], []
    for item in plan["checkpoints"]:
        snapshot = repo_dir(hf_home, item["repo_id"]) / "snapshots" / item["revision"]
        files = []
        for f in item["files"]:
            path = snapshot / f["path"]
            label = f"{item['repo_id']}@{item['revision'][:12]}/{f['path']}"
            if not path.is_file():
                problems.append(f"{label}: missing")
                continue
            digest = hash_file(path)
            expected = "sha256" if "sha256" in f else "git_oid"
            if path.stat().st_size != f["size"] or digest[expected] != f[expected]:
                problems.append(f"{label}: does not match the lock")
                continue
            files.append({"path": f["path"], "size": f["size"], "sha256": digest["sha256"]})
        checkpoints.append({
            "repo_id": item["repo_id"], "revision": item["revision"], "refs": item["refs"],
            "models": item["models"], "license": item["license"], "files": files,
            "snapshot": str(snapshot.relative_to(hf_home))})
    if problems:
        raise ProvisionError("provisioned files are not usable:\n  - " + "\n  - ".join(problems))
    body = {
        "schema_version": INVENTORY_SCHEMA,
        "inventory_id": f"{plan['profile']}-{plan['catalog']['version']}",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "profile": plan["profile"], "policy_version": plan["policy_version"],
        "cache_root": str(hf_home), "catalog": plan["catalog"],
        "runtime": {"name": plan["runtime"], "provides": plan["provides"],
                    "version": os.environ.get("AOB_RUNTIME_VERSION") or None,
                    "python": platform.python_version(), "machine": platform.machine(),
                    "packages": installed_packages()},
        "models": plan["models"], "checkpoints": checkpoints,
    }
    return {**body, "inventory_sha256": tsfm_catalog.canonical_sha256(body)}


# --------------------------------------------------------------------------- #
# Catalogue for one profile
# --------------------------------------------------------------------------- #
def profile_catalog(document: dict, plan: dict, eligible: Optional[Iterable[str]] = None) -> dict:
    """The public catalogue cut down to what a profile provisions.

    Without `eligible` the public statuses are kept, except that a card waiting only for a
    package this image adds (runtime 'preloaded') becomes active. With it (from a release report), exactly
    the eligible models are active and the others stay visible as experimental.
    """
    chosen = set(plan["models"])
    models = [dict(m) for m in document["models"] if m["model_id"] in chosen]
    suffix = plan["profile"]
    if eligible is None:
        for m in models:
            if (m.get("runtime") or {}).get("profile") == "preloaded":
                m["status"] = "active"
    else:
        eligible = set(eligible)
        suffix += "-released"
        for m in models:
            m["status"] = "active" if m["model_id"] in eligible else "experimental"
    out = {k: v for k, v in document.items() if k not in ("models", "candidates", "$schema")}
    return {**out, "catalog_id": f"{document['catalog_id']}-{suffix}", "models": models}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def write_json(path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def summary(plan: dict) -> str:
    lines = [f"profile {plan['profile']} on runtime '{plan['runtime']}', catalogue "
             f"{plan['catalog']['version']}: {len(plan['models'])} models, "
             f"{len(plan['checkpoints'])} checkpoints, {plan['total_bytes'] / 1e9:.2f} GB"]
    for c in plan["checkpoints"]:
        size = sum(f["size"] for f in c["files"]) / 1e6
        lines.append(f"  {c['repo_id']}@{c['revision'][:12]}  {size:8.1f} MB  {c['license']}  "
                     f"{', '.join(c['models'])}{'  NOT LOCKED' if c.get('unlocked') else ''}")
    lines += [f"  excluded {e['model_id']}: {e['reason']}" for e in plan["excluded"]]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["plan", "lock", "download", "inventory", "catalog"])
    parser.add_argument("--catalog", default=tsfm_catalog.BUNDLED_CATALOG)
    parser.add_argument("--policy", default=str(POLICY))
    parser.add_argument("--lock-file", default=str(LOCK))
    parser.add_argument("--profile", default="core-cpu")
    parser.add_argument("--accept-license", action="append", default=[], metavar="ID")
    parser.add_argument("--hf-home", default=os.environ.get("HF_HOME", "/opt/hf"))
    parser.add_argument("--inventory", default="/opt/tsfm/inventory.json")
    parser.add_argument("--eligibility", help="release report; its eligible models become active")
    parser.add_argument("--out", help="output file for `catalog`")
    parser.add_argument("--json", action="store_true", help="print the plan as JSON")
    args = parser.parse_args(argv)
    try:
        catalog = tsfm_catalog.validate(tsfm_catalog.read(args.catalog))
        policy = read_json(args.policy)
        if args.command == "lock":
            write_json(args.lock_file, make_lock(catalog, policy))
            return 0
        lock = read_json(args.lock_file) if os.path.isfile(args.lock_file) else {}
        plan = make_plan(catalog, policy, lock, args.profile, args.accept_license)
        if args.command == "plan":
            print(json.dumps(plan, indent=2) if args.json else summary(plan))
        elif args.command == "catalog":
            if not args.out:
                parser.error("catalog needs --out")
            eligible = read_json(args.eligibility)["eligible_models"] if args.eligibility else None
            write_json(args.out, profile_catalog(read_json(args.catalog), plan, eligible))
            tsfm_catalog.validate(tsfm_catalog.read(args.out))
        else:
            if args.command == "download":
                download(plan, args.hf_home)
            inventory = build_inventory(plan, args.hf_home)
            write_json(args.inventory, inventory)
            print(f"{args.inventory}: {len(inventory['checkpoints'])} checkpoints, "
                  f"sha256 {inventory['inventory_sha256']}")
        return 0
    except (ProvisionError, tsfm_catalog.CatalogError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
