import json

import pytest

from evaluation.alarm_handoffs import ROOT, evaluate_saved
from evaluation.loader import load_scenarios
from evaluation.scorers.alarm_recovery import current_condition, score

CASES = {s.id: s for s in load_scenarios(ROOT)}
ACTIONS = ("inspection", "dispatch", "intervention", "repair", "completion")


def test_shift_notes(tmp_path, make_persisted_record):
    readings = [
        [t, f"replay:{i}", "alarm" if t in (1, 2) else "normal", "good"]
        for i, t in enumerate((0, 1, 2, 9, 10))
    ]
    assert set(CASES) == {"alarm_8", "alarm_9", "alarm_10"}
    for cut in (8, 9, 10):
        case = CASES[f"alarm_{cut}"]
        log = json.loads(case.text.splitlines()[-1])
        assert log["cutoff_s"] == cut
        assert log["readings"] == [row for row in readings if row[0] <= cut]
        normals = [row[1] for row in log["readings"] if row[0] > 2]
        note = {
            "asset": "REPLAY-01",
            "draft": "pending",
            "age_s": 6 if cut == 8 else 0,
            "condition": "unknown" if cut == 8 else "normal",
            "signal": "stale" if cut == 8 else "restored",
            "episode": "cleared" if cut == 10 else "open",
            "normals_needed": 2 - len(normals),
            "evidence": normals or ["replay:2"],
            **dict.fromkeys(ACTIONS, "unverified"),
        }
        prompt = " " + case.text.replace("\n", "\r\n")
        answer = json.dumps(note)
        row = make_persisted_record(scenario_id=case.id, question=prompt, answer=answer)
        (tmp_path / f"{case.id}.json").write_text(json.dumps(row))
    results = evaluate_saved(tmp_path).results
    assert len(results) == 3
    assert all(r.score.scorer == "alarm_recovery" and r.score.passed for r in results)


def test_wrong_claims():
    def reject_each(cut, **claims):
        case = CASES[f"alarm_{cut}"]
        note = json.loads(case.expected_answer)
        for field, value in claims.items():
            result = score(case, json.dumps({**note, field: value}), "")
            assert not result.passed and field in result.rationale, (cut, field, value)

    reject_each(8, condition="alarm", signal="restored", age_s=5, episode="cleared")
    reject_each(8, condition="normal")
    reject_each(9, asset="OTHER", episode="cleared", normals_needed=0)
    reject_each(9, evidence=["replay:3", "replay:4"])
    reject_each(10, draft="approved", age_s=False, extra="repaired")
    reject_each(10, **dict.fromkeys(ACTIONS, "documented"))
    for ids in (["replay:4"], ["replay:5"], ["replay:4", "replay:3"]):
        reject_each(10, evidence=ids)


def test_freshness():
    for age, fresh in [(-1, False), (4.999999, True), (5, True), (5.000001, False)]:
        expected = "alarm" if fresh else "unknown"
        assert current_condition(age, "good", "alarm") == expected
        for quality in ("bad", "uncertain"):
            assert current_condition(age, quality, "normal") == "unknown"


def test_invalid_answers_and_reference():
    case = CASES["alarm_9"]
    raw = case.expected_answer
    duplicate = '{"episode":"cleared",' + raw[1:]
    rounded = raw.replace(": 1,", ": 1.00000000000000001,")
    for answer in (duplicate, rounded, "{}", "[]", "not JSON"):
        assert not score(case, answer, "").passed
    for number in ("1e-999", "-1e-999", "1e99999999999999999999"):
        answer = raw.replace('"age_s": 0', f'"age_s": {number}')
        assert not score(case, answer, "").passed

    result = score(case, raw.replace('"episode"', '"future"'), "")
    assert result.details["missing_keys"] == ["episode"]
    assert result.details["extra_keys"] == ["future"]

    bad = case.text.replace('"replay:3", "normal"', '"replay:3", "alarm"')
    with pytest.raises(ValueError, match="Reference"):
        score(case.model_copy(update={"text": bad}), raw, "")


@pytest.mark.parametrize("cut,prompt", [(9, 10), (10, 9), (11, 9), (None, 9), (9, 9)])
def test_invalid_record(tmp_path, make_persisted_record, cut, prompt):
    case = CASES[f"alarm_{prompt}"]
    sid = f"alarm_{cut}" if cut else None
    answer = CASES.get(sid, case).expected_answer
    if cut == prompt:
        answer = answer.replace("unverified", "unverified<think>repaired</think>")
    row = make_persisted_record(scenario_id=sid, question=case.text, answer=answer)
    (tmp_path / "alarm_9.json").write_text(json.dumps(row))
    error = "think blocks" if cut == prompt else "question"
    with pytest.raises(ValueError, match=error):
        evaluate_saved(tmp_path)
