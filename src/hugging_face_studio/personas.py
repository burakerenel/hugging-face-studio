"""Saved characters: a name, a way of talking, a voice sample and a portrait."""

import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from . import media, paths

LANGUAGES = {
    "tr": "Türkçe", "en": "English", "de": "Deutsch", "fr": "Français", "es": "Español", "it": "Italiano",
    "pt": "Português", "nl": "Nederlands", "pl": "Polski", "ru": "Русский", "ar": "العربية", "hi": "हिन्दी",
    "sv": "Svenska", "da": "Dansk", "no": "Norsk", "fi": "Suomi", "el": "Ελληνικά", "ms": "Melayu",
    "sw": "Kiswahili",
}
MIN_SECONDS, MAX_SECONDS = 4, 30


@dataclass
class Persona:
    id: str
    name: str = ""
    character: str = ""
    language: str = "tr"
    sample_line: str = ""

    @property
    def folder(self) -> Path:
        return root() / self.id

    @property
    def voice(self) -> Path | None:
        path = self.folder / "voice.wav"
        return path if path.is_file() else None

    @property
    def portrait(self) -> Path | None:
        path = self.folder / "portrait.png"
        return path if path.is_file() else None

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "persona.json").write_text(json.dumps(asdict(self), indent=1, ensure_ascii=False), "utf-8")

    def set_voice(self, source: Path) -> None:
        """Keep the first seconds as clean mono. Raises ValueError when the sample is unusable."""
        audio = media.samples(source, 24_000)[: 24_000 * MAX_SECONDS]
        if len(audio) < 24_000 * MIN_SECONDS:
            raise ValueError("short")
        if float(abs(audio).max()) < 0.01:
            raise ValueError("silent")
        self.folder.mkdir(parents=True, exist_ok=True)
        media.save_wav(self.folder / "voice.wav", audio / float(abs(audio).max()) * 0.9, 24_000)

    def set_portrait(self, source: Path) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        image = media.open_image(source)
        image.thumbnail((1024, 1024))
        image.save(self.folder / "portrait.png")


def root() -> Path:
    path = paths.home() / "personas"
    path.mkdir(parents=True, exist_ok=True)
    return path


def create(name: str) -> Persona:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] or "persona"
    return Persona(f"{slug}-{uuid.uuid4().hex[:4]}", name)


def load_all() -> list[Persona]:
    found = []
    for file in sorted(root().glob("*/persona.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            found.append(Persona(**data | {"id": file.parent.name}))
        except (OSError, ValueError, TypeError):
            continue
    return found


def delete(persona: Persona) -> None:
    folder = persona.folder.resolve()
    if folder.parent == root().resolve() and (folder / "persona.json").is_file():
        shutil.rmtree(folder)
