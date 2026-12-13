"""Where runtime data lives: everything stays under one working folder."""

import os
from pathlib import Path


def home() -> Path:
    """HUGGING_FACE_STUDIO_HOME, else the source checkout, else the current directory."""
    if env := os.environ.get("HUGGING_FACE_STUDIO_HOME"):
        return Path(env).expanduser().resolve()
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").is_file():
        return checkout
    return Path.cwd()


def models_dir() -> Path:
    path = home() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def outputs_dir() -> Path:
    path = home() / "outputs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_file() -> Path:
    return home() / "settings.json"
