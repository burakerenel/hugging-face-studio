"""Token usage, the computer's live state, and the knowledge base."""

import time
from collections import defaultdict
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidgetItem,
    QWidget,
)

from . import knowledge, monitor, theme, usage
from .i18n import tr
from .live import Bars, Cores, Spark
from .widgets import Card, Page, Segments, background, button, clear, column, label, row, scroll, table

MARGINS = (30, 24, 30, 20)


class Tile(Card):
    def __init__(self, name: str):
        self.value, self.note = label("0", "big", wrap=False), label(name="small")
        super().__init__(column(label(name, "muted", wrap=False), self.value, self.note, margins=(16, 12, 16, 12),
                                spacing=3))

    def show_value(self, value: str, note: str = "") -> None:
        self.value.setText(value)
        self.note.setText(note)


class UsagePage(Page):
    PERIODS = ("today", "week", "month", "everything")

    def __init__(self, window):
        super().__init__(window)
        self.entries: list[usage.Entry] = []
        self.period = "week"
        self.periods = Segments([(p, tr(f"period_{p}")) for p in self.PERIODS], self.period)
        self.periods.changed.connect(self._period)
        self.model, self.purpose, self.split = QComboBox(), QComboBox(), QComboBox()
        self.search = QLineEdit(placeholderText=tr("search_runs"), clearButtonEnabled=True)
        for key in ("run", "model", "purpose", "request"):
            self.split.addItem(tr(f"by_{key}"), key)
        for box in (self.model, self.purpose, self.split):
            box.currentIndexChanged.connect(lambda _: self.show_filtered())
        self.search.textChanged.connect(lambda _: self.show_filtered())
        self.tiles = {k: Tile(tr(f"tile_{k}")) for k in ("total", "input", "cached", "output", "cost")}
        self.chart = Bars({"input": tr("tile_input"), "cached": tr("tile_cached"), "output": tr("tile_output")},
                          usage.human)
        self.table = table(tr("col_name"), tr("col_requests"), tr("tile_input"), tr("tile_cached"), tr("tile_output"),
                           tr("tile_total"), tr("tile_cost"), stretch=0)
        self.table.setMinimumHeight(240)
        body = QWidget()
        body.setLayout(column(
            label(tr("usage"), "h1"), label(tr("usage_intro"), "muted"),
            row(self.periods, 1, self.model, self.purpose, (self.search, 1)),
            row(*((t, 1) for t in self.tiles.values()), spacing=12),
            Card(column(label(tr("per_day"), "h3"), self.chart, margins=(16, 14, 16, 10))),
            row(label(tr("details"), "h3"), 1, self.split), (self.table, 1), spacing=14, margins=MARGINS,
        ))
        self.setLayout(column(scroll(body)))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.reload()

    def _period(self, name: str) -> None:
        self.period = name
        self.show_filtered()

    def reload(self) -> None:
        self.entries = usage.load()
        for box, values, every in (
            (self.model, sorted({e.model for e in self.entries}), tr("all_models")),
            (self.purpose, sorted({e.purpose for e in self.entries if e.purpose}), tr("all_purposes")),
        ):
            chosen = box.currentData()
            box.blockSignals(True)
            box.clear()
            box.addItem(every, "")
            for value in values:
                box.addItem(tr(f"purpose_{value}") if box is self.purpose else value, value)
            box.setCurrentIndex(max(0, box.findData(chosen)))
            box.blockSignals(False)
        self.show_filtered()

    def show_filtered(self) -> None:
        today = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
        since = {"today": today, "week": today - 6 * 86400, "month": today - 29 * 86400, "everything": 0}[self.period]
        words = self.search.text().lower()
        found = [e for e in self.entries if e.time >= since
                 and (not self.model.currentData() or e.model == self.model.currentData())
                 and (not self.purpose.currentData() or e.purpose == self.purpose.currentData())
                 and words in f"{e.title} {e.model}".lower()]
        inward, cached = sum(e.input + e.written for e in found), sum(e.cached for e in found)
        outward = sum(e.output for e in found)
        self.tiles["total"].show_value(usage.human(inward + cached + outward), tr("requests", len(found)))
        self.tiles["input"].show_value(usage.human(inward), tr("note_input"))
        self.tiles["cached"].show_value(usage.human(cached), tr("note_cached"))
        self.tiles["output"].show_value(usage.human(outward), tr("note_output"))
        costs = [e.cost for e in found]
        known = [c for c in costs if c is not None]
        self.tiles["cost"].show_value(_money(sum(known)) if known else "–",
                                      tr("note_cost") if len(known) == len(costs) else tr("note_cost_part"))
        self._chart(found, since, today)
        self._table(found)

    def _chart(self, found, since: float, today: float) -> None:
        slots: dict[str, dict[str, float]] = {}
        if self.period == "today":
            names = [f"{h:02d}:00" for h in range(time.localtime().tm_hour + 1)]
            form = "%H:00"
        else:
            first = since or min((e.time for e in found), default=today)
            count = min(120, int((today - first) // 86400) + 2) if not since else round((today - since) / 86400) + 1
            names = list(dict.fromkeys(time.strftime("%d.%m", time.localtime(today + 43200 - 86400 * i))
                                       for i in range(max(1, count) - 1, -1, -1)))
            form = "%d.%m"
        for name in names:
            slots[name] = {"input": 0, "cached": 0, "output": 0}
        for e in found:
            if slot := slots.get(time.strftime(form, time.localtime(e.time))):
                slot["input"] += e.input + e.written
                slot["cached"] += e.cached
                slot["output"] += e.output
        self.chart.show_days(list(slots.items()))

    def _table(self, found) -> None:
        split, groups = self.split.currentData(), defaultdict(list)
        for i, e in enumerate(found):
            key = {"run": e.run or e.title or e.purpose, "model": e.model, "purpose": e.purpose, "request": i}[split]
            groups[key].append(e)
        lines = sorted(groups.values(), key=lambda g: -max(e.time for e in g))[:400]
        self.table.setRowCount(len(lines))
        for place, group in enumerate(lines):
            last = max(group, key=lambda e: e.time)
            when = time.strftime("%d.%m %H:%M", time.localtime(last.time))
            purpose = tr(f"purpose_{last.purpose}") if last.purpose else "–"
            name = {"run": f"{last.title or purpose}   ·   {when}", "model": last.model, "purpose": purpose,
                    "request": f"{when}   ·   {purpose}   ·   {last.title}   ·   {last.model}"}[split]
            costs = [e.cost for e in group]
            cells = (name, str(len(group)), usage.human(sum(e.input + e.written for e in group)),
                     usage.human(sum(e.cached for e in group)), usage.human(sum(e.output for e in group)),
                     usage.human(sum(e.total for e in group)), _money(sum(costs)) if None not in costs else "–")
            for column_, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if column_:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(last.model if not column_ else "")
                self.table.setItem(place, column_, item)


def _money(value: float) -> str:
    return f"${value:.2f}" if value >= 0.1 else f"${value:.3f}"


class SystemPage(Page):
    """Graphics card, processor and memory: what is built in and what it is doing right now."""

    def __init__(self, window):
        super().__init__(window)
        self.now, self.facts = {}, {}
        cards = []
        for i, name in enumerate(("gpu", "cpu", "ram")):
            now, facts = label(name="small"), QWidget()
            facts.setLayout(column(spacing=5))
            spark = Spark(window.history, name, theme.SERIES[(1, 0, 2)[i]], "", small=False)
            value = label("–", "big", wrap=False)
            self.now[name], self.facts[name] = (value, spark, now), facts
            items = [row(label(tr(f"sys_{name}"), "h2"), 1, value), spark, now]
            if name == "cpu":
                self.cores = Cores()
                items += [label(tr("per_core"), "small"), self.cores]
            cards.append(Card(column(*items, facts, 1, margins=(18, 16, 18, 16), spacing=10)))
        small = []
        for name in ("disk", "system"):
            facts = QWidget()
            facts.setLayout(column(spacing=5))
            self.facts[name] = facts
            small.append(Card(column(label(tr(f"sys_{name}"), "h2"), facts, 1, margins=(18, 16, 18, 16))))
        self.flow = label(name="muted")
        small[0].layout().insertWidget(2, self.flow)
        body = QWidget()
        body.setLayout(column(label(tr("system"), "h1"), label(tr("system_intro"), "muted"),
                              row(*((c, 1) for c in cards), spacing=14), row(*((c, 1) for c in small), spacing=14), 1,
                              spacing=14, margins=MARGINS))
        self.setLayout(column(scroll(body)))
        background(self, lambda: monitor.facts(window.hw), self._facts)

    def _facts(self, facts) -> None:
        for name, values in facts.items():
            layout = self.facts[name].layout()
            clear(layout)
            for key, value in values:
                layout.addLayout(row(label(tr(key), "muted", wrap=False), 1, label(value, wrap=False)))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self.refresh)

    def refresh(self) -> None:
        if not self.isVisible():
            return
        last = self.window_.history.last
        notes = {
            "gpu": tr("gpu_now", last.gpu_memory) if last.gpu_memory is not None else "",
            "cpu": "", "ram": tr("ram_now", last.ram_used, last.swap, last.models),
        }
        if last.gpu_heat is not None:
            notes["gpu"] += f"  ·  {last.gpu_heat:.0f} °C"
        for name, (value, spark, note) in self.now.items():
            number = getattr(last, name)
            value.setText(tr("no_measure") if number is None else f"{number:.0f}%")
            note.setText(notes[name])
            note.setVisible(bool(notes[name]))
            spark.refresh()
        self.cores.show_values(last.cores)
        self.flow.setText(tr("disk_now", last.read, last.written, last.down))


class KnowledgePage(Page):
    """Who the user is, rules that always apply and reference texts. One base per organization or job."""

    def __init__(self, window):
        super().__init__(window)
        self.base: knowledge.Base | None = None
        self.choice = QComboBox()
        self.choice.setMinimumWidth(240)
        self.choice.activated.connect(lambda: self.open(knowledge.load(self.choice.currentData())))
        new = button(tr("new_base"), "plus")
        new.clicked.connect(self.create)
        self.use = QCheckBox(tr("base_use"))
        self.use.toggled.connect(self._use)
        self.remove = button(icon="trash", name="ghost", tip=tr("delete"))
        self.remove.clicked.connect(self._delete)

        self.name = QLineEdit(placeholderText=tr("base_name"))
        self.about = QPlainTextEdit(placeholderText=tr("base_about_hint"))
        self.rules = QPlainTextEdit(placeholderText=tr("base_rules_hint"))
        for box in (self.about, self.rules):
            box.setMinimumHeight(150)
        self.saver = QTimer(self, interval=600, singleShot=True)
        self.saver.timeout.connect(self.save)
        for signal in (self.name.textEdited, self.about.textChanged, self.rules.textChanged):
            signal.connect(lambda *_: self.saver.start())
        self.size = label(name="small")
        files = button(tr("add_files"), "attach")
        files.clicked.connect(self.add_files)
        write = button(tr("add_note"), "text")
        write.clicked.connect(self.add_note)
        self.message = label(name="muted")
        self.notes = column(spacing=8)
        self.form = QWidget()
        self.form.setLayout(column(
            row(self.name, self.use, self.remove, 1, self.size),
            row((column(label(tr("base_about"), "h3"), self.about), 1),
                (column(label(tr("base_rules"), "h3"), self.rules), 1), spacing=14),
            row((label(tr("base_notes"), "h3"), 1), write, files), self.message, self.notes, spacing=14,
        ))
        self.empty = Card(column(label(tr("base_empty"), "h2"), label(tr("base_empty_text"), "muted"),
                                 margins=(24, 22, 24, 22)))
        body = QWidget()
        body.setLayout(column(
            row((column(label(tr("knowledge"), "h1"), label(tr("knowledge_intro"), "muted"), spacing=4), 1),
                self.choice, new), self.empty, self.form, 1, spacing=16, margins=MARGINS,
        ))
        self.setLayout(column(scroll(body)))
        self.reload(window.settings.knowledge)

    def reload(self, chosen: str = "") -> None:
        bases = knowledge.load_all()
        self.choice.clear()
        for base in bases:
            self.choice.addItem(base.name or tr("new_base"), base.id)
        self.choice.setVisible(len(bases) > 1)
        self.empty.setVisible(not bases)
        self.form.setVisible(bool(bases))
        if bases:
            current = next((b for b in bases if b.id == chosen), bases[0])
            self.choice.setCurrentIndex(self.choice.findData(current.id))
            self.open(current)
        else:
            self.base = None

    def open(self, base: knowledge.Base | None) -> None:
        if self.saver.isActive():
            self.save()
        self.saver.stop()
        self.base = None  # filling in the form is not an edit
        if not base:
            return
        self.name.setText(base.name)
        self.about.setPlainText(base.about)
        self.rules.setPlainText(base.rules)
        self.use.blockSignals(True)
        self.use.setChecked(self.window_.settings.knowledge == base.id)
        self.use.blockSignals(False)
        self.saver.stop()
        self.base = base
        self._show_notes()

    def _show_notes(self) -> None:
        clear(self.notes)
        for note in self.base.notes:
            on = QCheckBox(note.title, checked=note.on)
            on.toggled.connect(lambda value, n=note: self._switch(n, value))
            remove = button(icon="trash", name="ghost", tip=tr("delete"))
            remove.clicked.connect(lambda _=False, n=note: self._drop(n))
            card = Card(row(on, (label(" ".join(note.text[:150].split()), "small"), 1),
                            label(tr("characters", len(note.text)), "badge", wrap=False), remove,
                            margins=(14, 8, 8, 8), spacing=12))
            self.notes.addWidget(card)
        self.size.setText(tr("base_size", usage.human(self.base.size)))

    def save(self) -> None:
        if not self.base:
            return
        base = self.base
        base.name, base.about, base.rules = (self.name.text().strip(), self.about.toPlainText().strip(),
                                             self.rules.toPlainText().strip())
        base.save()
        self.choice.setItemText(self.choice.findData(base.id), base.name or tr("new_base"))
        self.size.setText(tr("base_size", usage.human(base.size)))
        self.window_.create_page.show_knowledge()

    def create(self) -> None:
        if self.saver.isActive():
            self.saver.stop()
            self.save()
        base = knowledge.create(tr("new_base"))
        base.save()
        self.window_.settings.knowledge = base.id
        self.window_.settings.save()
        self.reload(base.id)
        self.window_.create_page.show_knowledge()
        self.name.setFocus()
        self.name.selectAll()

    def _use(self, on: bool) -> None:
        if self.base:
            self.window_.settings.knowledge = self.base.id if on else ""
            self.window_.settings.save()
            self.window_.create_page.show_knowledge()

    def _delete(self) -> None:
        question = tr("base_delete", self.base.name)
        if QMessageBox.question(self, "Hugging Face Studio", question) != QMessageBox.StandardButton.Yes:
            return
        self.saver.stop()
        knowledge.delete(self.base)
        if self.window_.settings.knowledge == self.base.id:
            self.window_.settings.knowledge = ""
            self.window_.settings.save()
        self.base = None
        self.reload()
        self.window_.create_page.show_knowledge()

    def _switch(self, note: knowledge.Note, on: bool) -> None:
        note.on = on
        self.save()

    def _drop(self, note: knowledge.Note) -> None:
        self.base.notes.remove(note)
        self.save()
        self._show_notes()

    def add_note(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getMultiLineText(self, tr("add_note"), tr("note_hint"))
        if ok and text.strip():
            self.base.notes.append(knowledge.Note(text.strip().splitlines()[0][:50], text.strip()[:knowledge.LIMIT]))
            self.save()
            self._show_notes()

    def add_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, tr("add_files"), "",
                                                f"{tr('files_filter')} (*.txt *.md *.pdf *.csv *.tsv *.xlsx *.srt)")
        problems = []
        for name in names:
            try:
                self.base.notes.append(knowledge.read_file(Path(name)))
            except (OSError, ValueError) as e:
                problems.append(str(e))
        self.message.setText("\n".join(problems))
        if names:
            self.save()
            self._show_notes()

