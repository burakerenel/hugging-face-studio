"""The other side of cluster.py: find helper computers, connect to them and give them steps of a run.

A helper is the user's own computer, connected with a code, or one they rent, connected with a key. A rented one costs
money, so it gets a step only when the user chose it for that.
"""

import hashlib
import hmac
import http.client
import json
import secrets
import socket
import ssl
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from urllib.parse import quote

import psutil

from . import cluster, pipelines, rent, timing
from .cluster import CHUNK, PORT, PROTOCOL, Refused
from .hardware import Hardware
from .runner import Cancelled, StepFailed
from .schema import TASKS, Candidate, Output, Step

_lock = threading.Lock()
TRANSFER = 4.0  # seconds a step loses on the way there and back


class Lost(RuntimeError):
    """The helper cannot be reached or no longer knows us. The step can run elsewhere."""


class WrongCode(ValueError):
    pass


@dataclass(frozen=True)
class Peer:
    id: str
    name: str
    host: str
    port: int
    fingerprint: str
    token: str
    label: str = ""  # what the user calls it
    others: tuple[str, ...] = ()  # more addresses of the same computer, such as the one in Tailscale
    rented: bool = False

    @property
    def title(self) -> str:
        return self.label or self.name


def load() -> list[Peer]:
    try:
        return [Peer(**p | {"others": tuple(p.get("others", ()))}) for p in cluster.read_json("helpers.json", [])]
    except (TypeError, AttributeError):
        return []


def _keep(change: Callable[[list[Peer]], list[Peer]]) -> None:
    with _lock:
        cluster.write_json("helpers.json", [asdict(p) for p in change(load())])


def rename(peer: Peer, label: str) -> None:
    label = " ".join(label.split())[:40]
    _keep(lambda known: [replace(p, label=label) if p.id == peer.id else p for p in known])


# Who does which kind of work: kind of result -> id of a helper, or HERE. Kinds that are missing go to whoever
# finishes first.
HERE = "here"


def roles() -> dict[str, str]:
    found = cluster.read_json("roles.json", {})
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}


def give_role(kind: str, who: str) -> None:
    with _lock:
        found = {k: v for k, v in roles().items() if k != kind}
        cluster.write_json("roles.json", found | ({kind: who} if who else {}))


def forget(peer: Peer) -> None:
    _keep(lambda known: [p for p in known if p.id != peer.id])


# --- Requests ---
class _Connection(http.client.HTTPSConnection):
    """Certificates are made by the helpers themselves, so each one is compared with the one seen when connecting."""

    def __init__(self, host: str, port: int, fingerprint: str, timeout: float):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        super().__init__(host, port, timeout=timeout, context=context)
        self.wanted, self.seen = fingerprint, ""

    def connect(self) -> None:
        super().connect()
        self.seen = hashlib.sha256(self.sock.getpeercert(True)).hexdigest()
        if self.wanted and not hmac.compare_digest(self.seen, self.wanted):
            self.close()
            raise Lost("This is not the computer that was connected before")


def _open(where, method: str, path: str, body=None, headers=None, timeout: float = 30):
    host, port, fingerprint, token = where
    connection = _Connection(host, port, fingerprint, timeout)
    try:
        auth = {"Authorization": f"Bearer {token}"} if token else {}
        connection.request(method, path, body, auth | (headers or {}))
        answer = connection.getresponse()
        if answer.status != 200:
            try:
                message = json.loads(answer.read(10_000)).get("error", "")
            except ValueError:
                message = ""
            raise Refused(answer.status, message or f"HTTP {answer.status}")
        return connection, answer
    except (OSError, http.client.HTTPException) as e:
        connection.close()
        raise Lost(str(e) or type(e).__name__) from e
    except BaseException:
        connection.close()
        raise


def _json(where, method: str, path: str, data=None, timeout: float = 30) -> tuple[dict, str]:
    body = json.dumps(data).encode() if data is not None else (b"" if method == "POST" else None)
    connection, answer = _open(where, method, path, body, timeout=timeout)
    try:
        return json.loads(answer.read()), connection.seen
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Lost(str(e)) from e
    finally:
        connection.close()


def _of(peer: Peer):
    return peer.host, peer.port, peer.fingerprint, peer.token


def ask(peer: Peer, method: str, path: str, data=None, timeout: float = 30) -> dict:
    return _json(_of(peer), method, path, data, timeout)[0]


# --- Finding and connecting ---
def find(seconds: float = 1.5) -> list[dict]:
    """Helpers on the local network that answer: id, name, host, port."""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        targets = {"255.255.255.255", "127.0.0.1"} | {
            a.broadcast for items in psutil.net_if_addrs().values() for a in items
            if a.family == socket.AF_INET and a.broadcast and cluster.is_local(a.address)}
        for target in targets:
            try:
                s.sendto(cluster.HELLO, (target, PORT))
            except OSError:
                pass  # this network is down
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                data, sender = s.recvfrom(2048)
                item = json.loads(data)
                found[str(item["id"])] = {"id": str(item["id"]), "name": str(item["name"])[:60], "host": sender[0],
                                          "port": int(item["port"])}
            except (OSError, ValueError, KeyError, TypeError):
                continue
    found.pop(cluster.identity()["id"], None)
    return sorted(found.values(), key=lambda f: f["name"])


def connect(host: str, port: int, code: str) -> Peer:
    """Prove that we know the code, and let the helper prove the same, before anything is trusted."""
    hello, fingerprint = _json((host, port, "", ""), "GET", "/hello", timeout=8)
    if hello.get("protocol") != PROTOCOL:
        raise Refused(400, "version")
    me, nonce = cluster.identity(), secrets.token_hex(16)
    if hello.get("id") == me["id"]:
        raise Refused(400, "self")
    try:
        key = cluster.code_key(code, str(hello["salt"]))
        answer, _ = _json((host, port, fingerprint, ""), "POST", "/pair",
                          me | {"nonce": nonce, "proof": cluster.proof(key, "guest", nonce, fingerprint)})
        if not hmac.compare_digest(str(answer["proof"]), cluster.proof(key, "helper", nonce, fingerprint)):
            raise WrongCode
    except Refused as e:
        raise WrongCode if e.status == 403 else e from e
    return _add(Peer(str(answer["id"]), str(answer["name"])[:60], host, port, fingerprint, str(answer["token"])))


def connect_rented(key: str) -> Peer:
    """Connect with the key its owner sent. The certificate is part of the key, so nobody can pretend to be it."""
    host, port, fingerprint, token = rent.read_invitation(key)
    peer = Peer("", "", host, port, fingerprint, token, rented=True)
    try:
        state = ask(peer, "GET", "/status", timeout=10)
    except Refused as e:
        raise WrongCode if e.status == 401 else e from e
    if state.get("protocol") != PROTOCOL:
        raise Refused(400, "version")
    if state["id"] == cluster.identity()["id"]:
        raise Refused(400, "self")
    return _add(replace(peer, id=str(state["id"]), name=str(state["name"])[:60]))


def _add(peer: Peer) -> Peer:
    old = next((p.label for p in load() if p.id == peer.id), "")
    peer = replace(peer, label=old)
    _keep(lambda known: [*(p for p in known if p.id != peer.id), peer])
    return peer


def look(peer: Peer, timeout: float = 3) -> dict | None:
    """What the helper is doing, or None when it does not answer."""
    try:
        state = ask(peer, "GET", "/status", timeout=timeout)
        return state if state.get("protocol") == PROTOCOL else None
    except (Lost, Refused):
        return None


def survey() -> list[tuple[Peer, dict | None]]:
    """All connected helpers with their state. One that moved to another address is found again."""
    known = load()
    if not known:
        return []
    with ThreadPoolExecutor(8) as pool:
        states = list(pool.map(look, known))
    for i, (peer, state) in enumerate(zip(known, states, strict=True)):
        if state:
            others = tuple(a for a in map(str, state.get("addresses", ())) if a != peer.host and cluster.is_local(a))
            if not peer.rented and others and set(others) != set(peer.others):
                known[i] = _moved(replace(peer, others=others))
        elif moved := _elsewhere(peer):
            known[i], states[i] = moved
    if any(s is None and not p.rented for p, s in zip(known, states, strict=True)):
        places = {f["id"]: f for f in find(0.8)}
        for i, (peer, state) in enumerate(zip(known, states, strict=True)):
            place = places.get(peer.id)
            if state is None and place and (place["host"], place["port"]) != (peer.host, peer.port):
                moved = replace(peer, host=place["host"], port=place["port"])
                if (state := look(moved)) is not None:  # its certificate proves that it is the same computer
                    known[i], states[i] = _moved(moved), state
    return list(zip(known, states, strict=True))


def _moved(peer: Peer) -> Peer:
    """Remember where a computer is, without undoing a new name."""
    _keep(lambda known: [replace(p, host=peer.host, port=peer.port, others=peer.others) if p.id == peer.id else p
                         for p in known])
    return peer


def _elsewhere(peer: Peer) -> tuple[Peer, dict] | None:
    """Try the other addresses: away from home the one in Tailscale still works."""
    for host in peer.others:
        moved = replace(peer, host=host, others=(*(o for o in peer.others if o != host), peer.host))
        if state := look(moved, 2):
            return _moved(moved), state
    return None


def online() -> list[tuple[Peer, dict]]:
    return [(peer, state) for peer, state in survey() if state]


# --- Files ---
class _Upload:
    """Reads a file for http.client and stops when the run is cancelled."""

    def __init__(self, path: Path, progress=None, cancelled: threading.Event | None = None):
        self.file, self.size, self.sent = path.open("rb"), path.stat().st_size, 0
        self.progress, self.cancelled = progress, cancelled

    def read(self, _size: int = 0) -> bytes:
        if self.cancelled and self.cancelled.is_set():
            raise Cancelled
        data = self.file.read(CHUNK)
        self.sent += len(data)
        if self.progress and data:
            self.progress(self.sent, self.size)
        return data


def _put(peer: Peer, path: str, source: Path, progress=None, cancelled=None) -> None:
    upload = _Upload(source, progress, cancelled)
    with upload.file:
        connection, _ = _open(_of(peer), "PUT", path, upload,
                              {"Content-Length": str(upload.size), "X-SHA256": cluster.digest(source)}, timeout=120)
        connection.close()


def send_file(peer: Peer, path: Path, progress=None) -> None:
    """Put a file into the helper's folder for received files."""
    _put(peer, f"/inbox/{quote(path.name, safe='')}", path, progress)


def _get(peer: Peer, path: str, item: dict, target: Path, cancelled: threading.Event) -> None:
    connection, answer = _open(_of(peer), "GET", path, timeout=120)

    def check(_done: int) -> None:
        if cancelled.is_set():
            raise Cancelled

    try:
        cluster.receive(answer, int(item["size"]), target, str(item["sha256"]), check)
    except (OSError, http.client.HTTPException) as e:
        raise Lost(str(e)) from e
    finally:
        connection.close()


# --- Steps ---
def run_step(peer: Peer, step: Step, inputs: list[Path], voice: str | None, folder: Path, seed: int, speed: str,
             cancelled: threading.Event, on_event: Callable[[str, dict], None]) -> tuple[Output, dict]:
    """Like runner.run_step, on another computer."""
    names = [f"in{i}{p.suffix.lower()}" for i, p in enumerate(inputs)]
    spoken = f"voice{Path(voice).suffix.lower()}" if voice else ""
    key = ""
    try:
        key = ask(peer, "POST", "/jobs", {"step": step.model_dump(), "inputs": names, "voice": spoken, "seed": seed,
                                          "speed": speed})["id"]
        files = [*zip(names, inputs, strict=True), *([(spoken, Path(voice))] if voice else [])]
        for name, path in files:
            _put(peer, f"/jobs/{key}/files/{name}", path, cancelled=cancelled)
        ask(peer, "POST", f"/jobs/{key}/start")
        after = 0
        while True:
            if cancelled.is_set():
                raise Cancelled
            news = ask(peer, "GET", f"/jobs/{key}/events?after={after}")
            after = news["next"]
            for event in news["events"]:
                kind = event.pop("kind")
                if kind == "error":
                    raise StepFailed(str(event["message"]))
                if kind != "result":
                    on_event(kind, event)
                    continue
                made = []
                for item in event["files"]:
                    name = str(item["name"])
                    if not cluster.NAME.fullmatch(name) or not name.startswith(step.id):
                        raise StepFailed("The helper sent an unexpected file")
                    _get(peer, f"/jobs/{key}/files/{name}", item, folder / name, cancelled)
                    made.append(folder / name)
                return (Output(step.id, step.task, str(event["output_kind"]), made[0], event["data"], made[1:]),
                        {"load": event["load"], "run": event["run"]})
    except Refused as e:
        raise Lost(str(e)) from e
    finally:
        if key:
            try:
                ask(peer, "DELETE", f"/jobs/{key}", timeout=3)
            except (Lost, Refused):
                pass  # it tidies up by itself when it hears nothing


def extend(candidates: list[Candidate], helpers: list[tuple[Peer, dict]]) -> list[Candidate]:
    """Models too large for this computer become available when a helper can run them."""
    there = {(m["task"], m["model_id"]) for _, state in helpers for m in state["models"]}
    return [replace(c, mode="remote") if not c.mode and (c.task, c.model_id) in there else c for c in candidates]


def reach(offered: list[Candidate], found: list[Candidate], helpers: list[tuple[Peer, dict]],
          target: str) -> list[Candidate]:
    """When the user picked a computer that is too small for a standard model, also offer one that it can run."""
    state = next((s for p, s in helpers if p.id == target), None)
    if not state:
        return offered
    there = {(m["task"], m["model_id"]) for m in state["models"]}
    covered, extra = {c.task for c in offered if (c.task, c.model_id) in there}, []
    for c in found:
        if c.mode and c.task not in covered and (c.task, c.model_id) in there and any(o.task == c.task
                                                                                     for o in offered):
            covered.add(c.task)
            extra.append(c)
    return [*offered, *extra]


def spread(repo: str, tag: str) -> None:
    """Tell the helpers about a model found on Hugging Face; each decides by itself whether it can run it."""
    for peer, _ in online():
        if peer.rented:
            continue  # its owner decides what is on it
        try:
            ask(peer, "POST", "/models", {"repo": repo, "tag": tag}, timeout=60)
        except (Lost, Refused):
            pass  # too large for it, or away


def wishes(steps: list[Step], chosen: dict, helpers: list[tuple[Peer, dict]], target: str = "") -> dict[str, str]:
    """Where the user wants steps to run: step -> id of a helper, or HERE.

    A name in the request comes first, then the computer picked for the whole request (`target`), then the roles.
    """
    names = {cluster.identity()["name"].casefold(): HERE}
    for peer, _ in helpers:
        names |= {peer.name.casefold(): peer.id, peer.title.casefold(): peer.id}
    known, result = {p.id for p, _ in helpers} | {HERE}, {}
    given = roles()
    for step in steps:
        if step.id in chosen:
            who = names.get((step.computer or "").strip().casefold()) or target \
                or given.get(TASKS[step.task].output, "")
            if who in known:
                result[step.id] = who
    return result


def obstacle(candidate: Candidate, state: dict) -> dict | None:
    """Why a helper cannot run a model: {"why": "memory", "needs", "has"} or {"why": "unknown"}. None: it can."""
    if any((m["task"], m["model_id"]) == (candidate.task, candidate.model_id) for m in state["models"]):
        return None
    try:
        box = Hardware(**{k: v for k, v in state["hardware"].items() if k != "budget_gb"})
    except TypeError:
        return {"why": "unknown"}
    mode, needs = pipelines.fit(candidate.components, candidate.task, box, candidate.pipeline)
    return {"why": "unknown"} if mode else {"why": "memory", "needs": needs, "has": box.budget_gb}


def seconds_on(state: dict, backend: str, needed: float) -> float:
    """An estimate for this computer, carried over to a helper."""
    return needed * timing.BACKEND.get(state["hardware"]["backend"], 1.0) / timing.BACKEND.get(backend, 1.0)


def place(steps: list[Step], chosen: dict, seconds: Callable[[Step], float], backend: str,
          helpers: list[tuple[Peer, dict]], wanted: dict[str, str] | None = None) -> dict[str, Peer]:
    """Which helper does which step; steps that are not listed stay here."""
    return schedule(steps, chosen, seconds, backend, helpers, wanted)[0]


def schedule(steps: list[Step], chosen: dict, seconds: Callable[[Step], float], backend: str,
             helpers: list[tuple[Peer, dict]], wanted: dict[str, str] | None = None) -> tuple[dict[str, Peer], float]:
    """Places as in place(), and the seconds until everything is done.

    Goes through the steps in order and gives each to the computer that would finish it first.
    """
    free, finished, result = {"": 0.0}, {}, {}
    for peer, state in helpers:
        free[peer.id] = 60.0 if state["busy"] else 0.0
    offers = {peer.id: {(m["task"], m["model_id"]): m["missing_gb"] for m in state["models"]}
              for peer, state in helpers}
    for step in steps:
        ready = max([finished.get(i, 0.0) for i in step.inputs], default=0.0)
        needed, candidate = seconds(step), chosen.get(step.id)
        wait = timing.download_seconds(candidate.missing_gb) if candidate and candidate.missing_gb else 0.0
        best, end = None, max(free[""], ready) + needed + wait
        able = [(p, s) for p, s in helpers if candidate and (step.task, step.model_id) in offers[p.id]]
        wish = (wanted or {}).get(step.id, "")
        only_there = candidate and candidate.mode == "remote"
        if wish == HERE and not only_there:
            able = []
        elif mine := [(p, s) for p, s in able if p.id == wish]:
            able, only_there = mine, True
        else:
            able = [(p, s) for p, s in able if not p.rented]
        if only_there and able:
            end = float("inf")
        for peer, state in able:
            missing = offers[peer.id][step.task, step.model_id]
            there = (max(free[peer.id], ready) + seconds_on(state, backend, needed) + TRANSFER
                     + (timing.download_seconds(missing) if missing else 0.0))
            if there < end:
                best, end = peer, there
        finished[step.id] = free[best.id if best else ""] = end
        if best:
            result[step.id] = best
    return result, max(finished.values(), default=0.0)
