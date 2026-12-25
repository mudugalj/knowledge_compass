"""Offline model catalogue. No download or server call happens during inference."""

from contextlib import contextmanager
from dataclasses import dataclass
import gc
import json
import os
from pathlib import Path
from threading import RLock
from .catalog import CONFIG, DEFAULTS, DISK, ONLINE

QWEN_EMBED = "disk:qwen3-embedding-0.6b"
QWEN_TEXT = "disk:qwen3-8b"
QWEN_VISION = "disk:qwen3.5-4b"


@dataclass(frozen=True)
class Model:
    name: str
    filename: str
    description: str


MODELS = {key: Model(item["name"], item["filename"], item["description"]) for key, item in DISK.items()}
EMBEDDERS = {key: spec for key, spec in MODELS.items() if "embedding" in DISK[key]["roles"]}
ANSWERS = {key: spec for key, spec in MODELS.items() if "answer" in DISK[key]["roles"]}


def disk_mode():
    mode = os.getenv("RAG_INFERENCE", "disk").strip().lower()
    if mode not in {"disk", "ollama"}:
        raise ValueError("Choose disk or ollama for RAG_INFERENCE.")
    return mode == "disk"


def configured(embedding):
    """Choose defaults for each front end. Reject server aliases in offline mode."""
    if not disk_mode():
        return (os.getenv("RAG_EMBED_MODEL", CONFIG["ollama"]["embedding"]) if embedding
                else os.getenv("RAG_ANSWER_MODEL", CONFIG["ollama"]["answers"][0]))
    choices = EMBEDDERS if embedding else ANSWERS
    value = (os.getenv("RAG_DISK_EMBED_MODEL", DEFAULTS["embedding"]) if embedding
             else os.getenv("RAG_DISK_ANSWER_MODEL", DEFAULTS["answer"]))
    for key, spec in choices.items():
        if value.lower() in {key, key.removeprefix("disk:"), spec.name.lower()}:
            return key
    raise ValueError(f"Unrecognized local model. Choose one of {', '.join(choices)}.")


def model_name(key):
    if key in ONLINE:
        return ONLINE[key]["name"]
    return MODELS[key].name if key in MODELS else key


def model_path(key):
    root = os.getenv("RAG_MODELS_DIR") or Path(__file__).resolve().parents[1] / ".models"
    return Path(root).expanduser().resolve() / MODELS[key].filename


def is_mlx(key):
    return DISK.get(key, {}).get("backend") == "mlx"


def adapter_path(key):
    return Path(DISK[key]["adapter"]).expanduser().resolve()


def files(key):
    """Check for all shards and supporting files without loading model weights."""
    path = model_path(key)
    if is_mlx(key):
        return [*(path / n for n in ("config.json", "tokenizer.json", "model.safetensors")),
                adapter_path(key) / "adapter_config.json", adapter_path(key) / "adapters.safetensors"]
    if path.suffix == ".gguf":
        return [path]
    paths = [path / name for name in ("config.json", "tokenizer.json", "tokenizer_config.json")]
    if key == QWEN_VISION:
        paths.extend([path / "chat_template.jinja", path / "preprocessor_config.json"])
    index = path / "model.safetensors.index.json"
    if index.is_file():
        weights = set(json.loads(index.read_text())["weight_map"].values())
        if not weights or any(Path(n).name != n or not n.endswith(".safetensors") for n in weights):
            raise ValueError("Invalid model shard list.")
        paths.extend([index, *(path / n for n in sorted(weights))])
    else:
        paths.append(path / "model.safetensors")
    return paths


def revision(key):
    """A replaced file changes the cache key, even when its name stays the same."""
    if key not in MODELS:
        return key
    try:
        stats = []
        for item in files(key):
            stat = item.stat()
            stats.append((str(item), stat.st_size, stat.st_mtime_ns))
        if all(size > 0 for _, size, _ in stats):
            return f"{key}:offline-v1:{stats}"
    except (OSError, KeyError, ValueError):
        pass
    raise ValueError(f"Missing or incomplete {model_name(key)} files at {model_path(key)}.")


def ready(key):
    try:
        revision(key)
        return True
    except ValueError:
        return False


# Share one encoder and one answer model across files and reruns. Serialize calls
# because the GGUF engine owns mutable inference state. Evict before loading a replacement.
_lock = RLock()
_loaded = {}


@contextmanager
def runtime(key, loader, slot=None):
    """`slot` keeps a second model loaded beside the answer model, such as the SQL writer."""
    with _lock:
        slot = slot or ("embedding" if key in EMBEDDERS else "answer")
        version = revision(key)
        if slot not in _loaded or _loaded[slot][0] != version:
            _loaded.pop(slot, None)
            gc.collect()
            _loaded[slot] = version, loader(key, model_path(key))
        yield _loaded[slot][1]


def torch_settings():
    """Load only packaged, local transformer implementations and tensor files."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    import torch
    device = os.getenv("RAG_TORCH_DEVICE") or (
        "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
    dtype = torch.float32 if device == "cpu" else torch.float16
    return device, dict(local_files_only=True, trust_remote_code=False, use_safetensors=True,
                        dtype=dtype, attn_implementation="sdpa")
