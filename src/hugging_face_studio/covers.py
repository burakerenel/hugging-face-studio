"""Cover pictures of the flows. They come with the app; Gemini Flash can draw new ones when its key is connected."""

from pathlib import Path

from . import media, paths
from .recipes import Recipe

STYLE = ("{0}. Playful polished 3D illustration, one clear subject in the center, soft studio light, rich gradient "
         "background in violet and blue, high detail, no text, no letters, no logos")


def _folder() -> Path:
    path = paths.home() / "covers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def find(flow: Recipe) -> Path | None:
    """One drawn on this computer wins over the one that came with the app."""
    for folder in (_folder(), Path(__file__).with_name("covers")):
        path = folder / f"{flow.key}.jpg"
        if path.is_file():
            return path
    return None


def keep(flow: Recipe, picture: Path, folder: Path | None = None) -> Path:
    from PIL import Image, ImageOps

    path = (folder or _folder()) / f"{flow.key}.jpg"
    ImageOps.fit(media.open_image(picture), (640, 300), Image.LANCZOS).save(path, quality=84)
    return path


def prompt(flow: Recipe) -> str:
    return STYLE.format(flow.art or f"a symbol for: {flow.title[0]}")


def draw_with_gemini(gemini, flow: Recipe) -> Path:
    raw = _folder() / f"{flow.key}.raw"
    try:
        gemini.draw(prompt(flow), raw)
        return keep(flow, raw)
    finally:
        raw.unlink(missing_ok=True)


def forget(flow: Recipe) -> None:
    (_folder() / f"{flow.key}.jpg").unlink(missing_ok=True)
