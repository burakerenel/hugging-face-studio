"""Doing a run again with other models. Steps that worked and are not touched by a change keep their results."""

import re
import shutil
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from . import hub, pipelines
from .schema import MODEL_TASKS, Candidate, Plan, Step

# What was chosen to suit the model that is replaced; empty means the best value for the new one.
OF_THE_MODEL = ("inference_steps", "guidance_scale", "fps", "lora_scale")
TRIGGER = re.compile(r"always write '([^']+)' in the prompt")


@dataclass
class Redo:
    plan: Plan
    done: dict[str, dict] = field(default_factory=dict)  # step -> its node, for steps that need not run again
    look: bool = False  # the smart model had to see results to go on or to answer
    new: list[str] = field(default_factory=list)  # names of the models that were put in
    prefer: dict[str, tuple[str, str, str]] = field(default_factory=dict)  # job -> task, model before, model now


def steps_of(run) -> list:
    """The steps that count. What failed in an earlier round was replaced by the smart model in a later one."""
    steps = [n for n in run.nodes if n.step]
    last = steps[-1].inputs[:1] if steps else []
    return [n for n in steps if n.state == "done" or n.inputs[:1] == last]


def options(node, candidates: list[Candidate]) -> list[Candidate]:
    """The models that can do the job of a step on this computer, the one it used included."""
    if node.task not in MODEL_TASKS:
        return []
    found = [c for c in candidates if c.mode and c.task == node.task]
    now = next((c for c in found if c.model_id == node.step["model_id"]), None)
    return [c for c in found if not now or hub.job(c) == hub.job(now)]


def swapped(step: dict, new: Candidate) -> Step:
    """The same step for another model."""
    step = step | dict.fromkeys(OF_THE_MODEL) | {"model_id": new.model_id}
    if pipelines.is_style(new) and (words := TRIGGER.search(new.note)) and words[1] not in step["prompt"]:
        step["prompt"] = f"{words[1]}, {step['prompt']}"
    return Step(**step)


def build(run, swaps: dict[str, Candidate], remember: bool) -> Redo:
    """`swaps` are the new models by step. With `remember` they become the standard for their job when it works."""
    steps, done, prefer, again = [], {}, {}, set()
    for node in steps_of(run):
        new = swaps.get(node.id)
        steps.append(swapped(node.step, new) if new else Step(**node.step))
        if new or node.state != "done" or not node.output or again & set(node.step["inputs"]):
            again.add(node.id)
        else:
            done[node.id] = node
        if new and remember and not pipelines.is_style(new):  # a style as the standard would be in every picture
            prefer[hub.job(new)] = (node.task, node.step["model_id"], new.model_id)
    look = any(e["kind"] == "wants" for e in run.journal)
    plan = Plan(title=run.title, steps=steps, follow_up="", answer="" if look else run.answer)
    return Redo(plan, deepcopy(done), look, [c.model_id.split("/")[-1] for c in swaps.values()], prefer)


def bring(redo: Redo, folder: Path) -> list:
    """Copy the results that are kept into the folder of the new run. Returns their nodes."""
    kept, missing = [], set()
    for step in redo.plan.steps:
        node = redo.done.get(step.id)
        if not node or missing & set(step.inputs) or not Path(node.output["path"]).exists():
            missing.add(step.id)  # it has to be made again, and so has everything that builds on it
            continue
        for file in Path(node.output["path"]).parent.iterdir():
            if re.match(re.escape(step.id) + r"[.-]", file.name) and not file.name.endswith(".job.json"):
                (shutil.copytree if file.is_dir() else shutil.copy2)(file, folder / file.name)
        files = [node.output["path"], *node.output["previews"]]
        for file in map(Path, files):  # whatever has a name of its own
            if not (folder / file.name).exists():
                shutil.copy2(file, folder / file.name)
        path, *previews = (str(folder / Path(f).name) for f in files)
        node.output |= {"path": path, "previews": previews}
        kept.append(node)
    return kept
