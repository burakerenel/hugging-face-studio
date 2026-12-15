"""Series: videos that belong together. Every episode goes on where the one before it ended.

What keeps them together: one description of the cast and the look that is used word for word in every episode, the
story so far, the models of the first episode, and the last frame of an episode, which opens the next one. The finished
videos are kept here as copies, so cleaning up the list of processes does not tear a hole into a series.
"""

import contextlib
import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import media, paths, tools
from .i18n import tr
from .schema import Output, SeriesDraft

MAX_EPISODES, MAX_AT_ONCE = 60, 12


@dataclass
class Episode:
    title: str
    story: str  # what is meant to happen
    told: str = ""  # what the finished episode told, in the words of the smart model
    run: str = ""  # the last try
    made: str = ""  # the run the video came from; empty while there is none
    after: str = ""  # `made` of the episode before, at that time


@dataclass
class Series:
    id: str
    title: str = ""
    idea: str = ""
    cast: str = ""  # English, goes into every picture prompt
    look: str = ""  # the same for style, light and colors
    seconds: int = 45
    tall: bool = True
    episodes: list[Episode] = field(default_factory=list)
    models: dict[str, str] = field(default_factory=dict)  # task -> model of the first finished episode

    @property
    def folder(self) -> Path:
        return _folder() / self.id

    def video(self, number: int) -> Path:
        return self.folder / f"{self.episodes[number].made}.mp4"

    def frame(self, number: int) -> Path:
        return self.folder / f"{self.episodes[number].made}.png"

    def ready(self, number: int) -> bool:
        return bool(self.episodes[number].made) and self.video(number).is_file()

    def stale(self, number: int) -> bool:
        """The episode before was made again, so this one no longer starts where that one ends."""
        return number > 0 and self.ready(number) and self.episodes[number].after != self.episodes[number - 1].made

    def following(self) -> int | None:
        """The first episode that is still to be made."""
        return next((i for i in range(len(self.episodes)) if not self.ready(i)), None)

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.folder / "series.tmp"
        temporary.write_text(json.dumps(asdict(self), indent=1, ensure_ascii=False), encoding="utf-8")
        temporary.replace(self.folder / "series.json")


def _folder() -> Path:
    path = paths.home() / "series"
    path.mkdir(parents=True, exist_ok=True)
    return path


def create(draft: SeriesDraft, idea: str, seconds: int, tall: bool) -> Series:
    series = Series(uuid.uuid4().hex[:12], draft.title.strip()[:80], idea, draft.cast, draft.look, seconds, tall)
    extend(series, draft)
    return series


def extend(series: Series, draft: SeriesDraft) -> None:
    room = MAX_EPISODES - len(series.episodes)
    series.episodes += [Episode(e.title.strip()[:80], e.story.strip()) for e in draft.episodes[:room]]
    series.save()


def load(id: str) -> Series | None:
    if not re.fullmatch(r"[a-f0-9]{12}", id or ""):
        return None
    try:
        data = json.loads((_folder() / id / "series.json").read_text(encoding="utf-8"))
        return Series(**data | {"id": id, "episodes": [Episode(**e) for e in data["episodes"]]})
    except (OSError, ValueError, TypeError, KeyError):
        return None


def load_all() -> list[Series]:
    files = sorted(_folder().glob("*/series.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    return [s for s in (load(f.parent.name) for f in files) if s]


def delete(series: Series) -> None:
    if load(series.id):
        shutil.rmtree(series.folder)


# --- Making an episode ---
def request(series: Series, number: int) -> str:
    """What the smart model is asked to make."""
    episode, parts = series.episodes[number], []
    parts.append(tr("series_ask", series.title, number + 1, len(series.episodes), episode.title, series.seconds,
                    tr("series_tall" if series.tall else "series_wide")))
    if number:
        told = "\n".join(f"{i}. {e.title}: {e.told or e.story}" for i, e in enumerate(series.episodes[:number], 1))
        parts += [tr("series_so_far") + "\n" + told, tr("series_go_on")]
    parts.append(tr("series_story") + "\n" + episode.story)
    if number + 1 < len(series.episodes):
        parts.append(tr("series_leave", series.episodes[number + 1].title))
    parts.append(tr("series_same") + f"\n- {series.cast}\n- {series.look}")
    if series.models:
        parts.append(tr("series_models") + "\n" + "\n".join(f"- {t}: {m}" for t, m in series.models.items()))
    parts.append(tr("series_end"))
    return "\n\n".join(parts)


def attachments(series: Series, number: int) -> list[Path]:
    """The last frame of the episode before."""
    return [series.frame(number - 1)] if number and series.frame(number - 1).is_file() else []


def film_of(run) -> tuple[Path, Path] | None:
    """The finished video of a run, and the same without subtitles: they must not end up in the next episode."""
    nodes = {n.id: n for n in run.nodes if n.output}
    last = next((n for n in reversed(run.nodes) if n.output and n.output["kind"] == "video"), None)
    if not last:
        return None
    path = clean = Path(last.output["path"])
    node = last
    while node and node.task in ("burn-subtitles", "add-audio"):
        node = nodes.get((node.inputs or [""])[0])
        if node and node.output["kind"] == "video":
            clean = Path(node.output["path"])
    return (path, clean) if path.is_file() and clean.is_file() else None


def last_frame(video: Path, target: Path) -> None:
    for start in (["-sseof", "-1"], ["-sseof", "-6"], []):  # the sound may go on after the last picture
        media.ffmpeg(*start, "-i", video, "-update", 1, "-an", target)
        if target.is_file():
            return
    raise media.MediaError("no picture in the video")


def finish(series: Series, number: int, run, after: str) -> bool:
    """Take the result of a run into the series. False when it brought no video."""
    films = film_of(run)
    if not films:
        return False
    episode, old = series.episodes[number], series.episodes[number].made
    series.folder.mkdir(parents=True, exist_ok=True)
    last_frame(films[1], series.folder / f"{run.id}.png")
    shutil.copy2(films[0], series.folder / f"{run.id}.mp4")
    episode.made, episode.after, episode.told = run.id, after, " ".join(run.answer.split())[:700]
    if not series.models or number == 0:
        series.models = {n.task: n.step["model_id"] for n in run.nodes
                         if n.output and n.step and n.step.get("model_id") and n.task != "speech-recognition"}
    series.save()
    if old and old != run.id:
        for suffix in (".mp4", ".png"):
            with contextlib.suppress(OSError):  # Windows: still being played
                (series.folder / f"{old}{suffix}").unlink(missing_ok=True)
    return True


def whole(series: Series) -> Path:
    """All finished episodes as one video."""
    videos = [series.video(i) for i in range(len(series.episodes)) if series.ready(i)]
    return tools.join_videos({}, videos, series.folder / "whole")[0]


def output(path: Path, number: int | str) -> Output:
    return Output(f"episode{number}", "join-videos", "video", path, {})
