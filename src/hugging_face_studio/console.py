"""The live record of a run: what the smart model thinks, who does what, every prompt, log line and result."""

import html
import json
import time

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QTextBrowser

from . import theme, timing, usage
from .i18n import TEXT, tr

TECHNICAL = {"writing", "tokens", "model", "prompt", "loading", "running", "wants", "log"}
LONG = {"thinking", "plan", "prompt", "error", "answer", "request"}  # can be opened with a click
SHOWN = 350


def person(who: str) -> str:
    """Name of whoever an entry is about."""
    return {"": "", "smart": tr("who_smart"), "here": tr("who_here")}.get(who, who)


def sentence(entry: dict) -> str:
    """One line of plain text for an entry."""
    kind, text = entry["kind"], entry["text"]
    if kind == "tokens":
        try:
            used = json.loads(text)
            line = tr("say_tokens", *(usage.human(used.get(k, 0)) for k in ("input", "cached", "thinking", "output")))
            return line + (f"  ·  ${used['cost']:.3f}" if used.get("cost") else "")
        except (ValueError, TypeError, AttributeError):
            return text
    if kind == "cannot":
        from .preview import why

        try:
            data = json.loads(text)
            return tr("say_cannot", data["title"], why(data))
        except (ValueError, KeyError):
            return text
    if kind == "result":
        name, _, seconds = text.rpartition("|")
        return tr("say_result", name, timing.human(float(seconds or 0)))
    if kind == "finished":
        return tr("say_finished", timing.human(float(text or 0)))
    if kind == "thinking" and "seconds" in entry:
        return tr("say_thought", timing.human(entry["seconds"]))
    if kind == "log":
        return text
    if f"say_{kind}" not in TEXT:
        return text
    return tr(f"say_{kind}", text.strip().split("\n")[0][:160]) if "{}" in tr(f"say_{kind}") else tr(f"say_{kind}")


class Console(QTextBrowser):
    """Shows a journal. Long entries are folded and open with a click; `advanced` adds the technical ones."""

    def __init__(self, advanced: bool):
        super().__init__(openLinks=False)
        self.setObjectName("console")
        self.advanced = advanced
        self.entries: list[dict] = []
        self.open: set[str] = set()
        self.drawn = ""
        self.anchorClicked.connect(self._toggle)
        self.timer = QTimer(self, interval=200, singleShot=True)  # logs may come by the hundred
        self.timer.timeout.connect(self.draw)

    def show_journal(self, entries: list[dict]) -> None:
        if entries is not self.entries:
            self.entries, self.drawn = entries, ""
            self.draw()
        elif not self.timer.isActive():
            self.timer.start()

    def set_advanced(self, on: bool) -> None:
        self.advanced = on
        self.draw()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.draw()

    def _toggle(self, url: QUrl) -> None:
        key = url.toString().removeprefix("#")
        self.open ^= {key}
        self.draw()

    def draw(self) -> None:
        # The run writes from other threads, so work on a copy.
        shown = [e for e in list(self.entries) if self.advanced or e["kind"] not in TECHNICAL][-SHOWN:]
        page = "".join(self._line(e) for e in shown)
        if page == self.drawn:
            return
        self.drawn = page
        bar = self.verticalScrollBar()
        before, at_end = bar.value(), bar.value() >= bar.maximum() - 24
        self.setHtml(f"<body style='color:{theme.TEXT}'>{page or tr('console_empty')}</body>")
        bar.setValue(bar.maximum() if at_end else before)

    def _line(self, entry: dict) -> str:
        kind, text = entry["kind"], entry["text"].strip()
        if entry["who"] == "smart":
            text = text.replace("**", "")
        color = {"thinking": theme.KIND["think"], "asking": theme.KIND["think"], "plan": theme.KIND["think"],
                 "answer": theme.KIND["think"], "result": theme.GREEN, "finished": theme.GREEN, "error": theme.RED,
                 "failed": theme.RED, "lost": theme.AMBER, "moved": theme.AMBER, "retry": theme.AMBER,
                 "download": theme.AMBER, "cannot": theme.AMBER, "waits": theme.HOVER,
                 "request": theme.HOVER, "step": theme.TEXT,
                 "placed": theme.HOVER}.get(kind, theme.MUTED)
        key = f"{entry['time']:.6f}"
        line = html.escape(sentence(entry | {"text": text}))
        folded = kind in LONG and len(text) > 80 or (kind in ("thinking", "plan") and text)
        if folded:
            opened = key in self.open
            line = (f"<a href='#{key}' style='color:{color}; text-decoration:none'>{'▾' if opened else '▸'} {line}"
                    "</a>")
        else:
            line = f"<span style='color:{color}'>{line}</span>"
        who = html.escape(person(entry["who"]))
        stamp = time.strftime("%H:%M:%S", time.localtime(entry["time"]))
        result = (f"<p style='margin:0 0 5px 0'><span style='color:{theme.FAINT}'>{stamp}</span>&nbsp; "
                  f"<b style='color:{theme.MUTED}'>{who}</b>{'&nbsp; ' if who else ''}{line}</p>")
        if folded and key in self.open:
            result += (f"<p style='margin:0 0 9px 26px; color:{theme.MUTED}'>"
                       f"{html.escape(text).replace(chr(10), '<br>')}</p>")
        elif kind == "thinking" and "seconds" not in entry and text:  # thinking right now: show the latest of it
            result += (f"<p style='margin:0 0 9px 26px; color:{theme.MUTED}'><i>…{html.escape(text[-280:])}</i></p>")
        return result
