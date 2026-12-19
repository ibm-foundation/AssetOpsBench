"""Check saved shift notes before the evaluator joins records by ID."""

import json
import sys
from pathlib import Path

from .evaluator import Evaluator, _strip_think_blocks
from .loader import load_scenarios
from .models import EvalReport, PersistedTrajectory
from .scorers.alarm_recovery import unique_fields

ROOT = Path(__file__).resolve().parents[1] / "scenarios/local/alarm_recovery"


def evaluate_saved(folder: Path) -> EvalReport:
    files = sorted(folder.rglob("*.json"))
    if not files:
        raise ValueError("No saved trajectories")
    questions = {s.id: s.text for s in load_scenarios(ROOT)}
    for path in files:
        with path.open(encoding="utf-8") as stream:
            raw = json.load(stream, object_pairs_hook=unique_fields)
        record = PersistedTrajectory.model_validate(raw)
        question = record.question.replace("\r\n", "\n").replace("\r", "\n").strip()
        if question != questions.get(record.scenario_id):
            raise ValueError(f"{path}: question does not match {record.scenario_id}")
        if _strip_think_blocks(record.answer) != record.answer.strip():
            raise ValueError(f"{path}: save the final answer without think blocks")

    report = Evaluator().evaluate(trajectories_path=folder, scenarios_paths=[ROOT])
    if len(report.results) != len(files):
        raise ValueError("Input and scored record counts differ")
    return report


if __name__ == "__main__":
    print(evaluate_saved(Path(sys.argv[1])).model_dump_json(indent=2))
