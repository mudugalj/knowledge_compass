"""Read non-secret deployment choices. Keep online authorization separate from selection."""

import json
import os
from pathlib import Path

from .policy import enabled

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "models.json").read_text())
ONLINE = CONFIG["online"]
DISK = CONFIG["disk"]
DEFAULTS = CONFIG["defaults"]


def candidates(role):
    return [key for key, entry in {**DISK, **ONLINE}.items() if role in entry["roles"]]


def supports_images(key):
    return key == "qwen3.5:4b" or (ONLINE.get(key) or DISK.get(key) or {}).get("images", False)


def audit_model(key):
    return ONLINE[key]["model_id"] if key in ONLINE else key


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
