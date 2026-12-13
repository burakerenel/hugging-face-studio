"""Small helpers around ffmpeg and Pillow, shared by the worker, the tools and the interface."""

import re
import subprocess
import sys
from pathlib import Path

from .schema import kind_of as kind_of

RATE = 16_000


class MediaError(RuntimeError):
    pass


def ffmpeg(*args, cwd: Path | None = None, data: bytes | None = None) -> bytes:
    import imageio_ffmpeg

    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)]
    stdin = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    done = subprocess.run(command, capture_output=True, cwd=cwd, **stdin, **flags)
    if done.returncode:
        lines = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise MediaError(lines[-1] if lines else f"ffmpeg failed ({done.returncode})")
    return done.stdout


def probe(path: Path) -> dict:
    """Duration in seconds, size and whether there is sound."""
    import imageio_ffmpeg

    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    done = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                          capture_output=True, stdin=subprocess.DEVNULL, **flags)
    text = done.stderr.decode("utf-8", "replace")
    time = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    return {
        "seconds": int(time[1]) * 3600 + int(time[2]) * 60 + float(time[3]) if time else 0.0,
        "width": int(size[1]) if size else 0, "height": int(size[2]) if size else 0,
        "audio": "Audio:" in text,
    }


def samples(path: Path, rate: int = RATE):
    """Mono float32 samples of any sound or video file."""
    import numpy as np

    raw = ffmpeg("-i", path, "-vn", "-ac", 1, "-ar", rate, "-f", "f32le", "-")
    if not raw:
        raise MediaError(f"{path.name} contains no sound")
    return np.frombuffer(raw, dtype=np.float32).copy()


def save_wav(path: Path, audio, rate: int) -> None:
    """Write float samples shaped (n,) or (n, channels) as 16-bit WAV."""
    import wave

    import numpy as np

    audio = np.asarray(audio, dtype=np.float32)
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    if peak > 1:
        audio = audio / peak
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1 if audio.ndim == 1 else audio.shape[1])
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((audio * 32767).astype("<i2").tobytes())


def peaks(path: Path, bars: int = 160) -> list[float]:
    """Loudness per bar between 0 and 1, for drawing a waveform."""
    import numpy as np

    audio = np.abs(samples(path, 8000))
    if not len(audio):
        return [0.0] * bars
    values = [float(part.max()) if len(part) else 0.0 for part in np.array_split(audio, bars)]
    top = max(values) or 1.0
    return [v / top for v in values]


def open_image(path: Path, mode: str = "RGB"):
    from PIL import Image, ImageOps

    if path.suffix.lower() in (".heic", ".heif"):  # iPhone photos
        import pillow_heif

        pillow_heif.register_heif_opener()
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert(mode)


def preview(image, path: Path, size: int = 768) -> Path:
    """JPEG copy for the smart model and thumbnails. Transparency becomes light gray."""
    from PIL import Image

    copy = image.copy()
    copy.thumbnail((size, size))
    if copy.mode == "RGBA":
        back = Image.new("RGB", copy.size, (225, 225, 228))
        back.paste(copy, mask=copy.getchannel("A"))
        copy = back
    copy.convert("RGB").save(path, quality=88)
    return path


def video_previews(video: Path, count: int = 3) -> list[Path]:
    seconds = probe(video)["seconds"]
    found = []
    for i in range(count):
        path = video.with_name(f"{video.stem}-frame{i}.jpg")
        at = max(0.0, seconds * (i + 0.5) / count)
        ffmpeg("-ss", f"{at:.2f}", "-i", video, "-frames:v", 1, "-vf", "scale='min(768,iw)':-2", path)
        if path.exists():
            found.append(path)
    return found


def font(size: int):
    from PIL import ImageFont

    for name in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def srt(chunks: list[dict]) -> str:
    def clock(t: float) -> str:
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    return "\n".join(f"{i}\n{clock(c['start'])} --> {clock(c['end'])}\n{c['text'].strip()}\n"
                     for i, c in enumerate(chunks, 1))
