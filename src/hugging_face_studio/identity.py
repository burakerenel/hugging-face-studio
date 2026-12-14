"""The app under its own name and icon. To the operating system it would otherwise be just another Python program.

macOS takes the name in the menu bar and the Dock from the app bundle a process was started from. So a small bundle is
made once on this computer: a copy of the starter that comes with Python, with our name, version and icon. The app then
goes on in it, as the same process. Without a framework build of Python there is no such starter, and nothing changes.
"""

import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, notify

NAME = notify.NAME
ID = "local.hugging-face-studio"
MARK = "HUGGING_FACE_STUDIO_BUNDLE"
inside = False  # whether this process runs in our own bundle


def starter() -> Path:
    return Path(sys.base_prefix).resolve() / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"


def enter() -> None:
    """Call before the first window. On macOS this starts the program again in our bundle and does not return."""
    global inside
    if sys.platform == "win32":
        import ctypes

        # Without this the taskbar groups the window with Python and shows its icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ID)
    if sys.platform != "darwin":
        return
    if os.environ.pop(MARK, ""):
        inside = True
        return
    try:
        if not starter().is_file():
            return
        program = str(build())
        sys.stdout.flush()
        os.execve(program, [program, "-P", "-m", "hugging_face_studio", *sys.argv[1:]], _environment() | {MARK: "1"})
    except (OSError, subprocess.SubprocessError) as e:
        print(f"app bundle: {e}", flush=True)


def _environment() -> dict[str, str]:
    # Python's own starter hands over the virtual environment in the same way.
    return os.environ | {"__PYVENV_LAUNCHER__": sys.executable}


def build() -> Path:
    """The program in our bundle, made again when Python or the version of the app changes."""
    from .theme import app_icon

    source, place = starter(), notify.folder() / "app"
    app, stamp = place / f"{NAME}.app", place / "version.txt"
    program = app / "Contents" / "MacOS" / NAME
    made_of = (str(source).encode(), source.read_bytes(), __version__.encode(), Path(__file__).read_bytes())
    version = hashlib.sha256(b"\0".join(made_of)).hexdigest()
    if program.is_file() and stamp.is_file() and stamp.read_text(encoding="utf-8") == version:
        return program
    stamp.unlink(missing_ok=True)
    shutil.rmtree(app, ignore_errors=True)
    program.parent.mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    shutil.copy(source, program)
    notify.write_icon(app_icon(), app / "Contents" / "Resources" / "app.icns")
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": ID, "CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleExecutable": NAME,
        "CFBundleIconFile": "app", "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
        "CFBundleAllowMixedLocalizations": True, "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "To record what you say.",
        "NSLocalNetworkUsageDescription": "To share work with your other computers.",
    }))
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True, capture_output=True, timeout=60)
    # Only a bundle that can start the app may take over from the Python that works.
    subprocess.run([str(program), "-P", "-c", "import hugging_face_studio"], env=_environment(), check=True,
                   capture_output=True, timeout=60)
    stamp.write_text(version, encoding="utf-8")
    return program
