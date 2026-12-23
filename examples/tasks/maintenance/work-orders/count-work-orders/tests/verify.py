"""Reward 1 if the counts and the most repaired conveyor are right, otherwise 0."""
import json
from pathlib import Path

COUNTS = {"BELT-01": 8, "BELT-02": 7, "BELT-03": 2, "BELT-04": 5}


def check(root=Path("/")):
    """Return what is wrong with the answer, or None."""
    try:
        answer = json.loads((root / "app/output/answer.json").read_text())
    except (OSError, ValueError) as error:
        return f"no readable answer.json: {error}"
    if not isinstance(answer, dict) or set(answer) != {"counts", "most_repaired"}:
        return "answer.json must have exactly the keys counts and most_repaired"
    if answer["counts"] != COUNTS:
        return f"wrong counts: {answer['counts']}"
    if answer["most_repaired"] != "BELT-01":
        return f"wrong most_repaired: {answer['most_repaired']}"


if __name__ == "__main__":
    problem = check()
    print(problem or "correct")
    Path("/logs/verifier").mkdir(parents=True, exist_ok=True)
    Path("/logs/verifier/reward.txt").write_text("0" if problem else "1")
