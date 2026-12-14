"""Saving a result in another format. What is offered depends on what the result is."""

import csv
import importlib.util
import json
import secrets
import shutil
from pathlib import Path

from . import media
from .schema import Output

# Extra arguments for ffmpeg. The sound of a video uses the same ones.
AUDIO = {
    ".mp3": ["-c:a", "libmp3lame", "-b:a", "320k"], ".wav": ["-c:a", "pcm_s16le"],
    ".m4a": ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"], ".flac": ["-c:a", "flac"],
    ".ogg": ["-c:a", "libvorbis", "-q:a", "7"], ".opus": ["-c:a", "libopus", "-b:a", "160k"],
}
VIDEO = {
    ".mp4": ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
             "-movflags", "+faststart"],
    ".mov": ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k"],
    ".webm": ["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-deadline", "realtime", "-cpu-used", "5",
              "-row-mt", "1", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-b:a", "160k"],
    ".gif": ["-vf", "fps=12,scale='min(640,iw)':-2:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse",
             "-an", "-loop", "0"],
}
EVEN = ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]  # a GIF may have odd sides, H.264 may not
IMAGE = (".png", ".jpg", ".webp", ".pdf")
MODEL = (".glb", ".stl", ".ply")


def _rows(data: dict) -> list[dict]:
    """The first list of records in an analysis: labels with scores, found objects, table rows."""
    for name, value in data.items():
        if name != "chunks" and isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            return value
    return []


def formats(output: Output) -> list[str]:
    """Suffixes the result can be saved with; its own comes first."""
    own = output.path.suffix.lower()
    if own == ".gif":
        found = [".mp4", ".webm"]
    elif output.kind == "audio":
        found = list(AUDIO)
    elif output.kind == "video":
        found = list(VIDEO)
        if media.probe(output.path)["audio"]:
            found += [".mp3", ".wav"]
    elif output.kind == "image":
        found = list(IMAGE)
    elif output.kind == "model3d":
        found = list(MODEL) if importlib.util.find_spec("trimesh") else []
    else:
        data = output.data
        found = [".txt"] if str(data.get("text", "")).strip() else []
        found += [".srt", ".vtt"] if data.get("chunks") else []
        found += [".csv"] if _rows(data) else []
    return list(dict.fromkeys([own, *found]))


def save(output: Output, target: Path) -> None:
    """Write the result to `target`; its suffix decides the format."""
    source, suffix = output.path, target.suffix.lower()
    part = target.with_name(f".{secrets.token_hex(4)}{suffix}")
    try:
        if suffix == source.suffix.lower():
            shutil.copy2(source, part)
        elif suffix not in formats(output):
            raise ValueError(suffix)
        elif source.suffix.lower() == ".gif":
            media.ffmpeg("-i", source, *EVEN, *VIDEO[suffix], part)
        elif output.kind in ("audio", "video"):
            if output.kind == "video" and suffix in VIDEO:
                media.ffmpeg("-i", source, *VIDEO[suffix], part)
            else:
                media.ffmpeg("-i", source, "-vn", *AUDIO[suffix], part)
        elif output.kind == "image":
            _image(source, part)
        elif output.kind == "model3d":
            import trimesh

            trimesh.load(source, force="mesh").export(part)
        else:
            _data(output.data, part)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def _image(source: Path, target: Path) -> None:
    from PIL import Image

    image = media.open_image(source, "RGBA")
    if target.suffix in (".jpg", ".pdf"):  # these know no transparency
        paper = Image.new("RGB", image.size, "white")
        paper.paste(image, mask=image.getchannel("A"))
        image = paper
    image.save(target, quality=95)


def _data(data: dict, target: Path) -> None:
    if target.suffix == ".txt":
        target.write_text(str(data["text"]), encoding="utf-8")
    elif target.suffix in (".srt", ".vtt"):
        text = media.srt(data["chunks"])
        if target.suffix == ".vtt":
            lines = [x.replace(",", ".") if " --> " in x else x for x in text.splitlines()]
            text = "WEBVTT\n\n" + "\n".join(lines) + "\n"
        target.write_text(text, encoding="utf-8")
    else:
        rows = _rows(data)
        with target.open("w", newline="", encoding="utf-8-sig") as file:  # Excel needs the mark at the beginning
            table = csv.DictWriter(file, list(dict.fromkeys(k for r in rows for k in r)))
            table.writeheader()
            table.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in r.items()} for r in rows)
