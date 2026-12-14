import plistlib
import subprocess
import sys

import pytest

from hugging_face_studio import __version__, identity, notify, settings

needs_starter = pytest.mark.skipif(sys.platform != "darwin" or not identity.starter().is_file(),
                                   reason="needs a framework build of Python on macOS")


@needs_starter
def test_the_bundle_carries_our_name_and_runs_the_same_python(tmp_path, monkeypatch):
    monkeypatch.setattr(notify, "folder", lambda: tmp_path)
    program = identity.build()
    info = plistlib.loads((program.parents[1] / "Info.plist").read_bytes())
    assert info["CFBundleName"] == "Hugging Face Studio" and info["CFBundleShortVersionString"] == __version__
    assert (program.parents[1] / "Resources" / "app.icns").stat().st_size > 10_000
    subprocess.run(["codesign", "--verify", str(program.parents[2])], check=True)
    # Workers are started with sys.executable, so it has to stay the Python of the virtual environment.
    code = "import sys, os; print(sys.executable, sys.prefix, '__PYVENV_LAUNCHER__' in os.environ)"
    told = subprocess.run([str(program), "-c", code], env=identity._environment(), capture_output=True, text=True)
    assert told.stdout.split("\n")[0] == f"{sys.executable} {sys.prefix} False"
    made = program.stat().st_mtime_ns
    assert identity.build().stat().st_mtime_ns == made


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS")
def test_the_app_still_opens_when_there_can_be_no_bundle(monkeypatch):
    def fail():
        raise OSError("read-only")

    monkeypatch.delenv(identity.MARK, raising=False)
    monkeypatch.setattr(identity, "build", fail)
    monkeypatch.setattr(identity.os, "execve", lambda *a: pytest.fail("must not start"))
    identity.enter()
    assert not identity.inside


def test_in_the_bundle_keys_go_through_the_python_that_saved_them(monkeypatch):
    chain, calls = {}, []

    def run(command, input, **_):
        action, _service, name = command[-3:]
        calls.append(action)
        if action == "set":
            chain[name] = input
        elif action == "delete":
            chain.pop(name, None)
        return subprocess.CompletedProcess(command, 0, chain.get(name, "") if action == "get" else "", "")

    monkeypatch.setattr(identity, "inside", True)
    monkeypatch.setattr(settings, "_known", {})
    monkeypatch.setattr(settings.subprocess, "run", run)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings.set_key("gemini", "secret")
    assert chain == {"gemini": "secret"} and settings.get_key("gemini") == "secret"
    settings._known.clear()
    assert settings.get_key("gemini") == "secret" == settings.get_key("gemini")
    settings.set_key("gemini", "")
    assert not settings.get_key("gemini") and calls == ["set", "get", "delete"]
