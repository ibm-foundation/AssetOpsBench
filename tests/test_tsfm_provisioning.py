"""Plan, lock, download and inventory with fakes: no weights, model packages or network."""

import sys

import pytest

from couchdb import tsfm_adapters, tsfm_catalog
from runtime.tsfm import provision_models as P, verify_inventory as V
from tsfm_fakes import POLICY, SHA, SHA2, catalog_file, estimator, hub, pinned, provisioned, read  # noqa: F401 - provisioned is a fixture


# ---- plan, lock, inventory ----------------------------------------------------------------
def test_plan_deduplicates_and_keeps_revisions_apart(provisioned):
    plan = provisioned.plan
    assert [(c["revision"], c["models"]) for c in plan["checkpoints"]] == [(SHA, ["one", "alias"]), (SHA2, ["two"])]
    assert {f["path"] for c in plan["checkpoints"] for f in c["files"]} == {"model.safetensors", "config.json"}
    assert plan["models"] == ["one", "alias", "two", "naive"]


def test_restricted_models_need_a_named_acceptance(tmp_path):
    nc = pinned("nc", license={"id": "cc-by-nc-4.0", "class": "non_commercial"})
    catalog = read(catalog_file(tmp_path, nc, estimator()))
    lock = P.make_lock(catalog, POLICY, hub)
    assert P.make_plan(catalog, POLICY, lock, "all")["checkpoints"] == []
    refused = P.make_plan(catalog, POLICY, lock, "op")
    assert "not accepted" in refused["excluded"][0]["reason"]
    assert P.make_plan(catalog, POLICY, lock, "op", ["cc-by-nc-4.0"])["models"] == ["nc", "naive"]


def test_lock_refuses_gated_moved_or_empty_repositories(tmp_path):
    catalog = read(catalog_file(tmp_path, pinned("one")))
    for change, text in [({"gated": "auto"}, "gated"), ({"sha": SHA2}, "expected"), ({"siblings": []}, "no usable")]:
        with pytest.raises(P.ProvisionError, match=text):
            P.make_lock(catalog, POLICY, lambda r, s: {**hub(r, s), **change})


def test_conflicting_refs_and_unlocked_models_are_errors(tmp_path):
    def ref(mid, sha):
        return pinned(mid, sha, checkpoint={"repo_id": "org/m", "revision": sha, "ref": "main"})

    catalog = read(catalog_file(tmp_path, ref("a", SHA), ref("b", SHA2)))
    with pytest.raises(P.ProvisionError, match="two revisions claim"):
        P.make_plan(catalog, POLICY, {}, "all")
    plan = P.make_plan(read(catalog_file(tmp_path, pinned("a"))), POLICY, {}, "all")
    with pytest.raises(P.ProvisionError, match="lock command"):
        P.download(plan, str(tmp_path), lambda *a: pytest.fail("must not download"))


def test_shipped_policy_and_lock_cover_the_shipped_catalogue():
    catalog, policy, lock = read(tsfm_catalog.BUNDLED_CATALOG), P.read_json(P.POLICY), P.read_json(P.LOCK)
    licences = {c["license"]["id"] for c in catalog.models}
    for name in policy["profiles"]:
        P.require_locked(P.make_plan(catalog, policy, lock, name, licences))
    for name in ("core-cpu", "full-cpu", "optional-gpu", "source-adapters"):
        for item in P.make_plan(catalog, policy, lock, name)["checkpoints"]:
            assert "nc" not in item["license"] and "mistral" not in item["license"].lower()


def test_every_profile_states_and_applies_its_size_and_hardware_rule():
    catalog, policy, lock = read(tsfm_catalog.BUNDLED_CATALOG), P.read_json(P.POLICY), P.read_json(P.LOCK)
    cards = {c["model_id"]: c for c in catalog.models}
    for name, profile in policy["profiles"].items():
        assert {"hardware", "max_weights_mb"} <= set(profile)
        for mid in P.make_plan(catalog, policy, lock, name)["models"]:
            if cards[mid].get("checkpoint"):
                assert cards[mid]["runtime"]["hardware"] in profile["hardware"]
                assert 0 < P.weights_mb(cards[mid], lock) <= (profile["max_weights_mb"] or float("inf"))
    core = P.make_plan(catalog, policy, lock, "core-cpu")
    assert set(policy["profiles"]["core-cpu"]["models"]) <= set(core["models"])  # nothing listed is too large
    full = P.make_plan(catalog, policy, lock, "full-cpu")
    assert "1538 MB" in next(e["reason"] for e in full["excluded"] if e["model_id"] == "patchtst_fm_r2")
    assert {"patchtst_fm_r2", "chronos_3_base"} <= set(P.make_plan(catalog, policy, lock, "optional-gpu")["models"])


def test_plan_opens_no_model_package(monkeypatch, capsys):
    for name in ("torch", "transformers", "sktime", "huggingface_hub"):
        monkeypatch.setitem(sys.modules, name, None)  # importing it would now fail
    assert P.main(["plan", "--profile", "core-cpu"]) == 0
    assert "core-cpu" in capsys.readouterr().out


def test_inventory_detects_damage(provisioned):
    home, inventory = str(provisioned.home), provisioned.inventory
    assert V.verify(inventory, home) == []
    folder = P.repo_dir(home, "org/m") / "snapshots" / SHA
    (folder / "extra.py").write_text("x = 1")
    (folder / "config.json").write_text("[]")
    (P.repo_dir(home, "org/m") / "snapshots" / SHA2 / "config.json").unlink()
    text = " ".join(V.verify(inventory, home))
    assert "checksum differs" in text and "not in the inventory" in text and "missing" in text


def test_wrong_download_never_becomes_an_inventory(provisioned):
    path = P.repo_dir(provisioned.home, "org/m") / "snapshots" / SHA / "model.safetensors"
    path.write_bytes(b"synthetic weights 0ne")
    with pytest.raises(P.ProvisionError, match="does not match the lock"):
        P.build_inventory(provisioned.plan, str(provisioned.home))


def test_environment_must_be_offline_and_hold_no_credential():
    assert V.environment_problems({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}) == []
    assert len(V.environment_problems({"HF_HUB_OFFLINE": "0", "HF_TOKEN": "synthetic"})) == 3


def test_released_catalogue_activates_only_eligible_models(provisioned):
    document = P.read_json(provisioned.path)
    out = P.profile_catalog(document, provisioned.plan, ["two"])
    assert {m["model_id"]: m["status"] for m in out["models"]} == {
        "one": "experimental", "alias": "experimental", "two": "active", "naive": "experimental"}
    path = provisioned.tmp / "released.json"
    P.write_json(path, out)
    tsfm_catalog.check_inventory(read(str(path)), provisioned.inventory)
    assert document["models"][0]["status"] == "active"


def test_auto_arima_is_active_only_where_its_package_is_installed():
    document, policy, lock = P.read_json(tsfm_catalog.BUNDLED_CATALOG), P.read_json(P.POLICY), P.read_json(P.LOCK)
    status = lambda d: next(m["status"] for m in d["models"] if m["model_id"] == "auto_arima")
    assert status(document) == "experimental"
    for name in policy["profiles"]:
        plan = P.make_plan(read(tsfm_catalog.BUNDLED_CATALOG), policy, lock, name)
        assert status(P.profile_catalog(document, plan)) == "active"
        assert status(P.profile_catalog(document, plan, [])) == "experimental"
    pins = (P.HERE / "requirements.preloaded.hashed.txt").read_text()
    assert "pmdarima==" in pins and "numpy" not in pins and "scikit" not in pins


def test_cuda_lock_matches_the_cpu_lock():
    """Same packages at the same versions, apart from Torch's build and its CUDA libraries."""
    import re

    def pins(name):
        text = (P.HERE / name).read_text()
        assert "--hash=sha256:" in text
        return dict(re.findall(r"^([\w.-]+)(?:\[[^]]*\])?==([^ \\]+)", text, re.M)), text
    (cpu, _), (cuda, text) = pins("requirements.extended.hashed.txt"), pins("requirements.extended-cuda.hashed.txt")
    assert "torch-2.11.0%2Bcu128" in text and "x86_64" in text
    different = {k for k in set(cpu) | set(cuda) if cpu.get(k) != cuda.get(k)}
    assert {k for k in different if not k.startswith(("nvidia-", "triton", "cuda"))} == set()


def test_every_adapter_has_a_checkpoint_parameter():
    assert all(a.path_param and a.binding in ("snapshot", "file", "hub_ref") for a in tsfm_adapters.CHECKPOINT_ADAPTERS.values())
