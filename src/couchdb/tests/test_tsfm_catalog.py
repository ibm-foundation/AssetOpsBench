"""Catalogue validation, selection and loading. CouchDB is mocked; no model is imported."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from couchdb import init_data as I
from couchdb import loader, tsfm_adapters
from couchdb import tsfm_catalog as T

SHA, SHA2 = "a" * 40, "b" * 40
TTM = "sktime.forecasting.ttm.TinyTimeMixerForecaster"
NAIVE = "sktime.forecasting.naive.NaiveForecaster"
SRC = Path(T.__file__).resolve().parents[1]


def naive(mid="n1", **over):
    return {"model_id": mid, "description": "synthetic card", "task_ids": ["tsfm_forecasting"],
            "sktime_class": NAIVE, "params": {"strategy": "last"}, **over}


def full(mid="m1", sha=SHA, **over):
    return {"model_id": mid, "version": "1", "status": "active", "availability": "provisionable",
            "description": "synthetic card", "task_ids": ["tsfm_forecasting"], "training_regime": "zero_shot",
            "sktime_class": TTM, "params": {"model_path": "org/model", "revision": sha, "fit_strategy": "zero-shot"},
            "checkpoint": {"repo_id": "org/model", "revision": sha, "ref": "main"},
            "capabilities": {"through_mcp": "point forecast"}, "runtime": {"profile": "scientific"},
            "license": {"id": "apache-2.0", "class": "permissive"}, **over}


def doc(*cards, **over):
    return {"schema_version": "1.0", "catalog_id": "synthetic", "catalog_version": "1", "models": list(cards), **over}


def check(value):
    return T.validate(T.parse(json.dumps(value).encode(), "test", "cli"))


def rejected(value, text):
    with pytest.raises(T.CatalogError) as err:
        check(value)
    assert text in str(err.value)


# ---- schema -------------------------------------------------------------------------------
def test_bundled_catalogue_is_valid_and_matches_its_json_schema():
    catalog = T.validate(T.read(T.BUNDLED_CATALOG))
    assert catalog.schema_version == "1.0" and len({c["model_id"] for c in catalog.models}) == len(catalog.models)
    jsonschema = pytest.importorskip("jsonschema")
    folder = Path(T.BUNDLED_CATALOG).parent
    schema = json.loads((folder / "model_catalog.schema.json").read_text())
    jsonschema.Draft202012Validator(schema).validate(json.loads(Path(T.BUNDLED_CATALOG).read_text()))


def test_example_catalogue_is_valid():
    assert len(T.validate(T.read(str(Path(T.BUNDLED_CATALOG).with_name("model_catalog.example.json")))).active()) == 2


def test_json_schema_and_validator_agree_on_vocabulary():
    schema = json.loads((Path(T.BUNDLED_CATALOG).parent / "model_catalog.schema.json").read_text())
    card = schema["$defs"]["card"]["properties"]
    assert set(schema["$defs"]["task"]["enum"]) == set(T.TASK_IDS)
    assert set(card["status"]["enum"]) == set(T.STATUSES)
    assert set(card["availability"]["enum"]) == set(T.AVAILABILITY)
    assert set(card["training_regime"]["enum"]) == set(T.REGIMES)
    assert set(card["runtime"]["properties"]["profile"]["enum"]) == set(T.RUNTIMES)
    assert set(card["license"]["properties"]["class"]["enum"]) == set(T.LICENSE_CLASSES)


def test_bundled_active_cards_are_conservative():
    """Active means: scientific runtime, permissive licence, and weights pinned to a commit."""
    for card in T.read(T.BUNDLED_CATALOG).active():
        assert card["runtime"]["profile"] == "scientific", card["model_id"]
        assert card["license"]["class"] == "permissive", card["model_id"]
        assert card["sktime_class"] not in tsfm_adapters.CHECKPOINT_ADAPTERS or card["checkpoint"]


def test_legacy_list_still_loads():
    catalog = check([{**naive(), "artifact_path": "artifacts/x", "status": "deactive"}, naive("n2")])
    assert catalog.schema_version == T.LEGACY_SCHEMA and [c["model_id"] for c in catalog.active()] == ["n2"]


def test_original_public_card_still_validates():
    check([{"model_id": "ttm_96_28", "description": "legacy card", "task_ids": ["tsfm_forecasting"],
            "sktime_class": TTM, "params": {"model_path": "ibm-granite/granite-timeseries-ttm-r2"},
            "artifact_path": "artifacts/tsfm_models/ttm_96_28", "status": "active", "version": "r2"}])


def test_two_revisions_of_one_repository():
    assert len(check(doc(full("a", SHA), full("b", SHA2))).models) == 2


@pytest.mark.parametrize("value, text", [
    ({"models": [naive()]}, "schema_version"),
    (doc(full(), schema_version="2.0"), "not supported"),
    (doc(full(), extra=1), "unknown top-level"),
    ({"model_id": "x"}, "expected a list"),
    ([], "no models"),
    (doc(full(), full()), "duplicate model_id"),
    ([naive("../x")], "model_id must match"),
    ([naive(task_ids=[])], "task_ids"),
    ([naive(task_ids=["nope"])], "unknown task_ids"),
    ([naive(sktime_class="subprocess.Popen")], "not an allowed estimator"),
    ([naive(sktime_class="os.system")], "not an allowed estimator"),
    ([naive(params={"x": {"_target_": "builtins.eval"}})], "_target_"),
    ([naive(params={"trust_remote_code": True})], "not allowed"),
    ([naive(params={"nested": [{"token": "synthetic"}]})], "not allowed"),
    ([naive(params={"url": "https://example.com/x"})], "URLs"),
    ([naive(params={"model_path": "../../etc"})], "traversal"),
    ([naive(params={"model_path": "/etc/passwd"})], "outside TSFM_WEIGHT_ROOTS"),
    ([naive(params={"model_path": "~/x"})], "unsafe"),
    ([naive(_rev="1-x")], "reserved"),
    (doc(full(checkpoint={"repo_id": "org/model", "revision": "main"})), "40-character"),
    (doc(full(checkpoint={"repo_id": "org/other", "revision": SHA})), "must equal checkpoint.repo_id"),
    (doc(full(params={"model_path": "org/model", "revision": SHA2, "fit_strategy": "zero-shot"})), "must equal checkpoint.revision"),
    (doc(full(params={"model_path": "org/model", "revision": SHA})), "fine-tunes by default"),
    (doc(full(training_regime=None)), "training_regime is required"),
    (doc(full(license={})), "license"),
    (doc(full(params={"model_path": "org/model", "revision": SHA, "fit_strategy": "zero-shot", "ignore_deps": True})), "not allowed"),
])
def test_invalid_catalogues_are_rejected(value, text):
    rejected(value, text)


def test_every_problem_is_listed_at_once():
    with pytest.raises(T.CatalogError) as err:
        check([naive(task_ids=[]), naive("b", sktime_class="x.Y")])
    assert len(err.value.problems) == 2


def test_duplicate_json_keys_are_rejected():
    with pytest.raises(T.CatalogError, match="duplicate JSON key"):
        T.parse(b'[{"model_id": "a", "model_id": "b"}]', "test", "cli")


def test_operator_weight_root_and_extra_class(monkeypatch, tmp_path):
    card = full(params={"model_path": str(tmp_path / "ck"), "fit_strategy": "zero-shot"})
    del card["checkpoint"]
    rejected(doc(card), "outside TSFM_WEIGHT_ROOTS")
    monkeypatch.setenv("TSFM_WEIGHT_ROOTS", str(tmp_path))
    check(doc(card))
    (tmp_path / "out").symlink_to("/etc")
    rejected(doc({**card, "params": {**card["params"], "model_path": str(tmp_path / "out")}}), "outside")
    monkeypatch.setenv("TSFM_EXTRA_ESTIMATOR_CLASSES", "my.pkg.Model")
    check([naive(sktime_class="my.pkg.Model")])


# ---- inventory ----------------------------------------------------------------------------
def inventory(*pins, provides=("scientific",), files=("model.safetensors",)):
    body = {"schema_version": "1.0", "inventory_id": "i", "profile": "test",
            "runtime": {"name": "scientific", "provides": list(provides)},
            "checkpoints": [{"repo_id": r, "revision": s, "refs": refs, "files": [{"path": f} for f in files],
                             "snapshot": "x"} for r, s, refs in pins]}
    return {**body, "inventory_sha256": T.canonical_sha256(body)}


def test_inventory_problems():
    card = full()
    assert T.inventory_problems([card], inventory(("org/model", SHA, ["main"]))) == []
    assert "not in the inventory" in T.inventory_problems([card], inventory(("org/model", SHA2, ["main"])))[0]
    gpu = full(runtime={"profile": "extended"})
    assert "'extended' runtime" in T.inventory_problems([gpu], inventory(("org/model", SHA, [])))[0]
    moirai = full(sktime_class="sktime.forecasting.moirai.MOIRAIForecaster", params={"checkpoint_path": "org/model"})
    assert "loads 'main'" in T.inventory_problems([moirai], inventory(("org/model", SHA, [])))[0]


def test_tampered_inventory_is_rejected(tmp_path):
    value = inventory(("org/model", SHA, []))
    value["checkpoints"][0]["revision"] = SHA2
    path = tmp_path / "i.json"
    path.write_text(json.dumps(value))
    with pytest.raises(T.CatalogError, match="checksum"):
        T.load_inventory(str(path))


# ---- selection and loading ----------------------------------------------------------------
@pytest.fixture
def couch(monkeypatch, tmp_path):
    """A manifest folder, and a record of every call that would change CouchDB."""
    calls = []
    monkeypatch.setattr(loader, "list_databases", lambda *a, **k: calls.append(("list",)) or ["old"])
    monkeypatch.setattr(loader, "drop_database", lambda db: calls.append(("drop", db)) or 200)
    monkeypatch.setattr(loader, "_ensure_db", lambda db, drop: calls.append(("ensure", db, drop)))
    monkeypatch.setattr(loader, "_bulk_insert", lambda db, docs: calls.append(("insert", db, [d.get("_id") for d in docs])))
    monkeypatch.setattr(loader, "_create_indexes", lambda *a: None)
    monkeypatch.setattr(loader, "_install_design", lambda *a: None)
    for name in (T.ENV_CATALOG, T.ENV_INVENTORY, "AOB_CATALOG_PROVENANCE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(I, "SCENARIOS_DATA_DIR", str(tmp_path))

    class Couch:
        def __init__(self):
            self.calls, self.dir = calls, tmp_path
            (tmp_path / "scenario_9").mkdir()

        def manifest(self, **value):
            (tmp_path / "scenario_9" / "manifest.json").write_text(json.dumps(value))

        def file(self, name, value):
            (tmp_path / name).write_text(value if isinstance(value, str) else json.dumps(value))
            return str(tmp_path / name)

        def loaded(self):
            return [c[2] for c in calls if c[:2] == ("insert", "model_catalog")]

    return Couch()


def test_precedence_and_complete_replacement(couch, monkeypatch):
    couch.file("scenario_9/mine.json", [naive("from_manifest"), naive("also_manifest")])
    couch.manifest(model_catalog="mine.json", asset=[{"asset_id": "a"}])
    env, cli = couch.file("env.json", [naive("from_env")]), couch.file("cli.json", doc(full("from_cli")))
    I.init_data(9)
    monkeypatch.setenv(T.ENV_CATALOG, env)
    I.init_data(9)
    I.init_data(9, model_catalog=cli)
    assert couch.loaded() == [["model:from_manifest", "model:also_manifest"], ["model:from_env"], ["model:from_cli"]]
    assert sum(c[:2] == ("insert", "asset") for c in couch.calls) == 3  # other collections are untouched


def test_manifest_can_ask_for_the_bundled_catalogue(couch):
    couch.manifest(model_catalog="default")
    I.init_data(9)
    assert "model:ttm_96_28" in couch.loaded()[0]


def test_scenarios_without_tsfm_ignore_the_environment_but_not_the_flag(couch, monkeypatch):
    couch.manifest(asset=[{"asset_id": "a"}])
    monkeypatch.setenv(T.ENV_CATALOG, "/does/not/exist.json")
    I.init_data(9)
    assert couch.loaded() == []
    I.init_data(9, model_catalog=couch.file("cli.json", [naive()]))
    assert couch.loaded() == [["model:n1"]]


@pytest.mark.parametrize("content", ["{not json", json.dumps([naive(), naive()]), json.dumps([naive(sktime_class="os.system")])])
@pytest.mark.parametrize("how", ["cli", "env", "manifest"])
def test_bad_catalogue_changes_nothing_and_never_falls_back(couch, monkeypatch, content, how):
    good, bad = couch.file("scenario_9/good.json", [naive()]), couch.file("scenario_9/bad.json", content)
    couch.manifest(asset=[{"asset_id": "a"}], model_catalog="bad.json" if how == "manifest" else "good.json")
    if how == "env":
        monkeypatch.setenv(T.ENV_CATALOG, bad)
    with pytest.raises(T.CatalogError):
        I.init_data(9, reset_first=True, model_catalog=bad if how == "cli" else None)
    assert couch.calls == [] and good


@pytest.mark.parametrize("path", ["/does/not/exist.json", "https://example.com/catalog.json", ""])
def test_missing_or_remote_override_is_an_error(couch, path):
    couch.manifest(model_catalog="default")
    with pytest.raises(T.CatalogError):
        I.init_data(9, reset_first=True, model_catalog=path)
    assert couch.calls == []


def test_inventory_is_checked_before_any_write(couch):
    couch.manifest(model_catalog=[full()])
    missing = couch.file("missing.json", inventory(("org/model", SHA2, [])))
    with pytest.raises(T.CatalogError, match="not in the inventory"):
        I.init_data(9, reset_first=True, model_inventory=missing)
    assert couch.calls == []
    I.init_data(9, model_inventory=couch.file("ok.json", inventory(("org/model", SHA, []))))
    assert couch.loaded() == [["model:m1"]]


def test_smaller_selection_needs_no_new_inventory(couch):
    provisioned = couch.file("i.json", inventory(("org/model", SHA, []), ("org/model", SHA2, [])))
    couch.manifest(model_catalog="default")
    changed = full("renamed", description="new words", version="2")
    I.init_data(9, model_catalog=couch.file("c.json", doc(changed)), model_inventory=provisioned)
    assert couch.loaded() == [["model:renamed"]]


def test_override_rebuilds_the_collection_even_with_reuse(couch):
    couch.manifest(model_catalog=[naive()], asset=[{"asset_id": "a"}])
    I.init_data(9, force=False, model_catalog=couch.file("c.json", [naive("x")]))
    assert ("ensure", "model_catalog", True) in couch.calls and ("ensure", "asset", False) in couch.calls


def test_provenance_record(couch, monkeypatch):
    couch.manifest(model_catalog="default")
    monkeypatch.setenv("AOB_IMAGE_DIGEST", "sha256:synthetic")
    path, out = couch.file("c.json", doc(full())), couch.dir / "p.json"
    inv = inventory(("org/model", SHA, []))
    I.init_data(9, model_catalog=path, model_inventory=couch.file("i.json", inv), provenance_out=str(out))
    record = json.loads(out.read_text())
    assert record["catalog"]["origin"] == "cli" and record["catalog"]["sha256"] == T.read(path).sha256
    assert record["inventory"]["sha256"] == inv["inventory_sha256"]
    assert record["runtime"]["image_digest"] == "sha256:synthetic"
    assert not any("provenance" in str(c) for c in couch.calls)  # never stored where agents read


def test_same_input_gives_the_same_catalogue(couch):
    cards = [naive("b"), naive("a")]
    couch.manifest(model_catalog=copy.deepcopy(cards))
    I.init_data(9)
    I.init_data(9)
    assert couch.loaded()[0] == couch.loaded()[1] == ["model:b", "model:a"]


def test_loader_unwraps_a_versioned_catalogue(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps(doc(full())))
    assert [d["model_id"] for d in loader.parse_json(str(path))] == ["m1"]


def test_validation_needs_no_scientific_package():
    code = ("import sys; from couchdb import tsfm_catalog as t; t.validate(t.read(t.BUNDLED_CATALOG)); "
            "print([m for m in ('sktime','torch','numpy','pandas','requests') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], cwd=SRC, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_script_form_imports(tmp_path):
    """The compose service runs the loader as `python3 /couchdb/init_data.py`."""
    out = subprocess.run([sys.executable, str(SRC / "couchdb" / "init_data.py"), "--help"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert out.returncode == 0 and "--model-catalog" in out.stdout
