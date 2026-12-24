"""Offline weights, embeddings, operational metadata and trial-local checkpoints.

Model packages are replaced by small stand-ins; nothing here loads or runs a real model.
"""

import json
import sys
import types

import numpy as np
import pandas as pd
import pytest

from couchdb import tsfm_adapters, tsfm_catalog
from servers.tsfm import main as M
from servers.tsfm.adapters import detection, embedding, forecasting
from servers.tsfm.engine import composition
from servers.tsfm.stores import model_store
from servers.tsfm.substrate import inventory as INV

SHA, SHA2 = "a" * 40, "b" * 40
FAKE = "servers.tsfm.tests.fake_hf_forecaster.FakeTTMForecaster"


@pytest.fixture
def offline(monkeypatch, tmp_path):
    """An inventory with two revisions of one repository, and the fake wrapper as an adapter."""
    monkeypatch.setitem(tsfm_adapters.CHECKPOINT_ADAPTERS, FAKE, tsfm_adapters.Checkpoint("model_path"))
    items = []
    for sha in (SHA, SHA2):
        rel = f"hub/models--org--m/snapshots/{sha}"
        (tmp_path / rel).mkdir(parents=True)
        items.append({"repo_id": "org/m", "revision": sha, "refs": [], "snapshot": rel, "files": []})
    body = {"runtime": {"provides": ["scientific"]}, "checkpoints": items}
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps({**body, "inventory_sha256": tsfm_catalog.canonical_sha256(body)}))
    monkeypatch.setenv("TSFM_MODEL_INVENTORY", str(path))
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    return tmp_path


def card(mid="off", sha=SHA, **over):
    return {"model_id": mid, "description": "synthetic card", "task_ids": ["tsfm_forecasting"], "sktime_class": FAKE,
            "status": "active", "params": {"model_path": "org/m", "fit_strategy": "zero-shot"},
            "checkpoint": {"repo_id": "org/m", "revision": sha}, **over}


def put(value):
    M._STORE.put(model_store.collection_name(), {**value, "_id": f"model:{value['model_id']}"})
    return value


# ---- inventory binding --------------------------------------------------------------------
def test_each_revision_binds_to_its_own_snapshot(offline):
    paths = {INV.bind(card(sha=s))["params"]["model_path"] for s in (SHA, SHA2)}
    assert paths == {str((offline / f"hub/models--org--m/snapshots/{s}").resolve()) for s in (SHA, SHA2)}


def test_missing_weights_are_an_error_not_a_fallback(offline):
    with pytest.raises(INV.WeightsUnavailable, match="not in the inventory"):
        INV.bind(card(sha="c" * 40))
    put(card("gone", sha="c" * 40))
    result = M.resolve_model("gone")
    assert result.resolvable is False and result.weights_available is False and "offline" in result.reason
    put(card("here"))
    assert M.resolve_model("here").weights_available is True


def test_without_an_inventory_nothing_changes(monkeypatch):
    monkeypatch.delenv("TSFM_MODEL_INVENTORY", raising=False)
    value = card()
    assert INV.bind(value) is value and INV.check(value) == (None, None)


def test_changed_paths_and_revisions(offline, monkeypatch):
    other = card(params={"model_path": "/ckpt/mine"})
    assert INV.bind(other) is other  # the caller asked for other weights
    monkeypatch.setitem(tsfm_adapters.CHECKPOINT_ADAPTERS, FAKE,
                        tsfm_adapters.Checkpoint("model_path", revision_param="revision"))
    with pytest.raises(INV.WeightsUnavailable, match="pinned"):
        INV.bind(card(params={"model_path": "org/m", "revision": SHA2}))


def test_file_and_hub_ref_bindings(offline, monkeypatch):
    A = tsfm_adapters
    snapshot = offline / f"hub/models--org--m/snapshots/{SHA}"
    (snapshot / "w.pth").write_text("synthetic")
    path = offline / "inventory.json"
    value = json.loads(path.read_text())
    value["checkpoints"][0].update(files=[{"path": "w.pth"}], refs=["main"])
    value["inventory_sha256"] = tsfm_catalog.canonical_sha256({k: v for k, v in value.items() if k != "inventory_sha256"})
    path.write_text(json.dumps(value) + " ")
    INV._load.cache_clear()
    monkeypatch.setitem(A.CHECKPOINT_ADAPTERS, FAKE, A.Checkpoint("model_path", A.FILE))
    pin = {"repo_id": "org/m", "revision": SHA, "file": "w.pth"}
    assert INV.bind(card(checkpoint=pin))["params"]["model_path"].endswith("w.pth")
    monkeypatch.setitem(A.CHECKPOINT_ADAPTERS, FAKE, A.Checkpoint("model_path", A.HUB_REF))
    assert INV.bind(card())["params"]["model_path"] == "org/m"


# ---- embeddings ---------------------------------------------------------------------------
def test_embedding_goes_in_transforms_only(monkeypatch):
    seen = []

    class Encoder:
        def fit_transform(self, X):
            seen.append(X.shape)
            return X.mean(axis=2)

    from servers.tsfm.substrate import resolver

    real = resolver.resolve
    monkeypatch.setattr(resolver, "resolve", lambda c: Encoder() if c.get("model_id") == "emb" else real(c))
    put({"model_id": "emb", "description": "synthetic encoder", "task_ids": ["tsfm_classification"], "params": {},
         "sktime_class": "servers.tsfm.adapters.embedding.SaturnEmbedding"})
    F, names = composition._tabular_features(np.ones((4, 32)), {"transforms": [{"model_id": "emb"}]}, None, M._STORE)
    assert F.shape == (4, 1) and names == ["SaturnEmbedding_0"] and seen == [(4, 1, 32)]
    with pytest.raises(ValueError, match="is an embedding"):
        composition._resolve_estimator({"model_id": "emb"}, M._STORE)
    put(card("not_emb"))
    with pytest.raises(ValueError, match="not an embedding"):
        composition._tabular_features(np.ones((4, 32)), {"transforms": [{"model_id": "not_emb"}]}, None, M._STORE)


# ---- operational metadata -----------------------------------------------------------------
def test_operational_metadata_is_whitelisted_and_tied_to_the_revision(monkeypatch, tmp_path):
    put(card("op"))
    assert M.describe_models(["op"]).models[0].operational is None
    path = tmp_path / "operational.json"
    entry = {"revision": SHA, "peak_memory_mb": 10, "quality": "secret", "score": 1, "recommendation": "secret"}
    path.write_text(json.dumps({"conditions": {"cpu": "synthetic", "note": "secret"}, "models": {"op": entry}}))
    monkeypatch.setenv("TSFM_OPERATIONAL_METADATA", str(path))
    assert M.describe_models(["op"]).models[0].operational == {"peak_memory_mb": 10, "conditions": {"cpu": "synthetic"}}
    put(card("op", sha=SHA2))
    assert M.describe_models(["op"]).models[0].operational is None
    path.write_text("not json")
    assert M.describe_models(["op"]).models[0].operational is None


# ---- trial-local checkpoints --------------------------------------------------------------
def finetuned(mid, path, base="ft_base"):
    return M.register_finetuned(model_id=mid, checkpoint_path=str(path), base_model_id=base, context_length=96,
                                prediction_length=24, description="synthetic checkpoint").model_dump()


def test_checkpoint_registration_records_provenance_and_stays_local(tmp_path):
    before = put(card("ft_base"))
    folder = tmp_path / "ck"
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    out = finetuned("ft_ok", folder)
    record = out["checkpoint_record"]
    assert record["verified"] and len(record["sha256"]) == 64 and record["parent_model_id"] == "ft_base"
    assert record["parent_checkpoint"] == before["checkpoint"]
    assert "checkpoint" not in out and "revision" not in out["params"]
    (folder / "config.json").write_text("{ }")
    assert finetuned("ft_ok", folder)["checkpoint_record"]["sha256"] != record["sha256"]
    stored = model_store.get_model(M._STORE, "ft_base")
    assert stored["params"] == before["params"] and stored["status"] == "active"


@pytest.mark.parametrize("path, text", [("../x", "'..'"), ("/tmp/../etc", "'..'"), ("https://h/x", "local path"),
                                        ("/etc", "outside the allowed")])
def test_unsafe_checkpoint_paths_are_refused(path, text):
    put(card("ft_base"))
    out = finetuned("ft_bad", path)
    assert text in out["error"] and model_store.get_model(M._STORE, "ft_bad") is None


def test_checkpoint_cannot_link_out_or_replace_a_public_model(tmp_path):
    put(card("ft_base"))
    (tmp_path / "ck").mkdir()
    (tmp_path / "ck" / "w").symlink_to("/etc/hosts")
    assert "outside the allowed" in finetuned("ft_bad", tmp_path / "ck")["error"]
    assert "existing catalog model" in finetuned("ft_base", tmp_path / "none")["error"]


# ---- adapters, with stand-in packages -----------------------------------------------------
class Tensor(np.ndarray):
    def float(self):
        return self

    cpu = float

    def numpy(self):
        return np.asarray(self)


def tensor(value):
    return np.asarray(value, dtype=float).view(Tensor)


@pytest.fixture
def no_requirements(monkeypatch):
    for cls in (forecasting.Chronos3Forecaster, forecasting.TimestralForecaster, detection.TimeRCDDetector):
        monkeypatch.setitem(cls._tags, "python_dependencies", None)
        monkeypatch.setitem(cls._tags, "python_version", None)
    monkeypatch.setattr(embedding, "_check_soft_dependencies", lambda *a, **k: True)


def module(monkeypatch, name, **members):
    value = types.ModuleType(name)
    value.__dict__.update(members)
    monkeypatch.setitem(sys.modules, name, value)


def test_chronos3_adapter(monkeypatch, no_requirements):
    class Pipeline:
        model = "module"

        @classmethod
        def from_pretrained(cls, path, device_map):
            assert (path, device_map) == ("/w/c3", "cpu")
            return cls()

        def predict_quantiles(self, inputs, prediction_length, quantile_levels):
            assert quantile_levels == [0.5]
            path = inputs[0][-1] + np.arange(1, prediction_length + 1)
            return [tensor(path.reshape(1, -1, 1))], None

    module(monkeypatch, "chronos", Chronos3Pipeline=Pipeline)
    forecasting._chronos3.cache_clear()
    y = pd.Series(np.arange(10.0))
    out = forecasting.Chronos3Forecaster("/w/c3").fit(y, fh=[1, 3]).predict()
    assert out.tolist() == [10.0, 12.0] and out.index.tolist() == [10, 12]


def test_timestral_adapter_reads_local_files_and_keeps_negative_values(monkeypatch, no_requirements):
    class Upstream:
        model = "module"

        @classmethod
        def from_pretrained(cls, path, device, local_files_only):
            assert local_files_only is True
            return cls()

        def forecast(self, context, prediction_length, clip_nonnegative):
            assert clip_nonnegative is False
            return types.SimpleNamespace(median=np.full((1, prediction_length), -1.0))

    module(monkeypatch, "timestral", TimestralForecaster=Upstream)
    forecasting._timestral.cache_clear()
    out = forecasting.TimestralForecaster("/w/t").fit(pd.Series(np.ones(8)), fh=[1, 2]).predict()
    assert out.tolist() == [-1.0, -1.0]


def test_wrong_forecast_length_is_an_error(monkeypatch, no_requirements):
    monkeypatch.setattr(forecasting.Chronos3Forecaster, "_load", lambda self: None)
    monkeypatch.setattr(forecasting.Chronos3Forecaster, "_forecast", lambda self, c, h: np.zeros(h + 1))
    with pytest.raises(ValueError, match="expected 2"):
        forecasting.Chronos3Forecaster("/w").fit(pd.Series(np.ones(8)), fh=[1, 2]).predict()


def test_time_rcd_adapter(monkeypatch, no_requirements):
    class Upstream:
        @classmethod
        def from_local(cls, path, variant, device):
            assert variant == "uni"
            return cls()

        def predict(self, values):
            assert values.shape[1] == 1
            return (values[:, 0] > 5).astype(float)

    module(monkeypatch, "time_rcd", TimeRCDDetector=Upstream)
    detection._time_rcd.cache_clear()
    y = pd.Series([0.0, 9.0, 0.0, 0.0, 9.0])
    found = detection.TimeRCDDetector("/w/uni.pth").fit(y).predict(y)
    assert composition._anomaly_labels(found, 5)[1] == [1, 4]
    gap = pd.Series([0.0, np.nan, 1.0])
    with pytest.raises(ValueError, match="(?i)nan|missing"):
        detection.TimeRCDDetector("/w/uni.pth").fit(gap).predict(gap)


def test_saturn_adapter_resamples_and_flattens(monkeypatch, no_requirements):
    def embed(model, x, pool):
        assert x.shape[1:] == (512, 2) and pool == "middle"
        return np.ones((len(x), 2, 3))

    module(monkeypatch, "saturn", load_pretrained=lambda path, device: "encoder", embed=embed)
    embedding._saturn.cache_clear()
    out = embedding.SaturnEmbedding("/w/s", batch_size=2).fit_transform(np.random.default_rng(0).normal(size=(5, 2, 40)))
    assert out.shape == (5, 6)
    with pytest.raises(ValueError, match="NaN"):
        embedding.SaturnEmbedding("/w/s").fit(None).transform(np.full((1, 1, 4), np.nan))


def test_adapter_classes_are_importable_and_listed():
    from servers.tsfm.substrate import resolver

    for path in tsfm_adapters.CHECKPOINT_ADAPTERS:
        if path.startswith("servers.tsfm.adapters."):
            assert resolver._import_target(path).__name__ == path.rsplit(".", 1)[1]


def test_mantis_uses_the_zero_shot_readout(monkeypatch):
    import types

    torch = pytest.importorskip("torch")
    import numpy as np

    from servers.tsfm.adapters import embedding

    seen = {}

    class FakeMantis(torch.nn.Module):
        def __init__(self, **kwargs):
            super().__init__()
            seen.update(kwargs)

        def from_pretrained(self, path):
            seen["path"] = path
            return self

        def forward(self, x):
            seen["shape"] = tuple(x.shape)
            return x.mean(dim=2)

    package, module = types.ModuleType("mantis"), types.ModuleType("mantis.architecture")
    module.MantisV2 = FakeMantis
    monkeypatch.setitem(sys.modules, "mantis", package)
    monkeypatch.setitem(sys.modules, "mantis.architecture", module)
    monkeypatch.setattr(embedding, "_check_soft_dependencies", lambda *a, **k: True)
    embedding._mantis.cache_clear()
    out = embedding.MantisEmbedding("/weights").fit(None).transform(np.ones((3, 2, 100)))
    embedding._mantis.cache_clear()
    assert out.shape == (3, 2) and seen["shape"] == (6, 1, 512)
    assert (seen["return_transf_layer"], seen["output_token"], seen["path"]) == (2, "combined", "/weights")


def test_loaded_ttm_normalisation_weights_survive_from_pretrained(tmp_path):
    """A tiny random model saved and loaded again: every value has to come back."""
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from sktime.libs.granite_ttm import TinyTimeMixerConfig, TinyTimeMixerForPrediction

    from servers.tsfm.substrate import resolver

    resolver._import_target("sktime.forecasting.ttm.TinyTimeMixerForecaster")
    config = TinyTimeMixerConfig(context_length=32, prediction_length=8, patch_length=8, patch_stride=8,
                                 d_model=8, num_layers=1, decoder_num_layers=1, decoder_d_model=8)
    model = TinyTimeMixerForPrediction(config)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.add_(0.5)
    model.save_pretrained(tmp_path)
    loaded = TinyTimeMixerForPrediction.from_pretrained(tmp_path).state_dict()
    changed = [k for k, v in model.state_dict().items() if not torch.equal(v, loaded[k])]
    assert len(loaded) > 10 and changed == []


def test_device_setting_places_only_pretrained_models(monkeypatch):
    from servers.tsfm.substrate import resolver

    ttm = {"sktime_class": "sktime.forecasting.ttm.TinyTimeMixerForecaster", "params": {"model_path": "x"}}
    chronos = {"sktime_class": "sktime.forecasting.chronos.ChronosForecaster", "params": {"config": {"seed": 1}}}
    naive = {"sktime_class": "sktime.forecasting.naive.NaiveForecaster", "params": {"sp": 24}}
    assert resolver.place(ttm) == ttm
    monkeypatch.setenv("TSFM_DEVICE", "cuda:1")
    assert resolver.place(ttm)["params"] == {"model_path": "x", "device": "cuda:1"}
    assert resolver.place(chronos)["params"] == {"config": {"device_map": "cuda:1", "seed": 1}}
    assert chronos["params"] == {"config": {"seed": 1}}
    assert resolver.place(naive) == naive
    own = {**ttm, "params": {"device": "cpu"}}
    assert resolver.place(own)["params"]["device"] == "cuda:1"
    monkeypatch.setenv("TSFM_DEVICE", "tpu")
    with pytest.raises(ValueError, match="TSFM_DEVICE"):
        resolver.place(ttm)
