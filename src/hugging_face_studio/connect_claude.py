"""Adds the MCP server to Claude Desktop, and writes the command that adds it to Claude Code."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import paths

NAME = "hugging-face-studio"


def desktop_file() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Claude/claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def entry() -> dict:
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":  # has no standard input and output
        python = python.with_name("python.exe")
    return {"command": str(python), "args": ["-m", "hugging_face_studio.mcp_server"],
            "env": {"HUGGING_FACE_STUDIO_HOME": str(paths.home())}
            | {k: os.environ[k] for k in ("HUGGING_FACE_STUDIO_AUTH_DIR",) if k in os.environ}}


def code_command() -> str:
    """For Claude Code; works from any folder."""
    item = entry()
    words = ["claude", "mcp", "add", "--scope", "user", NAME,
             *(w for k, v in item["env"].items() for w in ("-e", f"{k}={v}")), "--", item["command"], *item["args"]]
    return subprocess.list2cmdline(words) if sys.platform == "win32" else shlex.join(words)


def _read(file: Path) -> dict:
    if not file.exists():
        return {}
    data = json.loads(file.read_text(encoding="utf-8") or "{}")
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ValueError(f"{file} has an unexpected form")
    return data


def in_desktop() -> bool:
    try:
        return _read(desktop_file()).get("mcpServers", {}).get(NAME) == entry()
    except (OSError, ValueError):
        return False


def add_to_desktop() -> Path | None:
    """Keep everything that is there, add one entry. Returns the copy made of the file before."""
    file, copy = desktop_file(), None
    if not file.parent.is_dir():
        raise FileNotFoundError("Claude Desktop")
    data = _read(file)  # a damaged file is left alone
    if file.exists():
        copy = file.with_name(f"{file.stem}.before-studio-{time.strftime('%Y%m%d-%H%M%S')}.json")
        shutil.copy2(file, copy)
    data.setdefault("mcpServers", {})[NAME] = entry()
    part = file.with_name(f".{file.name}.part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if copy:
        shutil.copymode(copy, part)
    part.replace(file)
    return copy
