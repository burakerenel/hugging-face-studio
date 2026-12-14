import shutil
import subprocess

import pytest

from hugging_face_studio import export, media
from hugging_face_studio.schema import Output


def made(tmp_path, kind, name, *args) -> Output:
    path = tmp_path / name
    media.ffmpeg(*args, path)
    return Output("a", "t", kind, path)


@pytest.mark.parametrize("kind", ["audio", "video", "gif"])
def test_every_offered_format_can_be_read_again(tmp_path, kind):
    tone = ["-f", "lavfi", "-i", "sine=440:duration=1"]
    picture = ["-f", "lavfi", "-i", "testsrc=size=65x49:rate=10:duration=1"]
    output = {"audio": lambda: made(tmp_path, "audio", "a.wav", *tone),
              "video": lambda: made(tmp_path, "video", "a.mp4", *tone, "-f", "lavfi", "-i",
                                    "testsrc=size=64x48:rate=10:duration=1", "-pix_fmt", "yuv420p"),
              "gif": lambda: made(tmp_path, "image", "a.gif", *picture)}[kind]()
    offered = export.formats(output)
    assert offered[0] == output.path.suffix and len(offered) > 2
    assert (".mp3" in offered) == (kind != "gif")
    for suffix in offered:
        target = tmp_path / f"saved{suffix}"
        export.save(output, target)
        assert target.stat().st_size > 100
        media.ffmpeg("-i", target, "-f", "null", "-")
    assert not list(tmp_path.glob(".*"))


def test_pictures_lose_transparency_where_it_is_unknown(tmp_path):
    from PIL import Image

    Image.new("RGBA", (20, 10), (255, 0, 0, 0)).save(tmp_path / "a.png")
    output = Output("a", "t", "image", tmp_path / "a.png")
    for suffix in export.formats(output):
        export.save(output, tmp_path / f"b{suffix}")
    assert Image.open(tmp_path / "b.jpg").getpixel((5, 5)) == (255, 255, 255)
    assert (tmp_path / "b.pdf").read_bytes().startswith(b"%PDF")


def test_texts(tmp_path):
    (tmp_path / "a.json").write_text("{}")
    data = {"text": "Merhaba", "chunks": [{"start": 0, "end": 1.5, "text": "Merhaba"}]}
    output = Output("a", "automatic-speech-recognition", "data", tmp_path / "a.json", data)
    assert export.formats(output) == [".json", ".txt", ".srt", ".vtt"]
    export.save(output, tmp_path / "b.vtt")
    text = (tmp_path / "b.vtt").read_text()
    assert text.startswith("WEBVTT\n\n") and "00:00:01.500" in text
    output = Output("a", "t", "data", tmp_path / "a.json", {"labels": [{"label": "kedi", "score": 0.9}]})
    export.save(output, tmp_path / "b.csv")
    assert (tmp_path / "b.csv").read_text(encoding="utf-8-sig").splitlines() == ["label,score", "kedi,0.9"]


def test_a_failure_leaves_the_old_file(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"not a sound")
    (tmp_path / "b.mp3").write_bytes(b"old")
    output = Output("a", "t", "audio", tmp_path / "a.wav")
    with pytest.raises((RuntimeError, OSError, subprocess.SubprocessError)):
        export.save(output, tmp_path / "b.mp3")
    assert (tmp_path / "b.mp3").read_bytes() == b"old" and shutil.which("python3")
    assert not list(tmp_path.glob(".*"))
