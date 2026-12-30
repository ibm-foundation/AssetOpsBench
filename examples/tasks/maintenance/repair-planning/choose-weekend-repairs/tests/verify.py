"""Reward 1 if the chosen repairs and both totals are right, otherwise 0."""
import json
from pathlib import Path

WORK_ORDERS, LABOUR_HOURS, HOT_HOURS = ["7102", "7103"], 16, 86


def check(root=Path("/")):
    """Return what is wrong with the answer, or None."""
    try:
        answer = json.loads((root / "app/output/answer.json").read_text())
    except (OSError, ValueError) as error:
        return f"no readable answer.json: {error}"
    if not isinstance(answer, dict) or set(answer) != {"work_orders", "labour_hours", "hot_hours"}:
        return "answer.json must have exactly the keys work_orders, labour_hours and hot_hours"
    chosen = answer["work_orders"]
    if not isinstance(chosen, list) or sorted(map(str, chosen)) != WORK_ORDERS:
        return f"wrong work_orders: {chosen}"
    if answer["labour_hours"] != LABOUR_HOURS:
        return f"wrong labour_hours: {answer['labour_hours']}"
    if answer["hot_hours"] != HOT_HOURS:
        return f"wrong hot_hours: {answer['hot_hours']}"


if __name__ == "__main__":
    problem = check()
    print(problem or "correct")
    Path("/logs/verifier").mkdir(parents=True, exist_ok=True)
    Path("/logs/verifier/reward.txt").write_text("0" if problem else "1")
