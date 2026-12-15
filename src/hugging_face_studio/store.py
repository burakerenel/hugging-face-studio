"""Local model storage: plain folders under models/, with Docker-style pruning.

Each model folder holds a marker file. Its modification time is the moment the model was last used,
and only folders that contain a marker can ever be deleted.
"""

import json
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .schema import Download

MARKER = ".studio-model.json"
DAY = 86_400
GRACE = 3_600  # never auto-delete something used within the last hour; another window may be running it


@dataclass(frozen=True)
class StoredModel:
    repo: str
    path: Path
    size: int
    last_used: float
    complete: bool


def folder(repo: str) -> Path:
    return paths.models_dir() / repo.replace("/", "--")


def _read(path: Path) -> dict:
    try:
        data = json.loads((path / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, download: Download, files: dict[str, int], complete: bool) -> None:
    data = {"repo": download.repo, "revision": download.revision, "files": files, "complete": complete}
    (path / MARKER).write_text(json.dumps(data, indent=1), encoding="utf-8")


def is_complete(download: Download) -> bool:
    path = folder(download.repo)
    data = _read(path)
    if not data.get("complete") or data.get("revision") != download.revision:
        return False
    for name, size in download.files.items():
        file = path / name
        if not file.is_file() or file.stat().st_size != size:
            return False
    return True


def touch(repo: str) -> None:
    marker = folder(repo) / MARKER
    if marker.is_file():
        os.utime(marker)


def _size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass  # removed while walking (a partial download being finalised)
    return total


def _fetch(repo: str, name: str, revision: str, path: Path, token: str) -> None:
    """One file. Only public models are used, so a token that has expired must not stand in the way."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import HfHubHTTPError

    try:
        hf_hub_download(repo, name, revision=revision, local_dir=path, token=token or False)
    except HfHubHTTPError as e:
        if not token or e.response.status_code not in (401, 403):
            raise
        print("Hugging Face did not accept the token in Settings; downloading without it", flush=True)
        hf_hub_download(repo, name, revision=revision, local_dir=path, token=False)


def ensure(
    download: Download, progress: Callable[[int, int], None] = lambda done, total: None, token: str = "",
) -> Path:
    """Download whatever is missing into models/<org>--<name> and mark the model as used."""
    path = folder(download.repo)
    if is_complete(download):
        touch(download.repo)
        return path

    path.mkdir(parents=True, exist_ok=True)
    present = _size(path)
    missing = max(0, download.size - present)
    free = shutil.disk_usage(path).free
    if missing + 2e9 > free:
        raise OSError(f"Not enough disk space: {missing / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free")

    old = _read(path)
    same = old.get("revision") == download.revision
    files = (old.get("files", {}) if same else {}) | download.files
    _write(path, download, files, complete=False)

    stop = threading.Event()

    def report() -> None:
        while not stop.wait(1):
            progress(min(_size(path), download.size), download.size)

    thread = threading.Thread(target=report, daemon=True)
    thread.start()
    try:
        for name in download.files:
            _fetch(download.repo, name, download.revision, path, token)
    finally:
        stop.set()
        thread.join()
    _write(path, download, files, complete=True)
    if not is_complete(download):
        _write(path, download, files, complete=False)
        raise OSError(f"{download.repo}: downloaded files do not match the expected sizes")
    return path


def list_models() -> list[StoredModel]:
    """Every stored model, least recently used first."""
    found = []
    for path in paths.models_dir().iterdir():
        if path.is_symlink() or not path.is_dir() or not (path / MARKER).is_file():
            continue
        data = _read(path)
        found.append(
            StoredModel(
                repo=data.get("repo", path.name.replace("--", "/", 1)),
                path=path,
                size=_size(path),
                last_used=(path / MARKER).stat().st_mtime,
                complete=bool(data.get("complete")),
            )
        )
    return sorted(found, key=lambda m: m.last_used)


def select_prune(
    models: list[StoredModel], older_than_days: float | None = None, max_total_gb: float | None = None,
    now: float | None = None,
) -> list[StoredModel]:
    """Models to remove: unused for N days, then least recently used until the total fits the cap."""
    now = time.time() if now is None else now
    models = sorted(models, key=lambda m: m.last_used)
    chosen = [m for m in models if older_than_days is not None and now - m.last_used > older_than_days * DAY]
    if max_total_gb is not None:
        total = sum(m.size for m in models) - sum(m.size for m in chosen)
        for model in models:
            if total <= max_total_gb * 1e9:
                break
            if model not in chosen and now - model.last_used > GRACE:
                chosen.append(model)
                total -= model.size
    return chosen


def delete(models: list[StoredModel]) -> int:
    """Delete the given models and return the bytes reclaimed."""
    root = paths.models_dir().resolve()
    reclaimed = 0
    for model in models:
        path = model.path
        if path.is_symlink() or path.resolve().parent != root or not (path / MARKER).is_file():
            raise ValueError(f"Refusing to delete {path}: not a model folder of this app")
        # Move the marker out of the way last, so an interrupted delete can be repeated.
        for child in path.iterdir():
            if child.name != MARKER:
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        shutil.rmtree(path)
        reclaimed += model.size
    return reclaimed
