"""Read, validate and identify a TSFM model catalogue before anything is written.

Standard library only, so it runs wherever the CouchDB loader runs. It never imports an
estimator, reads weights or uses the network.

A catalogue is either
  * an object: {"schema_version", "catalog_id", "catalog_version", "models": [...],
    "candidates": [...]}  (see shared/tsfm/model_catalog.schema.json), or
  * a bare list of cards, the format used before schema 1.0. Existing files keep loading.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

try:  # package (python -m couchdb.init_data) or script (python3 /couchdb/init_data.py)
    from . import tsfm_adapters as adapters
except ImportError:
    import tsfm_adapters as adapters

COLLECTION = "model_catalog"
ENV_CATALOG = "AOB_MODEL_CATALOG"
ENV_INVENTORY = "TSFM_MODEL_INVENTORY"
ENV_WEIGHT_ROOTS = "TSFM_WEIGHT_ROOTS"
SUPPORTED_SCHEMA_MAJOR = 1
BUNDLED_CATALOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "scenarios_data", "shared", "tsfm", "model_catalog.json")
LEGACY_SCHEMA = "legacy-list"

STATUSES = ("active", "experimental", "deprecated", "superseded")
AVAILABILITY = ("provisionable", "requires_runtime", "requires_adapter", "experimental",
                "restricted", "deprecated", "classical", "negative_control")
REGIMES = ("zero_shot", "fit_on_series", "fine_tune")
RUNTIMES = ("scientific", "preloaded", "extended", "source_adapters", "operator")
LICENSE_CLASSES = ("permissive", "conditional", "non_commercial", "unverified")
TASK_IDS = ("tsfm_forecasting", "tsfm_regression", "tsfm_classification", "tsfm_clustering",
            "tsfm_anomaly_detection", "tsfm_imputation", "tsfm_similarity_search",
            "tsfm_evaluation")

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
# Never legitimate in a card: they run remote code, pass options through or carry a secret.
_FORBIDDEN_PARAMS = {"trust_remote_code", "token", "use_auth_token", "api_key", "password",
                     "hf_kwargs", "callbacks", "compute_metrics"}
# Older files may still carry these; a schema 1.x catalogue may not.
_FORBIDDEN_IN_1X = {"ignore_deps"}


class CatalogError(ValueError):
    """The selected catalogue cannot be used. Lists every problem found."""

    def __init__(self, source: str, problems: Iterable[str]):
        self.source, self.problems = source, list(problems)
        super().__init__(f"model catalogue {source} rejected:\n  - " + "\n  - ".join(self.problems))


@dataclass
class Catalog:
    source: str
    origin: str  # cli | environment | manifest | bundled
    sha256: str
    models: List[dict]
    schema_version: str = LEGACY_SCHEMA
    catalog_id: Optional[str] = None
    catalog_version: Optional[str] = None
    candidates: List[dict] = field(default_factory=list)

    def active(self) -> List[dict]:
        return [m for m in self.models if m.get("status", "active") == "active"]


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key {key!r}")
        out[key] = value
    return out


def parse(raw: bytes, source: str, origin: str) -> Catalog:
    """Parse catalogue bytes. Raises CatalogError; does not check the cards."""
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except ValueError as exc:
        raise CatalogError(source, [f"not valid JSON: {exc}"]) from exc
    sha = hashlib.sha256(raw).hexdigest()
    if isinstance(data, list):
        return Catalog(source, origin, sha, data)
    if not isinstance(data, dict) or "models" not in data:
        raise CatalogError(source, ["expected a list of cards, or an object with a 'models' list"])
    problems = []
    version = data.get("schema_version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+", version):
        problems.append("schema_version must be a 'major.minor' string")
    elif int(version.split(".")[0]) != SUPPORTED_SCHEMA_MAJOR:
        problems.append(f"schema_version {version} is not supported (this loader reads "
                        f"{SUPPORTED_SCHEMA_MAJOR}.x)")
    for key in ("catalog_id", "catalog_version"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            problems.append(f"{key} is required")
    for key in ("models", "candidates"):
        if not isinstance(data.get(key, []), list):
            problems.append(f"{key} must be a list")
    unknown = set(data) - {"$schema", "schema_version", "catalog_id", "catalog_version",
                           "description", "models", "candidates"}
    if unknown:
        problems.append(f"unknown top-level fields: {sorted(unknown)}")
    if problems:
        raise CatalogError(source, problems)
    return Catalog(source, origin, sha, data["models"], version, data["catalog_id"],
                   data["catalog_version"], data.get("candidates", []))


def read(path: str, origin: str = "cli") -> Catalog:
    """Read a local catalogue file. URLs and missing files are errors."""
    if "://" in str(path):
        raise CatalogError(str(path), ["only local files are accepted"])
    if not os.path.isfile(path):
        raise CatalogError(str(path), ["file not found"])
    with open(path, "rb") as handle:
        return parse(handle.read(), os.path.abspath(path), origin)


# --------------------------------------------------------------------------- #
# Card validation
# --------------------------------------------------------------------------- #
def weight_roots() -> List[str]:
    """Directories the operator mounts for external weights (absolute, read-only)."""
    raw = os.environ.get(ENV_WEIGHT_ROOTS, "")
    return [os.path.realpath(p) for p in raw.split(os.pathsep) if p.strip()]


def _path_problem(value: str, roots: List[str], allow_relative: bool) -> Optional[str]:
    if "://" in value:
        return "URLs are not allowed"
    if "\x00" in value or "\\" in value or value.startswith("~"):
        return "unsafe characters"
    if ".." in value.split("/"):
        return "path traversal"
    if os.path.isabs(value):
        real = os.path.realpath(value)
        if any(real == r or real.startswith(r + os.sep) for r in roots):
            return None
        return f"absolute path is outside {ENV_WEIGHT_ROOTS}"
    if allow_relative or _REPO.match(value):
        return None
    return "expected a Hugging Face id 'owner/name' or an absolute path under an allowed root"


def _param_problems(params: Any, where: str, roots: List[str], versioned: bool) -> List[str]:
    out: List[str] = []
    names = set(adapters.path_params())
    forbidden = _FORBIDDEN_PARAMS | (_FORBIDDEN_IN_1X if versioned else set())

    def walk(node, at):
        if isinstance(node, dict):
            if "_target_" in node:
                target = node["_target_"]
                if not isinstance(target, str) or not adapters.is_allowed(target):
                    out.append(f"{at}: _target_ {target!r} is not an allowed estimator class")
            for key, value in node.items():
                if key in forbidden and value not in (None, False):
                    out.append(f"{at}.{key}: parameter is not allowed in a catalogue")
                if key in names and value is not None:
                    bad = ("must be a string" if not isinstance(value, str)
                           else _path_problem(value, roots, allow_relative=not versioned))
                    if bad:
                        out.append(f"{at}.{key}: {bad}")
                walk(value, f"{at}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{at}[{i}]")
        elif isinstance(node, str) and "://" in node:
            out.append(f"{at}: URLs are not allowed in params")

    walk(params, where)
    return out


def _is_length(value) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 0)


def card_problems(card: Any, *, versioned: bool, roots: List[str]) -> List[str]:
    """Every problem in one card. `versioned` applies the schema 1.x requirements."""
    if not isinstance(card, dict):
        return ["card is not an object"]
    out: List[str] = []
    mid = card.get("model_id")
    if not isinstance(mid, str) or not _ID.match(mid):
        out.append("model_id must match [A-Za-z0-9._-] and start with a letter or digit")
    if not isinstance(card.get("description"), str) or len(card["description"].strip()) < 3:
        out.append("description is required")
    tasks = card.get("task_ids")
    if not isinstance(tasks, list) or not tasks:
        out.append("task_ids must be a non-empty list")
    elif [t for t in tasks if t not in TASK_IDS]:
        out.append(f"unknown task_ids {[t for t in tasks if t not in TASK_IDS]}")
    status = card.get("status", "active")
    if status not in STATUSES and (versioned or not isinstance(status, str)):
        # legacy lists use other words too; anything but "active" is simply not listed
        out.append(f"status must be one of {STATUSES}")
    for key in ("context_length", "prediction_length"):
        if not _is_length(card.get(key)):
            out.append(f"{key} must be a non-negative integer or null")
    regime = card.get("training_regime")
    if regime is not None and regime not in REGIMES:
        out.append(f"training_regime must be one of {REGIMES}")
    reserved = [k for k in card if k.startswith("_") and k != "_id"]
    if reserved:
        out.append(f"reserved fields {reserved}")
    if card.get("_id") not in (None, f"model:{mid}"):
        out.append("_id must be omitted or equal 'model:<model_id>'")

    cls = card.get("sktime_class")
    if cls is not None and (not isinstance(cls, str) or not adapters.is_allowed(cls)):
        out.append(f"sktime_class {cls!r} is not an allowed estimator class")
    params = card.get("params")
    if params is not None and not isinstance(params, dict):
        out.append("params must be an object")
        params = None
    params = params or {}
    out += _param_problems(params, "params", roots, versioned)
    if isinstance(card.get("artifact_path"), str):
        bad = _path_problem(card["artifact_path"], roots, allow_relative=True)
        if bad:
            out.append(f"artifact_path: {bad}")
    if card.get("hf_repo") is not None and not (
            isinstance(card["hf_repo"], str) and _REPO.match(card["hf_repo"])):
        out.append("hf_repo must be 'owner/name'")
    if card.get("remote_endpoint") and versioned:
        out.append("remote_endpoint is not supported for offline execution")

    checkpoint = card.get("checkpoint")
    adapter = adapters.CHECKPOINT_ADAPTERS.get(cls) if isinstance(cls, str) else None
    if checkpoint is not None:
        out += _checkpoint_problems(checkpoint, params, adapter, cls)
    if not versioned:
        return out

    if not isinstance(card.get("version"), str) or not card["version"].strip():
        out.append("version is required")
    if card.get("availability") not in AVAILABILITY:
        out.append(f"availability must be one of {AVAILABILITY}")
    runtime = card.get("runtime")
    if not isinstance(runtime, dict) or runtime.get("profile") not in RUNTIMES:
        out.append(f"runtime.profile must be one of {RUNTIMES}")
    lic = card.get("license")
    if not isinstance(lic, dict) or lic.get("class") not in LICENSE_CLASSES or not lic.get("id"):
        out.append(f"license needs an id and a class from {LICENSE_CLASSES}")
    if not isinstance(card.get("capabilities"), dict):
        out.append("capabilities is required")
    if card.get("status", "active") in ("active", "experimental"):
        if not cls:
            out.append("sktime_class is required for an active or experimental card")
        if regime is None:
            out.append("training_regime is required, because wrappers differ in what fit() does")
        if adapter and checkpoint is None and not os.path.isabs(
                str(params.get(adapter.path_param, ""))):
            out.append("a pretrained adapter needs a pinned checkpoint {repo_id, revision}")
    if (cls == "sktime.forecasting.ttm.TinyTimeMixerForecaster" and regime == "zero_shot"
            and params.get("fit_strategy") != "zero-shot"):
        out.append("TTM fine-tunes by default; a zero_shot card must set fit_strategy='zero-shot'")
    return out


def _checkpoint_problems(checkpoint, params, adapter, cls) -> List[str]:
    if not isinstance(checkpoint, dict):
        return ["checkpoint must be an object"]
    out = []
    unknown = set(checkpoint) - {"repo_id", "revision", "ref", "file"}
    if unknown:
        out.append(f"checkpoint has unknown fields {sorted(unknown)}")
    if not isinstance(checkpoint.get("repo_id"), str) or not _REPO.match(checkpoint["repo_id"]):
        out.append("checkpoint.repo_id must be 'owner/name'")
    if not isinstance(checkpoint.get("revision"), str) or not _SHA.match(checkpoint["revision"]):
        out.append("checkpoint.revision must be a full 40-character commit hash")
    ref = checkpoint.get("ref")
    if ref is not None and (not isinstance(ref, str) or not _ID.match(ref)):
        out.append("checkpoint.ref must be a plain branch name")
    if adapter is None:
        out.append(f"{cls} does not take a checkpoint")
        return out
    name = checkpoint.get("file")
    if adapter.binding == adapters.FILE:
        if not isinstance(name, str) or os.path.isabs(name) or ".." in name.split("/"):
            out.append("checkpoint.file must be a relative path inside the repository")
    elif name is not None:
        out.append("checkpoint.file is only used by single-file adapters")
    if params.get(adapter.path_param) != checkpoint.get("repo_id"):
        out.append(f"params.{adapter.path_param} must equal checkpoint.repo_id")
    if adapter.revision_param and params.get(adapter.revision_param) != checkpoint.get("revision"):
        out.append(f"params.{adapter.revision_param} must equal checkpoint.revision")
    return out


def validate(catalog: Catalog) -> Catalog:
    """Check every card. Raises CatalogError listing all problems; returns the catalogue."""
    roots, problems, seen = weight_roots(), [], set()
    versioned = catalog.schema_version != LEGACY_SCHEMA
    if not catalog.models:
        problems.append("the catalogue has no models")
    for i, card in enumerate(catalog.models):
        mid = card.get("model_id") if isinstance(card, dict) else None
        label = mid if isinstance(mid, str) else f"models[{i}]"
        problems += [f"{label}: {p}" for p in card_problems(card, versioned=versioned, roots=roots)]
        if isinstance(mid, str):
            if mid in seen:
                problems.append(f"{mid}: duplicate model_id")
            seen.add(mid)
    for i, item in enumerate(catalog.candidates):
        cid = item.get("candidate_id") if isinstance(item, dict) else None
        if not isinstance(cid, str) or not _ID.match(cid) or not item.get("reason"):
            problems.append(f"candidates[{i}]: candidate_id and reason are required")
        elif cid in seen:
            problems.append(f"{cid}: candidate_id duplicates another entry")
        else:
            seen.add(cid)
    if problems:
        raise CatalogError(catalog.source, problems)
    return catalog


# --------------------------------------------------------------------------- #
# Provisioned inventory
# --------------------------------------------------------------------------- #
def load_inventory(path: str) -> dict:
    """Read an inventory and check its own checksum. File hashes are verify_inventory's job."""
    try:
        with open(path, encoding="utf-8") as handle:
            inventory = json.load(handle)
    except (OSError, ValueError) as exc:
        raise CatalogError(str(path), [f"model inventory is unreadable: {exc}"]) from exc
    if not isinstance(inventory, dict) or not isinstance(inventory.get("checkpoints"), list):
        raise CatalogError(str(path), ["model inventory has no checkpoints list"])
    body = {k: v for k, v in inventory.items() if k != "inventory_sha256"}
    if inventory.get("inventory_sha256") != canonical_sha256(body):
        raise CatalogError(str(path), ["model inventory checksum does not match its content"])
    return inventory


def find_checkpoint(inventory: dict, repo_id: str, revision: str) -> Optional[dict]:
    for item in inventory["checkpoints"]:
        if item.get("repo_id") == repo_id and (
                item.get("revision") == revision or revision in item.get("refs", [])):
            return item
    return None


def inventory_problems(cards: Iterable[dict], inventory: dict) -> List[str]:
    """Why these cards could not run offline on this inventory. Empty means none found."""
    out = []
    provides = set((inventory.get("runtime") or {}).get("provides") or [])
    for card in cards:
        mid, cls = card.get("model_id"), card.get("sktime_class")
        need = (card.get("runtime") or {}).get("profile")
        if need and need != "operator" and need not in provides:
            out.append(f"{mid}: needs the '{need}' runtime; this image provides {sorted(provides)}")
        adapter = adapters.CHECKPOINT_ADAPTERS.get(cls)
        if not adapter:
            continue
        params, pin = card.get("params") or {}, card.get("checkpoint")
        target = params.get(adapter.path_param)
        if pin:
            repo_id, revision = pin["repo_id"], pin["revision"]
        elif isinstance(target, str) and os.path.isabs(target):
            if not os.path.exists(target):
                out.append(f"{mid}: external weights not found at the configured path")
            continue
        elif isinstance(target, str):
            repo_id, revision = target, params.get("revision") or "main"
        else:
            out.append(f"{mid}: no checkpoint is configured")
            continue
        item = find_checkpoint(inventory, repo_id, revision)
        if item is None:
            out.append(f"{mid}: weights {repo_id}@{revision[:12]} are not in the inventory")
        elif pin and pin.get("file") and pin["file"] not in {f["path"] for f in item["files"]}:
            out.append(f"{mid}: {pin['file']} is not in the inventory")
        elif adapter.binding == adapters.HUB_REF and "main" not in item.get("refs", []):
            out.append(f"{mid}: this adapter loads 'main', which is not the pinned revision")
    return out


def check_inventory(catalog: Catalog, inventory: dict) -> None:
    problems = inventory_problems(catalog.active(), inventory)
    if problems:
        raise CatalogError(catalog.source, problems)


# --------------------------------------------------------------------------- #
# Provenance
# --------------------------------------------------------------------------- #
def provenance(catalog: Catalog, inventory: Optional[dict] = None,
               scenario_id: Any = None) -> Dict[str, Any]:
    """What was loaded, for the operator's records. Not written to an agent-visible database."""
    runtime = (inventory or {}).get("runtime") or {}
    return {
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scenario_id": scenario_id,
        "catalog": {
            "origin": catalog.origin, "source": catalog.source, "sha256": catalog.sha256,
            "schema_version": catalog.schema_version, "catalog_id": catalog.catalog_id,
            "catalog_version": catalog.catalog_version, "models": len(catalog.models),
            "active_model_ids": sorted(m["model_id"] for m in catalog.active()),
        },
        "inventory": None if inventory is None else {
            "inventory_id": inventory.get("inventory_id"),
            "schema_version": inventory.get("schema_version"),
            "sha256": inventory.get("inventory_sha256"), "profile": inventory.get("profile"),
        },
        "runtime": {"name": runtime.get("name"), "version": runtime.get("version"),
                    "image_digest": os.environ.get("AOB_IMAGE_DIGEST") or None},
    }
