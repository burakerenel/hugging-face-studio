"""Notifications of the operating system. Clicking one brings the app back."""

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

NAME = "Hugging Face Studio"
# macOS shows a notification under the app that sent it and opens that app on a click. A Python program is not an app
# there, so a tiny one is built once on this computer. Started with a message it shows it; started without one, it was
# clicked. The texts are read from a file as plain data, so nothing in them can be run as a script.
APPLET = '''\
use framework "AppKit"
use scripting additions

on folderPath()
	return (current application's NSBundle's mainBundle()'s bundlePath()'s stringByDeletingLastPathComponent()) as text
end folderPath

on run
	set message to folderPath() & "/message.txt"
	try
		set theLines to paragraphs of (do shell script "/bin/cat " & quoted form of message)
		do shell script "/bin/rm -f " & quoted form of message
		display notification (item 2 of theLines) with title (item 1 of theLines) sound name "Glass"
		delay 1
	on error number n
		if n is not -128 then clicked()
	end try
end run

on reopen
	clicked()
end reopen

on clicked()
	try
		do shell script "/usr/bin/touch " & quoted form of (folderPath() & "/clicked")
		set owner to (do shell script "/bin/cat " & quoted form of (folderPath() & "/owner.txt")) as integer
		set studio to current application's NSRunningApplication's runningApplicationWithProcessIdentifier:owner
		if studio is not missing value then studio's activateWithOptions:3
	end try
end clicked
'''

_tray = None
_watcher = None
_lock = threading.Lock()


def folder() -> Path:
    # Not next to the models: macOS would ask for permission if the helper read a folder such as the Desktop.
    return Path.home() / "Library" / "Application Support" / NAME


def on_click(callback: Callable[[], None]) -> None:
    """Call back on the interface thread when a notification is clicked."""
    if sys.platform == "darwin":
        _watch(callback)
    elif sys.platform == "win32":
        _windows_tray().messageClicked.connect(callback)


def send(title: str, text: str) -> None:
    title, text = (" ".join(part.split()) for part in (title[:80], text[:200]))
    if sys.platform == "darwin":
        from .theme import app_icon

        threading.Thread(target=_mac, args=(title, text, app_icon()), daemon=True).start()
    elif sys.platform == "win32":
        _windows_tray().showMessage(title, text, _tray.MessageIcon.Information, 8000)
    else:
        _start(["notify-send", f"--app-name={NAME}", "--", title, text])


def _start(command: list[str]) -> None:
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        print(f"notification: {e}", flush=True)


def _mac(title: str, text: str, icon) -> None:
    try:
        with _lock:
            app = build(icon)
            (folder() / "owner.txt").write_text(str(os.getpid()), encoding="utf-8")
            (folder() / "message.txt").write_text(f"{title}\n{text or ' '}\n", encoding="utf-8")
        _start(["open", "-g", "-n", str(app)])
    except (OSError, subprocess.SubprocessError) as e:
        print(f"notification: {e}", flush=True)


def build(icon) -> Path:
    """The helper app, made again only when its script changes. `icon` is a QImage."""
    place = folder()
    app, stamp = place / f"{NAME}.app", place / "version.txt"
    version = hashlib.sha256(APPLET.encode()).hexdigest()
    if app.is_dir() and stamp.is_file() and stamp.read_text(encoding="utf-8") == version:
        return app
    place.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(app, ignore_errors=True)

    def run(*command: str, **more) -> None:
        subprocess.run(command, check=True, capture_output=True, timeout=60, **more)

    run("osacompile", "-o", str(app), "-", input=APPLET.encode())
    resources = app / "Contents" / "Resources"
    write_icon(icon, resources / "applet.icns")
    (resources / "Assets.car").unlink(missing_ok=True)  # its icon would win over ours
    info = app / "Contents" / "Info.plist"
    data = plistlib.loads(info.read_bytes())
    data.pop("CFBundleIconName", None)
    data |= {"CFBundleIdentifier": "local.hugging-face-studio.notifier", "CFBundleName": NAME,
             "CFBundleDisplayName": NAME, "CFBundleIconFile": "applet", "LSUIElement": True}
    info.write_bytes(plistlib.dumps(data))
    run("codesign", "--force", "--sign", "-", str(app))
    stamp.write_text(version, encoding="utf-8")
    return app


def write_icon(icon, target: Path) -> None:
    """A QImage as an icon file for macOS."""
    from PySide6.QtCore import Qt

    with tempfile.TemporaryDirectory(suffix=".iconset") as icons:
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                edge = size * scale
                icon.scaled(edge, edge, mode=Qt.TransformationMode.SmoothTransformation).save(f"{icons}/{name}")
        subprocess.run(["iconutil", "-c", "icns", "-o", str(target), icons], check=True, capture_output=True,
                       timeout=60)


def _watch(callback: Callable[[], None]) -> None:
    global _watcher
    from PySide6.QtCore import QFileSystemWatcher

    folder().mkdir(parents=True, exist_ok=True)
    click = folder() / "clicked"
    click.unlink(missing_ok=True)

    def changed(_path: str) -> None:
        if click.exists():
            click.unlink(missing_ok=True)
            callback()

    _watcher = QFileSystemWatcher([str(folder())])
    _watcher.directoryChanged.connect(changed)


def _windows_tray():
    global _tray
    from PySide6.QtWidgets import QSystemTrayIcon

    from . import theme

    if _tray is None:
        _tray = QSystemTrayIcon(theme.icon("create", theme.ACCENT))
        _tray.show()
    return _tray
