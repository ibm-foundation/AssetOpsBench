"""Feature-card execution is disabled.

The registration and validation paths both reach load_program, which rejects
stored source before it can be loaded or run.
"""

from __future__ import annotations

import copy
from typing import Optional


class FeatureValidationError(Exception):
    pass


def load_program(code: str, class_name: str = "Transformation"):
    """Reject feature-card source without executing it."""
    raise FeatureValidationError("executing feature-card code is disabled in the TSFM server")


def _no_inplace(before, after) -> bool:
    """transform must return a NEW object, not mutate its input (EFE check)."""
    return after is not before


def validate_and_run(doc: dict, X_fit, X_in, metadata: Optional[dict] = None) -> dict:
    """Raise FeatureValidationError at program loading, before fit or transform."""
    checks = {"entry_points": False, "no_inplace": False, "invertible_ok": None}
    cls = load_program(doc["code"], doc.get("class_name", "Transformation"))
    checks["entry_points"] = True

    inst = cls()
    X_fit_guard = copy.deepcopy(X_fit)
    state = inst.fit(X_fit, metadata or {})
    # fit may return state or store on self; support both
    if state is None:
        state = getattr(inst, "state_", inst)

    out = inst.transform(X_in, state)
    checks["no_inplace"] = _no_inplace(X_in, out)

    # invertibility round-trip when declared and supported
    if doc.get("invertible") and hasattr(inst, "inverse_transform"):
        import numpy as np
        recon = inst.inverse_transform(out, state)
        try:
            checks["invertible_ok"] = bool(np.allclose(np.asarray(recon, dtype=float),
                                                        np.asarray(X_in, dtype=float),
                                                        rtol=1e-4, atol=1e-6))
        except Exception:
            checks["invertible_ok"] = None

    if not checks["no_inplace"]:
        raise FeatureValidationError("transform mutated its input in place")
    if doc.get("invertible") and checks["invertible_ok"] is False:
        raise FeatureValidationError("declared invertible but round-trip failed")

    return {"output": out, "state": state, "checks": checks,
            "feature_id": doc.get("feature_id"), "target_model": doc.get("target_model")}
