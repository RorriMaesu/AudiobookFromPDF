"""Private app data. Import before Qt, PDF or ML libraries."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1])
DATA = Path(os.environ.get("AUDIOBOOK_DATA") or ROOT / ".local").resolve()
SYSTEM = os.environ.get("SystemDrive", "C:").lower()


class StudioError(Exception):
    """An actionable error that can safely be displayed in the studio."""


def safe(path):
    path = Path(path).resolve()
    if os.name == "nt" and path.drive.lower() in {"c:", SYSTEM}:
        raise StudioError("Keep the studio and its data off the Windows drive. Choose another drive.")
    if not path.is_relative_to(DATA):
        raise StudioError("This location is outside the private studio folder.")
    return path


def directory(path):
    path = safe(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def capacity(target, need=0):
    if shutil.disk_usage(target).free < need + 512 * 1024**2:
        raise StudioError("Space is running low. Free some space on the data drive and resume.")


def prepare():
    directory(DATA)
    capacity(DATA)
    for folder, keys in {
        "temp": "TEMP TMP TMPDIR",
        "cache/hf": "HF_HOME",
        "cache/hf/hub": "HF_HUB_CACHE TRANSFORMERS_CACHE",
        "cache/torch": "TORCH_HOME",
        "cache/inductor": "TORCHINDUCTOR_CACHE_DIR",
        "cache/cuda": "CUDA_CACHE_PATH",
        "cache/triton": "TRITON_CACHE_DIR",
        "cache/numba": "NUMBA_CACHE_DIR",
        "cache": "XDG_CACHE_HOME",
        "cache/mpl": "MPLCONFIGDIR",
    }.items():
        target = directory(DATA / folder)
        for key in keys.split():
            os.environ[key] = str(target)
    tempfile.tempdir = str(DATA / "temp")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", TOKENIZERS_PARALLELISM="false")
    with tempfile.TemporaryFile(dir=DATA):
        pass


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(2**20), b""):
            result.update(chunk)
    return result.hexdigest()


def read(path, default=None):
    if default is not None and not path.exists():
        return default
    return json.loads(safe(path).read_text("utf8"))


def write(path, value):
    path = safe(path)
    tmp = safe(path.with_suffix(".writing"))
    with tmp.open("w", encoding="utf8") as output:
        json.dump(value, output, ensure_ascii=False, separators=(",", ":"))
        output.flush()
        os.fsync(output.fileno())
    os.replace(tmp, path)


def project(key):
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise StudioError("Invalid book ID.")
    return directory(DATA / "books" / key)
