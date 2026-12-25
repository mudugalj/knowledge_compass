"""Read non-secret deployment choices. Keep online authorization separate from selection."""

import json
import re
import os
from pathlib import Path

from .policy import enabled

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "models.json").read_text())
ONLINE = CONFIG["online"]
DISK = CONFIG["disk"]
DEFAULTS = CONFIG["defaults"]


def candidates(role, scope=None):
    """Models for a role. A model trained for one subject lists `scopes`: it is offered only when the
    dataset or workspace name contains one of them. Without a scope every model is returned (CLI, tests)."""
    return [key for key, entry in {**DISK, **ONLINE}.items()
            if role in entry["roles"] and (scope is None or in_scope(key, scope))]


def in_scope(key, scope):
    wanted = (DISK.get(key) or ONLINE.get(key) or {}).get("scopes")
    name = re.sub(r"[^a-z0-9]", "", str(scope).casefold())
    return not wanted or any(re.sub(r"[^a-z0-9]", "", w.casefold()) in name for w in wanted)


def supports_images(key):
    return key == "qwen3.5:4b" or (ONLINE.get(key) or DISK.get(key) or {}).get("images", False)


def audit_model(key):
    return ONLINE[key]["model_id"] if key in ONLINE else key


def price(key):
    """USD per million tokens, from `price_per_mtok: {"input": .., "output": ..}` in models.json; None if not set."""
    rates = (ONLINE.get(key) or {}).get("price_per_mtok")
    return rates if isinstance(rates, dict) and {"input", "output"} <= set(rates) else None


def authorize(key, role):
    if key not in candidates(role):
        raise ValueError(f"Choose a configured {role} model.")
    if key in ONLINE:
        flag = "RAG_ALLOW_HOSTED_" + role.upper()
        if not enabled(flag):
            raise ValueError(f"Online {role} calls are disabled. Set {flag}=1 only for approved data.")


def selected_judge():
    default = DEFAULTS["hosted_judge"] if enabled("RAG_USE_JUDGE") else DEFAULTS["judge"]
    return os.getenv("RAG_JUDGE_MODEL", default)
