import json
import os

import httpx
import pytest
from huggingface_hub.errors import HfHubHTTPError
from test_gui import window  # noqa: F401
from test_scroll import settle

from hugging_face_studio import hub, runner, settings, store, worker
from hugging_face_studio.schema import Download

TOKEN = "hf_" + "x" * 30


@pytest.fixture(autouse=True)
def no_token(monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)


def test_the_token_is_checked_saved_and_removed(window, monkeypatch):  # noqa: F811
    page = window().pages["settings"]
    monkeypatch.setattr(hub, "owner", lambda token: "ada" if token == TOKEN else "")

    def save(text):
        page.hub_key.setText(text)
        page.hub_save.click()
        for _ in range(20):
            settle()
            if page.hub_save.isEnabled():
                return

    save("hf_wrong")
    assert not settings.hub_token() and "does not accept" in page.hub_message.text()
    save(f" {TOKEN} ")
    assert settings.hub_token() == TOKEN and "ada" in page.hub_message.text() and not page.hub_key.text()
    page.hub_remove.click()
    assert not settings.hub_token() and page.hub_remove.isHidden()


def test_only_the_download_process_gets_the_token(monkeypatch, tmp_path):
    settings.set_key(settings.HUB, TOKEN)
    monkeypatch.setenv("HF_TOKEN", "from-the-shell")
    started = []

    class Popen:
        stdout = ()

        def __init__(self, command, env, **_):
            started.append((command[3:], env.get("HF_TOKEN")))

    monkeypatch.setattr(runner.subprocess, "Popen", Popen)
    runner.Process("--warm")
    runner.Fetcher([Download("a/b", "r1", {"w": 1})], tmp_path, lambda *_: None)
    assert started[0] == (["--warm"], None)
    assert started[1][0][0] == "--fetch" and started[1][1] == TOKEN
    assert TOKEN not in "".join(f.read_text() for f in tmp_path.glob("downloads-*.json"))


@pytest.mark.parametrize("status, used", [(None, [TOKEN]), (401, [TOKEN, False]), (500, [TOKEN])])
def test_an_expired_token_does_not_stop_a_download(monkeypatch, tmp_path, status, used):
    seen = []

    def download(repo, name, revision, local_dir, token):
        seen.append(token)
        if status and token:
            raise HfHubHTTPError("no", response=httpx.Response(status, request=httpx.Request("GET", "https://x.test")))
        (local_dir / name).write_bytes(b"1234")

    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    monkeypatch.setenv("HF_TOKEN", TOKEN)
    job = tmp_path / "job.json"
    job.write_text(json.dumps([{"repo": "a/b", "revision": "r1", "files": {"w": 4}}]), encoding="utf-8")
    assert worker.fetch(job) == (1 if status == 500 else 0)
    assert seen == used and "HF_TOKEN" not in os.environ
    assert store.is_complete(Download("a/b", "r1", {"w": 4})) == (status != 500)
