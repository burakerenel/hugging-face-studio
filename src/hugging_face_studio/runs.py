"""A run is one request with its whole pipeline. It is saved next to its outputs after every change."""

import json
import re
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import (
    cluster,
    documents,
    experience,
    knowledge,
    media,
    paths,
    peers,
    personas,
    pipelines,
    planner,
    providers,
    redo,
    runner,
    timing,
    usage,
)
from .hardware import Hardware
from .i18n import tr
from .providers import Provider
from .runner import Cancelled, StepFailed
from .schema import Candidate, Output, Plan, Step

MAX_ROUNDS = 4
ACTIVE = ("waiting", "thinking", "downloading", "loading", "running")


@dataclass
class Node:
    """A box in the pipeline: a step of a local model or tool, or the smart model thinking."""

    id: str
    title: str
    subtitle: str = ""
    kind: str = "think"  # think | the kind of the output
    task: str = ""
    inputs: list[str] = field(default_factory=list)
    state: str = "waiting"  # ACTIVE | done | failed | cancelled
    detail: str = ""
    progress: float = -1.0  # below 0: unknown
    estimate: float = 0.0
    measured: bool = False
    started: float = 0.0
    seconds: float = 0.0
    error: str = ""
    tokens: int = 0  # used by the smart model
    spend: dict = field(default_factory=dict)  # input, cached, output, thinking (tokens), cost (US dollars)
    thought: str = ""  # summary of its thinking, growing while it thinks
    thinking_seconds: float = 0.0
    place: str = ""  # name of the helper computer that does it; empty: this one
    step: dict | None = None
    output: dict | None = None

    @property
    def elapsed(self) -> float:
        return time.time() - self.started if self.state in ACTIVE and self.started else self.seconds


@dataclass
class Run:
    id: str
    request: str
    title: str = ""
    state: str = "running"  # running | done | failed | cancelled
    created: float = 0.0
    seconds: float = 0.0
    speed: str = "balanced"
    model: str = ""
    knowledge: str = ""  # id of the knowledge base in use
    steps: list[str] = field(default_factory=list)  # tasks of the flow it was started from
    flow: list[dict] = field(default_factory=list)  # the same with models, when it was started from a favorite
    models: dict[str, str] = field(default_factory=dict)  # job -> model the user picked for this request
    target: str = ""  # computer picked for the whole request: id of a helper, or peers.HERE
    answer: str = ""
    error: str = ""
    nodes: list[Node] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)  # attachments as Output dictionaries
    log: list[str] = field(default_factory=list, repr=False)
    # Everything that happened, in order: {"time", "kind", "who", "step", "text"}. See Director._say.
    journal: list[dict] = field(default_factory=list, repr=False)
    by: str = ""  # who sent the request when it was not typed here, e.g. "Claude"

    @property
    def folder(self) -> Path:
        return paths.outputs_dir() / self.id

    @property
    def outputs(self) -> list[Output]:
        return [Output.from_dict(n.output) for n in self.nodes if n.output]

    @property
    def empty_handed(self) -> bool:
        """Steps were tried, and not one of them brought a result."""
        steps = [n for n in self.nodes if n.step]
        return bool(steps) and not any(n.output for n in steps)

    @property
    def elapsed(self) -> float:
        return time.time() - self.created if self.state == "running" else self.seconds

    @property
    def tokens(self) -> int:
        return sum(n.tokens for n in self.nodes)

    @property
    def remaining(self) -> float:
        """Estimated seconds until the planned steps are done."""
        total = 0.0
        for node in self.nodes:
            if node.state == "waiting":
                total += node.estimate
            elif node.state in ACTIVE:
                if node.state == "running" and node.progress > 0.05:
                    total += node.elapsed * (1 - node.progress) / node.progress
                else:
                    total += max(2.0, node.estimate - node.elapsed)
        return total

    @property
    def result(self) -> Output | None:
        """What to show first: the last picture, video, sound or model; analysis only if there is nothing else."""
        outputs = self.outputs
        return next((o for o in reversed(outputs) if o.kind != "data"), outputs[-1] if outputs else None)

    def node(self, id: str) -> Node:
        return next(n for n in self.nodes if n.id == id)

    def save(self) -> None:
        data = asdict(self)
        data.pop("log")
        data["journal"] = [e for e in data["journal"] if e["kind"] != "log"][-400:]
        target = self.folder / "run.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        temporary.replace(target)


def load_all() -> list[Run]:
    """Saved runs, newest first."""
    found = []
    for file in paths.outputs_dir().glob("*/run.json"):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            run = Run(**data | {"id": file.parent.name, "nodes": [Node(**n) for n in data["nodes"]]})
        except (OSError, ValueError, TypeError, KeyError):
            continue
        if run.state == "running":  # the app was closed meanwhile
            run.state = "cancelled"
            for node in run.nodes:
                if node.state in ACTIVE:
                    node.state = "cancelled"
        if run.state == "done" and run.empty_handed:  # saved by a version that called this done
            run.state = "failed"
        found.append(run)
    return sorted(found, key=lambda r: r.created, reverse=True)


def delete(run: Run) -> None:
    folder = run.folder.resolve()
    if folder.parent == paths.outputs_dir().resolve() and (folder / "run.json").is_file():
        shutil.rmtree(folder)


def create(request: str, attachments: list[Path], speed: str, model: str, base: str = "",
           steps: tuple[str, ...] = (), flow: tuple[dict, ...] = (), target: str = "",
           models: dict[str, str] | None = None) -> Run:
    slug = re.sub(r"[^a-z0-9]+", "-", request.lower()).strip("-")[:32]
    run = Run(f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}".rstrip("-"), request, request[:70], created=time.time(),
              speed=speed, model=model, knowledge=base, steps=list(steps), flow=list(flow), target=target,
              models=dict(models or {}))
    name, number = run.id, 1
    while run.folder.exists():  # the same request twice within a second
        number += 1
        run.id = f"{name}-{number}"
    run.folder.mkdir(parents=True)
    for i, source in enumerate(attachments, 1):
        path = run.folder / f"file{i}{source.suffix.lower()}"
        shutil.copy2(source, path)
        kind = media.kind_of(path) or "data"
        run.files.append(Output(f"file{i}", "file", kind, path, {"name": source.name}).to_dict())
    run.save()
    return run


class _Either:
    """Set when the whole run is cancelled or this one step is interrupted."""

    def __init__(self, *events: threading.Event):
        self.events = events

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


class Director:
    """Lets the smart model plan, runs the steps, and shows it the results when it asks for them."""

    def __init__(self, run: Run, changed: Callable[[], None], helpers: Callable[[], list] = list, ask: bool = False):
        self.run_, self._changed, self._helpers = run, changed, helpers
        self._ask = ask  # show who does what, and wait for approve(), before the first steps start
        self.draft: dict | None = None  # what is shown meanwhile, see propose()
        self._drafted: tuple = ()
        self._order: list[str] = []  # boxes of a run that is repeated
        self._approved, self._picks = threading.Event(), {}
        self._saving = threading.Lock()
        self._extra: list[runner.Fetcher] = []  # downloads for steps that came back from a lost helper
        self.cancelled = threading.Event()
        self._arms: list[tuple] = []  # helper computers and their state, as last seen
        self._moves: dict[str, str] = {}  # step -> computer it was sent to by the user
        self._stops: dict[str, threading.Event] = {}
        self._here = ""  # the model step this computer works on
        self._chosen: dict[str, Candidate] = {}
        self._process: runner.Process | None = None
        self._fetcher: runner.Fetcher | None = None

    def cancel(self) -> None:
        self.cancelled.set()
        for item in (self._process, self._fetcher, *self._extra):
            if item:
                item.kill() if isinstance(item, runner.Process) else item.stop()

    def interrupt(self, step_id: str, target: str) -> None:
        """Stop one step and start it again: on this computer (peers.HERE) or on the helper with this id."""
        node = self.run_.node(step_id)
        if node.state not in ACTIVE or not node.step or not node.step["model_id"]:
            return
        self._moves[step_id] = target
        if node.state != "waiting":
            self._stops.setdefault(step_id, threading.Event()).set()
            process = self._process
            if self._here == step_id and process:
                process.kill()

    def places(self, step_id: str) -> list[tuple[str, str]]:
        """Computers on which a step that is not finished could be started again: (id, name)."""
        node, candidate = self.run_.node(step_id), self._chosen.get(step_id)
        if not candidate or node.state not in ACTIVE or self.draft:
            return []
        here = [] if candidate.mode == "remote" else [(peers.HERE, cluster.identity()["name"])]
        return here + [(peer.id, peer.title) for peer, state in self._arms if any(
            (m["task"], m["model_id"]) == (candidate.task, candidate.model_id) for m in state["models"])]

    # --- The plan, before it starts ---
    def propose(self, picks: dict[str, str]) -> dict:
        """Who would do what. `picks` are computers chosen for steps; the others go where they finish first."""
        steps, chosen, hw = self._drafted
        seconds = self._estimator(chosen, hw)
        where, total = peers.schedule(steps, chosen, seconds, hw.backend, self._arms, picks)
        lines, price, currency = [], 0.0, ""
        for step in steps:
            candidate, needed = chosen.get(step.id), seconds(step)
            place = where[step.id].id if step.id in where else peers.HERE
            options = [{"id": peers.HERE, "name": cluster.identity()["name"], "seconds": needed, "price": None,
                        "missing_gb": candidate.missing_gb if candidate else 0.0,
                        "problem": {"why": "memory", "needs": candidate.peak_gb, "has": hw.budget_gb}
                        if candidate and candidate.mode == "remote" else None}]
            for peer, state in self._arms if candidate else ():
                there = peers.seconds_on(state, hw.backend, needed)
                missing = next((m["missing_gb"] for m in state["models"] if (m["task"], m["model_id"]) == (
                    candidate.task, candidate.model_id)), 0.0)
                rate = (state.get("account") or {}).get("prices", {})
                cost = there / 3600 * float(rate.get("hour", 0)) if peer.rented else None
                options.append({"id": peer.id, "name": peer.title, "seconds": there, "missing_gb": missing,
                                "price": cost, "problem": peers.obstacle(candidate, state)})
                if cost is not None and place == peer.id:
                    price, currency = price + cost, str(rate.get("currency", ""))[:4]
            lines.append({"id": step.id, "title": step.title, "task": step.task, "model_id": step.model_id,
                          "kind": runner.output_kind(step), "place": place, "options": options})
        return {"steps": lines, "seconds": total, "price": price, "currency": currency}

    def approve(self, picks: dict[str, str]) -> None:
        """Start the plan that was shown, with these computers."""
        self._picks = dict(picks)
        self._approved.set()

    def _confirm(self, steps: list[Step], chosen, hw, wanted: dict[str, str]) -> dict[str, str]:
        """Show the plan and wait. Returns the computer the user wants for every step of a model."""
        self._ask, self._drafted = False, (steps, chosen, hw)
        for step in steps:  # rented computers cost money, so they are only suggested when nothing else is possible
            if step.id in chosen and chosen[step.id].mode == "remote" and step.id not in wanted:
                able = [p for p, s in self._arms if not peers.obstacle(chosen[step.id], s)]
                if able and all(p.rented for p in able):
                    wanted = wanted | {step.id: able[0].id}
        self.draft, began = self.propose(wanted), time.time()
        self._say("waits")
        self._changed()
        while not self._approved.wait(0.2):
            if self.cancelled.is_set():
                self.draft = None
                raise Cancelled
        self.draft = None
        self.run_.created += time.time() - began  # waiting for the user is not working time
        return wanted | self._picks

    def _estimator(self, chosen, hw: Hardware) -> Callable[[Step], float]:
        return lambda s: timing.estimate(s.task, s.model_id if s.id in chosen else "",
                                         self._units(s, chosen.get(s.id), self.run_), hw.backend)[0]

    def _explain(self, steps: list[Step], chosen, wanted: dict[str, str], where: dict) -> None:
        """Say why a step does not run where the user wanted it."""
        for step in steps:
            wish = wanted.get(step.id, "")
            arm = next(((p, s) for p, s in self._arms if p.id == wish), None)
            if arm and (step.id not in where or where[step.id].id != wish):
                reason = peers.obstacle(chosen[step.id], arm[1]) or {"why": "unknown"}
                self._say("cannot", json.dumps({"title": step.title} | reason), arm[0].title, step.id)

    def _arm(self, key: str):
        return next((peer for peer, _ in self._arms if peer.id == key), None)

    def _say(self, kind: str, text: str = "", who: str = "", step: str = "") -> dict:
        """Write in the journal. who: "" the app, "smart" the smart model, "here", or the name of a helper."""
        entry = {"time": time.time(), "kind": kind, "who": who, "step": step, "text": text}
        journal = self.run_.journal
        journal.append(entry)
        if len(journal) > 1500:
            del journal[:200]
        return entry

    def _claim(self, process) -> None:
        self._process = process

    def _log(self, text: str, who: str = "here", step: str = "") -> None:
        self._say("log", text, who, step)
        self.run_.log.append(text)
        del self.run_.log[:-1500]

    def direct(self, provider: Provider | None, hw: Hardware, candidates: list[Candidate], check_result: bool,
               show: bool, given: Plan | None = None, learned: Plan | None = None,
               again: redo.Redo | None = None) -> Run:
        """`given` is a finished plan, for instance from Claude; then no smart model is asked. `learned` is one that
        worked for the same request before; the smart model is asked only when it fails this time. `again` repeats a
        run with other models."""
        run = self.run_
        try:
            self._say("request", run.request, run.by)
            self._direct(provider, hw, candidates, check_result, show, given, learned, again)
            if run.empty_handed:  # the smart model may have explained it, but nothing was made
                self._finish("failed", next((n.error for n in reversed(run.nodes) if n.error), ""))
            else:
                run.state = "done"
                self._say("finished", f"{time.time() - run.created:.0f}")
        except Cancelled:
            self._finish("cancelled", "")
        except Exception as e:
            self._finish("failed", str(e) or type(e).__name__)
            raise
        finally:
            run.seconds = time.time() - run.created
            for fetcher in (self._fetcher, *self._extra):
                if fetcher:
                    fetcher.stop()
            run.save()
            self._changed()
        return run

    def _finish(self, state: str, error: str) -> None:
        self.run_.state, self.run_.error = state, error
        self._say(state, error)
        for node in self.run_.nodes:
            if node.state in ACTIVE:
                node.seconds = node.elapsed if node.started else 0
                node.state = state if node.started else "cancelled"

    def _think(self, node: Node):
        """Follows the smart model while it works: what it thinks goes into its box and into the journal."""
        entry, seen = None, {"shown": 0.0, "written": 0}

        def listen(kind: str, text: str) -> None:
            nonlocal entry
            now = time.time()
            if kind == "thinking":
                if entry is None:
                    entry = self._say("thinking", "", "smart", node.id)
                node.thought += text
                entry["text"] += text
                lines = [x for x in node.thought.splitlines() if x.strip()]
                node.detail = lines[-1][-160:].replace("**", "") if lines else ""
            else:
                if not seen["written"]:
                    node.thinking_seconds = now - node.started
                    if entry:
                        entry["seconds"] = node.thinking_seconds
                    self._say("writing", "", "smart", node.id)
                seen["written"] += len(text)
                node.detail = f"{seen['written']}"
            if now - seen["shown"] > 0.15:
                seen["shown"] = now
                self._changed()

        return listen

    def _direct(self, provider, hw, candidates, check_result, show, given=None, learned=None,
                again=None) -> None:
        run, people = self.run_, personas.load_all()
        files = []
        for item in run.files:
            output = Output.from_dict(item)
            if output.kind == "image":
                output.previews = [media.preview(media.open_image(output.path),
                                                 run.folder / f"{output.step_id}-view.jpg")]
            elif output.kind in ("video", "audio"):
                output.data["seconds"] = round(media.probe(output.path)["seconds"], 1)
                if output.kind == "video":
                    output.previews = media.video_previews(output.path)
            elif output.kind == "table":
                output.data |= documents.describe_table(output.path)
            elif output.kind == "text":
                text = documents.read_text(output.path)
                output.data |= {"characters": len(text), "beginning": text[:8000]}
            files.append(output)
        base = knowledge.load(run.knowledge)
        run.files = [f.to_dict() for f in files]
        self._arms = self._helpers()
        me = {"name": cluster.identity()["name"], "gpu": hw.gpu or hw.cpu, "this_one": True}
        arms = [{"name": p.title, "gpu": s["hardware"]["gpu"] or s["hardware"]["cpu"],
                 "memory_gb": s["hardware"]["vram_gb"] or s["hardware"]["ram_gb"],
                 "can_run": sorted({c.model_id for c in candidates if c.mode and not peers.obstacle(c, s)})}
                for p, s in self._arms]
        me["can_run"] = sorted({c.model_id for c in candidates if c.mode and c.mode != "remote"})
        target = me["name"] if run.target == peers.HERE else next((p.title for p, _ in self._arms
                                                                   if p.id == run.target), "")
        if given:
            self._given(given, candidates, files, people, hw)
            return
        history, failure = [], ""
        if again:
            self._given(again.plan, candidates, files, people, hw, again)
            if not provider or not (again.look or check_result):
                return
            history = [again.plan.model_dump()]
        if learned:
            failure = self._again(learned, candidates, files, people, hw)
            if failure is None:
                return
            if failure and not provider:
                raise StepFailed(failure)
            history = [learned.model_dump()] if failure else []
        for number in range(1 if again else 0, MAX_ROUNDS):
            node = Node(f"think{number}", "", run.model, inputs=[n.id for n in run.nodes if n.output], estimate=25,
                        state="thinking", started=time.time())
            run.nodes.append(node)
            self._changed()
            spent: list[int] = []
            entries: list[usage.Entry] = []
            self._say("asking", run.model, "smart", node.id)
            usage.context.set({"purpose": "look" if history else "plan", "run": run.id, "title": run.title,
                               "spent": spent, "entries": entries})
            following = providers.listener.set(self._think(node))
            providers.effort.set(providers.EFFORTS.get(run.speed, "medium"))
            try:
                plan = planner.next_plan(provider, run.model, run.request, hw, candidates, people, files, history,
                                         run.outputs, failure, number == MAX_ROUNDS - 1, show,
                                         base.for_model() if base else None, run.flow or run.steps,
                                         [me, *arms], target, experience.advice())
            finally:
                providers.listener.reset(following)
                node.tokens = sum(spent)
                node.spend = {k: sum(getattr(e, k) for e in entries) for k in ("input", "cached", "written", "output",
                                                                               "thinking")}
                node.spend["cost"] = sum(e.cost or 0 for e in entries)
                self._say("tokens", json.dumps(node.spend), "smart", node.id)
            if self.cancelled.is_set():
                raise Cancelled
            node.state, node.seconds = "done", time.time() - node.started
            node.detail = plan.follow_up or plan.answer
            run.title = (run.title if history else plan.title) or run.title
            run.answer = plan.answer or run.answer
            history.append(plan.model_dump())
            self._plan(plan, node.id)
            run.save()
            if not plan.steps:
                return
            known = {o.step_id: o.kind for o in [*files, *run.outputs]}
            chosen = planner.check(plan, candidates, known, people)
            failure = self._steps(plan.steps, chosen, files, people, hw, node.id)
            if failure and number == MAX_ROUNDS - 1:
                raise StepFailed(failure)
            if not failure and not plan.follow_up and not (check_result and number < MAX_ROUNDS - 1):
                return

    def _plan(self, plan: Plan, step: str) -> None:
        if plan.steps:
            self._say("plan", "\n".join(f"{i}. {s.title}: {s.reason}" for i, s in enumerate(plan.steps, 1)), "smart",
                      step)
        if plan.follow_up:
            self._say("wants", plan.follow_up, "smart", step)
        if plan.answer:
            self._say("answer", plan.answer, "smart", step)

    def _again(self, plan: Plan, candidates, files, people, hw) -> str | None:
        """Use a plan once more. None when it worked, "" when it does not fit any longer, otherwise what failed."""
        run = self.run_
        try:
            chosen = planner.check(plan, candidates, {f.step_id: f.kind for f in files}, people)
        except planner.PlanError:
            return ""
        node = Node("learned", "", tr("learned"), state="done", started=time.time(), detail=tr("say_learned"))
        run.nodes.append(node)
        run.title = plan.title or run.title
        self._say("learned", "", "", node.id)
        self._plan(plan, node.id)
        if failure := self._steps(plan.steps, chosen, files, people, hw, node.id):
            return failure
        run.answer = plan.answer
        return None

    def _given(self, plan: Plan, candidates, files, people, hw, again: redo.Redo | None = None) -> None:
        """Run a plan that somebody else made, or what has to be done again of an earlier one."""
        run = self.run_
        names = ", ".join(dict.fromkeys(again.new)) if again else ""
        node = Node("think0", tr("redo") if again else "", names or run.by or run.model, state="done",
                    started=time.time(), detail=plan.answer)
        run.nodes.append(node)
        run.title = plan.title or run.title
        if again:
            self._say("redo", names)
            for old in redo.bring(again, run.folder):
                old.inputs = [node.id, *old.step["inputs"]]
                run.nodes.append(old)
            self._order = [node.id, *(s.id for s in plan.steps)]
            plan = plan.model_copy(update={"steps": [s for s in plan.steps if s.id not in {n.id for n in run.nodes}]})
        else:
            self._plan(plan, node.id)
        known = {o.step_id: o.kind for o in [*files, *run.outputs]}
        chosen = planner.check(plan, candidates, known, people) if plan.steps else {}
        if failure := self._steps(plan.steps, chosen, files, people, hw, node.id):
            raise StepFailed(failure)
        run.answer = plan.answer

    def _steps(self, steps: list[Step], chosen, files, people, hw, parent: str) -> str:
        """Run the steps, spread over the connected computers. Returns a description of the failure, if any."""
        run = self.run_
        self._chosen |= chosen
        for step in steps:
            run.nodes.append(self._node(step, chosen.get(step.id), hw, parent))
        if self._order:  # what is made again goes back to its place among the results that were kept
            place = {name: i for i, name in enumerate(self._order)}
            run.nodes.sort(key=lambda n: place.get(n.id, len(place)))
        self._changed()
        helpers = self._arms = self._helpers() if chosen else []
        wanted = peers.wishes(steps, chosen, helpers, run.target) if helpers else {}
        where = {}
        if helpers:
            where = peers.place(steps, chosen, self._estimator(chosen, hw), hw.backend, helpers, wanted)
            self._explain(steps, chosen, wanted, where)
            if self._ask:
                wanted = self._confirm(steps, chosen, hw, wanted)
                where = peers.place(steps, chosen, self._estimator(chosen, hw), hw.backend, helpers, wanted)
        for step_id, peer in where.items():
            run.node(step_id).place = peer.title
        for step in steps if helpers else ():
            if step.id in chosen:
                self._say("placed", step.title, where[step.id].title if step.id in where else "here", step.id)
        if lost := [s for s in steps if s.id in chosen and s.id not in where and chosen[s.id].mode == "remote"]:
            return f"{lost[0].id}: no connected computer can run {lost[0].model_id} right now"
        here = [s for s in steps if s.id in chosen and s.id not in where]
        if here:
            runner.WORKERS.warm_up()
        needed = [d for s in here for d in runner.downloads_for(chosen[s.id], run.speed)]
        if self._fetcher:
            self._fetcher.stop()
        self._fetcher = fetcher = runner.Fetcher(
            needed, run.folder, lambda kind, data: self._downloading(kind, data, steps, chosen)
        )
        voices = {p.id: str(p.voice) for p in people if p.voice}
        done = {s.id: threading.Event() for s in steps}
        failures: list[str] = []
        errors: list[BaseException] = []

        def work(mine: list[Step], peer) -> None:
            """The steps of one computer, in order. Each waits for the steps on other computers that it builds on."""
            try:
                for step in mine:
                    for needed_ in step.inputs:
                        if needed_ in done:
                            done[needed_].wait()
                    if self.cancelled.is_set():
                        raise Cancelled
                    if failures:
                        run.node(step.id).state = "cancelled"
                    elif problem := self._step(step, chosen.get(step.id), steps.index(step), files, voices, peer,
                                               fetcher):
                        failures.append(problem)
                    done[step.id].set()
            except BaseException as e:
                errors.append(e)
                self.cancelled.set()
            finally:
                for step in mine:  # nobody may wait for a step that will not come
                    done[step.id].set()

        helpers = {peer.id: peer for peer in where.values()}
        threads = [threading.Thread(target=work, daemon=True,
                                    args=([s for s in steps if where.get(s.id) == peer], peer))
                   for peer in helpers.values()]
        for thread in threads:
            thread.start()
        work([s for s in steps if s.id not in where], None)
        for thread in threads:
            thread.join()
        if errors:
            raise next((e for e in errors if not isinstance(e, Cancelled)), errors[0])
        self._save()
        self._changed()
        return failures[0] if failures else ""

    def _save(self) -> None:
        with self._saving:
            self.run_.save()

    def _step(self, step: Step, candidate: Candidate | None, index: int, files, voices, peer, fetcher) -> str:
        """Run one step, here or on a helper computer. Returns a description of the failure, if any."""
        run, node = self.run_, self.run_.node(step.id)
        if moved := self._moves.pop(step.id, ""):  # sent elsewhere while it was waiting
            before, peer = peer, self._arm(moved)
            node.place = peer.title if peer else ""
            if before and not peer:
                fetcher = self._fetch_here(step, candidate)
        node.state, node.started = "downloading" if candidate else "running", time.time()
        self._say("step", step.title, node.place or "here", step.id)
        if step.model_id:
            self._say("model", step.model_id, node.place or "here", step.id)
        if step.prompt.strip():
            self._say("prompt", step.prompt, node.place or "here", step.id)
        self._changed()
        made = {o.step_id: o.path for o in [*files, *run.outputs]}
        inputs, voice = [made[i] for i in step.inputs], voices.get(step.persona or "")
        seed = int(run.created) % 100_000 + index

        def on_event(kind: str, data: dict) -> None:
            self._working(node, kind, data)

        def once(seed: int, stopped: _Either):
            nonlocal peer, fetcher
            if peer:
                try:
                    return peers.run_step(peer, step, inputs, voice, run.folder, seed, run.speed, stopped, on_event)
                except peers.Lost as e:
                    self._say("lost", str(e), peer.title, step.id)
                    if candidate.mode == "remote":
                        raise StepFailed(f"{peer.title}: {e}. This computer is too small for the model") from e
                    peer, node.place, node.progress, node.detail = None, "", -1, ""
                    fetcher = self._fetch_here(step, candidate)
            if candidate:
                node.state = "downloading"
                if candidate.missing_gb > 0.05:
                    self._say("download", f"{candidate.model_id} ({candidate.missing_gb:.1f} GB)", "here", step.id)
                fetcher.wait([d.repo for d in runner.downloads_for(candidate, run.speed)], stopped)
                node.state, node.progress = "loading", -1
                self._here = step.id
                self._changed()
            return runner.run_step(step, candidate, inputs, voice, run.folder, seed, run.speed, stopped, on_event,
                                   self._claim)

        def follow_moves(seed: int):
            """Runs the step; when the user interrupts it, starts it again where they want it."""
            nonlocal peer, fetcher
            while True:
                stop = self._stops[step.id] = threading.Event()
                try:
                    return once(seed, _Either(self.cancelled, stop))
                except Cancelled:
                    if self.cancelled.is_set():
                        raise
                    before, peer = peer, self._arm(self._moves.pop(step.id, peers.HERE))
                    node.place, node.progress, node.detail = peer.title if peer else "", -1, ""
                    node.state, node.started = "downloading", time.time()
                    self._say("moved", step.title, node.place or "here", step.id)
                    if before and not peer:
                        fetcher = self._fetch_here(step, candidate)
                    self._changed()

        try:
            began = time.time()
            for attempt in range(2):
                try:
                    output, times = follow_moves(seed + attempt * 1000)
                    break
                except StepFailed as e:
                    # A black picture is usually bad luck with the random start: draw once more, same model.
                    if attempt or "black image" not in str(e):
                        raise
                    self._say("retry", "", node.place or "here", step.id)
        except StepFailed as e:
            node.state, node.error, node.seconds = "failed", str(e), time.time() - node.started
            self._say("error", str(e), node.place or "here", step.id)
            self._save()
            self._changed()
            return f"{step.id} ({step.task}, {step.model_id}): {e}"
        node.output, node.state, node.progress = output.to_dict(), "done", 1.0
        node.seconds = time.time() - began
        self._say("result", f"{output.path.name}|{node.seconds:.1f}", node.place or "here", step.id)
        if not peer:  # how fast another computer is says nothing about this one
            timing.record(timing.key(step.task, step.model_id if candidate else ""), times["load"], times["run"],
                          self._units(step, candidate, run))
        self._save()
        self._changed()
        return ""

    def _fetch_here(self, step: Step, candidate: Candidate) -> runner.Fetcher:
        """A download of its own, for a step that was meant for another computer."""
        fetcher = runner.Fetcher(runner.downloads_for(candidate, self.run_.speed), self.run_.folder,
                                 lambda kind, data: self._downloading(kind, data, [step], {step.id: candidate}))
        self._extra.append(fetcher)
        return fetcher

    def _units(self, step: Step, candidate: Candidate | None, run: Run) -> float:
        if not candidate:
            return 1.0
        seconds = 30.0
        for item in [*run.files, *(n.output for n in run.nodes if n.output)]:
            if step.inputs and item["step_id"] == step.inputs[0]:
                seconds = item["data"].get("seconds", 30.0)
        settings = pipelines.call_settings(step, candidate, run.speed)
        return pipelines.work_units(step.task, settings, seconds, len(step.prompt))

    def _node(self, step: Step, candidate: Candidate | None, hw: Hardware, parent: str) -> Node:
        model = step.model_id if candidate else ""
        missing = candidate.missing_gb if candidate else 0.0
        units = self._units(step, candidate, self.run_)
        seconds, measured = timing.estimate(step.task, model, units, hw.backend, missing)
        return Node(step.id, step.title, step.model_id.split("/")[-1], runner.output_kind(step), step.task,
                    [parent, *step.inputs], estimate=seconds, measured=measured, step=step.model_dump())

    def _downloading(self, kind: str, data: dict, steps, chosen) -> None:
        if kind == "log":
            self._log(data["text"])
            return
        for step in steps:
            candidate = chosen.get(step.id)
            if self.run_.node(step.id).place:
                continue
            if candidate and data["repo"] in {d.repo for d in runner.downloads_for(candidate, self.run_.speed)}:
                node = self.run_.node(step.id)
                if node.state in ("waiting", "downloading"):
                    node.detail = f"{data['done'] / 1e9:.1f} / {data['total'] / 1e9:.1f} GB"
                    node.progress = data["done"] / max(1, data["total"])
        self._changed()

    def _working(self, node: Node, kind: str, data: dict) -> None:
        who = node.place or "here"
        if kind == "log":
            self._log(data["text"], who, node.id)
            return
        if kind in ("loading", "running") or (kind == "download" and node.state != "downloading"):
            self._say(kind, "", who, node.id)
        if kind == "download":  # on a helper computer
            node.state, node.progress = "downloading", data["done"] / max(1, data["total"])
            node.detail = f"{data['done'] / 1e9:.1f} / {data['total'] / 1e9:.1f} GB"
        elif kind == "loading":
            node.state, node.progress, node.detail = "loading", -1, ""
        elif kind == "running":
            node.state, node.started, node.detail = "running", time.time(), ""
        elif kind == "progress":
            node.state, node.progress = "running", data["done"] / max(1, data["total"])
        self._changed()


def single_step(step: Step, candidate: Candidate, inputs: list[Path], folder: Path, voice: str | None = None,
                on_event=lambda kind, data: None, cancelled: threading.Event | None = None) -> Output:
    """Run one model without planning: dictation and voice previews."""
    cancelled = cancelled or threading.Event()
    folder.mkdir(parents=True, exist_ok=True)
    needed = runner.downloads_for(candidate, "balanced")
    fetcher = runner.Fetcher(needed, folder, on_event)
    try:
        fetcher.wait([d.repo for d in needed], cancelled)
        output, _ = runner.run_step(step, candidate, inputs, voice, folder, 7, "balanced", cancelled, on_event,
                                    lambda process: None)
        return output
    finally:
        fetcher.stop()


def simple(task: str, model_id: str, prompt: str = "", **values) -> Step:
    """A step with every optional setting left to the app."""
    return Step(**dict.fromkeys(Step.model_fields) | {
        "id": task, "task": task, "title": "", "model_id": model_id, "prompt": prompt, "negative_prompt": "",
        "inputs": [], "labels": [], "reason": "",
    } | values)
