"""Renting out this computer: a key for every user, what each one used, what it costs, and the credit that is left.

Credit is a number its owner gives; payments happen outside the app. The ledger is a file that only grows, so the
running server and the command line can both write to it without losing anything.
"""

import base64
import hashlib
import ipaddress
import json
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, fields

import psutil

from . import cluster

PREFIX = "hfs1_"
MICRO = 1_000_000  # money is counted in millionths, as whole numbers
_lock = threading.Lock()


@dataclass(frozen=True)
class Prices:
    currency: str = "$"
    hour: float = 0.50  # an hour of computing
    million_io: float = 0.20  # a million disk operations
    gigabyte: float = 0.05  # a gigabyte sent or received
    thousand_tokens: float = 0.0  # a thousand tokens read or written by a language model

    @classmethod
    def load(cls) -> "Prices":
        data = cluster.read_json("prices.json", {})
        try:
            known = {f.name: f.type(data[f.name]) for f in fields(cls) if f.name in data}
            found = cls(**known)
        except (TypeError, ValueError):
            return cls()
        return found if all(v >= 0 for k, v in asdict(found).items() if k != "currency") else cls()

    def save(self) -> None:
        cluster.write_json("prices.json", asdict(self))

    def of(self, seconds: float = 0, io: int = 0, size: int = 0, tokens: int = 0) -> int:
        """Price in millionths."""
        return round(MICRO * (seconds / 3600 * self.hour + io / 1e6 * self.million_io + size / 1e9 * self.gigabyte
                              + tokens / 1000 * self.thousand_tokens))


# --- Users and their keys ---
def users() -> dict[str, dict]:
    """hash of the key -> {id, name, created}"""
    found = cluster.read_json("tenants.json", {})
    return found if isinstance(found, dict) else {}


def add_user(name: str, credit: float) -> str:
    """Returns the key. Only its hash is kept, so it can be shown just this once."""
    token = secrets.token_urlsafe(32)
    user = {"id": secrets.token_hex(6), "name": " ".join(name.split())[:60] or "User", "created": time.time()}
    with _lock:
        cluster.write_json("tenants.json", users() | {hashlib.sha256(token.encode()).hexdigest(): user})
    grant(user["id"], credit)
    return token


def remove_user(user_id: str) -> None:
    """The key stops working. What was used stays in the ledger."""
    with _lock:
        cluster.write_json("tenants.json", {k: u for k, u in users().items() if u["id"] != user_id})


def invitation(host: str, port: int, fingerprint: str, token: str) -> str:
    """Everything another computer needs, in one line to copy."""
    return PREFIX + base64.urlsafe_b64encode(json.dumps([host, port, fingerprint, token]).encode()).decode().rstrip("=")


def read_invitation(text: str) -> tuple[str, int, str, str]:
    plain = re.sub(r"\s", "", text).removeprefix(PREFIX)
    try:
        data = json.loads(base64.urlsafe_b64decode(plain + "=" * (-len(plain) % 4)))
        host, port, fingerprint, token = str(data[0]), int(data[1]), str(data[2]), str(data[3])
    except (ValueError, TypeError, IndexError, KeyError) as e:
        raise ValueError("key") from e
    if not valid_host(host) or not 0 < port < 65536 or not re.fullmatch(r"[0-9a-f]{64}", fingerprint) or not token:
        raise ValueError("key")
    return host, port, fingerprint, token


def valid_host(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(re.fullmatch(r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9-]+)*", host))


# --- The ledger ---
@dataclass
class Account:
    granted: int = 0
    spent: int = 0
    steps: int = 0
    seconds: float = 0.0
    io: int = 0
    io_cost: int = 0
    io_seconds: float = 0.0  # computing time during which disk operations could be counted
    size: int = 0
    tokens: int = 0

    @property
    def left(self) -> int:
        return self.granted - self.spent

    @property
    def iops(self) -> float | None:
        return self.io / self.io_seconds if self.io_seconds else None

    @property
    def per_thousand_tokens(self) -> float | None:
        """What was really paid for a thousand tokens, everything included."""
        return self.token_cost / MICRO / self.tokens * 1000 if self.tokens else None

    token_cost: int = 0  # of the steps that read or wrote tokens


def _write(entry: dict) -> None:
    line = json.dumps({"time": round(time.time(), 1)} | entry) + "\n"
    with _lock, (cluster.folder() / "ledger.jsonl").open("a", encoding="utf-8") as file:
        file.write(line)


def grant(user_id: str, amount: float) -> None:
    """Give credit, or take some back with a negative amount."""
    _write({"user": user_id, "kind": "credit", "amount": round(amount * MICRO)})


def charge_step(user_id: str, task: str, model: str, seconds: float, io: int | None, tokens: int) -> None:
    prices = Prices.load()
    _write({"user": user_id, "kind": "step", "task": task, "model": model, "seconds": round(seconds, 2), "io": io,
            "tokens": tokens, "io_cost": prices.of(io=io or 0),
            "cost": prices.of(seconds=seconds, io=io or 0, tokens=tokens)})


def charge_traffic(user_id: str, size: int) -> None:
    if size:
        _write({"user": user_id, "kind": "traffic", "bytes": size, "cost": Prices.load().of(size=size)})


class Ledger:
    """Sums of the ledger. Reads only what was added since the last look."""

    def __init__(self):
        self.accounts: dict[str, Account] = {}
        self.read_to = 0
        self._reading = threading.Lock()

    def all(self) -> dict[str, Account]:
        with self._reading:
            file = cluster.folder() / "ledger.jsonl"
            size = file.stat().st_size if file.is_file() else 0
            if size < self.read_to:  # somebody put another file there
                self.accounts, self.read_to = {}, 0
            if size > self.read_to:
                with file.open("rb") as f:
                    f.seek(self.read_to)
                    new = f.read()
                new = new[: new.rfind(b"\n") + 1]  # a line may be half written
                self.read_to += len(new)
                for line in new.splitlines():
                    try:
                        self._add(json.loads(line))
                    except (ValueError, KeyError, TypeError):
                        continue
            return self.accounts

    def of(self, user_id: str) -> Account:
        return self.all().get(user_id) or Account()

    def _add(self, entry: dict) -> None:
        account = self.accounts.setdefault(str(entry["user"]), Account())
        if entry["kind"] == "credit":
            account.granted += int(entry["amount"])
            return
        account.spent += int(entry["cost"])
        if entry["kind"] == "traffic":
            account.size += int(entry["bytes"])
            return
        account.steps += 1
        account.seconds += entry["seconds"]
        account.tokens += entry["tokens"]
        if entry["tokens"]:
            account.token_cost += entry["cost"]
        if entry["io"] is not None:
            account.io += entry["io"]
            account.io_cost += entry["io_cost"]
            account.io_seconds += entry["seconds"]


# --- Measuring ---
def disk_operations(pid: int) -> int | None:
    """Reads and writes of a process and its children so far. macOS does not tell."""
    try:
        process = psutil.Process(pid)
        family = [process, *process.children(recursive=True)]
        counts = [p.io_counters() for p in family]
    except (AttributeError, psutil.Error, OSError):
        return None
    return sum(c.read_count + c.write_count for c in counts)


class Meter:
    """Follows one step: how long the model worked and how often it used the disk."""

    def __init__(self):
        self.began = self.seconds = 0.0
        self.before: int | None = None
        self.io: int | None = None
        self.pid = 0

    def start(self, pid: int) -> None:
        self.pid, self.began, self.before = pid, time.monotonic(), disk_operations(pid)

    def stop(self) -> None:
        if self.began:
            self.look()
            self.began = 0.0

    def look(self) -> None:
        if not (began := self.began):
            return
        self.seconds = time.monotonic() - began
        now = disk_operations(self.pid)
        if now is not None and self.before is not None:
            self.io = max(self.io or 0, now - self.before)

    def cost(self, prices: Prices) -> int:
        """What has come together so far."""
        if self.began:
            self.look()
        return prices.of(seconds=self.seconds, io=self.io or 0)


def money(micro: float, currency: str = "") -> str:
    value = micro / MICRO
    digits = 2 if abs(value) >= 1 or not micro else 4
    return f"{value:.{digits}f} {currency or Prices.load().currency}"
