"""Idempotency tests for seed_robot_profiles.py against an in-memory CouchDB."""
import copy

import pytest

from couchdb import seed_robot_profiles as seed


class FakeDB:
    """Minimal couchdb3.Database stand-in: get/save with revision checks."""

    def __init__(self):
        self.docs = {}
        self.saves = 0

    def get(self, doc_id):
        doc = self.docs.get(doc_id)
        return copy.deepcopy(doc) if doc is not None else None

    def save(self, doc):
        current = self.docs.get(doc["_id"])
        if current is not None and doc.get("_rev") != current["_rev"]:
            raise RuntimeError("conflict")
        rev = int(current["_rev"].split("-")[0]) + 1 if current else 1
        self.docs[doc["_id"]] = {**copy.deepcopy(doc), "_rev": f"{rev}-x"}
        self.saves += 1


@pytest.fixture
def fake_db(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(seed, "_connect", lambda: db)
    monkeypatch.setattr(seed, "_ensure_indexes", lambda db_name: None)
    return db


def _actions(output: str) -> list[str]:
    return [line.split("]")[0].strip(" [") for line in output.splitlines() if line.strip().startswith("[")]


def test_first_run_creates_every_document(fake_db, capsys):
    seed.run()
    assert set(_actions(capsys.readouterr().out)) == {"CREATE"}
    assert len(fake_db.docs) == len(seed.ASSETS) + 2
    state = fake_db.docs[f"robot_state:{seed.ROBOT_ID}"]
    assert state["power_state"] == "POWERED_ON"
    assert state["stance_state"] == "STANDING"


def test_second_run_is_a_no_op(fake_db, capsys):
    seed.run()
    capsys.readouterr()
    before = copy.deepcopy(fake_db.docs)
    saves = fake_db.saves
    seed.run()
    assert set(_actions(capsys.readouterr().out)) == {"SKIP"}
    assert fake_db.saves == saves
    assert fake_db.docs == before


def test_reseed_keeps_scenario_values(fake_db):
    seed.run()
    state_id = f"robot_state:{seed.ROBOT_ID}"
    state = fake_db.get(state_id)
    state.update(battery_charge_pct=18.0, stance_state="SITTING")
    fake_db.save(state)
    seed.run()
    assert fake_db.docs[state_id]["battery_charge_pct"] == 18.0
    assert fake_db.docs[state_id]["stance_state"] == "SITTING"


def test_reseed_patches_only_missing_fields(fake_db, capsys):
    """A robot_state seeded before power/stance tracking gains just those fields."""
    state_id = f"robot_state:{seed.ROBOT_ID}"
    old = seed._nominal_robot_state()
    del old["power_state"], old["stance_state"]
    old["battery_charge_pct"] = 42.0
    fake_db.save(old)
    seed.run()
    assert f"[PATCH] {state_id}" in capsys.readouterr().out
    doc = fake_db.docs[state_id]
    assert doc["power_state"] == "POWERED_ON" and doc["stance_state"] == "STANDING"
    assert doc["battery_charge_pct"] == 42.0


def test_dry_run_writes_nothing(fake_db):
    seed.run(dry_run=True)
    assert fake_db.docs == {}


def test_verify_after_seed(fake_db):
    assert seed.verify() is False
    seed.run()
    assert seed.verify() is True


def test_reset_restores_nominal_state(fake_db):
    seed.run()
    state_id = f"robot_state:{seed.ROBOT_ID}"
    state = fake_db.get(state_id)
    state["battery_charge_pct"] = 5.0
    fake_db.save(state)
    seed.reset()
    assert fake_db.docs[state_id]["battery_charge_pct"] == 85.0


def test_seeded_documents_have_no_top_level_iot_keys(fake_db):
    """IoT telemetry and registry selectors key on these top-level fields."""
    seed.run()
    for doc in fake_db.docs.values():
        assert not {"asset_id", "timestamp", "siteid", "assetnum"} & doc.keys(), doc["_id"]
