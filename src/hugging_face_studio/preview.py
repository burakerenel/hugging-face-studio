"""The plan before it starts: which computer does what, how long it takes, and why one cannot."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QWidget

from . import peers, theme, timing
from .i18n import tr
from .widgets import Card, button, clear, column, label, plain, row


def why(problem: dict) -> str:
    """The reason a computer cannot run a model, in plain words."""
    if problem.get("why") == "memory":
        return tr("why_memory", problem["needs"], problem["has"])
    return tr("why_unknown")


class PlanPreview(Card):
    """Emits started(choices) or stopped(). `propose` works the plan out again after a change."""

    started = Signal(object)
    stopped = Signal()

    def __init__(self, ask: bool):
        super().__init__()
        self.lines, self.sum = QWidget(), label(name="muted")
        self.lines.setLayout(column(spacing=10))
        self.always = QCheckBox(tr("preview_always"), checked=ask)
        stop, go = button(tr("cancel"), name="ghost"), button(tr("preview_go"), "play", "primary", color="white")
        stop.clicked.connect(self.stopped)
        go.clicked.connect(lambda: self.started.emit(self.picks()))
        self.setLayout(column(
            label(tr("preview_head"), "h2"), label(tr("preview_hint"), "muted"), self.lines,
            row(self.always, (self.sum, 1), stop, go, spacing=14), margins=(18, 16, 18, 14), spacing=10))
        self.choices: dict[str, QComboBox] = {}
        self.draft: dict | None = None
        self.propose = None
        self.hide()

    def picks(self) -> dict[str, str]:
        return {step: box.currentData() for step, box in self.choices.items()}

    def show_draft(self, draft: dict | None, propose=None) -> None:
        if draft is self.draft:
            return
        self.draft, self.propose = draft, propose
        self.setVisible(bool(draft))
        if draft:
            self._fill(draft)

    def _again(self) -> None:
        self._fill(self.propose(self.picks()))

    def _fill(self, plan: dict) -> None:
        clear(self.lines.layout())
        self.choices = {}
        for number, step in enumerate(plan["steps"], 1):
            mark = label(wrap=False)
            mark.setPixmap(theme.pixmap(step["kind"], theme.KIND.get(step["kind"], theme.MUTED), 20))
            chosen = next(o for o in step["options"] if o["id"] == step["place"])
            title = plain(f"{number}. {step['title']}", "h3")
            about = plain(step["model_id"].split("/")[-1] or tr("tool"), "small")
            facts = [timing.human(chosen["seconds"])]
            if chosen["missing_gb"] > 0.05:
                facts.append(tr("preview_download", chosen["missing_gb"]))
            if chosen["price"] is not None:
                facts.append(f"≈ {chosen['price']:.3f} {plan['currency']}")
            if step["model_id"] and len(step["options"]) > 1:
                where = self.choices[step["id"]] = QComboBox()
                for option in step["options"]:
                    name = option["name"] + (f"  –  {why(option['problem'])}" if option["problem"] else "")
                    where.addItem(theme.icon("system", theme.MUTED), name, option["id"])
                    where.model().item(where.count() - 1).setEnabled(not option["problem"])
                where.setCurrentIndex(where.findData(step["place"]))
                where.activated.connect(self._again)
                where.setMinimumWidth(230)
            else:
                where = plain(chosen["name"], "muted", wrap=False)
            others = [f"{o['name']}: {why(o['problem'])}" for o in step["options"] if o["problem"]]
            parts = [title, about]
            if others:
                note = plain("  ·  ".join(others), "small")
                note.setStyleSheet(f"color: {theme.AMBER}")
                parts.append(note)
            self.lines.layout().addLayout(row(
                mark, (column(*parts, spacing=2), 1), label("→", "muted", False), where,
                plain("  ·  ".join(facts), "muted", wrap=False), spacing=12))
        done = {s["place"] for s in plan["steps"] if s["model_id"]}
        text = tr("preview_sum", timing.human(plan["seconds"]))
        if done == {peers.HERE}:
            text += f"  ·  {tr('preview_here')}"
        if plan["price"]:
            text += f"  ·  ≈ {plan['price']:.3f} {plan['currency']}"
        self.sum.setText(text)
