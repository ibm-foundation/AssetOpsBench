"""Check an offline inventory against the files on disk. Reads files only; no model import.

    python -m runtime.tsfm.verify_inventory --inventory /opt/tsfm/inventory.json --hf-home /opt/hf
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List

from couchdb import tsfm_catalog

from .provision_models import hash_file, repo_dir

OFFLINE = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
SECRETS = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")


def verify(inventory: dict, hf_home: str, *, hashes: bool = True) -> List[str]:
    """Problems found. Empty means the inventory describes the cache exactly."""
    problems, root = [], Path(hf_home).resolve()
    for item in inventory["checkpoints"]:
        label = f"{item['repo_id']}@{item['revision'][:12]}"
        snapshot = root / item["snapshot"]
        if snapshot != repo_dir(root, item["repo_id"]) / "snapshots" / item["revision"]:
            problems.append(f"{label}: unexpected snapshot path")
            continue
        listed = {f["path"] for f in item["files"]}
        for f in item["files"]:
            path = snapshot / f["path"]
            if not path.is_file():
                problems.append(f"{label}/{f['path']}: missing")
            elif not path.resolve().is_relative_to(root):
                problems.append(f"{label}/{f['path']}: links outside the model cache")
            elif path.stat().st_size != f["size"]:
                problems.append(f"{label}/{f['path']}: size differs")
            elif hashes and hash_file(path)["sha256"] != f["sha256"]:
                problems.append(f"{label}/{f['path']}: checksum differs")
        if snapshot.is_dir():
            for path in snapshot.rglob("*"):
                name = path.relative_to(snapshot).as_posix()
                if not path.is_dir() and name not in listed:
                    problems.append(f"{label}/{name}: present but not in the inventory")
        for ref in item.get("refs", []):
            path = repo_dir(root, item["repo_id"]) / "refs" / ref
            if not path.is_file() or path.read_text().strip() != item["revision"]:
                problems.append(f"{label}: ref '{ref}' does not point at this revision")
    return problems


def environment_problems(environ=os.environ) -> List[str]:
    """Settings that would allow a download, or a credential that should not be here."""
    out = [f"{name} must be 1" for name in OFFLINE if environ.get(name) != "1"]
    return out + [f"{name} is set; the offline image needs no credential" for name in SECRETS if environ.get(name)]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inventory", default=os.environ.get("TSFM_MODEL_INVENTORY", "/opt/tsfm/inventory.json"))
    parser.add_argument("--hf-home", default=os.environ.get("HF_HOME", "/opt/hf"))
    parser.add_argument("--quick", action="store_true", help="check names and sizes, not checksums")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        inventory = tsfm_catalog.load_inventory(args.inventory)
        problems = environment_problems() + verify(inventory, args.hf_home, hashes=not args.quick)
    except tsfm_catalog.CatalogError as exc:
        inventory, problems = {}, exc.problems
    if args.json:
        print(json.dumps({"status": "FAIL" if problems else "PASS", "problems": problems,
                          "inventory_sha256": inventory.get("inventory_sha256")}, indent=2))
    else:
        print("\n".join(f"FAIL {p}" for p in problems) or
              f"PASS {len(inventory['checkpoints'])} checkpoints match the inventory")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
