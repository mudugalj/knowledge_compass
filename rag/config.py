"""Settings shared by everything else: folders, the model list (models.json), what is allowed, and file checksums."""

from contextlib import contextmanager
from functools import lru_cache
import gc
import hashlib
import json
import os
from pathlib import Path
import re
from threading import RLock

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    """Read secrets and switches from `.env` (or RAG_ENV_FILE). Variables already set in the shell win."""
    path = Path(os.getenv("RAG_ENV_FILE") or ROOT / ".env").expanduser()
    if path.is_file():
        from dotenv import load_dotenv
        load_dotenv(path, override=False)


def index_dir() -> Path:
    """Everything generated lives here: indexes, datasets, converted tables and saved runs."""
    return Path(os.getenv("RAG_INDEX_DIR") or ROOT / ".rag").expanduser().resolve()


def enabled(name: str) -> bool:
    return os.getenv(name, "").lower().strip() in {"true", "yes", "1"}


def permitted(path) -> bool:
    """RAG_SOURCE_ROOTS (optional) limits which folders may be read. Unset means any folder."""
    allowed = [Path(p).expanduser().resolve() for p in os.getenv("RAG_SOURCE_ROOTS", "").split(os.pathsep) if p]
    return not allowed or any(Path(path).resolve().is_relative_to(root) for root in allowed)


# ---- checksums ----------------------------------------------------------------------------------------------------
def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@lru_cache(maxsize=512)
def _file_digest(path, identity):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum(path: Path) -> str:
    """SHA-256 of a source file, computed again only when the file changes."""
    if not permitted(path):
        raise ValueError("Choose a source inside the configured RAG_SOURCE_ROOTS.")
    info = path.stat()
    return _file_digest(path, (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))


# ---- models -------------------------------------------------------------------------------------------------------
CONFIG = json.loads((Path(__file__).parent / "models.json").read_text(encoding="utf-8"))
DISK, ONLINE, DEFAULTS = CONFIG["disk"], CONFIG["online"], CONFIG["defaults"]
EMBEDDER = DEFAULTS["embedding"]


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).casefold())


def candidates(role: str, scope: str | None = None) -> list[str]:
    """Models for a role. One trained for a single project lists `scopes` and is offered only there."""
    def fits(entry):
        wanted = entry.get("scopes")
        return scope is None or not wanted or any(_plain(w) in _plain(scope) for w in wanted)
    own = [SERVER] if server_url() and role != "embedding" else []
    return own + [key for key, entry in {**DISK, **ONLINE}.items() if role in entry["roles"] and fits(entry)]


SERVER = "server"  # your own model server, e.g. llama.cpp or vLLM on a Linux GPU machine; see docs/SETUP_OPTIONS.md


def server_url() -> str:
    """RAG_MODEL_SERVER, e.g. http://127.0.0.1:8080/v1. Empty means: run the models in this process."""
    url = os.getenv("RAG_MODEL_SERVER", "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        raise ValueError("RAG_MODEL_SERVER must start with http:// or https://, e.g. http://127.0.0.1:8080/v1.")
    return url


def default_model(role: str = "answer") -> str:
    """Your model server when one is set, else the default in models.json, else the first model that is downloaded."""
    if server_url():
        return SERVER
    choices = [DEFAULTS[role], *(key for key in candidates(role) if key in DISK)]
    return next((key for key in choices if key in DISK and ready(key)), DEFAULTS[role])


def authorize(key: str, role: str) -> None:
    """Online models are refused unless RAG_ALLOW_HOSTED_ANSWER / RAG_ALLOW_HOSTED_JUDGE is set."""
    if key not in candidates(role):
        raise ValueError(f"Choose a configured {role} model.")
    if key in ONLINE and not enabled(f"RAG_ALLOW_HOSTED_{role.upper()}"):
        raise ValueError(f"Online {role} calls are disabled. Set RAG_ALLOW_HOSTED_{role.upper()}=1 only for approved data.")


def model_name(key: str) -> str:
    if key == SERVER:
        return f"Model server ({server_url().split('//')[-1].split('/')[0].split('@')[-1]})"
    return (DISK.get(key) or ONLINE.get(key) or {}).get("name", key)


def model_path(key: str) -> Path:
    root = Path(os.getenv("RAG_MODELS_DIR") or ROOT / ".models").expanduser().resolve()
    return root / Path(DISK[key]["filename"]).expanduser()  # an absolute filename wins over the models folder


def is_mlx(key: str) -> bool:
    return DISK.get(key, {}).get("backend") == "mlx"


def adapter_path(key: str) -> Path | None:
    adapter = DISK[key].get("adapter")
    return Path(adapter).expanduser().resolve() if adapter else None


def _files(key: str) -> list[Path]:
    path = model_path(key)
    if not is_mlx(key):
        return [path]
    files = [path / name for name in ("config.json", "tokenizer.json", "model.safetensors")]
    if adapter := adapter_path(key):
        files += [adapter / "adapter_config.json", adapter / "adapters.safetensors"]
    return files


def revision(key: str) -> str:
    """Identifies the exact model files, so replacing one rebuilds what depended on it."""
    if key not in DISK:
        return key
    try:
        stats = [(str(f), f.stat().st_size, f.stat().st_mtime_ns) for f in _files(key)]
        if all(size > 0 for _, size, _ in stats):
            return f"{key}:offline-v1:{stats}"
    except OSError:
        pass
    raise ValueError(f"Missing or incomplete {model_name(key)} files at {model_path(key)}.")


def ready(key: str) -> bool:
    """Can this model be used now? A server is assumed to be up; if it is not, the answer says so."""
    if key in ONLINE:
        roles = ONLINE[key]["roles"]
        return bool(os.getenv("ANTHROPIC_API_KEY")) and any(enabled(f"RAG_ALLOW_HOSTED_{r.upper()}") for r in roles)
    try:
        revision(key)
        return True
    except ValueError:
        return False


# One embedding model and one answer model are kept loaded. The GGUF engine is not re-entrant, so calls are serialized.
_lock = RLock()
loaded: dict = {}


@contextmanager
def runtime(key: str, loader, slot: str | None = None):
    """`slot` keeps a second model loaded beside the answer model, such as the SQL writer of an adapter."""
    with _lock:
        slot = slot or ("embedding" if "embedding" in DISK[key]["roles"] else "answer")
        version = revision(key)
        if slot not in loaded or loaded[slot][0] != version:
            loaded.pop(slot, None)
            gc.collect()
            loaded[slot] = version, loader(key, model_path(key))
        yield loaded[slot][1]
