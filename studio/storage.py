"""Private app data and user-chosen model storage. Import before Qt, PDF or ML libraries."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1])
SYSTEM = os.environ.get("SystemDrive", "C:").lower()


class StudioError(Exception):
    """An actionable error that can safely be displayed in the studio."""


def _is_writable_dir(path):
    try:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write-probe-{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def config_path():
    """Return the bootstrap location file (portable beside the app if present/writable, else LocalAppData)."""
    portable_cfg = ROOT / "studio-config.json"
    if portable_cfg.is_file():
        return portable_cfg
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            return Path(local_app) / "AudiobookFromPDF" / "config.json"
    return Path.home() / ".audiobookfrompdf" / "config.json"


def load_bootstrap():
    """Load saved user-chosen storage locations without failing on missing or unreadable config."""
    for candidate in (ROOT / "studio-config.json", config_path()):
        try:
            if candidate.is_file():
                data = json.loads(candidate.read_text("utf8"))
                if isinstance(data, dict) and data.get("data_dir"):
                    return data
        except (OSError, ValueError):
            pass
    return {}


def save_bootstrap(data_dir, models_dir=None, portable_ai=None):
    """Persist user-chosen storage locations cleanly (works even when app is in Program Files)."""
    data_dir = Path(data_dir).resolve()
    models_dir = Path(models_dir).resolve() if models_dir else (data_dir / "models")
    payload = dict(data_dir=str(data_dir), models_dir=str(models_dir))
    if portable_ai:
        payload["portable_ai"] = str(Path(portable_ai).resolve())
    target = ROOT / "studio-config.json" if (ROOT / "portable.flag").is_file() else config_path()
    if not _is_writable_dir(target.parent):
        target = config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".writing")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf8")
    os.replace(tmp, target)
    return target


def list_drives():
    """Enumerate available local fixed drives on Windows with labels and free/total GiB."""
    drives = []
    if os.name != "nt":
        usage = shutil.disk_usage(Path.home())
        return [dict(letter="/", label="Home", free_gb=round(usage.free / 2**30, 1),
                     total_gb=round(usage.total / 2**30, 1), is_system=False)]
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if not (bitmask & (1 << i)):
            continue
        letter = f"{chr(65 + i)}:"
        root = letter + "\\"
        dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
        # DRIVE_FIXED (3) or DRIVE_REMOVABLE (2)
        if dtype not in (2, 3):
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        buf = ctypes.create_unicode_buffer(261)
        try:
            ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0)
            vol_label = buf.value.strip()
        except OSError:
            vol_label = ""
        drives.append(dict(
            letter=letter,
            root=root,
            label=vol_label or ("Windows" if letter.lower() == SYSTEM else "Local Disk"),
            free_gb=round(usage.free / 2**30, 1),
            total_gb=round(usage.total / 2**30, 1),
            is_system=(letter.lower() in {"c:", SYSTEM}),
            fixed=(dtype == 3),
        ))
    drives.sort(key=lambda d: (d["is_system"], not d["fixed"], -d["free_gb"]))
    return drives


def recommend_storage_dir():
    """Prefer a roomy non-system fixed drive when present; cleanly support single-drive C: PCs."""
    drives = list_drives()
    secondary = [d for d in drives if not d["is_system"] and d["fixed"] and d["free_gb"] >= 10.0]
    if secondary:
        return Path(secondary[0]["root"]) / "AudiobookFromPDF"
    return Path.home() / "AudiobookFromPDF"


def _resolve_initial_roots():
    env_data = os.environ.get("AUDIOBOOK_DATA")
    if env_data:
        data_root = Path(env_data).resolve()
        env_models = os.environ.get("AUDIOBOOK_MODELS")
        models_root = Path(env_models).resolve() if env_models else (data_root / "models")
        return data_root, models_root, False
    boot = load_bootstrap()
    if boot.get("data_dir"):
        data_root = Path(boot["data_dir"]).resolve()
        models_root = Path(boot.get("models_dir") or (data_root / "models")).resolve()
        return data_root, models_root, False
    # Existing source checkout with .local already configured stays seamless with zero wizard interruption.
    local_dir = ROOT / ".local"
    if local_dir.is_dir() and _is_writable_dir(local_dir):
        return local_dir.resolve(), (local_dir / "models").resolve(), False
    default_root = recommend_storage_dir().resolve()
    return default_root, (default_root / "models").resolve(), True


DATA, MODELS_DIR, NEEDS_ONBOARDING = _resolve_initial_roots()


def set_roots(data_dir, models_dir=None):
    """Switch active storage and model roots in memory (used by onboarding wizard and library mover)."""
    global DATA, MODELS_DIR, NEEDS_ONBOARDING
    DATA = Path(data_dir).resolve()
    MODELS_DIR = Path(models_dir).resolve() if models_dir else (DATA / "models")
    NEEDS_ONBOARDING = False
    os.environ["AUDIOBOOK_DATA"] = str(DATA)
    os.environ["AUDIOBOOK_MODELS"] = str(MODELS_DIR)
    return DATA, MODELS_DIR


def safe(path):
    path = Path(path).resolve()
    if not path.is_relative_to(DATA):
        raise StudioError("This location is outside the private studio folder.")
    return path


def safe_model(path):
    """Validate a path strictly inside the user's chosen AI models directory."""
    path = Path(path).resolve()
    if not path.is_relative_to(MODELS_DIR):
        raise StudioError("This location is outside the chosen AI models folder.")
    return path


def directory(path):
    path = safe(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_directory(path=None):
    target = safe_model(MODELS_DIR if path is None else path)
    target.mkdir(parents=True, exist_ok=True)
    return target


def capacity(target, need=0):
    check_path = Path(target)
    while not check_path.exists() and check_path.parent != check_path:
        check_path = check_path.parent
    if shutil.disk_usage(check_path).free < need + 512 * 1024**2:
        raise StudioError("Space is running low. Free some space on the target drive or choose another drive.")


def prepare():
    if not _is_writable_dir(DATA):
        raise StudioError(
            f"The studio cannot write to {DATA}. Choose a writable folder on another drive or in your user profile."
        )
    directory(DATA)
    capacity(DATA)
    model_directory(MODELS_DIR)
    for folder, keys in {
        "temp": "TEMP TMP TMPDIR",
        "logs": "",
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
    os.environ.update(
        AUDIOBOOK_DATA=str(DATA),
        AUDIOBOOK_MODELS=str(MODELS_DIR),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        TOKENIZERS_PARALLELISM="false",
    )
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


def move_folder_verified(src_dir, dst_dir, progress=lambda done, total, msg: None, cancelled=lambda: False):
    """Safely copy a data or models directory to a new drive/folder and verify every file size."""
    src = Path(src_dir).resolve()
    dst = Path(dst_dir).resolve()
    if src == dst:
        return dict(files=0, bytes=0, destination=str(dst))
    if dst.is_relative_to(src) or src.is_relative_to(dst):
        raise StudioError("Choose a destination folder outside the current folder.")
    if not _is_writable_dir(dst):
        raise StudioError(f"Cannot write to {dst}. Choose another folder.")

    skip_names = {"studio.lock", "stop"}
    files = []
    total_bytes = 0
    if src.exists():
        for item in src.rglob("*"):
            if item.is_file() and item.name not in skip_names and not item.name.endswith((".writing", ".part")):
                rel = item.relative_to(src)
                if rel.parts and rel.parts[0] in {"temp", "cache"}:
                    continue
                sz = item.stat().st_size
                files.append((item, rel, sz))
                total_bytes += sz

    capacity(dst, total_bytes)
    copied_bytes = 0
    for idx, (item, rel, sz) in enumerate(files, 1):
        if cancelled():
            raise StudioError("Move cancelled. Your original folder is completely untouched.")
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        shutil.copy2(item, tmp)
        if tmp.stat().st_size != sz:
            tmp.unlink(missing_ok=True)
            raise StudioError(f"Verification failed while copying {rel}. Your original folder is untouched.")
        os.replace(tmp, target)
        copied_bytes += sz
        progress(idx, max(1, len(files)), f"Copying {idx:,} of {len(files):,} files ({copied_bytes / 2**20:.1f} MiB)")

    return dict(files=len(files), bytes=copied_bytes, destination=str(dst))
