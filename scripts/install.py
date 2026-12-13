#!/usr/bin/env python3
"""Create .venv and install Hugging Face Studio with the PyTorch build that matches this machine.

Windows: py scripts\\install.py        macOS / Linux: python3 scripts/install.py
"""

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CUDA_INDEX = "https://download.pytorch.org/whl/cu132"


def has_nvidia() -> bool:
    if sys.platform == "darwin" or not shutil.which("nvidia-smi"):
        return False
    return subprocess.run(["nvidia-smi", "-L"], capture_output=True, check=False).returncode == 0


def main() -> None:
    if not (3, 11) <= sys.version_info[:2] < (3, 15):
        sys.exit("Python 3.11 to 3.14 is required.")
    target = ROOT / ".venv"
    scripts = target / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    if not python.exists():
        print(f"Creating {target}")
        venv.create(target, with_pip=True)

    def pip(*args: str) -> None:
        subprocess.run([str(python), "-m", "pip", "install", *args], check=True)

    pip("--upgrade", "pip")
    if has_nvidia():
        print("NVIDIA GPU found: installing the CUDA build of PyTorch")
        # --force-reinstall replaces a CPU build that pip would otherwise consider good enough.
        check = "import torch, sys; sys.exit(0 if torch.version.cuda else 1)"
        if subprocess.run([str(python), "-c", check], capture_output=True, check=False).returncode:
            pip("--force-reinstall", "torch", "torchvision", "--index-url", CUDA_INDEX)
    pip("-e", f"{ROOT}[local]")
    print(f"\nDone. Start the app with:\n  {scripts / 'hugging-face-studio'}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"Installation failed: {' '.join(map(str, e.cmd))}")
