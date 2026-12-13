"""How many tokens the smart models used. One line per request in usage.jsonl, only on this computer."""

import json
import threading
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass

from . import paths

# What the current request is for; set by whoever asks. {"purpose", "run", "title", "spent"}
context: ContextVar[dict | None] = ContextVar("usage", default=None)
_lock = threading.Lock()

# US dollars per million tokens at Anthropic's list prices: (input, output, cache read). Cache writes cost 1.25x input.
PRICES = {
    "claude-fable-5-2": (8, 40, 0.20), "claude-fable-5-1": (10, 50, 1.0), "claude-fable-5": (10, 50, 1.0),
    "claude-opus-5-5": (4, 20, 0.20), "claude-opus-5": (5, 25, 0.5), "claude-opus-4-8": (5, 25, 0.5),
    "claude-opus-4-7": (5, 25, 0.5), "claude-opus-4-6": (5, 25, 0.5), "claude-sonnet-5-5": (2, 10, 0.10),
    "claude-sonnet-5": (2, 10, 0.2), "claude-sonnet-4-6": (3, 15, 0.3), "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4-5": (1, 5, 0.1),
}


@dataclass
class Entry:
    time: float
    provider: str
    model: str
    input: int = 0  # read for the first time
    cached: int = 0  # read again from the provider's cache, much cheaper
    written: int = 0  # stored in the cache
    output: int = 0
    thinking: int = 0  # part of the output that was spent on thinking
    purpose: str = ""  # plan | look | persona | flow | cover
    run: str = ""
    title: str = ""

    @property
    def total(self) -> int:
        return self.input + self.cached + self.written + self.output

    @property
    def cost(self) -> float | None:
        """Approximate US dollars, or None when the price is not known."""
        price = next((p for name, p in PRICES.items() if self.model == name or self.model.startswith(name + "-20")),
                     None)
        if not price:
            return None
        inward, outward, cache = price
        return (self.input * inward + self.written * inward * 1.25 + self.cached * cache + self.output * outward) / 1e6


def _file():
    return paths.home() / "usage.jsonl"


def record(provider: str, model: str, input: int, output: int, cached: int = 0, written: int = 0,
           thinking: int = 0) -> None:
    about = context.get() or {}
    entry = Entry(time.time(), provider, model, input or 0, cached or 0, written or 0, output or 0, thinking or 0,
                  about.get("purpose", ""), about.get("run", ""), about.get("title", ""))
    if "spent" in about:
        about["spent"].append(entry.total)
    if "entries" in about:
        about["entries"].append(entry)
    with _lock, _file().open("a", encoding="utf-8") as out:
        out.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")


def load() -> list[Entry]:
    found = []
    try:
        for line in _file().read_text(encoding="utf-8").splitlines():
            try:
                found.append(Entry(**json.loads(line)))
            except (ValueError, TypeError):
                continue
    except OSError:
        pass
    return found


def human(tokens: float) -> str:
    if tokens >= 1e6:
        return f"{tokens / 1e6:.2f}M"
    return f"{tokens / 1e3:.1f}K" if tokens >= 1000 else str(round(tokens))
