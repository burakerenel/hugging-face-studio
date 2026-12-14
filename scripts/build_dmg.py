#!/usr/bin/env python3
"""Build the macOS disk image: dist/Hugging-Face-Studio-<version>-macOS-arm64.dmg

    pip install PySide6  &&  python scripts/build_dmg.py [--ref v0.2.1]

The app in the image is small: a standalone Python, a Git checkout of a commit of this folder (HEAD, or --ref) and
scripts/macos/launcher.sh, which installs the rest on the first start with scripts/install.py. A full bundle with
PyTorch would be several GB and could not use the update button, which updates a Git installation in place.
Needs macOS (hdiutil, iconutil, codesign) and PySide6 for the icon. Signed ad hoc only.
"""

import argparse
import hashlib
import plistlib
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # the app's own icon and names, of this folder (not of --ref)
NAME = "Hugging Face Studio"
# python-build-standalone, the Python that uv uses. Raise both together.
PYTHON_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261211/"
              "cpython-3.12.16+20261211-aarch64-apple-darwin-install_only.tar.gz")
PYTHON_SHA256 = "d23c2f686408b109ed02e3ad3aa23cbd7dcc2da2cc98b52a7992f1b368a74d97"


def run(*command: str | Path, **more) -> str:
    return subprocess.run([str(part) for part in command], check=True, capture_output=True, text=True,
                          **more).stdout.strip()


def python_archive(cache: Path) -> Path:
    archive = cache / PYTHON_URL.rsplit("/", 1)[1]
    if not archive.is_file():
        cache.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {archive.name}")
        urllib.request.urlretrieve(PYTHON_URL, archive.with_suffix(".part"))
        archive.with_suffix(".part").rename(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA256:
        archive.rename(archive.with_suffix(".bad"))
        sys.exit(f"{archive.name} does not match its checksum; it was set aside as .bad")
    return archive


def checkout(target: Path, ref: str) -> None:
    """`ref` of this folder as a shallow Git checkout that the update button accepts (update.check)."""
    commit = run("git", "-C", ROOT, "rev-parse", f"{ref}^{{commit}}")
    run("git", "init", "-q", target)
    run("git", "-C", target, "fetch", "-q", "--depth", "1", ROOT.as_uri(), commit)
    run("git", "-C", target, "checkout", "-q", "--detach", "FETCH_HEAD")
    from hugging_face_studio.update import URL

    run("git", "-C", target, "remote", "add", "origin", URL)
    # The update refuses a HEAD that no tag or remote branch contains, as a sign of local work.
    tags = run("git", "-C", ROOT, "tag", "--points-at", commit).split()
    for tag in tags:
        run("git", "-C", target, "tag", tag, "HEAD")
    if not tags:
        run("git", "-C", target, "update-ref", "refs/remotes/origin/main", "HEAD")


def icon(target: Path) -> None:
    from PySide6.QtGui import QGuiApplication

    from hugging_face_studio.notify import write_icon
    from hugging_face_studio.theme import app_icon

    _app = QGuiApplication(["build", "-platform", "offscreen"])
    write_icon(app_icon(), target)


def bundle(app: Path, ref: str, version: str, cache: Path) -> None:
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    resources = contents / "Resources"
    resources.mkdir()
    program = contents / "MacOS" / NAME
    shutil.copy2(ROOT / "scripts" / "macos" / "launcher.sh", program)
    program.chmod(0o755)
    run("tar", "-xzf", python_archive(cache), "-C", resources)  # makes Resources/python
    checkout(resources / "source", ref)
    icon(resources / "app.icns")
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "io.github.burakerenel.hugging-face-studio", "CFBundleName": NAME,
        "CFBundleDisplayName": NAME, "CFBundleExecutable": NAME, "CFBundleIconFile": "app",
        "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleShortVersionString": version, "CFBundleVersion": version, "LSMinimumSystemVersion": "12.0",
        "LSArchitecturePriority": ["arm64"], "NSHighResolutionCapable": True,
        # The app runs as this bundle's process (identity.enter needs a framework Python), so it asks for these.
        "NSMicrophoneUsageDescription": "To record what you say.",
        "NSLocalNetworkUsageDescription": "To share work with your other computers.",
    }))
    run("codesign", "--force", "--sign", "-", app)


def main() -> None:
    if sys.platform != "darwin":
        sys.exit("The disk image is built on macOS.")
    parser = argparse.ArgumentParser(description="Build the macOS disk image.")
    parser.add_argument("--ref", default="HEAD", help="commit or tag to pack, such as v0.2.1")
    ref = parser.parse_args().ref
    if ref == "HEAD" and run("git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"):
        print("Note: changes that are not committed are left out of the image.")
    init = run("git", "-C", ROOT, "show", f"{ref}:src/hugging_face_studio/__init__.py")
    version = re.search(r'__version__ = "(.+)"', init).group(1)

    stage = ROOT / "build" / "dmg" / "stage"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    bundle(stage / f"{NAME}.app", ref, version, stage.parent / "cache")
    (stage / "Applications").symlink_to("/Applications")
    (ROOT / "dist").mkdir(exist_ok=True)
    image = ROOT / "dist" / f"Hugging-Face-Studio-{version}-macOS-arm64.dmg"
    run("hdiutil", "create", "-quiet", "-ov", "-volname", NAME, "-srcfolder", stage, "-fs", "HFS+", "-format", "UDZO",
        image)
    print(f"{image} ({image.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"Failed: {' '.join(map(str, e.cmd))}\n{e.stderr}")
