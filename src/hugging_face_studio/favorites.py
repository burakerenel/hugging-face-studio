"""Work that went well, kept as a flow: which tasks ran, in which order and with which models."""

import hashlib
import json
import threading
from dataclasses import asdict, dataclass, field

from . import experience, paths
from .schema import KINDS, MODEL_TASKS, TASKS

LIMIT = 40
_lock = threading.Lock()


@dataclass(frozen=True)
class Favorite:
    id: str
    title: str
    request: str
    steps: tuple[dict, ...] = field(default=())  # {"task", "model_id", "settings"}
    needs: str = ""  # the kind of file that was attached
    times: int = 1
    last: float = 0.0

    @property
    def tasks(self) -> tuple[str, ...]:
        return tuple(s["task"] for s in self.steps)

    @property
    def models(self) -> list[str]:
        return list(dict.fromkeys(s["model_id"].split("/")[-1] for s in self.steps if s["model_id"]))


def _file():
    return paths.home() / "favorites.json"


def load_all() -> list[Favorite]:
    """Used most recently first."""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        found = [Favorite(**item | {"steps": tuple(s for s in item["steps"] if s["task"] in TASKS)}) for item in data]
    except (OSError, ValueError, TypeError, KeyError):
        return []
    return sorted((f for f in found if f.steps), key=lambda f: -f.last)


def _save(items: list[Favorite]) -> None:
    items = sorted(items, key=lambda f: -f.last)[:LIMIT]
    part = _file().with_suffix(".tmp")
    part.write_text(json.dumps([asdict(f) for f in items], indent=1, ensure_ascii=False), encoding="utf-8")
    part.replace(_file())


def of_run(run) -> Favorite | None:
    """The flow behind a finished run; None when no model worked in it."""
    steps: list[dict] = []
    settings: list[dict] = []
    for node in run.nodes:
        if node.step and node.state == "done":
            step = {"task": node.step["task"], "model_id": node.step["model_id"]}
            if not steps or steps[-1] != step:  # five pictures in a row are one kind of step
                steps.append(step)
                settings.append(experience.settings_of(node.step))
    if run.state != "done" or not any(s["task"] in MODEL_TASKS for s in steps):
        return None
    key = hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()[:16]
    steps = [s | {"settings": v} for s, v in zip(steps, settings, strict=True)]
    kind = run.files[0]["kind"] if run.files else ""
    return Favorite(key, run.title, run.request, tuple(steps), kind if kind in KINDS else "", 1, run.created)


def remember(run) -> None:
    if new := of_run(run):
        with _lock:
            known = load_all()
            times = next((f.times for f in known if f.id == new.id), 0) + 1
            _save([*(f for f in known if f.id != new.id), Favorite(**vars(new) | {"times": times})])


def begin(runs: list) -> None:
    """The first time: look through the work that was done before there were favorites."""
    if not _file().is_file():
        for run in sorted(runs, key=lambda r: r.created):
            remember(run)
        if not _file().is_file():
            _save([])


def forget(key: str) -> None:
    with _lock:
        _save([f for f in load_all() if f.id != key])
