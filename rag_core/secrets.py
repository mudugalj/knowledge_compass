"""Load local development secrets without putting them into source or logs."""

from __future__ import annotations

import os
from pathlib import Path


def load_local_env() -> Path:
    """Load ``work/.env`` (or ``RAG_ENV_FILE``), preserving exported values.

    The file is optional. Existing process environment variables win because
    ``override=False`` is used. A real `.env` file must stay out of version
    control and must never be copied into code archives.
    """
    default_path = Path(__file__).resolve().parent.parent / ".env"
    env_path = Path(os.environ.get("RAG_ENV_FILE", str(default_path))).expanduser()
    if env_path.is_dir():
        raise ValueError(f"RAG_ENV_FILE must point to a .env file, not a directory: {env_path}")
    if not env_path.exists():
        return env_path
    try:
        from dotenv import load_dotenv
    except ImportError as exc:
        raise RuntimeError(
            "Loading a .env file requires python-dotenv. Install it with requirements/base.txt."
        ) from exc
    load_dotenv(dotenv_path=env_path, override=False)
    return env_path
