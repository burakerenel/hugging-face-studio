"""What this computer learned from finished work. Everything stays in experience.json until the user shares it.

Plans: when the same request comes again, the plan that worked is used once more and no smart model is asked.
Lessons: which model failed with what, and what helped. The smart model reads the ones that help it plan.
"""

import hashlib
import json
import platform
import re
import threading
import time
from urllib.parse import urlencode

from . import __version__, paths, timing, update
from .hardware import Hardware
from .schema import TASKS, Plan

PLANS, LESSONS = 200, 100
SETTINGS = ("language", "width", "height", "duration_seconds", "fps", "inference_steps", "guidance_scale", "strength",
            "temperature", "expressiveness")
# Mistakes in this app, not of a model. They are worth reporting, but must not turn the smart model against a model.
OUR_FAULT = re.compile(r"(Attribute|Type|Name|Key|Index|Import|ModuleNotFound|Assertion|UnboundLocal)\w*Error")
NOT_A_LESSON = re.compile(r"stopped unexpectedly|was lost|credit|not offer|file is missing|no connected computer", re.I)
_lock = threading.Lock()


def _file():
    return paths.home() / "experience.json"


def load() -> dict:
    """{"plans": {key: {"plan", "time"}}, "lessons": [...]}"""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        return {"plans": dict(data["plans"]), "lessons": [x for x in data["lessons"] if x["task"] in TASKS]}
    except (OSError, ValueError, TypeError, KeyError):
        return {"plans": {}, "lessons": []}


def _save(data: dict) -> None:
    plans = sorted(data["plans"].items(), key=lambda p: -p[1]["time"])[:PLANS]
    lessons = sorted(data["lessons"], key=lambda x: -x["last"])[:LESSONS]
    part = _file().with_suffix(".tmp")
    part.write_text(json.dumps({"plans": dict(plans), "lessons": lessons}, indent=1, ensure_ascii=False),
                    encoding="utf-8")
    part.replace(_file())


def forget() -> None:
    with _lock:
        _file().unlink(missing_ok=True)


def settings_of(step: dict) -> dict:
    """Settings that were chosen on purpose."""
    return {k: step[k] for k in SETTINGS if step.get(k) is not None}


# --- Plans ---
def _key(run) -> str:
    about = [" ".join(run.request.casefold().split()), [f["kind"] for f in run.files], run.knowledge,
             list(run.steps), [[s["task"], s["model_id"]] for s in run.flow]]
    if run.models:  # the same words with other models are another request
        about.append(sorted(run.models.items()))
    return hashlib.sha256(json.dumps(about, ensure_ascii=False).encode()).hexdigest()[:24]


def recall(run) -> Plan | None:
    """The plan that worked for exactly this request."""
    found = load()["plans"].get(_key(run))
    try:
        return Plan(**found["plan"]) if found else None
    except (ValueError, TypeError, KeyError):  # made by another version
        return None


def _plan_of(run) -> Plan | None:
    """The plan of a run that needed only one, and in which everything worked."""
    thinking, steps = [n for n in run.nodes if n.kind == "think"], [n for n in run.nodes if n.step]
    if not thinking or not steps or any(n.state != "done" or n.inputs[:1] != [thinking[0].id] for n in steps):
        return None
    try:
        return Plan(title=run.title, follow_up="", answer=run.answer,
                    steps=[n.step | {"computer": None} for n in steps])
    except ValueError:
        return None


def prefer(task: str, before: str, now: str) -> None:
    """The user likes another model better: use it in the known plans too."""
    with _lock:
        data = load()
        for known in data["plans"].values():
            for step in known["plan"]["steps"]:
                if (step["task"], step["model_id"]) == (task, before):
                    step |= {"model_id": now, "inference_steps": None, "guidance_scale": None, "fps": None}
        _save(data)


# --- Lessons ---
def clean(error: str) -> str:
    """An error message without anything that could tell who or where the user is."""
    text = re.sub(r"https?://\S+", "<address>", error.strip())
    text = re.sub(r"[A-Za-z]:\\[^\s'\"]+|(?<![\w<])/(?:[\w.~-]+/)+[^\s'\",:)]*", "<path>", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<mail>", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", text)
    text = re.sub(r"'[^'\n]{25,}'|\"[^\"\n]{25,}\"", "<text>", text)
    return " ".join(text.split())[:220]


def _fix(failed, later: list) -> dict | None:
    """What was done differently by the step that reached the goal in the end."""
    for node in later:
        if node.state == "done" and node.kind == failed.kind:
            before, after = settings_of(failed.step), settings_of(node.step)
            changed = {k: after.get(k) for k in before | after if before.get(k) != after.get(k)}
            return {"task": node.step["task"], "model_id": node.step["model_id"], "changed": changed}
    return None


def learn(run, hw: Hardware, plans: bool = True) -> None:
    """Look back at a run that has ended. Without `plans` what is known about its request stays as it is."""
    if run.state not in ("done", "failed"):
        return
    with _lock:
        data = load()
        if not plans:
            pass
        elif run.state == "done" and (plan := _plan_of(run)):
            data["plans"][_key(run)] = {"plan": plan.model_dump(), "time": time.time()}
        elif any(n.kind == "think" for n in run.nodes):
            data["plans"].pop(_key(run), None)
        steps = [n for n in run.nodes if n.step and n.step["model_id"]]
        for i, node in enumerate(steps):
            about = {"task": node.step["task"], "model_id": node.step["model_id"]}
            same = [x for x in data["lessons"] if (x["task"], x["model_id"]) == tuple(about.values())]
            if node.state == "done":
                for lesson in same:  # whatever it was, it works now
                    if not lesson["fix"]:
                        lesson["works_now"] = True
            elif node.state == "failed" and not NOT_A_LESSON.search(node.error):
                error = clean(node.error)
                lesson = next((x for x in same if x["error"] == error), None)
                if not lesson:
                    lesson = about | {"error": error, "times": 0, "fix": None}
                    data["lessons"].append(lesson)
                fix = _fix(node, steps[i + 1 :])
                lesson |= {"times": lesson["times"] + 1, "last": time.time(), "version": __version__,
                           "works_now": False, "fix": fix or lesson["fix"],
                           "on": "another computer" if node.place else hw.backend}
        _save(data)


def begin(runs: list) -> None:
    """The first time: take over the plans of work that was done before the app learned from it."""
    if not _file().is_file():
        data = load()
        for run in sorted(runs, key=lambda r: r.created):
            if run.state == "done" and (plan := _plan_of(run)):
                data["plans"][_key(run)] = {"plan": plan.model_dump(), "time": run.created}
        _save(data)


def advice(limit: int = 12) -> list[dict]:
    """What the smart model should know before it plans again."""
    useful = [x for x in load()["lessons"] if x["fix"] and not x.get("works_now") and x["version"] == __version__
              and not OUR_FAULT.match(x["error"])]
    useful.sort(key=lambda x: -x["last"])
    return [{k: x[k] for k in ("task", "model_id", "error", "times", "fix")} for x in useful[:limit]]


# --- Sharing ---
def report(hw: Hardware) -> str:
    """Text for an issue on GitHub. No requests, no names, no files: models, errors, what helped, and speed."""
    memory = f"{hw.vram_gb:.0f} GB VRAM" if hw.vram_gb else f"{hw.ram_gb:.0f} GB"
    lines = [f"Hugging Face Studio {__version__}  |  {hw.os} {platform.machine()}  |  {hw.gpu or hw.cpu}, {memory}, "
             f"{hw.backend}", "", "### Problems and what helped"]
    lessons = sorted(load()["lessons"], key=lambda x: -x["last"])
    for x in lessons[:30]:
        lines.append(f"- **{x['task']}** `{x['model_id']}` on {x['on']}, {x['times']}x, version {x['version']}: "
                     f"`{x['error'].replace('`', '')}`")
        if fix := x["fix"]:
            same = (fix["task"], fix["model_id"]) == (x["task"], x["model_id"])
            settings = ", ".join(f"{k}={v}" for k, v in fix["changed"].items())
            lines.append("  - helped: " + (f"the same model{', ' + settings if settings else ', tried again'}" if same
                                           else f"`{fix['model_id'] or fix['task']}`"))
        elif x.get("works_now"):
            lines.append("  - works now")
    if not lessons:
        lines.append("- none")
    if speeds := timing.measured():
        lines += ["", "### Speed on this computer (seconds per unit of work)"]
        lines += [f"- `{name}`: {unit:.2f}" for name, unit in sorted(speeds.items())[:40]]
    return "\n".join(lines)


def issue_url(text: str) -> str:
    """Opens GitHub's form with the text filled in; the user sends it there. Addresses have a limit in length."""
    while len(url := f"{update.URL}/issues/new?" + urlencode({"title": "Experience report", "body": text})) > 7000:
        text = text[: text.rindex("\n")] if "\n" in text else text[: len(text) // 2]
    return url
