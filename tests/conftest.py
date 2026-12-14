import os
import threading

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from hugging_face_studio import cluster, runner
from hugging_face_studio.hardware import Hardware
from hugging_face_studio.schema import Candidate, Download, Output, Step


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.data = {}

    def get_password(self, service, name):
        return self.data.get(name)

    def set_password(self, service, name, value):
        self.data[name] = value

    def delete_password(self, service, name):
        if name not in self.data:
            raise PasswordDeleteError(name)
        del self.data[name]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Keep tests away from real models, saved logins, API keys and the system keychain."""
    monkeypatch.setenv("HUGGING_FACE_STUDIO_HOME", str(tmp_path))
    monkeypatch.setenv("HUGGING_FACE_STUDIO_AUTH_DIR", str(tmp_path / "auth"))
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "unused"))  # restored after each test
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    keyring.set_keyring(MemoryKeyring())
    return tmp_path


@pytest.fixture
def mac():
    return Hardware("Darwin", "Apple M3", 17.2, "mps", "Apple M3", 0, 100)


@pytest.fixture
def nvidia():
    return Hardware("Windows", "x86", 34.0, "cuda", "RTX 3060", 12.9, 100)


@pytest.fixture
def make_step():
    def make(id="s1", task="text-to-image", model_id="org/image", **kwargs):
        values = dict.fromkeys(Step.model_fields) | {
            "id": id, "task": task, "model_id": model_id, "prompt": "a fox", "negative_prompt": "", "reason": "",
            "title": "", "inputs": [], "labels": [],
        }
        return Step(**(values | kwargs))

    return make


@pytest.fixture
def candidates():
    def one(model_id, task, pipeline):
        download = Download(model_id, "abc", {"x.safetensors": 4})
        return Candidate(model_id, task, pipeline, 1.0, "mit", 1, {"unet": 1.0}, [download], mode="full", peak_gb=3)

    return [
        one("org/image", "text-to-image", "StableDiffusionPipeline"),
        one("org/video", "image-to-video", "StableVideoDiffusionPipeline"),
    ]


@pytest.fixture
def node(mac, candidates, tmp_path, monkeypatch):
    """A real server on this computer. Both sides share one folder, but have different ids."""
    ids = iter(["helper", *["guest"] * 200])
    monkeypatch.setattr(cluster, "identity", lambda: {"id": next(ids), "name": "Büro PC"})
    monkeypatch.setattr(cluster.time, "sleep", lambda seconds: threading.Event().wait(min(seconds, 0.02)))
    node = cluster.Node(mac, lambda: candidates, port=0, public=True)
    node.start()
    yield node
    node.stop()


class NoDownloads:
    def __init__(self, *args): pass
    def wait(self, *args): pass
    def stop(self): pass


@pytest.fixture
def fake_work(monkeypatch):
    """Steps that only copy their input, and remember where they ran."""
    calls = []

    def run_step(step, candidate, inputs, voice, folder, seed, speed, cancelled, on_event, claim):
        calls.append((step.id, folder))
        on_event("progress", {"done": 1, "total": 2})
        path, view = folder / f"{step.id}.png", folder / f"{step.id}-view.jpg"
        path.write_bytes(b"made from " + b"".join(p.read_bytes() for p in inputs) + step.prompt.encode())
        view.write_bytes(b"small")
        return Output(step.id, step.task, "image", path, {"x": 1}, [view]), {"load": 1.0, "run": 2.0}

    monkeypatch.setattr(runner, "run_step", run_step)
    monkeypatch.setattr(runner, "Fetcher", NoDownloads)
    monkeypatch.setattr(runner, "downloads_for", lambda *args: [])
    monkeypatch.setattr(runner.WORKERS, "warm_up", lambda: None)
    return calls
