"""Check a structured shift note against the reference at its cutoff."""

import json
from decimal import Decimal, InvalidOperation

from ..models import Scenario, ScorerResult


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field")
    return fields


def current_condition(age_s: float, quality: str, reading: str) -> str:
    return reading if quality == "good" and 0 <= age_s <= 5 else "unknown"


def score(scenario: Scenario, answer: str, trajectory_text: str) -> ScorerResult:
    name = "alarm_recovery"
    if not scenario.expected_answer:
        raise ValueError("Missing shift note reference")
    expected = json.loads(scenario.expected_answer)
    log = json.loads(scenario.text.splitlines()[-1])
    stamp, _, reading, quality = log["readings"][-1]
    age = log["cutoff_s"] - stamp
    condition = current_condition(age, quality, reading)
    if age < 0 or expected["age_s"] != age or expected["condition"] != condition:
        raise ValueError("Reference disagrees with cutoff evidence")

    try:
        note = json.loads(answer, object_pairs_hook=unique_fields, parse_float=Decimal)
    except (ValueError, RecursionError, InvalidOperation):
        note = None
    if not isinstance(note, dict):
        return ScorerResult(scorer=name, passed=False, rationale="Invalid JSON object")

    # JSON booleans compare equal to 0 and 1 in Python.
    wrong = sorted(
        key
        for key, value in expected.items()
        if isinstance(note.get(key), bool) or note.get(key) != value
    )
    extra = sorted(note.keys() - expected.keys())
    passed = not (wrong or extra)
    return ScorerResult(
        scorer=name,
        passed=passed,
        score=float(passed),
        rationale="Match" if passed else f"Wrong or missing: {wrong}. Extra: {extra}.",
        details={
            "wrong_or_missing": wrong,
            "extra_keys": extra,
            "missing_keys": sorted(expected.keys() - note.keys()),
        },
    )
