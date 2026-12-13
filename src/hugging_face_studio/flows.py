"""Flows written by the user or picked by the community, kept as plain Markdown.

There is no server: the community list is one Markdown file in a GitHub repository. The app reads the raw file and
opens GitHub's own edit page for contributions, so GitHub handles accounts, forks, review and history. Entries higher
in the file are shown first.
"""

import re
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx

from . import paths
from .recipes import Recipe
from .schema import TASKS

NEEDS = ("", "image", "video", "audio", "table", "text")
FILE = "src/hugging_face_studio/COMMUNITY.md"  # in the repository
MAX_BYTES, MAX_FLOWS, REFRESH = 400_000, 200, 6 * 3600


def to_markdown(flow: Recipe) -> str:
    """One entry. A second language is written only when it differs."""
    title, title_tr = (" ".join(t.split()) for t in flow.title)
    lines = [f"## {title}", "", f"- id: {flow.key}"]
    if flow.by:
        lines.append(f"- by: {flow.by}")
    if flow.needs:
        lines.append(f"- needs: {flow.needs}")
    lines.append(f"- tasks: {', '.join(flow.tasks)}")
    if title_tr != title:
        lines.append(f"- title-tr: {title_tr}")
    if flow.about[1] != flow.about[0]:
        lines.append(f"- about-tr: {' '.join(flow.about[1].split())}")
    if flow.art:
        lines.append(f"- art: {' '.join(flow.art.split())}")
    lines += ["", " ".join(flow.about[0].split()), "", "```prompt", flow.prompt[0].replace("```", "'''").strip(), "```"]
    if flow.prompt[1] != flow.prompt[0]:
        lines += ["", "```prompt-tr", flow.prompt[1].replace("```", "'''").strip(), "```"]
    return "\n".join(lines) + "\n"


def parse(text: str, source: str) -> list[Recipe]:
    """Entries of a Markdown file. Anything malformed or unknown is skipped, never guessed."""
    found, seen = [], set()
    for part in re.split(r"^## ", text.replace("\r\n", "\n"), flags=re.M)[1:]:
        blocks = dict(re.findall(r"^```(prompt|prompt-tr)\n(.*?)\n```", part, flags=re.M | re.S))
        head = part.split("```", 1)[0]
        title, _, rest = head.partition("\n")
        facts = {k.lower(): v.strip() for k, v in re.findall(r"^- ([\w-]+): (.+)$", rest, flags=re.M)}
        about = " ".join(x.strip() for x in rest.splitlines() if x.strip() and not x.startswith("- "))
        prompt, key = blocks.get("prompt", "").strip(), facts.get("id", "")
        tasks = tuple(t for t in (x.strip() for x in facts.get("tasks", "").split(",")) if t in TASKS)
        if not (title.strip() and prompt and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", key)) or key in seen:
            continue
        if facts.get("needs", "") not in NEEDS or len(prompt) > 6000:
            continue
        seen.add(key)
        title = title.strip()[:70]
        about = about[:200]
        found.append(Recipe(
            key, facts.get("art", "")[:200], (title, facts.get("title-tr", title)[:70]),
            (about, facts.get("about-tr", about)[:200]), (prompt, blocks.get("prompt-tr", prompt).strip()[:6000]),
            tasks, facts.get("needs", ""), source, facts.get("by", "")[:40],
        ))
    return found[:MAX_FLOWS]


# --- The user's own flows ---
def _folder() -> Path:
    path = paths.home() / "flows"
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_key(title: str) -> str:
    plain = title.lower().translate(str.maketrans("çğıöşü", "cgiosu"))
    return (re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:30] or "flow") + "-" + uuid.uuid4().hex[:4]


def save(flow: Recipe) -> None:
    (_folder() / f"{flow.key}.md").write_text(to_markdown(flow), encoding="utf-8")


def delete(flow: Recipe) -> None:
    if flow.source == "mine" and re.fullmatch(r"[a-z0-9-]+", flow.key):
        (_folder() / f"{flow.key}.md").unlink(missing_ok=True)


def mine() -> list[Recipe]:
    files = sorted(_folder().glob("*.md"), key=lambda f: f.stat().st_mtime, reverse=True)
    return [flow for file in files for flow in parse(file.read_text(encoding="utf-8"), "mine")[:1]]


# --- The community's ---
def valid_repo(repo: str) -> bool:
    return bool(re.fullmatch(r"[\w.-]{1,39}/[\w.-]{1,100}", repo))


def _cache() -> Path:
    return paths.home() / "community.md"


def community() -> list[Recipe]:
    """From the last download, else the list that came with the app."""
    for path in (_cache(), Path(__file__).with_name("COMMUNITY.md")):
        try:
            if found := parse(path.read_text(encoding="utf-8"), "community"):
                return found
        except (OSError, UnicodeDecodeError):
            continue
    return []


def refresh(repo: str, force: bool = False) -> bool:
    """Download the list when it is old. True when it was updated. Raises ValueError with the reason when it fails."""
    if not repo:
        return False
    if not valid_repo(repo):
        raise ValueError(f"{repo!r} is not an owner/name repository.")
    cache = _cache()
    if not force and cache.is_file() and time.time() - cache.stat().st_mtime < REFRESH:
        return False
    try:
        answer = httpx.get(f"https://raw.githubusercontent.com/{repo}/HEAD/{FILE}", timeout=20,
                           headers={"User-Agent": "hugging-face-studio"}).raise_for_status()
    except httpx.HTTPError as e:
        raise ValueError(f"GitHub: {e}") from e
    if len(answer.content) > MAX_BYTES or not parse(answer.text, "community"):
        raise ValueError(f"{repo}/{FILE} holds no flows.")
    cache.write_text(answer.text, encoding="utf-8")
    return True


def edit_url(repo: str) -> str:
    """GitHub's editor. For anyone but the owner it makes a fork and then a pull request."""
    return f"https://github.com/{repo}/edit/HEAD/{quote(FILE)}"
