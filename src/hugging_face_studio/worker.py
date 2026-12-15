"""Separate process that does the heavy work, so the app stays responsive and memory is really returned.

python -m hugging_face_studio.worker          reads job files from stdin, one path per line
python -m hugging_face_studio.worker --fetch  downloads the models listed in the file given next
"""

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from . import media, store, tools
from .schema import Download

EVENT = "@@studio "
IDLE_SECONDS = 300


def emit(kind: str, **data) -> None:
    # The leading newline ends any half-written line from a library, so the event always starts a line.
    print("\n" + EVENT + json.dumps({"kind": kind, **data}), flush=True)


def fetch(file: Path) -> int:
    token = os.environ.pop("HF_TOKEN", "")
    for item in json.loads(file.read_text(encoding="utf-8")):
        download = Download(**item)
        try:
            store.ensure(
                download, lambda done, total, r=download.repo: emit("download", repo=r, done=done, total=total), token
            )
        except Exception as e:
            traceback.print_exc()
            emit("error", repo=download.repo, message=f"{type(e).__name__}: {e}")
            return 1
        emit("fetched", repo=download.repo)
    return 0


class Server:
    def __init__(self):
        self.key, self.engine, self.torch, self.device = None, None, None, ""
        self.busy, self.last = False, time.monotonic()

    def _stop_when_idle(self) -> None:
        while True:
            time.sleep(5)
            if not self.busy and time.monotonic() - self.last > IDLE_SECONDS:
                os._exit(0)  # gives the model's memory back

    def _torch(self):
        if self.torch is None:
            import torch

            from .engines import limit_attention_memory, pick_device

            self.torch, self.device = torch, pick_device(torch)
            if self.device == "mps":
                limit_attention_memory(torch)
        return self.torch

    def run(self, job: dict) -> None:
        inputs, output = [Path(p) for p in job["inputs"]], Path(job["output"])
        started = time.monotonic()
        load, tokens = 0.0, 0
        if job["pipeline"] == "tool":
            path, data = tools.TOOLS[job["task"]](job, inputs, output)
            previews = self._preview(path, data, output)
        else:
            torch = self._torch()
            if self.key != job["key"]:
                from . import engines

                folders = [store.folder(d["repo"]) for d in job["downloads"]]
                for item in job["downloads"]:
                    store.touch(item["repo"])
                self.engine = engines.create(job, folders, torch, self.device, emit)
                self.key = job["key"]
                load = time.monotonic() - started
            emit("running")
            with torch.inference_mode():
                self.engine.tokens = 0  # language models count what they read and write
                path, data, previews = self.engine.run(job, inputs, output)
                tokens = self.engine.tokens
        emit("result", path=str(path), data=data, previews=[str(p) for p in previews], load=load, tokens=tokens,
             run=time.monotonic() - started - load)

    @staticmethod
    def _preview(path: Path, data: dict, output: Path) -> list[Path]:
        if mesh := data.pop("_preview", None):
            points, faces, colors = mesh
            return [tools.render_mesh(points, faces, colors, output.with_name(f"{output.name}-view{i}.jpg"), a)
                    for i, a in enumerate((0.35, -0.35))]
        kind = media.kind_of(path)
        if kind == "image":
            return [media.preview(media.open_image(path), output.with_name(output.name + "-view.jpg"))]
        return media.video_previews(path) if kind == "video" else []

    def serve(self) -> None:
        threading.Thread(target=self._stop_when_idle, daemon=True).start()
        if "--warm" in sys.argv:
            try:
                self._torch()  # ready before the first model job arrives
            except ImportError:
                pass  # reported by the job that needs it
        for line in sys.stdin:
            if not line.strip():
                continue
            self.busy = True
            try:
                self.run(json.loads(Path(line.strip()).read_text(encoding="utf-8")))
            except ImportError as e:
                traceback.print_exc()
                emit("error", message=f"Local AI packages are missing ({e}). Run: python scripts/install.py")
            except Exception as e:
                traceback.print_exc()
                emit("error", message=f"{type(e).__name__}: {e}")
            self.busy, self.last = False, time.monotonic()


def main() -> int:
    if "--fetch" in sys.argv:
        return fetch(Path(sys.argv[-1]))
    Server().serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
