"""Updating the app to the newest release on GitHub.

The files of a running app cannot be replaced on Windows. So a copy of this file runs on its own: it waits until the
app has closed, switches the source folder to the release, installs what is new, and starts the app again. When
something goes wrong it goes back to the version that worked. The copy uses nothing but Python itself.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

REPO = "burakerenel/hugging-face-studio"
URL = f"https://github.com/{REPO}"
TAG = re.compile(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})")
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


class UpdateError(RuntimeError):
    """The first argument is the key of a text for the user."""


@dataclass(frozen=True)
class Release:
    tag: str
    notes: str

    @property
    def version(self) -> str:
        return self.tag.removeprefix("v")

    @property
    def page(self) -> str:
        return f"{URL}/releases/tag/{self.tag}"


def number(tag: str) -> tuple[int, ...]:
    found = TAG.fullmatch(tag)
    return tuple(map(int, found.groups())) if found else ()


def newest(current: str) -> Release | None:
    """The latest release when it is newer than `current`."""
    import httpx

    answer = httpx.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15, follow_redirects=True,
                       headers={"User-Agent": "hugging-face-studio", "Accept": "application/vnd.github+json"})
    if answer.status_code == 404:  # nothing was released yet
        return None
    data = answer.raise_for_status().json()
    tag = str(data.get("tag_name", ""))
    return Release(tag, str(data.get("body") or "")[:4000]) if number(tag) > number(current) else None


# --- The source folder ---
def root() -> Path:
    return Path(__file__).resolve().parents[2]


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, env=os.environ | {"GIT_TERMINAL_PROMPT": "0"},
                          **HIDDEN)
    if done.returncode:
        raise UpdateError("update_failed", (done.stderr or done.stdout).strip()[-600:])
    return done.stdout.strip()


def check(folder: Path) -> None:
    """Refuse when an update would touch work of the user."""
    if not (folder / ".git").exists() or not shutil.which("git"):
        raise UpdateError("update_by_hand")
    if git(folder, "status", "--porcelain", "--untracked-files=no"):
        raise UpdateError("update_changed")
    if git(folder, "rev-list", "--count", "HEAD", "--not", "--remotes", "--tags") != "0":
        raise UpdateError("update_changed")


def begin(release: Release, home: Path) -> None:
    """Start the copy that does the work. It waits for the end of this process."""
    folder = root()
    check(folder)
    copy = Path(tempfile.mkdtemp(prefix="studio-update-")) / "studio_update.py"
    shutil.copy2(__file__, copy)
    flags = {"creationflags": HIDDEN["creationflags"]} if sys.platform == "win32" else {"start_new_session": True}
    # The pipe stays open as long as the app lives. Its end is the sign that the files are free.
    begin.waiting = subprocess.Popen(
        [sys.executable, "-I", str(copy), str(folder), release.tag, str(home)], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=copy.parent, **flags)


def outcome(home: Path) -> dict | None:
    """How the last update ended. Told once."""
    file = home / "update.json"
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        file.unlink()
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


# --- In the copy ---
def install(folder: Path, log) -> None:
    python = [sys.executable.replace("pythonw.exe", "python.exe")]
    quiet = {"stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL, "cwd": folder} | HIDDEN
    if subprocess.run([*python, "-m", "pip", "--version"], **quiet).returncode:
        subprocess.run([*python, "-m", "ensurepip", "--upgrade"], check=True, **quiet)
    subprocess.run([*python, str(folder / "scripts" / "install.py")], check=True, **quiet)


def switch(folder: Path, tag: str, log, source: str = URL) -> None:
    """Bring the folder to the release, or leave it as it was."""
    if not number(tag):
        raise UpdateError("update_failed", tag)
    check(folder)
    before = git(folder, "rev-parse", "HEAD")
    git(folder, "fetch", "--no-tags", source, f"+refs/tags/{tag}:refs/tags/{tag}")
    packages = (folder / "pyproject.toml").read_bytes()
    git(folder, "reset", "--keep", f"refs/tags/{tag}")
    if (folder / "pyproject.toml").read_bytes() == packages:
        return
    try:
        install(folder, log)
    except (subprocess.CalledProcessError, OSError):
        git(folder, "reset", "--keep", before)
        raise


def run(folder: Path, tag: str, home: Path) -> None:
    sys.stdin.buffer.read()
    time.sleep(2)  # Windows lets go of the files a moment later
    result = {"ok": True, "version": tag.removeprefix("v"), "text": "", "detail": ""}
    with (home / "update.log").open("w", encoding="utf-8") as log:
        try:
            switch(folder, tag, log)
        except UpdateError as e:
            result |= {"ok": False, "text": e.args[0], "detail": " ".join(map(str, e.args[1:]))}
        except Exception as e:
            result |= {"ok": False, "text": "update_failed", "detail": f"{type(e).__name__}: {e}"[:600]}
        print(json.dumps(result), file=log)
    (home / "update.json").write_text(json.dumps(result), encoding="utf-8")
    flags = {} if sys.platform == "win32" else {"start_new_session": True}
    subprocess.Popen([sys.executable, "-m", "hugging_face_studio"], cwd=folder, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
