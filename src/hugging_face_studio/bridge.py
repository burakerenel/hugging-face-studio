"""Lets a program on this same computer, such as the MCP server for Claude, use the running app.

It listens on 127.0.0.1 only, on a port that changes with every start, and wants the key from a file that only this
user can read. It is off until the user switches it on in the settings.
"""

import hmac
import json
import secrets
import threading
import time
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal

from . import atlas, cluster, hub, knowledge, peers, personas, planner, runs
from .schema import TASKS, Plan, kind_of

FILE = "bridge.json"
LONGEST_WAIT = 50  # seconds one request may wait for a run


class Problem(ValueError):
    """Something the caller can put right."""


class Bridge(QObject):
    _asked = Signal(object)

    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self._asked.connect(lambda task: task(), Qt.ConnectionType.QueuedConnection)
        self.token = secrets.token_urlsafe(32)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.bridge = self
        self.port = self.server.server_port
        cluster.write_json(FILE, {"port": self.port, "token": self.token})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if cluster.read_json(FILE, {}).get("token") == self.token:
            (cluster.folder() / FILE).unlink(missing_ok=True)

    def _inside(self, function):
        """Run in the interface thread, where the state of the app lives."""
        result: Future = Future()

        def work() -> None:
            try:
                result.set_result(function())
            except Exception as e:
                result.set_exception(e)

        self._asked.emit(work)
        return result.result(20)

    def call(self, name: str, args: dict):
        tool = getattr(self, f"tool_{name}", None)
        if not tool:
            raise Problem(f"Unknown tool {name!r}")
        return tool(**args)

    # --- Looking ---
    def tool_status(self) -> dict:
        window = self.window_
        hw = window.hw
        helpers = [{"name": p.title, "reachable": bool(s)} | ({
            "gpu": s["hardware"]["gpu"] or s["hardware"]["cpu"], "memory_gb": s["hardware"]["vram_gb"]
            or s["hardware"]["ram_gb"], "busy": s["busy"], "jobs": s.get("jobs", [])} if s else {})
            for p, s in peers.survey()]

        def state() -> dict:
            return {
                "computer": {"name": cluster.identity()["name"], "gpu": hw.gpu or hw.cpu,
                             "memory_for_one_model_gb": round(hw.budget_gb, 1)},
                "running": self._brief(window.active) if window.active else None,
                "queue": [self._brief(r) for r in window.queue],
                "recent": [self._brief(r) for r in window.runs if r is not window.active and r not in window.queue][:8],
                "personas": [{"id": p.id, "name": p.name, "language": p.language} for p in personas.load_all()],
                "knowledge_in_use": (base.for_model() if (base := knowledge.load(window.settings.knowledge)) else None),
            }

        return self._inside(state) | {"helper_computers": helpers}

    def _models(self) -> list:
        found = self._inside(lambda: list(self.window_.candidates))
        found = found or hub.discover(self.window_.hw, *self._inside(self.window_.param_range))
        return peers.extend(found, peers.online()) if peers.load() else found

    def tool_models(self, tasks: list[str] | None = None) -> dict:
        found = self._models()
        offer = hub.standards(found, self.window_.settings.standards)
        if tasks:
            if unknown := set(tasks) - set(TASKS):
                raise Problem(f"Unknown tasks: {', '.join(sorted(unknown))}")
            extra = [c for c in found if c.mode and c not in offer and c.installed]
            return {k: v for k, v in planner.menu([*offer, *extra]).items() if k in tasks}
        return {task: {"does": entry["does"], "inputs": entry["inputs"], "output": entry["output"],
                       "models": [m["model_id"] for m in entry.get("models") or entry.get("data_sets") or []]}
                for task, entry in planner.menu(offer).items()}

    def tool_search(self, words: str = "", kind: str = "", only_runnable: bool = True, sort: str = "") -> dict:
        if kind and kind not in atlas.TAGS:
            raise Problem(f"kind must be one of {', '.join(atlas.TAGS)}")
        query = {"sort": sort} if sort in atlas.SORTS else {}
        found, _, looked = atlas.browse(self.window_.hw, 24, 4, tag=kind, words=words, runs=only_runnable, **query)
        return {"looked_at": looked, "models": [
            {"model_id": f.repo, "kind": f.tag, "task": f.task, "parameters_b": round(f.params_b, 3),
             "memory_gb": round(f.need_gb, 1), "runs_here": not f.why, "why_not": f.why, "likes": f.likes,
             "license": f.license} for f in found[:30]]}

    def tool_add_model(self, model_id: str, kind: str = "") -> dict:
        window = self.window_
        candidate = atlas.build(atlas.find(model_id, kind, window.hw), window.hw)
        if peers.load():
            peers.spread(model_id, kind)
        wide = peers.extend([candidate], peers.online()) if not candidate.mode and peers.load() else [candidate]
        if not wide[0].mode:
            raise Problem(f"{model_id} needs {candidate.peak_gb:.1f} GB; no computer here can run it")
        self._inside(lambda: window.add_model(candidate))
        return planner.describe(candidate) | {"task": candidate.task, "memory_gb": round(candidate.peak_gb, 1)}

    # --- Working ---
    def tool_run_steps(self, title: str, steps: list[dict], files: list[str] = (), message: str = "",
                       speed: str = "", request: str = "") -> dict:
        plan = Plan.model_validate({"title": title, "steps": steps, "follow_up": "", "answer": message})
        if not plan.steps:
            raise Problem("There are no steps")
        paths = self._files(files)
        planner.check(plan, self._models(), {f"file{i}": kind_of(p) for i, p in enumerate(paths, 1)},
                      personas.load_all())
        return self._start(request or title, paths, speed, plan)

    def tool_create(self, request: str, files: list[str] = (), speed: str = "") -> dict:
        if not self._inside(self.window_.settings.connected):
            raise Problem("No smart model is connected in the app. Plan the steps yourself and use run_steps.")
        return self._start(request, self._files(files), speed, None)

    @staticmethod
    def _files(names) -> list[Path]:
        paths = [Path(n).expanduser() for n in names]
        for path in paths:
            if not path.is_absolute() or not path.is_file() or not kind_of(path):
                raise Problem(f"{path} is not a picture, video, sound, table or text file with a full path")
        return paths

    def _start(self, request: str, files: list[Path], speed: str, plan: Plan | None) -> dict:
        if speed and speed not in ("fast", "balanced", "best"):
            raise Problem("speed must be fast, balanced or best")

        def work() -> dict:
            run = self.window_.launch(request, files, speed, plan=plan, by="Claude")
            if not run:
                raise Problem("The app cannot start runs right now; it shows the reason")
            return self._brief(run)

        return self._inside(work)

    def _run(self, name: str) -> runs.Run:
        run = next((r for r in self.window_.runs if r.id == name), None)
        if not run:
            raise Problem(f"There is no run {name!r}")
        return run

    def _brief(self, run: runs.Run) -> dict:
        state = "queued" if run in self.window_.queue else run.state
        return {"run_id": run.id, "title": run.title, "state": state, "seconds": round(run.elapsed)}

    def tool_get_run(self, run_id: str, wait_seconds: int = 0, with_log: bool = False) -> dict:
        run, end = self._inside(lambda: self._run(run_id)), time.monotonic() + min(wait_seconds, LONGEST_WAIT)
        while time.monotonic() < end and (run.state == "running" or run in self.window_.queue):
            time.sleep(0.3)
        show = self.window_.settings.share_previews

        def state() -> dict:
            result = self._brief(run) | {"message": run.answer, "error": run.error, "steps": []}
            previews = []
            for node in run.nodes:
                if not node.step:
                    continue
                step = {"id": node.id, "title": node.title, "task": node.task, "state": node.state,
                        "computer": node.place or cluster.identity()["name"], "seconds": round(node.elapsed),
                        "progress": node.progress if node.progress >= 0 else None, "error": node.error}
                if node.output:
                    text = json.dumps(node.output["data"], ensure_ascii=False)
                    step |= {"file": node.output["path"], "kind": node.output["kind"],
                             "data": node.output["data"] if len(text) < 8000 else text[:8000]}
                    previews += [{"step": node.id, "path": p} for p in node.output["previews"][:2]]
                result["steps"].append(step)
            result["previews"] = previews[-4:] if show and run.state != "running" else []
            if with_log:
                result["log"] = [f"{e['who'] or 'app'} {e['kind']}: {e['text'][:300]}" for e in run.journal[-80:]]
            return result

        return self._inside(state)

    def tool_stop_run(self, run_id: str) -> dict:
        def work() -> dict:
            run, window = self._run(run_id), self.window_
            if run in window.queue:
                window.queue.remove(run)
                run.state = "cancelled"
                run.save()
            elif run is window.active:
                window.stop()
            else:
                raise Problem("This run is already over")
            return {"stopped": run.id}

        return self._inside(work)

    def tool_move_step(self, run_id: str, step_id: str, computer: str) -> dict:
        def work() -> dict:
            run, window = self._run(run_id), self.window_
            places = window.places_for(run, step_id)
            target = next((k for k, name in places if name.casefold() == computer.strip().casefold()), None)
            if target is None:
                names = ", ".join(name for _, name in places) or "none: it is not running or has no model"
                raise Problem(f"The step can be started again on: {names}")
            window.director.interrupt(step_id, target)
            return {"moved": step_id, "to": computer}

        return self._inside(work)


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        bridge = self.server.bridge
        given = self.headers.get("Authorization", "").encode()
        # A web page cannot get in: it does not know the key, and browsers always name where they come from.
        local = self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")
        if not local or "Origin" in self.headers or not hmac.compare_digest(given, f"Bearer {bridge.token}".encode()):
            self._answer(403, {"error": "Not allowed"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length < 2_000_000:
                raise Problem("This request cannot be read")
            data = json.loads(self.rfile.read(length))
            self._answer(200, {"result": bridge.call(str(data["tool"]), dict(data.get("args") or {}))})
        except (ValueError, TypeError, KeyError, hub.HubError, OSError) as e:
            self._answer(400, {"error": str(e) or type(e).__name__})
        except Exception as e:
            self._answer(500, {"error": f"{type(e).__name__}: {e}"})

    def _answer(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass
