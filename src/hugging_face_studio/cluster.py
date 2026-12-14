"""This computer as a helper for others: one encrypted port for files and jobs.

python -m hugging_face_studio.cluster           shares a computer without a screen and prints the code to connect
python -m hugging_face_studio.cluster --help    renting it out: users, credit and prices

Trust starts with the code shown on the helper. Both sides prove that they know it, bound to the helper's certificate,
so nobody in between can listen or pretend. After that the other computer holds a long random token. A job can only name
a task and a model from this computer's own list.

Only computers on the local network and on Tailscale are answered, unless the owner opens the port to the internet.
From there the code does not work; a key made for that user is needed, and a key allows jobs and nothing else.
"""

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import socket
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import psutil

from . import auth, hub, paths, rent, runner
from .hardware import Hardware
from .schema import TASKS, Candidate, Step

PORT = 47800
PROTOCOL = 2
HELLO = b"hugging-face-studio?"
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # without those that look alike
NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,120}")
MAX_FILE = 20_000_000_000
SPARE_DISK = 2_000_000_000
CHUNK = 1 << 20
ABANDONED = 120  # seconds without a sign of life from the computer that sent a job
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
STRANGERS = 12  # connections at a time from one address on the internet
RENTED_FILE, RENTED_JOBS = 2_000_000_000, 4  # limits for whoever rents this computer


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# --- Identity ---
def folder() -> Path:
    path = auth.folder() / "cluster"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def read_json(name: str, default):
    try:
        return json.loads((folder() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(name: str, data) -> None:
    auth._save(folder() / name, data)


def identity() -> dict:
    """A lasting id and the name people see."""
    data = read_json("me.json", {})
    if not data.get("id"):
        data = {"id": uuid.uuid4().hex}
        write_json("me.json", data)
    return {"id": data["id"], "name": platform.node().removesuffix(".local") or "Computer"}


def certificate() -> tuple[Path, str]:
    """(file with key and certificate, fingerprint), made once on this computer."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    file = folder() / "certificate.pem"
    if not file.is_file():
        import datetime

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hugging-face-studio")])
        now = datetime.datetime.now(datetime.UTC)
        made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=2))
                .not_valid_after(now + datetime.timedelta(days=7300)).sign(key, hashes.SHA256()))
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()) + made.public_bytes(serialization.Encoding.PEM)
        part = file.with_suffix(".part")
        part.unlink(missing_ok=True)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(pem)
        part.replace(file)
    made = x509.load_pem_x509_certificate(file.read_bytes())
    return file, made.fingerprint(hashes.SHA256()).hex()


def addresses() -> list[str]:
    """This computer's addresses on the local network."""
    found = [a.address for items in psutil.net_if_addrs().values() for a in items if a.family == socket.AF_INET]
    return sorted((a for a in found if is_local(a) and not a.startswith(("127.", "169.254."))),
                  key=lambda a: (is_tailscale(a), not a.startswith("192.168.")))


def is_tailscale(address: str) -> bool:
    try:
        return ipaddress.ip_address(address) in TAILSCALE
    except ValueError:
        return False


def is_local(address: str) -> bool:
    """On the local network or in the user's own Tailscale network."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or is_tailscale(address)


# --- The code ---
def new_code() -> str:
    letters = "".join(secrets.choice(LETTERS) for _ in range(8))
    return f"{letters[:4]}-{letters[4:]}"


def code_key(code: str, salt: str) -> bytes:
    """Slow on purpose: a code caught on the way cannot be guessed offline."""
    plain = re.sub(r"[^A-Z0-9]", "", code.upper())
    return hashlib.scrypt(plain.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26, dklen=32)


def proof(key: bytes, side: str, nonce: str, fingerprint: str) -> str:
    return hmac.new(key, f"{side}|{nonce}|{fingerprint}".encode(), hashlib.sha256).hexdigest()


# --- Files ---
def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def receive(source, length: int, target: Path, wanted: str, progress: Callable[[int], None] | None = None) -> None:
    """Stream into a temporary file; it gets its name only when complete and unchanged."""
    if length > MAX_FILE or shutil.disk_usage(target.parent).free < length + SPARE_DISK:
        raise Refused(507, "Not enough free disk space")
    part, seen, left = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part"), hashlib.sha256(), length
    try:
        with part.open("wb") as f:
            while left:
                data = source.read(min(CHUNK, left))
                if not data:
                    raise Refused(400, "The file arrived incomplete")
                f.write(data)
                seen.update(data)
                left -= len(data)
                if progress:
                    progress(length - left)
        if not hmac.compare_digest(seen.hexdigest(), wanted):
            raise Refused(400, "The file arrived damaged")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def safe_name(name: str) -> str:
    """A file name without folders, control characters or names Windows reserves."""
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip(" .")[-120:] or "file"
    reserved = re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)", name.split(".")[0], re.IGNORECASE)
    return f"_{name}" if reserved else name


def free_path(place: Path, name: str) -> Path:
    path, number = place / name, 2
    while path.exists():
        path, number = place / f"{Path(name).stem} ({number}){Path(name).suffix}", number + 1
    return path


# --- Jobs ---
@dataclass
class Job:
    id: str
    owner: str
    folder: Path
    step: Step
    inputs: list[str]
    voice: str
    seed: int
    speed: str
    started: bool = False
    finished: bool = False
    events: list[dict] = field(default_factory=list)
    changed: threading.Condition = field(default_factory=threading.Condition)
    cancelled: threading.Event = field(default_factory=threading.Event)
    seen: float = field(default_factory=time.monotonic)
    active: list = field(default_factory=list)  # what cancelling has to stop
    state: str = "waiting"
    progress: float = -1.0
    detail: str = ""
    began: float = field(default_factory=time.time)
    user: str = ""  # id of the user who rents this computer and pays for the job
    meter: "rent.Meter | None" = None
    traffic: int = 0  # bytes that were not charged yet
    broke: bool = False  # stopped because the credit was used up

    def emit(self, kind: str, **data) -> None:
        with self.changed:
            self.events.append({"kind": kind, **data})
            if kind == "download":
                self.state, self.progress = "downloading", data["done"] / max(1, data["total"])
                self.detail = f"{data['done'] / 1e9:.1f} / {data['total'] / 1e9:.1f} GB"
            elif kind in ("loading", "running"):
                self.state, self.progress, self.detail = kind, -1.0, ""
            elif kind == "progress":
                self.state, self.progress = "running", data["done"] / max(1, data["total"])
            self.finished = self.finished or kind in ("result", "error")
            self.changed.notify_all()

    def cancel(self) -> None:
        self.cancelled.set()
        for item in list(self.active):
            item.kill() if isinstance(item, runner.Process) else item.stop()


class Node:
    """The server of a helper computer."""

    def __init__(self, hw: Hardware, offer: Callable[[], list[Candidate]],
                 arrived: Callable[[str, Path], None] = lambda sender, path: None,
                 changed: Callable[[], None] = lambda: None, port: int = PORT, public: bool = False):
        self.hw, self.offer, self.arrived, self.changed, self.port = hw, offer, arrived, changed, port
        self.me = identity()
        self.jobs: dict[str, Job] = {}
        self.guests: dict[str, dict] = read_json("guests.json", {})  # hash of the token -> {id, name}
        self.code, self.salt, self.misses = new_code(), secrets.token_hex(16), 0
        self._lock, self._pairing = threading.Lock(), threading.Lock()
        self._offer: tuple[float, list[Candidate]] = (0.0, [])
        self.fetches: dict[str, dict] = {}  # models another computer asked to have ready
        self.server: ThreadingHTTPServer | None = None
        self.closing = threading.Event()
        self.finder: socket.socket | None = None
        self.public, self.ledger = public, rent.Ledger()

    def start(self) -> None:
        file, self.fingerprint = certificate()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(file)
        self.place = paths.home() / "cluster"
        shutil.rmtree(self.place, ignore_errors=True)  # leftovers of an earlier session
        self.place.mkdir(parents=True)
        self.server = _Server(("0.0.0.0", self.port), self, context)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()
        try:
            self.finder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.finder.bind(("0.0.0.0", self.port))
            threading.Thread(target=self._answer, args=(self.finder,), daemon=True).start()
        except OSError:
            self.finder = None  # it can still be added by its address

    def stop(self) -> None:
        self.closing.set()
        for job in list(self.jobs.values()):
            job.cancel()
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()
        if self.finder:
            self.finder.close()

    def renew(self) -> None:
        self.code, self.salt, self.misses = new_code(), secrets.token_hex(16), 0
        self.changed()

    def forget(self, key: str) -> None:
        guest = self.guests.pop(key, None)
        write_json("guests.json", self.guests)
        for job in list(self.jobs.values()):
            if guest and job.owner == key:
                job.cancel()
        self.changed()

    def _answer(self, finder: socket.socket) -> None:
        """Tell computers that look for helpers where this one is."""
        while self.server:
            try:
                data, sender = finder.recvfrom(64)
                if data == HELLO and is_local(sender[0]):
                    finder.sendto(json.dumps(self.me | {"port": self.port}).encode(), sender)
            except OSError:
                if finder.fileno() < 0:
                    return
                time.sleep(0.2)

    def _watch(self) -> None:
        while not self.closing.wait(2):
            for job in list(self.jobs.values()):
                if time.monotonic() - job.seen > ABANDONED:
                    self.drop(job)
                elif job.meter and job.meter.began and self.left(job.user) <= 0:
                    job.broke = True
                    job.cancel()

    # --- Renting ---
    def left(self, user: str) -> int:
        """Credit of a user, less what their running jobs have cost until now."""
        prices = rent.Prices.load()
        running = [j for j in list(self.jobs.values()) if j.user == user]
        return self.ledger.of(user).left - sum(
            prices.of(size=j.traffic) + (j.meter.cost(prices) if j.meter and j.meter.began else 0) for j in running)

    def account(self, user: str) -> dict:
        """What a user may know about their own use."""
        account, prices = self.ledger.of(user), rent.Prices.load()
        return {"left": self.left(user), "spent": account.spent, "steps": account.steps, "prices": vars(prices)}

    # --- Requests ---
    def pair(self, data: dict) -> dict:
        with self._pairing:  # one attempt at a time, and every miss costs a second
            nonce, given = str(data.get("nonce", "")), str(data.get("proof", ""))
            key = code_key(self.code, self.salt)
            if not hmac.compare_digest(given, proof(key, "guest", nonce, self.fingerprint)):
                time.sleep(1)
                self.misses += 1
                if self.misses >= 5:
                    self.renew()
                raise Refused(403, "wrong code")
            token = secrets.token_urlsafe(32)
            guest = {"id": str(data.get("id", ""))[:64], "name": " ".join(str(data.get("name", "")).split())[:60]}
            self.guests = {k: g for k, g in self.guests.items() if g["id"] != guest["id"]}
            self.guests[hashlib.sha256(token.encode()).hexdigest()] = guest
            write_json("guests.json", self.guests)
            answer = {"token": token, "proof": proof(key, "helper", nonce, self.fingerprint)} | self.me
            self.renew()  # a code works once
            return answer

    def candidates(self) -> list[Candidate]:
        with self._lock:
            when, items = self._offer
            if not items or time.monotonic() - when > 10:
                items = [c for c in self.offer() if c.mode]
                self._offer = (time.monotonic(), items)
            return items

    def adopt(self, data: dict) -> dict:
        """Look at a model somebody found on Hugging Face. This computer measures and judges it by itself."""
        from . import atlas

        try:
            candidate = atlas.build(atlas.find(str(data.get("repo", "")), str(data.get("tag", "")), self.hw), self.hw)
        except hub.HubError as e:
            raise Refused(400, str(e)) from e
        if candidate.mode:
            hub.add(candidate, self.hw)
            self._offer = (0.0, [])
        return {"fits": bool(candidate.mode), "peak_gb": round(candidate.peak_gb, 1)}

    def fetch(self, owner: str, data: dict) -> dict:
        """Download a model now, so that it is ready when a job needs it."""
        wanted = str(data.get("task", "")), str(data.get("model_id", ""))
        candidate = next((c for c in self.candidates() if (c.task, c.model_id) == wanted), None)
        if not candidate:
            raise Refused(404, "This computer does not offer that model")
        key = candidate.model_id
        if key in self.fetches or candidate.installed:
            return {}
        job = self.fetches[key] = {"owner": owner, "task": "download", "model_id": key, "title": "", "prompt": "",
                                   "state": "downloading", "progress": 0.0, "detail": "", "began": time.time()}

        def report(kind: str, news: dict) -> None:
            if kind == "download":
                job["progress"] = news["done"] / max(1, news["total"])
                job["detail"] = f"{news['done'] / 1e9:.1f} / {news['total'] / 1e9:.1f} GB"

        def work() -> None:
            try:
                needed = runner.downloads_for(candidate, "balanced")
                self.place.mkdir(parents=True, exist_ok=True)
                fetcher = runner.Fetcher(needed, self.place, report)
                fetcher.wait([d.repo for d in needed], self.closing)
                fetcher.stop()
            except (runner.Cancelled, runner.StepFailed, hub.HubError, OSError):
                pass  # the job that needs it will try again and report the reason
            finally:
                self.fetches.pop(key, None)
                self._offer = (0.0, [])

        threading.Thread(target=work, daemon=True).start()
        return {}

    def doing(self, owner: str = "") -> list[dict]:
        """What runs here for other computers. Prompts are shown only to the one that sent them."""
        jobs = [{"owner": j.owner, "task": j.step.task, "model_id": j.step.model_id, "title": j.step.title,
                 "prompt": j.step.prompt, "state": j.state, "progress": j.progress, "detail": j.detail,
                 "began": j.began} for j in list(self.jobs.values()) if j.started and not j.finished]
        return [{k: v for k, v in j.items() if k != "owner"}
                | {"for": self.guests.get(j["owner"], {}).get("name", ""), "yours": j["owner"] == owner}
                | ({} if not owner or j["owner"] == owner else {"prompt": "", "title": ""})
                for j in [*jobs, *list(self.fetches.values())]]

    def status(self, owner: str = "") -> dict:
        memory = psutil.virtual_memory()
        return self.me | {
            "protocol": PROTOCOL, "addresses": addresses(), "hardware": self.hw.to_dict(), "cpu": psutil.cpu_percent(),
            "ram": memory.percent, "free_gb": round(shutil.disk_usage(paths.home()).free / 1e9, 1),
            "busy": runner.busy() or any(j.started and not j.finished for j in list(self.jobs.values())),
            "jobs": self.doing(owner),
            "models": [{"task": c.task, "model_id": c.model_id, "missing_gb": round(c.missing_gb, 2),
                        "peak_gb": round(c.peak_gb, 1)} for c in self.candidates()],
        }

    def rented_status(self, owner: str, user: str) -> dict:
        """For users from outside: nothing about the network, the files or the other people on this computer."""
        status = self.status(owner)
        status["jobs"] = [j | {"for": ""} for j in status["jobs"] if j["yours"]]
        return {k: v for k, v in status.items() if k != "addresses"} | {"account": self.account(user)}

    def add(self, owner: str, data: dict, user: str = "") -> dict:
        try:
            step = Step(**data["step"])
            inputs, voice = [str(n) for n in data["inputs"]], str(data.get("voice") or "")
            seed, speed = int(data["seed"]), str(data["speed"])
        except (KeyError, TypeError, ValueError) as e:
            raise Refused(400, "This job cannot be read") from e
        names = [step.id, *inputs, *([voice] if voice else [])]
        if not all(NAME.fullmatch(n) for n in names) or not TASKS[step.task].model:
            raise Refused(400, "This job cannot be read")
        if speed not in ("fast", "balanced", "best"):
            raise Refused(400, "This job cannot be read")
        if sum(j.owner == owner for j in list(self.jobs.values())) >= (RENTED_JOBS if user else 8):
            raise Refused(429, "Too many jobs")
        if user and self.left(user) <= 0:
            raise Refused(402, "The credit on this computer is used up")
        key = secrets.token_hex(8)
        job = Job(key, owner, self.place / key, step, inputs, voice, seed, speed, user=user,
                  meter=rent.Meter() if user else None)
        (job.folder / "in").mkdir(parents=True)
        self.jobs[key] = job
        return {"id": key}

    def begin(self, job: Job) -> dict:
        with job.changed:
            if not job.started:
                job.started = True
                threading.Thread(target=self._work, args=(job,), daemon=True).start()
        return {}

    def drop(self, job: Job) -> dict:
        job.cancel()
        if self.jobs.pop(job.id, None) and job.user:
            rent.charge_traffic(job.user, job.traffic)
        shutil.rmtree(job.folder, ignore_errors=True)
        return {}

    def _work(self, job: Job) -> None:
        step, tokens = job.step, 0
        try:
            candidate = next((c for c in self.candidates() if (c.task, c.model_id) == (step.task, step.model_id)), None)
            if not candidate:
                raise runner.StepFailed("This computer does not offer that model")
            files = [job.folder / "in" / n for n in [*job.inputs, *([job.voice] if job.voice else [])]]
            if not all(f.is_file() for f in files):
                raise runner.StepFailed("A file is missing")

            def forward(kind: str, data: dict) -> None:
                if kind == "log":
                    job.emit(kind, text=str(data["text"]).replace(str(Path.home()), "~")[:600])
                else:
                    job.emit(kind, **{k: v for k, v in data.items() if k in ("done", "total", "repo")})

            needed = runner.downloads_for(candidate, job.speed)
            fetcher = runner.Fetcher(needed, job.folder, forward)
            job.active.append(fetcher)
            fetcher.wait([d.repo for d in needed], job.cancelled)
            job.emit("loading")

            def claim(process) -> None:
                job.active[:] = [process] if process else []
                if job.meter:
                    job.meter.start(process.popen.pid) if process else job.meter.stop()

            output, times = runner.run_step(step, candidate, files[: len(job.inputs)],
                                            str(files[-1]) if job.voice else None, job.folder, job.seed, job.speed,
                                            job.cancelled, forward, claim)
            made, tokens = [output.path, *output.previews], int(times.get("tokens") or 0)
            self._charge(job, tokens)  # before the result goes out, so that the new balance is known by then
            job.emit("result", load=times["load"], run=times["run"], data=output.data, output_kind=output.kind,
                     files=[{"name": p.name, "size": p.stat().st_size, "sha256": digest(p)} for p in made])
            self._offer = (0.0, [])  # what is installed may have changed
        except runner.Cancelled:
            job.emit("error", message="The credit on this computer is used up" if job.broke else "Cancelled")
        except Exception as e:
            job.emit("error", message=str(e) if isinstance(e, runner.StepFailed) else f"{type(e).__name__}: {e}")
        finally:
            self._charge(job, tokens)

    @staticmethod
    def _charge(job: Job, tokens: int) -> None:
        meter, job.meter = job.meter, None
        if meter:
            meter.stop()
        if meter and meter.seconds:
            rent.charge_step(job.user, job.step.task, job.step.model_id, meter.seconds, meter.io, tokens)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, node: Node, context: ssl.SSLContext):
        self.node, self.context = node, context
        self.slots = threading.BoundedSemaphore(48)
        self.strangers: dict[str, int] = {}
        self.counting = threading.Lock()
        super().__init__(address, _Handler)

    def verify_request(self, request, client_address) -> bool:
        return self.node.public or is_local(client_address[0])

    def _enter(self, address: str) -> bool:
        """One address on the internet may not take all the places."""
        if is_local(address):
            return True
        with self.counting:
            if self.strangers.get(address, 0) >= STRANGERS:
                return False
            self.strangers[address] = self.strangers.get(address, 0) + 1
            return True

    def _leave(self, address: str) -> None:
        with self.counting:
            if address in self.strangers:
                self.strangers[address] -= 1
                if not self.strangers[address]:
                    del self.strangers[address]

    def process_request(self, request, client_address) -> None:
        if not self._enter(client_address[0]):
            self.shutdown_request(request)
        elif self.slots.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self._leave(client_address[0])
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address) -> None:
        try:
            request.settimeout(30)
            with self.context.wrap_socket(request, server_side=True) as secure:  # here, so nobody can hold up others
                self.finish_request(secure, client_address)
        except OSError:
            pass  # the other side went away, or does not speak our language
        finally:
            self.shutdown_request(request)
            self._leave(client_address[0])
            self.slots.release()


class _Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "Studio", ""
    server: _Server
    reading = False  # whether the body of the request was touched

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        try:
            answer = self._route(method)
            if isinstance(answer, Path):
                self._file(answer)
            else:
                self._json(200, answer)
        except Refused as e:
            self._json(e.status, {"error": str(e)})
            self._skip()
        except OSError:
            raise
        except Exception as e:
            self._json(500, {"error": type(e).__name__})

    def _skip(self) -> None:
        """Read what is left of a small request; closing earlier would take the answer away from the other side."""
        try:
            if not self.reading and (length := int(self.headers["Content-Length"] or 0)) <= 1_000_000:
                self.rfile.read(max(0, length))
        except (TypeError, ValueError):
            pass

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.end_headers()
        with path.open("rb") as f:
            shutil.copyfileobj(f, self.wfile, CHUNK)

    def _length(self) -> int:
        try:
            length = int(self.headers["Content-Length"])
        except (TypeError, ValueError):
            length = -1
        if length < 0:
            raise Refused(411, "Length required")
        return length

    def _body(self, limit: int) -> dict:
        length = self._length()
        if length > limit:
            raise Refused(413, "Too large")
        self.reading = True
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError as e:
            raise Refused(400, "This request cannot be read") from e
        if not isinstance(data, dict):
            raise Refused(400, "This request cannot be read")
        return data

    def _store(self, target: Path, limit: int = MAX_FILE) -> int:
        length = self._length()
        if length > limit:
            raise Refused(413, "This file is too large")
        self.reading = True
        receive(self.rfile, length, target, self.headers.get("X-SHA256", ""))
        return length

    def _route(self, method: str) -> dict | Path:
        node, url, near = self.server.node, urlsplit(self.path), is_local(self.client_address[0])
        parts = [unquote(p) for p in url.path.strip("/").split("/")]
        if near and (method, parts) == ("GET", ["hello"]):
            return node.me | {"protocol": PROTOCOL, "salt": node.salt}
        if near and (method, parts) == ("POST", ["pair"]):
            return node.pair(self._body(4096))
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        owner = hashlib.sha256(token.encode()).hexdigest()
        user = rent.users().get(owner, {}).get("id", "") if token and node.public else ""
        if not user and not (token and near and owner in node.guests):
            raise Refused(401, "not connected")
        if (method, parts) == ("GET", ["status"]):
            return node.rented_status(owner, user) if user else node.status(owner)
        if not user and (method, parts) == ("POST", ["models"]):
            return node.adopt(self._body(4096))
        if not user and (method, parts) == ("POST", ["fetch"]):
            return node.fetch(owner, self._body(4096))
        if not user and method == "PUT" and len(parts) == 2 and parts[0] == "inbox":
            place = paths.home() / "received"
            place.mkdir(parents=True, exist_ok=True)
            target = free_path(place, safe_name(parts[1]))
            self._store(target)
            node.arrived(node.guests[owner]["name"], target)
            return {}
        if (method, parts) == ("POST", ["jobs"]):
            return node.add(owner, self._body(1_000_000), user)
        job = node.jobs.get(parts[1]) if len(parts) > 1 and parts[0] == "jobs" else None
        if not job or job.owner != owner:
            raise Refused(404, "Not found")
        job.seen = time.monotonic()
        if method == "DELETE" and len(parts) == 2:
            return node.drop(job)
        if (method, parts[2:]) == ("POST", ["start"]):
            return node.begin(job)
        if (method, parts[2:]) == ("GET", ["events"]):
            after = parse_qs(url.query).get("after", ["0"])[0]
            return self._events(job, int(after) if after.isdecimal() else 0)
        if len(parts) == 4 and parts[2] == "files" and NAME.fullmatch(parts[3]):
            if method == "PUT" and not job.started:
                if parts[3] not in [*job.inputs, job.voice]:
                    raise Refused(404, "Not found")
                job.traffic += self._store(job.folder / "in" / parts[3], RENTED_FILE if user else MAX_FILE)
                job.seen = time.monotonic()
                return {}
            result = next((e for e in job.events if e["kind"] == "result"), None)
            if method == "GET" and result and parts[3] in [f["name"] for f in result["files"]]:
                job.traffic += (job.folder / parts[3]).stat().st_size
                return job.folder / parts[3]
        raise Refused(404, "Not found")

    @staticmethod
    def _events(job: Job, after: int) -> dict:
        """Waits until there is something new, so progress arrives at once and cancelling too."""
        with job.changed:
            job.changed.wait_for(lambda: len(job.events) > after, timeout=1)
            return {"events": job.events[after:], "next": len(job.events)}


def manage(words: argparse.Namespace) -> None:
    """Users, credit and prices from the command line. A server that is running notices at once."""
    people = {u["name"]: u["id"] for u in rent.users().values()}
    if words.command == "add":
        if not rent.valid_host(words.address):
            raise SystemExit("--address needs the address under which this computer is reached from outside")
        if words.name in people:
            raise SystemExit(f"{words.name} exists already")
        token = rent.add_user(words.name, words.credit)
        print("Key, shown only now:\n" + rent.invitation(words.address, words.port, certificate()[1], token))
    elif words.command == "prices":
        given = {k: v for k, v in vars(words).items() if k in vars(rent.Prices()) and v is not None}
        if any(isinstance(v, float) and v < 0 for v in given.values()):
            raise SystemExit("A price cannot be negative")
        prices = rent.Prices(**vars(rent.Prices.load()) | given)
        prices.save()
        print("\n".join(f"{k:16} {v}" for k, v in vars(prices).items()))
    elif words.command == "users":
        accounts, unit = rent.Ledger().all(), rent.Prices.load().currency
        print(f"{'name':20}{'credit left':>14}{'paid':>14}{'steps':>7}{'hours':>8}{'disk ops':>12}{'IOPS':>8}"
              f"{'disk cost':>12}{'tokens':>10}{'per 1000':>12}")
        for name, key in people.items():
            a = accounts.get(key) or rent.Account()
            each = a.per_thousand_tokens
            print(f"{name[:19]:20}{rent.money(a.left, unit):>14}{rent.money(a.spent, unit):>14}{a.steps:>7}"
                  f"{a.seconds / 3600:>8.2f}{'?' if a.iops is None else a.io:>12}"
                  f"{'?' if a.iops is None else round(a.iops):>8}{rent.money(a.io_cost, unit):>12}{a.tokens:>10}"
                  f"{'-' if each is None else f'{each:.4f} {unit}':>12}")
    elif words.name not in people:
        raise SystemExit(f"There is no user {words.name}")
    elif words.command == "credit":
        rent.grant(people[words.name], words.amount)
        print(f"{words.name}: {rent.money(rent.Ledger().of(people[words.name]).left)} left")
    else:
        rent.remove_user(people[words.name])
        print(f"The key of {words.name} no longer works")


def arguments() -> argparse.Namespace:
    port = int(os.environ.get("HUGGING_FACE_STUDIO_PORT") or PORT)
    parser = argparse.ArgumentParser(prog="python -m hugging_face_studio.cluster")
    parser.add_argument("--public", action="store_true", help="answer users with a key from the internet")
    parser.set_defaults(port=port)
    orders = parser.add_subparsers(dest="command")
    order = orders.add_parser("add", help="make a key for a user")
    order.add_argument("name")
    order.add_argument("--credit", type=float, default=0.0)
    order.add_argument("--address", required=True, help="public address or name of this computer")
    orders.add_parser("users", help="who used what, and what it cost")
    order = orders.add_parser("credit", help="give a user credit; a negative amount takes some back")
    order.add_argument("name")
    order.add_argument("amount", type=float)
    orders.add_parser("remove", help="make a key useless").add_argument("name")
    order = orders.add_parser("prices", help="show or change what users pay")
    order.add_argument("--currency")
    for name in ("hour", "million-io", "gigabyte", "thousand-tokens"):
        order.add_argument(f"--{name}", type=float)
    return parser.parse_args()


def main() -> None:
    from . import hardware
    from .settings import Settings

    words = arguments()
    if words.command:
        manage(words)
        return
    hw, settings = hardware.detect(), Settings.load()
    limits = settings.min_params_b, settings.max_params_b or hw.suggested_max_params_b
    shown = []

    def show() -> None:
        if node.code not in shown:
            shown.append(node.code)
            print(f"Code: {node.code}", flush=True)

    node = Node(hw, lambda: hub.discover(hw, *limits),
                lambda sender, path: print(f"{sender} sent {path}", flush=True), lambda: show(),
                words.port, words.public)
    node.start()
    print(f"{node.me['name']} helps on {', '.join(addresses()) or '127.0.0.1'}, port {node.port}", flush=True)
    show()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        runner.WORKERS.stop()


if __name__ == "__main__":
    main()
