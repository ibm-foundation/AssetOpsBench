"""Bind catalogue cards to the checkpoints provisioned in this image.

TSFM_MODEL_INVENTORY names the inventory written by runtime/tsfm/provision_models.py. Without
it nothing changes: cards resolve through the Hugging Face cache as before. With it, a card's
pinned revision is served from its own local snapshot, so two revisions of one repository can
coexist and a missing checkpoint fails before any model code runs.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

from couchdb import tsfm_adapters as adapters
from couchdb import tsfm_catalog


class WeightsUnavailable(ValueError):
    """The pinned checkpoint is not provisioned in this runtime."""


@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> dict:
    return tsfm_catalog.load_inventory(path)


def current() -> Optional[dict]:
    path = os.environ.get(tsfm_catalog.ENV_INVENTORY, "").strip()
    if not path:
        return None
    if not os.path.isfile(path):
        raise WeightsUnavailable(f"{tsfm_catalog.ENV_INVENTORY} is set but the file is missing")
    return _load(path, os.path.getmtime(path))


def snapshot_dir(item: dict) -> str:
    """Absolute snapshot directory, confined to the inventory's cache root."""
    root = os.path.realpath(os.environ.get("HF_HOME") or item.get("cache_root") or "/opt/hf")
    path = os.path.realpath(os.path.join(root, item["snapshot"]))
    if not path.startswith(root + os.sep):
        raise WeightsUnavailable("inventory snapshot path leaves the model cache")
    return path


def check(card: dict) -> tuple:
    """(available, problem). available is None without an inventory or a pinned checkpoint."""
    if not card.get("checkpoint") or not os.environ.get(tsfm_catalog.ENV_INVENTORY, "").strip():
        return None, None
    try:
        bind(card)
    except ValueError as exc:
        return False, str(exc)
    return True, None


def bind(card: dict) -> dict:
    """Return the card with its checkpoint parameter pointing at the provisioned copy.

    Only a pinned card is bound, and only while its path parameter still names the pinned
    repository. A caller who replaced the path asked for other weights, and one who changed
    only the revision gets an error instead of the pinned weights under another name.
    """
    pin, adapter = card.get("checkpoint"), adapters.CHECKPOINT_ADAPTERS.get(card.get("sktime_class"))
    if not pin or not adapter:
        return card
    inventory = current()
    if inventory is None:
        return card
    params = dict(card.get("params") or {})
    if params.get(adapter.path_param) != pin["repo_id"]:
        return card
    name = card.get("model_id") or pin["repo_id"]
    if adapter.revision_param and params.get(adapter.revision_param) not in (
            None, pin["revision"], pin.get("ref")):
        raise WeightsUnavailable(
            f"model '{name}' is pinned to {pin['revision'][:12]}; use the card for the other revision")
    problems = tsfm_catalog.inventory_problems([card], inventory)
    if problems:
        raise WeightsUnavailable("; ".join(problems))
    item = tsfm_catalog.find_checkpoint(inventory, pin["repo_id"], pin["revision"])
    path = snapshot_dir(item)
    if adapter.binding == adapters.FILE:
        path = os.path.join(path, pin["file"])
    if not os.path.exists(path):
        raise WeightsUnavailable(f"model '{name}' is listed in the inventory but its files are missing")
    if adapter.binding != adapters.HUB_REF:
        params[adapter.path_param] = path
    return {**card, "params": params}
