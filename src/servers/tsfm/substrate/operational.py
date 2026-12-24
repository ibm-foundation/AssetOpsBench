"""Optional measured cost of each model, published by the operator with the runtime.

TSFM_OPERATIONAL_METADATA names a file made by `python -m runtime.tsfm.reports export`. It is
kept apart from the catalogue because it depends on hardware and workload. Only the fields
below are passed on, so quality checks, scores or notes can never reach an agent through it.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Optional

logger = logging.getLogger("tsfm-mcp-server")

ENV = "TSFM_OPERATIONAL_METADATA"
FIELDS = ("mcp_call_seconds", "peak_memory_mb", "accelerator", "context_points", "horizon",
          "channels", "tasks")
CONDITIONS = ("measured_at", "cpu", "cpu_count", "memory_limit_mb", "gpu", "image_digest")


def for_card(card: dict) -> Optional[dict]:
    """Measured figures for this card, or None. A changed checkpoint gets none."""
    path = os.environ.get(ENV, "").strip()
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        entry = data["models"].get(card.get("model_id"))
        conditions = data.get("conditions") or {}
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        logger.warning("%s is unusable: %s", ENV, exc)
        return None
    if not isinstance(entry, dict):
        return None
    if entry.get("revision") != (card.get("checkpoint") or {}).get("revision"):
        return None
    out = {k: entry[k] for k in FIELDS if entry.get(k) is not None}
    out["conditions"] = {k: conditions[k] for k in CONDITIONS if conditions.get(k) is not None}
    return out
