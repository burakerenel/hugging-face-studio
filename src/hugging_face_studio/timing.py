"""How long things take on this computer: measured when possible, a rough guess before that."""

import json
import threading

from . import paths

# Seconds on an Apple M3: (loading, per work unit). See pipelines.work_units.
GUESS: dict[str, tuple[float, float]] = {
    "text-to-image": (12, 1.1), "image-to-image": (12, 1.2), "image-upscale": (4, 15), "background-removal": (4, 6),
    "depth-estimation": (6, 2), "image-classification": (6, 1), "zero-shot-image-classification": (8, 1),
    "object-detection": (6, 2), "zero-shot-object-detection": (8, 4), "image-segmentation": (6, 3),
    "text-to-video": (15, 1.1), "image-to-video": (20, 2.0), "text-to-speech": (8, 0.25), "text-to-music": (20, 1.0),
    "speech-recognition": (8, 0.3), "audio-classification": (6, 0.2), "text-to-3d": (12, 60), "image-to-3d": (12, 60),
}
GUESS |= {
    "image-text-to-text": (12, 14), "text-generation": (12, 14), "image-to-text": (8, 6), "mask-generation": (6, 20),
    "visual-document-retrieval": (20, 15), "keypoint-detection": (6, 2), "image-feature-extraction": (5, 2),
    "unconditional-image-generation": (6, 45), "video-to-video": (15, 5.6), "video-classification": (8, 3),
    "text-classification": (6, 3), "zero-shot-classification": (8, 6), "token-classification": (6, 3),
    "question-answering": (8, 4), "table-question-answering": (8, 3), "fill-mask": (6, 1),
    "sentence-similarity": (6, 2), "feature-extraction": (6, 4), "text-ranking": (6, 4),
    "voice-activity-detection": (2, 2), "translation": (6, 4), "summarization": (6, 8),
    "time-series-forecasting": (8, 3),
}
TOOL_SECONDS = 3.0
BACKEND = {"cuda": 0.35, "mps": 1.0, "cpu": 8.0}
DOWNLOAD_MB_S = 15.0
UNITS = ["s", "min", "h"]  # set to the interface language by i18n
_lock = threading.Lock()


def _file():
    return paths.home() / "timings.json"


def _read() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _blend(old: float | None, new: float) -> float:
    return new if old is None else old * 0.5 + new * 0.5


def key(task: str, model_id: str) -> str:
    """Restyling a video takes far longer per frame than making one with the same model."""
    return f"{model_id}|{task}" if task == "video-to-video" else model_id or task


def record(key: str, load: float, run: float, units: float) -> None:
    """Remember one run under its key(). Reused models report load 0."""
    with _lock:
        data = _read()
        entry = data.get(key, {})
        if load > 0:
            entry["load"] = _blend(entry.get("load"), load)
        entry["unit"] = _blend(entry.get("unit"), run / max(units, 0.01))
        data[key] = entry
        _file().write_text(json.dumps(data, indent=1), encoding="utf-8")


def measured() -> dict[str, float]:
    """Seconds per unit of work, by model."""
    return {name: e["unit"] for name, e in _read().items() if isinstance(e, dict) and "unit" in e}


def record_download(megabytes: float, seconds: float) -> None:
    if megabytes < 50 or seconds <= 0:
        return
    with _lock:
        data = _read()
        data["download"] = {"mb_s": _blend(data.get("download", {}).get("mb_s"), megabytes / seconds)}
        _file().write_text(json.dumps(data, indent=1), encoding="utf-8")


def download_seconds(gigabytes: float) -> float:
    speed = _read().get("download", {}).get("mb_s", DOWNLOAD_MB_S)
    return gigabytes * 1000 / max(speed, 0.1)


def estimate(task: str, model_id: str, units: float, backend: str, missing_gb: float = 0.0) -> tuple[float, bool]:
    """(seconds, measured): `measured` tells whether this computer has run the model before."""
    entry = _read().get(key(task, model_id), {})
    if task not in GUESS:
        return entry.get("unit", TOOL_SECONDS), "unit" in entry
    load, unit = (value * BACKEND.get(backend, 1.0) for value in GUESS[task])
    measured = "unit" in entry
    seconds = entry.get("load", load) + entry.get("unit", unit) * units
    return seconds + (download_seconds(missing_gb) if missing_gb else 0), measured


def human(seconds: float) -> str:
    """Short duration such as 45 s, 3 min or 1 h 10 min."""
    second, minute, hour = UNITS
    seconds = max(1, round(seconds))
    if seconds < 90:
        return f"{seconds} {second}" if seconds < 20 else f"{round(seconds / 5) * 5} {second}"
    minutes = round(seconds / 60)
    return f"{minutes} {minute}" if minutes < 60 else f"{minutes // 60} {hour} {minutes % 60} {minute}"
