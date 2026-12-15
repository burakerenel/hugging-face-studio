"""Starts worker processes and runs single steps in them."""

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from . import datasets, hub, paths, pipelines, timing
from .schema import TASKS, Candidate, Download, Output, Step
from .settings import hub_token
from .worker import EVENT

Events = Callable[[str, dict], None]


class Cancelled(Exception):
    pass


class StepFailed(RuntimeError):
    pass


def environment() -> dict[str, str]:
    env = os.environ | {
        "HUGGING_FACE_STUDIO_HOME": str(paths.home()),
        "HF_HOME": str(paths.models_dir() / ".cache"),  # keep download caches out of the user's home folder
        "PYTHONPATH": os.pathsep.join(
            filter(None, [str(Path(__file__).resolve().parents[1]), os.environ.get("PYTHONPATH")])
        ),
        "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTORCH_ENABLE_MPS_FALLBACK": "1",
        "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TQDM_DISABLE": "1",
        "DIFFUSERS_GGUF_CUDA_KERNELS": "false",  # they would be code downloaded from the Hub
    }
    # The local process has no use for the smart model's credentials, and only downloads use the Hugging Face token.
    private = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "ANTHROPIC_", "OPENAI_", "GEMINI_", "GOOGLE_API_KEY",
               "OPENROUTER_")
    return {k: v for k, v in env.items() if not k.startswith(private)}


class Process:
    def __init__(self, *args: str, token: str = ""):
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        self.key = ""
        self.popen = subprocess.Popen(
            [sys.executable, "-m", "hugging_face_studio.worker", *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            env=environment() | ({"HF_TOKEN": token} if token else {}), **flags,
        )

    @property
    def alive(self) -> bool:
        return self.popen.poll() is None

    def kill(self) -> None:
        if self.alive:
            self.popen.kill()
            self.popen.wait()

    def events(self):
        """Yield (kind, data) until the process ends."""
        for line in self.popen.stdout:
            line = line.rstrip()
            if line.startswith(EVENT):
                data = json.loads(line[len(EVENT) :])
                yield data.pop("kind"), data
            elif line:
                yield "log", {"text": line}


class Workers:
    """One process for tools, one for the current model, and a spare that has already imported PyTorch."""

    def __init__(self):
        self._lock = threading.Lock()
        self.tools: Process | None = None
        self.model: Process | None = None
        self.spare: Process | None = None

    def warm_up(self) -> None:
        with self._lock:
            if not (self.model and self.model.alive) and not (self.spare and self.spare.alive):
                self.spare = Process("--warm")

    def get(self, key: str) -> Process:
        with self._lock:
            if not key:
                if not (self.tools and self.tools.alive):
                    self.tools = Process()
                return self.tools
            if self.model and self.model.alive and self.model.key == key:
                return self.model
            if self.model:
                self.model.kill()  # frees its memory before the next model loads
            self.model = self.spare if self.spare and self.spare.alive else Process("--warm")
            self.spare = None
            self.model.key = key
            return self.model

    def stop(self) -> None:
        with self._lock:
            for process in (self.tools, self.model, self.spare):
                if process:
                    process.kill()
            self.tools = self.model = self.spare = None


WORKERS = Workers()
# One job at a time per process: this computer's own runs and those of others on the network share them.
TURNS = {"tool": threading.Lock(), "model": threading.Lock()}


def busy() -> bool:
    return TURNS["model"].locked()


class Fetcher:
    """Downloads everything a plan needs in the background, while earlier steps already run."""

    def __init__(self, downloads: list[Download], folder: Path, on_event: Events):
        unique = {}
        for download in downloads:  # two tasks may use different files of one repository
            if known := unique.get(download.repo):
                known.files.update(download.files)
            else:
                unique[download.repo] = Download(download.repo, download.revision, dict(download.files))
        self.ready = {repo: threading.Event() for repo in unique}
        self.error = ""
        self.on_event = on_event
        file = folder / f"downloads-{int(time.time())}.json"
        file.write_text(json.dumps([asdict(d) for d in unique.values()]), encoding="utf-8")
        self.process = Process("--fetch", str(file), token=hub_token()) if unique else None
        if self.process:
            threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        begin: dict[str, tuple[float, int]] = {}
        for kind, data in self.process.events():
            if kind == "download":
                start, first = begin.setdefault(data["repo"], (time.monotonic(), data["done"]))
                self.on_event("download", data)
                if data["done"] >= data["total"]:
                    timing.record_download((data["done"] - first) / 1e6, time.monotonic() - start)
            elif kind == "fetched":
                self.ready[data["repo"]].set()
            elif kind == "error":
                self.error = data["message"]
            else:
                self.on_event(kind, data)
        if not all(e.is_set() for e in self.ready.values()):
            self.error = self.error or "The download stopped unexpectedly"

    def wait(self, repos: list[str], cancelled: threading.Event) -> None:
        for repo in repos:
            while not self.ready[repo].wait(0.2):
                if cancelled.is_set():
                    raise Cancelled
                if self.error:
                    raise StepFailed(self.error)

    def stop(self) -> None:
        if self.process:
            self.process.kill()


def downloads_for(candidate: Candidate, speed: str) -> list[Download]:
    fast = pipelines.speedup(candidate, speed)
    return [*candidate.files, *([hub.lora(fast.repo, fast.file(speed))] if fast else [])]


def style_of(candidate: Candidate) -> str:
    """The file with a drawing style on top of a model that draws, if any."""
    if not pipelines.is_style(candidate):
        return ""
    return next(iter(candidate.downloads[1].files))


def output_kind(step: Step) -> str:
    if step.task == "dataset-sample" and step.model_id in datasets.CATALOG:
        return datasets.CATALOG[step.model_id].kind
    return TASKS[step.task].output


def run_step(
    step: Step, candidate: Candidate | None, inputs: list[Path], voice: str | None, folder: Path, seed: int,
    speed: str, cancelled: threading.Event, on_event: Events, claim: Callable[[Process | None], None],
) -> tuple[Output, dict]:
    """Run one step. `claim` is told which process is working, so that cancelling can kill it."""
    job = {
        "task": step.task, "model_id": step.model_id, "prompt": step.prompt, "negative_prompt": step.negative_prompt,
        "inputs": [str(p) for p in inputs], "voice": voice, "seed": seed, "output": str(folder / step.id),
        "step": step.model_dump(), "pipeline": "tool", "key": "", "settings": {},
    }
    if candidate:
        spec = pipelines.SPECS[candidate.pipeline]
        fast = pipelines.speedup(candidate, speed)
        speedup = {"file": fast.file(speed), "scheduler": fast.scheduler, "schedule": dict(fast.schedule)} \
            if fast else {}
        downloads = downloads_for(candidate, speed)
        loader = spec.tasks[step.task]
        job |= {
            "pipeline": candidate.pipeline, "loader": loader, "dtype": spec.dtype, "mode": candidate.mode,
            "speedup": speedup, "style": style_of(candidate), "quant": candidate.quant,
            "downloads": [asdict(d) for d in downloads], "settings": pipelines.call_settings(step, candidate, speed),
            "key": f"{loader}|{candidate.model_id}|{candidate.quant}|{candidate.mode}|{speedup.get('file', '')}",
        }
    file = folder / f"{step.id}.job.json"
    file.write_text(json.dumps(job, indent=1, ensure_ascii=False), encoding="utf-8")
    turn = TURNS["model" if candidate else "tool"]
    while not turn.acquire(timeout=0.2):
        if cancelled.is_set():
            raise Cancelled
    try:
        process = WORKERS.get(job["key"])
        claim(process)
        if cancelled.is_set():
            raise Cancelled
        process.popen.stdin.write(f"{file}\n")
        process.popen.stdin.flush()
        for kind, data in process.events():
            if cancelled.is_set():
                break
            if kind == "result":
                previews = [Path(p) for p in data["previews"]]
                return Output(step.id, step.task, output_kind(step), Path(data["path"]), data["data"], previews), data
            if kind == "error":
                raise StepFailed(data["message"])
            on_event(kind, data)
    except (BrokenPipeError, OSError) as e:
        if not cancelled.is_set():
            raise StepFailed(str(e)) from e
    finally:
        claim(None)
        turn.release()
    if cancelled.is_set():
        raise Cancelled
    raise StepFailed("The local model process stopped unexpectedly, often because memory ran out")
