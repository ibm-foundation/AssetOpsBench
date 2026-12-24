"""Synthetic cards, hub answers and weights for the offline TSFM tests. Nothing is downloaded."""

import hashlib
import json

import pytest

from couchdb import tsfm_catalog
from runtime.tsfm import provision_models as P

SHA, SHA2 = "a" * 40, "b" * 40
TTM = "sktime.forecasting.ttm.TinyTimeMixerForecaster"
WEIGHTS = {SHA: b"synthetic weights one", SHA2: b"synthetic weights two"}


def pinned(mid, sha=SHA, repo="org/m", **over):
    return {"model_id": mid, "version": "1", "status": "active", "availability": "provisionable",
            "description": "synthetic card", "task_ids": ["tsfm_forecasting"], "training_regime": "zero_shot",
            "model_family": "Fake", "sktime_class": TTM,
            "params": {"model_path": repo, "revision": sha, "fit_strategy": "zero-shot"},
            "checkpoint": {"repo_id": repo, "revision": sha}, "capabilities": {"through_mcp": "x"},
            "runtime": {"profile": "scientific", "hardware": "cpu"},
            "license": {"id": "apache-2.0", "class": "permissive"}, **over}


def estimator(mid="naive", **over):
    card = pinned(mid, sktime_class="sktime.forecasting.naive.NaiveForecaster", params={"strategy": "last"},
                  training_regime="fit_on_series", availability="classical", **over)
    del card["checkpoint"]
    return card


def catalog_file(tmp_path, *cards):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"schema_version": "1.0", "catalog_id": "synthetic", "catalog_version": "1",
                                "models": list(cards)}))
    return str(path)


def read(path):
    return tsfm_catalog.validate(tsfm_catalog.read(path))


def hub(repo_id, revision):
    """What the hub's metadata endpoint would answer."""
    data = WEIGHTS[revision]
    return {"sha": revision, "gated": False, "siblings": [
        {"rfilename": "model.safetensors", "size": len(data), "blobId": "x", "lfs": {"sha256": hashlib.sha256(data).hexdigest()}},
        {"rfilename": "config.json", "size": 2, "blobId": hashlib.sha1(b"blob 2\0{}").hexdigest()},
        {"rfilename": "model.ckpt", "size": 9, "blobId": "y"}, {"rfilename": "modeling.py", "size": 9, "blobId": "z"}]}


def fake_download(repo_id, revision, files, hf_home):
    folder = P.repo_dir(hf_home, repo_id) / "snapshots" / revision
    folder.mkdir(parents=True, exist_ok=True)
    for name in files:
        (folder / name).write_bytes(WEIGHTS[revision] if name.endswith("safetensors") else b"{}")


POLICY = {"policy_version": "t", "file_patterns": ["*.json", "*.safetensors"],
          "runtimes": {"scientific": {"provides": ["scientific"]},
                       "operator": {"provides": ["scientific", "operator"]}},
          "profiles": {"all": {"runtime": "scientific", "license_classes": ["permissive"], "include_estimators": True},
                       "op": {"runtime": "operator", "license_classes": ["permissive", "non_commercial"],
                              "require_license_acceptance": True, "include_estimators": True}}}


@pytest.fixture
def provisioned(tmp_path):
    path = catalog_file(tmp_path, pinned("one"), pinned("alias"), pinned("two", SHA2), estimator())
    catalog = read(path)
    plan = P.make_plan(catalog, POLICY, P.make_lock(catalog, POLICY, hub), "all")
    home = tmp_path / "hf"
    P.download(plan, str(home), fake_download)
    inventory = P.build_inventory(plan, str(home))
    P.write_json(tmp_path / "inventory.json", inventory)
    return type("Env", (), {"catalog": catalog, "path": path, "plan": plan, "home": home, "inventory": inventory,
                            "inventory_path": str(tmp_path / "inventory.json"), "tmp": tmp_path})
