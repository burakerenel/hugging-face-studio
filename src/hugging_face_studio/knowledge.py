"""What the smart model should always know: who it works for, house rules and reference texts."""

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import documents, paths

LIMIT = 60_000  # characters of reference texts sent with a request; about 15,000 tokens


@dataclass
class Note:
    title: str
    text: str
    on: bool = True


@dataclass
class Base:
    id: str
    name: str = ""
    about: str = ""  # who the user or the organization is
    rules: str = ""  # always follow these
    notes: list[Note] = field(default_factory=list)

    def save(self) -> None:
        (_folder() / f"{self.id}.json").write_text(json.dumps(asdict(self), indent=1, ensure_ascii=False), "utf-8")

    def for_model(self) -> dict:
        texts, left = [], LIMIT
        for note in self.notes:
            if note.on and left > 0:
                texts.append({"title": note.title, "text": note.text[:left]})
                left -= len(note.text)
        return {"name": self.name, "about": self.about, "rules": self.rules, "reference": texts}

    @property
    def size(self) -> int:
        """Rough number of tokens it adds to every request."""
        chars = len(self.about) + len(self.rules) + min(LIMIT, sum(len(n.text) for n in self.notes if n.on))
        return round(chars / 3.5)


def _folder() -> Path:
    path = paths.home() / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def create(name: str) -> Base:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20] or "base"
    return Base(f"{slug}-{uuid.uuid4().hex[:4]}", name)


def load(id: str) -> Base | None:
    if not re.fullmatch(r"[\w-]+", id or ""):
        return None
    try:
        data = json.loads((_folder() / f"{id}.json").read_text(encoding="utf-8"))
        return Base(**data | {"id": id, "notes": [Note(**n) for n in data["notes"]]})
    except (OSError, ValueError, TypeError, KeyError):
        return None


def load_all() -> list[Base]:
    return [b for b in (load(f.stem) for f in sorted(_folder().glob("*.json"))) if b]


def delete(base: Base) -> None:
    (_folder() / f"{base.id}.json").unlink(missing_ok=True)


def read_file(path: Path) -> Note:
    if path.suffix.lower() in (".csv", ".tsv", ".xlsx"):
        text = documents.read_table(path).head(400).to_csv(index=False)
    else:
        text = documents.read_text(path)
    if not text.strip():
        raise ValueError(f"{path.name}: no text found")
    return Note(path.stem, text[:LIMIT])
