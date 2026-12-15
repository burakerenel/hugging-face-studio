"""Main window: side menu, pages and the queue of runs."""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import psutil
from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPixmap,
    QPixmapCache,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QWidget,
)

from . import (
    __version__,
    atlas,
    auth,
    brands,
    categories,
    cluster,
    datasets,
    dictation,
    experience,
    favorites,
    hardware,
    hub,
    identity,
    knowledge,
    media,
    notify,
    peers,
    personas,
    pipelines,
    planner,
    recorder,
    redo,
    runner,
    runs,
    theme,
    timing,
    update,
    usage,
)
from . import store as model_store
from .bridge import Bridge
from .computers import ComputersPage
from .console import Console, sentence
from .explore import TYPICAL, ExplorePage, FlowCard, all_flows, estimate
from .flowpicker import FlowPicker, ModelPicker, PlacePicker, job_name
from .hubpage import HubPage, LuckyDialog, tag_name
from .i18n import pick, set_language, tr
from .insight import KnowledgePage, SystemPage, UsagePage
from .live import Backdrop, History, Sampler, Spark, Toast, fade_from, logo
from .monitor import rate
from .preferences import SettingsPage, StoragePage
from .preview import PlanPreview
from .providers import PROVIDERS, MissingCredentials, UsageLimit, connect
from .recipes import RECIPES, Recipe
from .schema import KINDS, MODEL_TASKS, TASKS, Candidate, Output, Plan
from .seriespage import SeriesPage
from .settings import Settings, get_key
from .widgets import (
    Board,
    Card,
    Ghost,
    Grid,
    Job,
    Page,
    Pipeline,
    Player,
    ResultView,
    Segments,
    background,
    button,
    clear,
    column,
    label,
    pretty,
    row,
    scroll,
    table,
    thumbnail,
)

MARGINS = (30, 24, 30, 20)
ADVANCED = ("models", "storage", "usage", "system")  # hidden in the simple view
SECTIONS = (("create", "explore", "series", "hub", "runs"), ("personas", "knowledge", "datasets"),
            ("models", "storage", "usage", "system", "computers"), ("settings", "help"))


def shown(candidate: Candidate) -> str:
    """The model's name, with the quantization this machine uses, if any."""
    return tr("quantized", candidate.model_id, candidate.level) if candidate.quant else candidate.model_id


class CreatePage(Page):
    def __init__(self, window: "Window"):
        super().__init__(window)
        self.setAcceptDrops(True)
        self.files: list[Path] = []
        self.recorder, self.transcribing = recorder.Recorder(), False
        self.flow = FlowPicker()
        self.place = PlacePicker()
        self.models = ModelPicker(window)
        settings = window.settings

        self.subtitle = label(name="muted")
        self.prompt = QPlainTextEdit(placeholderText=tr("placeholder"))
        self.prompt.setObjectName("prompt")
        self.prompt.setFixedHeight(92)
        self.prompt.setTabChangesFocus(True)
        self.prompt.textChanged.connect(self._typed)
        self.prompt.setAcceptDrops(False)  # files dropped on the text belong to the page, which attaches them
        self.attached = QHBoxLayout()
        self.attached.setSpacing(8)
        attach = button(icon="attach", name="ghost", tip=tr("attach"))
        attach.clicked.connect(lambda: self.choose_file(""))
        self.mic = button(icon="mic", name="ghost", tip=tr("dictate"))
        self.mic.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # what is spoken goes to the field with the focus
        self.mic.clicked.connect(self.dictate)
        self.model = QComboBox(toolTip=tr("pick_model"))
        self.model.setObjectName("pill")
        self.model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.model.activated.connect(self._pick_model)
        self.know = QComboBox(toolTip=tr("pick_knowledge"))
        self.know.setObjectName("pill")
        self.know.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.know.activated.connect(self._pick_knowledge)
        self.speed = Segments([(s, tr(s)) for s in pipelines.SPEEDS], settings.speed,
                              {s: tr(f"{s}_tip") for s in pipelines.SPEEDS})
        self.speed.changed.connect(self.set_speed)
        self.go = button(tr("start"), "play", "primary", color="white")
        self.go.clicked.connect(self.start)
        luck = button(tr("lucky"), "dice", tip=tr("lucky_tip"))
        luck.clicked.connect(lambda: self.window_.feel_lucky())
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self, activated=self.start)
        self.flow.changed.connect(self._flow_picked)
        hero = Card(column(self.prompt, self.attached, row((self.flow, 1), self.models, self.know, self.place),
                           row(attach, self.mic, self.model, 1, self.speed, self.go),
                           margins=(18, 16, 14, 14)), name="hero")
        self.note = label(name="muted")
        self.note.setOpenExternalLinks(True)
        self.note.hide()
        stage = Backdrop()
        head = label(tr("headline"), "h0")
        stage.setLayout(column(row((head, 1), luck), self.subtitle, hero, self.note, spacing=10,
                               margins=(30, 24, 30, 24)))

        self.recent = QWidget()
        self.recent.setLayout(row(spacing=12))
        self.recent_head = label(tr("recent"), "h2")
        every = button(tr("see_all"), "explore", "ghost")
        every.clicked.connect(lambda: self.window_.go("explore"))
        own = button(tr("new_flow"), "plus", "ghost")
        own.clicked.connect(lambda: self.window_.explore_page.write(None))
        self.group = ""
        self.groups = Segments([("", tr("every_area")), *((g, tr(f"area_{g}")) for g in categories.GROUPS)], "",
                               style="tag")
        self.groups.changed.connect(self._pick_group)
        self.grid = Grid(248, 318)
        body = QWidget()
        body.setLayout(column(
            stage, row(label(tr("try_these"), "h2", wrap=False), 1, own, every), row(self.groups, 1), self.grid,
            self.recent_head, self.recent, 1, spacing=16, margins=(24, 20, 24, 20),
        ))
        self.setLayout(column(scroll(body)))
        self.ticker = QTimer(self, interval=200)
        self.ticker.timeout.connect(self._listening)
        self.hint = 0
        self.hints = QTimer(self, interval=4500)
        self.hints.timeout.connect(self._next_hint)
        self.hints.start()
        self.show_models()
        self.show_knowledge()
        self.refresh()

    def _next_hint(self) -> None:
        """The empty prompt keeps suggesting something else."""
        if self.isVisible() and not self.prompt.toPlainText():
            self.hint += 1
            self.prompt.setPlaceholderText(pick(RECIPES[self.hint * 7 % len(RECIPES)].prompt))

    def refresh(self) -> None:
        window = self.window_
        self.subtitle.setText(tr("sub", window.settings.model))
        flows = all_flows()
        if window.candidates:
            flows.sort(key=lambda f: 0 if f.source else
                       1 + (estimate(f.tasks, window.standard, window.hw)[1] > 0.05))
        flows = [f for f in flows if not self.group or any(categories.GROUP_OF[c] == self.group for c in f.categories)]
        self.grid.set_items([FlowCard(window, f) for f in flows])
        self.show_recent()

    def _pick_group(self, group: str) -> None:
        self.group = group
        self.refresh()

    def show_recent(self) -> None:
        clear(self.recent.layout())
        done = [r for r in self.window_.runs if r.state == "done" and r.result][:7]
        self.recent.setVisible(bool(done))
        self.recent_head.setVisible(bool(done))
        for run in done:
            picture = thumbnail(run.result, QSize(132, 84), "runs")
            name = label(picture.fontMetrics().elidedText(run.title, Qt.TextElideMode.ElideRight, 130), "small", False)
            card = Card(column(picture, name, margins=(8, 8, 8, 8), spacing=5), clickable=True)
            card.setToolTip(run.title)
            card.clicked.connect(lambda r=run: self.window_.show_run(r))
            self.recent.layout().addWidget(card)
        self.recent.layout().addStretch()

    # --- Smart model and knowledge, chosen without leaving this page ---
    def show_models(self) -> None:
        settings, known = self.window_.settings, self.window_.smart_models
        self.model.clear()
        for provider, info in PROVIDERS.items():
            names = list(known.get(provider, []))
            if provider == settings.provider and settings.model not in names:
                names.insert(0, settings.model)
            if not names or provider not in self.window_.linked:
                continue
            for name in names:
                self.model.addItem(theme.icon("think", theme.KIND["think"]), name, (provider, name))
                self.model.setItemData(self.model.count() - 1, info.name, Qt.ItemDataRole.ToolTipRole)
            self.model.insertSeparator(self.model.count())
        self.model.addItem(theme.icon("plus"), tr("connect_more"), None)
        self.model.setCurrentIndex(max(0, next((i for i in range(self.model.count()) if self.model.itemData(i)
                                                == (settings.provider, settings.model)), self.model.count() - 1)))

    def _pick_model(self) -> None:
        chosen = self.model.currentData()
        if not chosen:
            self.show_models()
            self.window_.go("settings")
            return
        self.window_.choose_model(*chosen)

    def show_knowledge(self) -> None:
        self.know.clear()
        self.know.addItem(theme.icon("knowledge"), tr("no_knowledge"), "")
        for base in knowledge.load_all():
            self.know.addItem(theme.icon("knowledge", theme.KIND["image"]), base.name or tr("new_base"), base.id)
        self.know.insertSeparator(self.know.count())
        self.know.addItem(theme.icon("plus"), tr("edit_knowledge"), None)
        self.know.setCurrentIndex(max(0, self.know.findData(self.window_.settings.knowledge)))

    def _pick_knowledge(self) -> None:
        chosen = self.know.currentData()
        if chosen is None:
            self.show_knowledge()
            self.window_.go("knowledge")
            return
        self.window_.settings.knowledge = chosen
        self.window_.settings.save()
        page = self.window_.pages["knowledge"]
        page.reload(page.base.id if page.base else chosen)

    def use(self, recipe: Recipe, start: bool) -> None:
        self.flow.choose(recipe, picked=False)
        self.prompt.setPlainText(pick(recipe.prompt))
        self.set_files([f for f in self.files if media.kind_of(f) == recipe.needs])
        if recipe.needs and not self.files and not self.choose_file(recipe.needs):
            return
        if start:
            self.start()
        else:
            self.prompt.setFocus()

    def _flow_picked(self) -> None:
        """A flow chosen from the menu brings an example along when nothing is written yet."""
        flow = self.flow.flow
        if flow and self.flow.picked:
            if not self.prompt.toPlainText().strip():
                self.prompt.setPlainText(flow.request if isinstance(flow, favorites.Favorite) else pick(flow.prompt))
                self.prompt.selectAll()
            self.prompt.setFocus()

    def _typed(self) -> None:
        """The flow of a card belongs to its text: when that is gone, the flow is too."""
        if self.flow.flow and not self.flow.picked and not self.prompt.toPlainText().strip():
            self.flow.choose(None)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.place.reload()

    def set_speed(self, speed: str) -> None:
        self.window_.settings.speed = speed
        self.window_.settings.save()

    def choose_file(self, kind: str) -> bool:
        suffixes = KINDS[kind] if kind else set().union(*KINDS.values())
        if kind == "audio":
            suffixes = suffixes | KINDS["video"]
        pattern = " ".join(f"*{s}" for s in sorted(suffixes))
        names, _ = QFileDialog.getOpenFileNames(self, tr("pick_file"), "", f"{tr('files_filter')} ({pattern})")
        self.add_files([Path(n) for n in names])
        return bool(names)

    def add_files(self, paths: list[Path]) -> None:
        for path in paths:
            if path.suffix.lower() in (".heic", ".heif"):
                try:
                    converted = Path(tempfile.mkdtemp(prefix="studio-")) / f"{path.stem}.jpg"
                    media.open_image(path).save(converted, quality=95)
                    path = converted
                except (OSError, ValueError) as e:
                    self.window_.notify(str(e))
                    continue
            if not media.kind_of(path):
                self.window_.notify(tr("wrong_file", path.name))
            elif path not in self.files:
                self.files.append(path)
        self.set_files(self.files)

    def set_files(self, files: list[Path]) -> None:
        self.files = files
        clear(self.attached)
        for path in files:
            kind = media.kind_of(path)
            picture = thumbnail(Output("", "", kind, path, previews=[path] if kind == "image" else []), QSize(40, 40))
            remove = button(icon="close", name="ghost", tip=tr("delete"))
            remove.clicked.connect(lambda _=False, p=path: self.set_files([f for f in self.files if f != p]))
            self.attached.addWidget(Card(row(picture, label(path.name[:28], wrap=False), remove, margins=(6, 4, 4, 4))))
        if files:
            self.attached.addStretch()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.add_files([Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()])

    def start(self) -> None:
        request = self.prompt.toPlainText().strip()
        if not request:
            self.prompt.setFocus()
            return
        flow = self.flow.flow
        if flow and flow.needs and not self.files and not self.choose_file(flow.needs):
            return
        if flow and not self.flow.picked and request != pick(flow.prompt).strip():
            flow = None  # the text of the card was changed into something else
        if self.window_.launch(request, self.files, steps=flow.tasks if flow else (), target=self.place.currentData(),
                               flow=flow.steps if isinstance(flow, favorites.Favorite) else (),
                               models=self.models.picked):
            self.flow.choose(None)
            self.models.choose({})
            self.prompt.clear()
            self.set_files([])

    # --- Dictation ---
    def dictate(self) -> None:
        """The system's own dictation is quicker and better than a small model; that one is only for Linux."""
        if sys.platform in ("darwin", "win32"):
            self.window_.activateWindow()
            self.prompt.setFocus()
            self.prompt.moveCursor(QTextCursor.MoveOperation.End)
            QTimer.singleShot(60, self, self._system_dictation)  # once the field really has the focus
        else:
            self._record()

    def _system_dictation(self) -> None:
        self.say(tr("dictate_mac" if sys.platform == "darwin" else "dictate_windows") if dictation.start()
                 else tr("dictate_none"))

    def _record(self) -> None:
        if self.recorder.recording:
            self.ticker.stop()
            self.mic.setIcon(theme.icon("mic"))
            path = Path(tempfile.mkdtemp(prefix="studio-")) / "speech.wav"
            self._transcribe(path) if self.recorder.stop(path) else self.say(tr("no_sound"))
            return
        if self.window_.busy or self.transcribing:
            self.say(tr("busy_mic"))
            return
        try:
            self.recorder.start()
        except Exception as e:  # PortAudio raises its own types, and OSError when the library is missing
            self.say(tr("no_mic", e))
            return
        runner.WORKERS.warm_up()
        self.mic.setIcon(theme.icon("stop", theme.RED))
        self.ticker.start()

    def _listening(self) -> None:
        bars = "▁▂▃▄▅▆▇█"
        level = bars[min(7, int(self.recorder.level * 16))]
        self.say(f"{level}  {tr('dictating', int(self.recorder.seconds))}")

    def say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _transcribe(self, path: Path) -> None:
        model = self.window_.model_for("speech-recognition")
        if not model:
            self.say(tr("searching"))
            return
        self.transcribing = True
        self.say(tr("transcribing"))

        def work(emit):
            return runs.single_step(runs.simple("speech-recognition", model.model_id), model, [path], path.parent,
                                    on_event=emit)

        def done(output: Output | None, message: str = "") -> None:
            self.transcribing = False
            self.say(message)
            if output and (text := output.data["text"].strip()):
                cursor = self.prompt.textCursor()
                before = self.prompt.toPlainText()
                cursor.insertText((" " if before and not before.endswith((" ", "\n")) else "") + text)
                self.prompt.setFocus()

        job = Job(self, work)
        job.event.connect(lambda kind, d: self.say(tr("dictate_first", d["done"] / 1e9, d["total"] / 1e9))
                          if kind == "download" else None)
        job.succeeded.connect(done)
        job.failed.connect(lambda e: done(None, str(e)))
        job.finished.connect(job.deleteLater)
        job.start()


class RunsPage(Page):
    """List of runs, and the live view of one of them."""

    def __init__(self, window: "Window"):
        super().__init__(window)
        self.run: runs.Run | None = None
        self.chosen, self.shown = "", ""
        self.follow, self.ended = True, ""

        self.list = column(spacing=8)
        holder = QWidget()
        holder.setLayout(column(self.list, 1))
        overview = QWidget()
        overview.setObjectName("page")
        self.queue_note = label(name="muted")
        overview.setLayout(column(label(tr("runs"), "h1"), self.queue_note, scroll(holder), spacing=12,
                                  margins=MARGINS))

        back = button(tr("back"), "back", "ghost")
        back.clicked.connect(self.show_list)
        self.title = label(name="h2")
        self.facts = label(name="muted")
        self.stop = button(tr("stop"), "stop", "danger", color=theme.RED)
        self.stop.clicked.connect(self.window_.stop)
        self.rerun = button(tr("rerun"), "again")
        self.rerun.clicked.connect(self._rerun)
        self.graph = Pipeline()
        self.graph.selected.connect(self.select)
        self.graph.swap.connect(self._offer)
        self.swaps: dict[str, Candidate] = {}  # step -> model the user wants instead
        self.changed, self.remember = label(wrap=False), QCheckBox(tr("swap_remember"), checked=True)
        forget = button(tr("cancel"), name="ghost")
        forget.clicked.connect(lambda: self._swap({}))
        go = button(tr("swap_go"), "play", "primary", color="white")
        go.clicked.connect(self._redo)
        self.change = Card(row((column(self.changed, label(tr("swap_hint"), "muted"), spacing=2), 1), self.remember,
                               forget, go, spacing=14, margins=(18, 12, 14, 12)))
        self.change.hide()
        graph_area = Board(self.graph)
        graph_area.setObjectName("board")
        self.graph.setObjectName("board")
        self.graph_area = graph_area

        self.result = ResultView()
        self.save = button(tr("save_as"), "save")
        self.save.setMenu(QMenu(self.save))
        self.save.menu().aboutToShow.connect(lambda: self.result.fill_formats(self.save.menu()))
        self.result.said.connect(window.notify)
        self.folder = button(tr("open_folder"), "folder")
        self.folder.clicked.connect(self.result.reveal)
        self.reuse = button(tr("use_result"), "create")
        self.reuse.clicked.connect(self._reuse)
        self.actions = QWidget()
        self.actions.setLayout(row(self.save, self.folder, self.reuse, 1))
        left = Card(column((self.result, 1), self.actions, margins=(14, 14, 14, 12), spacing=12))

        self.tabs = QTabWidget()
        self.answer = QTextBrowser(openExternalLinks=True)
        self.step = QTextBrowser()
        self.console = Console(window.settings.advanced)
        self.move = button(tr("interrupt"), "again")
        self.move.setMenu(QMenu(self.move))
        self.move.menu().aboutToShow.connect(self._fill_places)
        self.move.hide()
        about_step = QWidget()
        self.other = button(tr("swap"), "swap")
        self.other.clicked.connect(lambda: self._offer(self.chosen))
        self.other.hide()
        about_step.setLayout(column((self.step, 1), row(self.move, self.other, 1), spacing=8))
        for widget, name in ((self.console, "live"), (self.answer, "answer"), (about_step, "step")):
            self.tabs.addTab(widget, tr(f"tab_{name}"))
        lower = QSplitter()
        lower.addWidget(left)
        lower.addWidget(self.tabs)
        lower.setSizes([640, 340])
        lower.setHandleWidth(14)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(graph_area)
        split.addWidget(lower)
        split.setSizes([250, 430])
        split.setHandleWidth(14)
        detail = QWidget()
        detail.setObjectName("page")
        head = row(back, (column(self.title, self.facts, spacing=2), 1), self.stop, self.rerun, spacing=12)
        self.plan = PlanPreview(window.settings.preview)
        self.plan.started.connect(self._approve)
        self.plan.stopped.connect(window.stop)
        detail.setLayout(column(head, self.plan, self.change, (split, 1), spacing=14, margins=(20, 16, 24, 18)))

        self.stack = QStackedWidget()
        self.stack.addWidget(overview)
        self.stack.addWidget(detail)
        self.setLayout(column(self.stack))
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self._tick)
        self.clock.start()
        self.reload()

    def reload(self) -> None:
        clear(self.list)
        window = self.window_
        self.queue_note.setText(tr("queue_count", len(window.queue)) if window.queue else "")
        self.queue_note.setVisible(bool(window.queue))
        if not window.runs:
            self.list.addWidget(label(tr("no_runs"), "muted"))
        for run in window.runs[:150]:
            self.list.addWidget(self._entry(run))

    def _entry(self, run: runs.Run) -> Card:
        state = "queued" if run in self.window_.queue else run.state
        dot = label("●", wrap=False)
        colors = {"running": theme.ACCENT, "done": theme.GREEN, "failed": theme.RED}
        dot.setStyleSheet(f"color: {colors.get(state, theme.MUTED)}; font-size: 15px;")
        steps = [n.title for n in run.nodes if n.kind != "think"]
        about = "  →  ".join(steps[:5]) or run.request[:110]
        when = time.strftime("%d.%m.%Y %H:%M", time.localtime(run.created))
        facts = [tr(f"state_{state}"), when]
        if run.seconds:
            facts.append(tr("took", timing.human(run.seconds)))
        remove = button(icon="trash", name="ghost", tip=tr("delete"))
        remove.clicked.connect(lambda: self._delete(run))
        remove.setEnabled(run is not self.window_.active)
        text = column(label(run.title, "h3"), label(about, "muted"), label("  ·  ".join(facts), "small"), spacing=3)
        card = Card(row(dot, thumbnail(run.result, QSize(84, 60), "runs"), (text, 1), remove, spacing=14,
                        margins=(16, 10, 10, 10)), clickable=True)
        card.clicked.connect(lambda: self.open(run))
        return card

    def _delete(self, run: runs.Run) -> None:
        if QMessageBox.question(self, "Hugging Face Studio", tr("delete_run")) == QMessageBox.StandardButton.Yes:
            self.window_.remove(run)

    def show_list(self) -> None:
        self.result.clear()
        self.run = None
        self.reload()
        self.stack.setCurrentIndex(0)

    def open(self, run: runs.Run) -> None:
        if run is not self.run:
            self.graph_area.auto = True
        self.run, self.chosen, self.shown, self.follow = run, "", "", True
        self.swaps = {}
        self.result.clear()
        self.actions.hide()
        self.stack.setCurrentIndex(1)
        # While it works, what happens is more interesting than the message that is not there yet.
        self.tabs.setCurrentIndex(0 if run.state == "running" or not run.answer else 1)
        self.update_run()

    def _tick(self) -> None:
        if self.run and self.run.state == "running" and self.isVisible():
            self._facts()

    def _facts(self) -> None:
        run = self.run
        queued = run in self.window_.queue
        waits = run is self.window_.active and self.window_.director and self.window_.director.draft
        facts = [tr("state_queued" if queued else "state_asks" if waits else f"state_{run.state}")]
        if waits:
            self.facts.setText("  ·  ".join([*facts, run.model]))
            return
        if not queued:
            facts.append(timing.human(run.elapsed))
            if run.state == "running" and len(run.nodes) > 1:
                facts.append(tr("left", timing.human(run.remaining)))
        facts += [tr(run.speed), run.model]
        if run.tokens:
            facts.append(f"{usage.human(run.tokens)} token")
        self.facts.setText("  ·  ".join(facts))

    def update_run(self) -> None:
        """Bring the detail view up to date. Called for every event of the active run."""
        run = self.run
        if not run:
            return
        self.title.setText(run.title)
        self._facts()
        director = self.window_.director if run is self.window_.active else None
        self.plan.show_draft(director.draft if director else None, director.propose if director else None)
        self.stop.setVisible(run is self.window_.active)
        self.rerun.setVisible(run.state != "running")
        self._show_swaps()
        self.graph_area.show_run(run)
        active = next((n for n in run.nodes if n.state in runs.ACTIVE and n.started), None)
        if active and self.follow and run.state == "running":
            self.graph.select(active.id)
            self.graph_area.see(active.id)
        message = run.answer or (f"*{run.request}*" if run.state == "running" else "")
        if run.error:
            message = f"**{tr('state_failed')}**\n\n{run.error}\n\n{message}"
        if self.answer.property("raw") != message:
            self.answer.setProperty("raw", message)
            self.answer.setMarkdown(message)
        self.console.show_journal(run.journal)
        if run.state == "done" and run.answer and self.ended != run.id:
            self.ended = run.id
            if self.tabs.currentIndex() == 0 and run is self.window_.active:
                self.tabs.setCurrentIndex(1)
        if self.follow:
            newest = run.result if run.state != "running" else next(iter(reversed(run.outputs)), None)
            if newest:
                self._show(newest, play=run.state == "done" and newest.kind == "audio")
                if run.state != "running":
                    self.graph.select(newest.step_id)
                    self._describe(newest.step_id)
        if self.chosen:
            self._describe(self.chosen)

    def _approve(self, picks: dict[str, str]) -> None:
        settings = self.window_.settings
        if settings.preview != self.plan.always.isChecked():
            settings.preview = self.plan.always.isChecked()
            settings.save()
        if self.window_.director:
            self.window_.director.approve(picks)

    def _show(self, output: Output, play: bool = False) -> None:
        key = f"{output.step_id}|{self.run.state if play else ''}"
        if key == self.shown:
            return
        self.shown = key
        before = None
        node = self.run.node(output.step_id)
        if output.task in ("image-to-image", "image-upscale", "blur-objects", "background-removal") and node.step:
            known = {o["step_id"]: o for o in [*self.run.files, *(n.output for n in self.run.nodes if n.output)]}
            before = Path(known[node.step["inputs"][0]]["path"]) if node.step["inputs"][0] in known else None
            if output.task == "background-removal":
                before = None
        self.result.show_output(output, before, play)
        self.actions.show()
        self.reuse.setVisible(output.kind in KINDS)

    def select(self, name: str) -> None:
        self.follow, self.chosen = False, name
        node = self.run.node(name)
        if node.output:
            self._show(Output.from_dict(node.output))
        self._describe(name)
        self.tabs.setCurrentIndex(2)

    def _fill_places(self) -> None:
        menu, run, step = self.move.menu(), self.run, self.chosen
        menu.clear()
        for key, name in self.window_.places_for(run, step):
            menu.addAction(theme.icon("system", theme.MUTED), tr("restart_on", name),
                           lambda k=key: self.window_.director and self.window_.director.interrupt(step, k))

    def _describe(self, name: str) -> None:
        node = self.run.node(name)
        parts = [f"### {node.title or tr('thinks' if name == 'think0' else 'looks')}"]
        if node.error:
            parts.append(f"**{tr('step_error')}:** {node.error}")
        if step := node.step:
            parts.append(step["reason"])
            if node.place or peers.load():
                parts.append(f"**{tr('step_place')}:** {node.place or cluster.identity()['name']}")
            parts.append(f"**{tr('step_model')}:** {step['model_id'] or tr('tool')}  \n`{node.task}`")
            if step["prompt"]:
                parts.append(f"**{tr('step_prompt')}**\n\n{step['prompt']}")
            if step["lyrics"]:
                parts.append(step["lyrics"].replace("\n", "  \n"))
            skip = ("id", "task", "title", "model_id", "prompt", "reason", "inputs", "lyrics")
            extra = {k: v for k, v in step.items() if v and k not in skip}
            if extra:
                parts.append(f"**{tr('step_settings')}**\n```\n{pretty(extra)}\n```")
            if node.output:
                parts.append(f"`{node.output['path']}`")
        else:
            facts = []
            if node.thinking_seconds:
                facts.append(tr("say_thought", timing.human(node.thinking_seconds)))
            if node.spend:
                facts.append(sentence({"kind": "tokens", "text": json.dumps(node.spend)}))
            parts.append("  \n".join(facts))
            if node.thought:
                parts.append(f"**{tr('its_thinking')}**\n\n{node.thought}")
            elif node.detail and not node.detail.isdecimal():
                parts.append(node.detail)
        self.move.setVisible(bool(self.window_.places_for(self.run, name)))
        self.other.setVisible(name in self.graph.swappable)
        text = "\n\n".join(parts)
        if self.step.property("raw") != text:
            self.step.setProperty("raw", text)
            self.step.setMarkdown(text)

    # --- Other models for a run that has ended ---
    def _show_swaps(self) -> None:
        run = self.run
        ended = run.state != "running" and run not in self.window_.queue
        self.graph.swappable = {n.id for n in redo.steps_of(run) if n.task in MODEL_TASKS} if ended else set()
        self.graph.swaps = {k: c.model_id.split("/")[-1] for k, c in self.swaps.items()}
        self.graph.update()
        self.changed.setText(tr("swap_ready", ", ".join(dict.fromkeys(self.graph.swaps.values()))))
        self.change.setVisible(bool(self.swaps))
        # A drawing style cannot be the standard: it would be in every picture.
        self.remember.setVisible(not all(map(pipelines.is_style, self.swaps.values())))

    def _swap(self, swaps: dict[str, Candidate]) -> None:
        self.swaps = swaps
        self._show_swaps()

    def _offer(self, name: str) -> None:
        """The models that can do this step, as a menu at the mouse."""
        menu = self.offer = self._models_for(name)
        menu.popup(QCursor.pos())

    def _models_for(self, name: str) -> QMenu:
        node, menu = self.run.node(name), QMenu(self)
        wanted = self.swaps.get(name)
        menu.aboutToHide.connect(menu.deleteLater)
        for c in redo.options(node, self.window_.candidates):
            used = c.model_id == node.step["model_id"]
            facts = tr("installed") if c.installed else f"{c.download_gb:.1f} GB"
            text = f"{tr('swap_now', c.model_id) if used else c.model_id}   ·   {facts}"
            others = {k: v for k, v in self.swaps.items() if k != name}
            action = menu.addAction(QIcon(logo(c.owner, 20)), text.replace("&", "&&"),
                                    lambda new=others if used else others | {name: c}: self._swap(new))
            if c is wanted or (used and not wanted):
                menu.setDefaultAction(action)
        menu.addSeparator()
        menu.addAction(theme.icon("hub", theme.MUTED), tr("swap_more"), lambda: self.window_.find_models(node.task))
        return menu

    def _redo(self) -> None:
        run = self.run
        again = redo.build(run, self.swaps, self.remember.isChecked())
        new = self.window_.launch(run.request, [Path(f["path"]) for f in run.files], run.speed, run.knowledge,
                                  tuple(run.steps), flow=tuple(run.flow), target=run.target, again=again,
                                  models=run.models)
        if new:
            self._swap({})
            self.window_.pages["series"].repeated(run, new)

    def _rerun(self) -> None:
        run = self.run
        new = self.window_.launch(run.request, [Path(f["path"]) for f in run.files], run.speed, run.knowledge,
                                  tuple(run.steps), flow=tuple(run.flow), target=run.target, models=run.models)
        if new:
            self.window_.pages["series"].repeated(run, new)

    def _reuse(self) -> None:
        if path := self.result.path:
            self.window_.go("create")
            self.window_.create_page.add_files([path])


class PersonasPage(Page):
    def __init__(self, window: "Window"):
        super().__init__(window)
        self.idea = QLineEdit(placeholderText=tr("persona_idea"))
        self.invent = button(tr("invent"), "create", "primary", color="white")
        self.invent.clicked.connect(self.create_from_idea)
        self.idea.returnPressed.connect(self.invent.click)
        blank = button(tr("new_persona"), "plus")
        blank.clicked.connect(lambda: self.edit(personas.create("")))
        self.message = label(name="muted")
        self.grid = Grid(250, 258)
        body = QWidget()
        body.setLayout(column(self.grid, 1))
        self.setLayout(column(
            label(tr("personas"), "h1"), label(tr("persona_intro"), "muted"), row((self.idea, 1), self.invent, blank),
            self.message, (scroll(body), 1), spacing=14, margins=MARGINS,
        ))
        self.message.hide()
        self.reload()

    def reload(self) -> None:
        self.grid.set_items([self._card(p) for p in personas.load_all()])

    def _card(self, persona: personas.Persona) -> Card:
        picture = thumbnail(Output("", "", "image", persona.folder, previews=[persona.portrait] if persona.portrait
                                   else []), QSize(84, 84))
        voice = tr("voice_own" if persona.voice else "voice_default")
        tell = button(tr("start"), "play", "ghost", tip=tr("ask_persona", persona.name))
        tell.clicked.connect(lambda: self.tell(persona))
        remove = button(icon="trash", name="ghost", tip=tr("delete"))
        remove.clicked.connect(lambda: self.remove(persona))
        facts = label(f"{voice}  ·  {personas.LANGUAGES.get(persona.language, persona.language)}", "small")
        card = Card(column(row(picture, 1), label(persona.name, "h3"), label(persona.character[:110], "muted"), 1,
                           facts, row(tell, 1, remove), margins=(16, 14, 12, 8), spacing=7), clickable=True)
        card.clicked.connect(lambda: self.edit(persona))
        return card

    def tell(self, persona: personas.Persona) -> None:
        self.window_.go("create")
        self.window_.create_page.prompt.setPlainText(tr("ask_persona", persona.name))
        self.window_.create_page.prompt.setFocus()

    def remove(self, persona: personas.Persona) -> None:
        question = tr("delete_persona", persona.name)
        if QMessageBox.question(self, "Hugging Face Studio", question) == QMessageBox.StandardButton.Yes:
            personas.delete(persona)
            self.reload()

    def edit(self, persona: personas.Persona) -> None:
        dialog = PersonaDialog(self.window_, persona)
        dialog.exec()
        self.reload()

    def create_from_idea(self) -> None:
        idea = self.idea.text().strip()
        if not idea or not self.window_.can_think():
            return
        provider, model = self.window_.smart_model()
        self.invent.setEnabled(False)
        self.message.setText(tr("inventing"))
        self.message.show()

        def done(draft) -> None:
            self.invent.setEnabled(True)
            self.message.hide()
            self.idea.clear()
            persona = personas.create(draft.name)
            persona.character, persona.sample_line = draft.character, draft.sample_line
            persona.save()
            self.reload()
            self.edit_new(persona, draft.portrait_prompt)

        def failed(error) -> None:
            self.invent.setEnabled(True)
            self.message.setText(str(error))

        def work():
            usage.context.set({"purpose": "persona", "title": idea[:60]})
            return planner.draft_persona(connect(*provider), model, idea)

        background(self, work, done, failed)

    def edit_new(self, persona: personas.Persona, portrait_prompt: str) -> None:
        dialog = PersonaDialog(self.window_, persona)
        if not self.window_.busy:
            dialog.draw(portrait_prompt)
        dialog.exec()
        self.reload()


class PersonaDialog(QDialog):
    def __init__(self, window: "Window", persona: personas.Persona):
        super().__init__(window)
        self.window_, self.persona = window, persona
        self.recorder = recorder.Recorder()
        self.temporary = Path(tempfile.mkdtemp(prefix="studio-"))
        self.job: Job | None = None
        self.setWindowTitle(persona.name or tr("new_persona"))
        self.resize(720, 640)

        self.picture = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.picture.setFixedSize(190, 190)
        self.picture.setStyleSheet(f"background: {theme.SIDE}; border-radius: 12px;")
        choose = button(tr("portrait"), "image")
        choose.clicked.connect(self.choose_portrait)
        self.draw_button = button(tr("draw_portrait"), "create")
        self.draw_button.clicked.connect(lambda: self.draw(""))
        self.name = QLineEdit(persona.name, placeholderText=tr("persona_name"))
        self.character = QPlainTextEdit(persona.character, placeholderText=tr("persona_character"))
        self.character.setFixedHeight(104)
        self.language = QComboBox()
        for code, name in personas.LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(persona.language)))

        self.consent = QCheckBox(tr("consent"))
        self.consent.toggled.connect(self.refresh)
        self.record = button(tr("record_voice"), "mic")
        self.record.clicked.connect(self.toggle_record)
        self.file = button(tr("import_voice"), "folder")
        self.file.clicked.connect(self.import_voice)
        self.voice_state = label(name="badge", wrap=False)
        voice = Card(column(
            row(label(tr("persona_voice"), "h3"), 1, self.voice_state), label(tr("voice_tip"), "muted"), self.consent,
            row(self.record, self.file, 1), margins=(16, 14, 16, 14), spacing=10,
        ))
        self.line = QLineEdit(persona.sample_line, placeholderText=tr("try_text"))
        self.speak = button(tr("try_voice"), "play")
        self.speak.clicked.connect(self.try_voice)
        self.player = Player(compact=True)
        self.player.hide()
        self.message = label(name="muted")
        save = button(tr("save_persona"), "check", "primary", color="white")
        save.clicked.connect(self.finish)
        self.setLayout(column(
            row(column(self.picture, choose, self.draw_button),
                (column(self.name, self.character, row(label(tr("persona_language"), "muted", wrap=False),
                                                       self.language, 1), 1, spacing=10), 1), spacing=18),
            voice, row((self.line, 1), self.speak), self.player, self.message, 1, row(1, save),
            spacing=14, margins=(22, 20, 22, 18),
        ))
        self.clock = QTimer(self, interval=250)
        self.clock.timeout.connect(lambda: self.record.setText(tr("stop_record", int(self.recorder.seconds))))
        self.refresh()

    def store(self) -> None:
        self.persona.name = self.name.text().strip() or tr("new_persona")
        self.persona.character = self.character.toPlainText().strip()
        self.persona.language = self.language.currentData()
        self.persona.sample_line = self.line.text().strip()
        self.persona.save()

    def refresh(self) -> None:
        portrait = QPixmap(str(self.persona.portrait)) if self.persona.portrait else theme.pixmap("personas",
                                                                                                 theme.MUTED, 60)
        if portrait.width() > 190:
            portrait = portrait.scaled(190, 190, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
        self.picture.setPixmap(portrait)
        self.voice_state.setText(tr("voice_own" if self.persona.voice else "voice_default"))
        allowed = self.consent.isChecked() and not self.job
        self.record.setEnabled(allowed)
        self.file.setEnabled(allowed)
        self.speak.setEnabled(not self.job)
        self.draw_button.setEnabled(not self.job)

    def choose_portrait(self) -> None:
        pattern = " ".join(f"*{s}" for s in KINDS["image"])
        name, _ = QFileDialog.getOpenFileName(self, tr("portrait"), "", f"{tr('files_filter')} ({pattern})")
        if name:
            self.persona.set_portrait(Path(name))
            self.refresh()

    def toggle_record(self) -> None:
        if not self.recorder.recording:
            try:
                self.recorder.start()
            except Exception as e:  # see CreatePage.dictate
                self.message.setText(tr("no_mic", e))
                return
            self.record.setIcon(theme.icon("stop", theme.RED))
            self.clock.start()
            return
        self.clock.stop()
        self.record.setIcon(theme.icon("mic"))
        self.record.setText(tr("record_voice"))
        path = self.temporary / "voice.wav"
        self.use_voice(path) if self.recorder.stop(path) else self.message.setText(tr("no_sound"))

    def import_voice(self) -> None:
        pattern = " ".join(f"*{s}" for s in KINDS["audio"] | KINDS["video"])
        name, _ = QFileDialog.getOpenFileName(self, tr("import_voice"), "", f"{tr('files_filter')} ({pattern})")
        if name:
            self.use_voice(Path(name))

    def use_voice(self, path: Path) -> None:
        try:
            self.persona.set_voice(path)
            self.message.clear()
            self.player.show()
            self.player.open(self.persona.voice, False)
        except ValueError as e:
            self.message.setText(tr(f"voice_{e}") if str(e) in ("short", "silent") else str(e))
        except media.MediaError as e:
            self.message.setText(str(e))
        self.refresh()

    def _work(self, step, inputs, text: str, done, voice: str | None = None) -> None:
        model = self.window_.model_for(step.task)
        if self.window_.busy or not model:
            self.message.setText(tr("busy_mic") if self.window_.busy else tr("searching"))
            return
        step.model_id = model.model_id
        self.message.setText(text)
        folder = self.temporary / str(time.time_ns())
        self.job = job = Job(self, lambda emit: runs.single_step(step, model, inputs, folder, voice, emit))

        def end(output, message: str = "") -> None:
            self.job = None
            self.message.setText(message)
            if output:
                done(output)
            self.refresh()

        job.event.connect(lambda kind, d: self.message.setText(tr("downloading", d["repo"], d["done"] / 1e9,
                                                                  d["total"] / 1e9)) if kind == "download" else None)
        job.succeeded.connect(end)
        job.failed.connect(lambda e: end(None, str(e)))
        job.start()
        self.refresh()

    def try_voice(self) -> None:
        text = self.line.text().strip()
        if not text:
            self.line.setFocus()
            return

        def done(output: Output) -> None:
            self.player.show()
            self.player.open(output.path, False, play=True)

        step = runs.simple("text-to-speech", "", text, language=self.language.currentData())
        self._work(step, [], tr("speaking"), done, str(self.persona.voice) if self.persona.voice else None)

    def draw(self, prompt: str) -> None:
        prompt = prompt or f"{self.name.text()}, {self.character.toPlainText()[:160]}"
        step = runs.simple("text-to-image", "", f"portrait, head and shoulders, soft light, detailed, {prompt}")

        def done(output: Output) -> None:
            self.persona.set_portrait(output.path)

        self._work(step, [], tr("state_running") + "…", done)

    def finish(self) -> None:
        self.store()
        self.accept()

    def done(self, result: int) -> None:
        self.player.stop()
        if self.recorder.recording:
            self.recorder.stop(self.temporary / "unused.wav")
        if self.job:  # let the model finish in the background rather than destroy a running thread
            self.job.setParent(self.window_)
            for signal in (self.job.event, self.job.succeeded, self.job.failed):
                signal.disconnect()
            self.job.finished.connect(self.job.deleteLater)
        super().done(result)


class DataSetsPage(Page):
    def __init__(self, window: "Window"):
        super().__init__(window)
        self.sets = list(datasets.CATALOG.values())
        self.offset = 0
        self.tabs = Segments([(d.id, pick(d.title)) for d in self.sets], self.sets[0].id)
        self.tabs.changed.connect(self.choose)
        self.value = QComboBox()
        self.value.setMinimumWidth(230)
        self.value.activated.connect(lambda: self.load(0))
        more = button(tr("more"), "again")
        more.clicked.connect(lambda: self.load(self.offset + 12))
        self.facts = label(name="small")
        self.message = label(name="muted")
        self.bar = QProgressBar(textVisible=False, minimum=0, maximum=0)
        self.waiting = QWidget()
        self.waiting.setLayout(column(self.bar, self.message, spacing=6))
        self.turn = 0
        self.grid = Grid(200, 226)
        self.player = Player(compact=True)
        self.player.hide()
        body = QWidget()
        body.setLayout(column(self.grid, 1))
        self.setLayout(column(
            label(tr("datasets"), "h1"), label(tr("datasets_intro"), "muted"), row(self.tabs, 1),
            row(self.value, more, (self.facts, 1)), self.waiting, (scroll(body), 1), self.player, spacing=14,
            margins=MARGINS,
        ))
        self.loaded = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self.loaded:
            self.loaded = True
            self.choose(self.sets[0].id)

    def choose(self, name: str) -> None:
        self.data = datasets.CATALOG[name]
        self.value.clear()
        for value in self.data.values:
            self.value.addItem(value.replace("_", " "), value)
        self.facts.setText(f"{self.data.id}  ·  {tr('license', self.data.license)}")
        self.load(0)

    def load(self, offset: int) -> None:
        self.offset = offset
        data, value = self.data, self.value.currentData()
        self.turn += 1
        turn = self.turn
        self.message.setText(tr("fetching"))
        self.waiting.show()
        self.bar.show()
        self.grid.set_items([Ghost(picture=True) for _ in range(12)])

        def event(kind: str, news) -> None:  # every sample appears as soon as it is here
            if turn != self.turn:
                return
            if kind == "found":
                self.grid.set_items([Ghost(picture=True) for _ in range(news)])
            else:
                number, item = news
                self.grid.replace(number, self._card(item))

        def done(count: int) -> None:
            if turn != self.turn:
                return
            self.waiting.hide()
            if not count and offset:
                self.load(0)

        def failed(error) -> None:
            if turn == self.turn:
                self.message.setText(str(error))
                self.bar.hide()
                self.grid.set_items([])

        job = Job(self, lambda emit: datasets.page(data.id, value, 12, offset, lambda n: emit("found", n),
                                                   lambda n, item: emit("item", (n, item))))
        job.event.connect(event)
        job.succeeded.connect(done)
        job.failed.connect(failed)
        job.finished.connect(job.deleteLater)
        job.start()

    def _card(self, item: dict) -> Card:
        path, sound = item["path"], self.data.kind == "audio"
        picture = thumbnail(Output("", "", self.data.kind, path, previews=[] if sound else [path]), QSize(170, 128))
        use = button(tr("use_this"), "create", "ghost")
        use.clicked.connect(lambda: self.use(path))
        card = Card(column(picture, label(item["caption"][:60], "small"), 1, row(use, 1), margins=(14, 14, 8, 6)),
                    clickable=True)
        card.clicked.connect(lambda: self.listen(path) if sound else self.use(path))
        return card

    def listen(self, path: Path) -> None:
        self.player.show()
        self.player.open(path, False, play=True)

    def use(self, path: Path) -> None:
        self.player.stop()
        self.window_.go("create")
        self.window_.create_page.add_files([path])


class Choice(QComboBox):
    """A menu inside a table: scrolling the table must not change it."""

    def wheelEvent(self, event) -> None:
        event.ignore()


KIND_FILTERS = ("", "image", "video", "audio", "model3d", "data")


def touches(task: str) -> set[str]:
    """The filters of the Models page a task belongs to: what it makes and what it works on, so that recognizing
    speech is found under sound and describing a picture under pictures."""
    info = TASKS.get(task)
    if not info:
        return {"data"}
    kinds = {info.output, *(k.rstrip("+?") for i in info.inputs for k in i.split("|"))}
    return {k if k in KIND_FILTERS else "data" for k in kinds if k != "text"} or {"data"}


class ModelsPage(Page):
    def __init__(self, window: "Window"):
        super().__init__(window)
        self.job: Job | None = None
        low, high = window.param_range()
        self.low, self.high = self._spin(low), self._spin(high)
        self.button = button(tr("search"), "models")
        self.button.clicked.connect(self.apply_filter)
        self.info = label(name="muted")
        self.table = table(tr("col_task"), tr("col_model"), tr("col_params"), tr("col_memory"), tr("col_download"),
                           tr("col_speed"), tr("col_fits"), tr("col_license"), stretch=1)
        self.table.cellDoubleClicked.connect(self.open_model)
        self.view = Segments([("standard", tr("standard_models")), ("all", tr("every_model"))], "standard")
        self.view.changed.connect(self._view)
        self.kind = ""  # only models that make this, as in KIND_FILTERS
        self.kinds = Segments([(k, tr(f"kind_filter_{k or 'all'}")) for k in KIND_FILTERS], "",
                              icons={k: k for k in KIND_FILTERS if k})
        self.kinds.changed.connect(self._kind)
        self.reset = button(tr("standard_reset"), "again", "ghost")
        self.reset.clicked.connect(self._reset)
        self.standards = table(tr("col_task"), tr("col_standard"), tr("col_memory"), tr("col_download"),
                               tr("col_speed"), tr("col_fits"), stretch=1)
        self.standards.verticalHeader().setDefaultSectionSize(44)
        self.filter = QWidget()
        self.filter.setLayout(row(label(tr("params_from"), wrap=False), self.low, label(tr("params_to"), wrap=False),
                                  self.high,
                self.button, (self.info, 1)))
        self.setLayout(column(
            label(tr("models"), "h1"), label(tr("standard_intro"), "muted"), row(self.view, 1, self.reset),
            row(self.kinds, 1), self.filter, (self.standards, 1), (self.table, 1), spacing=14, margins=MARGINS,
        ))
        self._view("standard")

    def _view(self, name: str) -> None:
        for widget in (self.standards, self.reset):
            widget.setVisible(name == "standard")
        for widget in (self.table, self.filter):
            widget.setVisible(name == "all")

    def _kind(self, kind: str) -> None:
        self.kind = kind
        self._hide_others()

    def _hide_others(self) -> None:
        """Show only the rows whose models make the chosen kind of thing."""
        for grid, models in ((self.standards, self.window_.standard), (self.table, self.window_.candidates)):
            for line, c in enumerate(models[:grid.rowCount()]):
                grid.setRowHidden(line, bool(self.kind) and self.kind not in touches(c.task))

    def _reset(self) -> None:
        self.window_.settings.standards = {}
        self.window_.settings.save()
        self._changed()

    def _choose(self, name: str, model: str) -> None:
        self.window_.settings.standards[name] = model
        self.window_.settings.save()
        # Later: replacing the table while one of its menus is still closing would destroy the sender.
        QTimer.singleShot(0, self, self._changed)

    def _changed(self) -> None:
        self.show_standards()
        self.window_.create_page.refresh()
        self.window_.explore_page.refresh()

    def show_standards(self) -> None:
        window = self.window_
        self.reset.setEnabled(bool(window.settings.standards))
        current = window.standard
        self.standards.setRowCount(len(current))
        for line, c in enumerate(current):
            name = hub.job(c)
            others = [o for o in window.candidates if o.mode and hub.job(o) == name]
            choice = Choice()
            for other in others:
                mark = tr("installed") if other.installed else f"{other.download_gb:.1f} GB"
                choice.addItem(QIcon(logo(other.owner, 20)), f"{shown(other)}   ·   {mark}", other.model_id)
            choice.setCurrentIndex(choice.findData(c.model_id))
            choice.setEnabled(len(others) > 1)
            choice.setToolTip(c.note)
            choice.activated.connect(lambda _, n=name, w=choice: self._choose(n, w.currentData()))
            seconds, measured = timing.estimate(c.task, c.model_id, TYPICAL.get(c.task, 1), window.hw.backend)
            cells = (job_name(name, c.task), "", f"{c.peak_gb:.1f} GB", f"{c.download_gb:.1f} GB",
                     ("" if measured else "~") + timing.human(seconds),
                     tr("installed") if c.installed else tr("on_first_use"))
            for place, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if place == 5 and c.installed:
                    item.setForeground(QColor(theme.GREEN))
                self.standards.setItem(line, place, item)
            self.standards.setCellWidget(line, 1, choice)
        self._hide_others()

    @staticmethod
    def _spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(minimum=0, maximum=200, decimals=1, singleStep=0.5, suffix=" B")
        spin.setValue(value)
        return spin

    def apply_filter(self) -> None:
        settings = self.window_.settings
        settings.min_params_b = self.low.value()
        # Keep following the hardware unless the user picked another limit.
        suggested = self.window_.hw.suggested_max_params_b
        settings.max_params_b = 0.0 if self.high.value() == suggested else self.high.value()
        settings.save()
        self.search(refresh=True)

    def search(self, refresh: bool = False) -> None:
        if self.job:
            return
        self.info.setText(tr("searching"))
        self.button.setEnabled(False)
        low, high = self.window_.param_range()
        self.job = Job(self, lambda emit: self._look(low, high, refresh))
        self.job.succeeded.connect(self._found)
        self.job.failed.connect(lambda e: self._end(str(e)))
        self.job.start()

    def _look(self, low: float, high: float, refresh: bool) -> list[Candidate]:
        found = hub.discover(self.window_.hw, low, high, refresh=refresh)
        brands.fetch(c.owner for c in found)
        return found

    def _end(self, message: str) -> None:
        job, self.job = self.job, None
        job.wait()
        job.deleteLater()
        self.button.setEnabled(True)
        self.info.setText(message)

    def _found(self, candidates: list[Candidate]) -> None:
        self._end("")
        self.window_.candidates = candidates
        self.found(candidates)

    def found(self, candidates: list[Candidate]) -> None:
        self.info.setText(tr("found", len(candidates), sum(bool(c.mode) for c in candidates)))
        self.table.setRowCount(len(candidates))
        for line, c in enumerate(candidates):
            state = tr("installed") if c.installed and c.mode else tr(f"mode_{c.mode}")
            seconds, measured = timing.estimate(c.task, c.model_id, TYPICAL.get(c.task, 1), self.window_.hw.backend)
            speed = (("" if measured else "~") + timing.human(seconds)) if c.mode else ""
            category = categories.of_tasks([c.task])[0]
            cells = (pick((category, categories.NAMES[category])), shown(c), f"{c.params_b:.2f} B",
                     f"{c.peak_gb:.1f} GB", f"{c.download_gb:.1f} GB",
                     speed, state, c.license)
            for place, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if not c.mode:
                    item.setForeground(QColor(theme.FAINT))
                elif c.installed and place in (1, 6):
                    item.setForeground(QColor(theme.GREEN))
                if place == 1 and brands.trusted(c.owner):
                    item.setIcon(QIcon(logo(c.owner, 20)))
                    item.setToolTip(tr("trusted_by", brands.name(c.owner)))
                self.table.setItem(line, place, item)
        self._hide_others()
        self._changed()

    def open_model(self, line: int, _column: int) -> None:
        QDesktopServices.openUrl(QUrl(f"https://huggingface.co/{self.table.item(line, 1).text()}"))


TIPS = (
    ("think", ("Who does what?", "Kim ne yapıyor?"),
     ("The smart model (Claude, GPT or Gemini) is the mind: it plans, writes and looks at results. Small Hugging Face "
      "models are the hands: they draw, speak, compose and recognize, all on this computer.",
      "Akıllı model (Claude, GPT veya Gemini) işin zihni: planlar, yazar, sonuçlara bakar. Küçük Hugging Face "
      "modelleri ise eli kolu: çizer, konuşur, besteler, tanır. Hepsi bu bilgisayarda çalışır.")),
    ("text", ("Just say what you want", "Ne istediğini söyle, yeter"),
     ("No prompt skills needed. Say what it is for, how long it should be and what mood you want.",
      "Prompt bilmen gerekmez. Ne için olduğunu, uzunluğunu ve havasını söyle.")),
    ("usage", ("Why is the first time slow?", "İlk sefer neden yavaş?"),
     ("Models are downloaded once. A ~ in front of a time means it is a guess; after the first run it is measured on "
      "this computer.",
      "Modeller bir kez iner. Sürenin başındaki ~ tahmin demek; ilk çalıştırmadan sonra bu bilgisayarda ölçülen süre "
      "kullanılır.")),
    ("create", ("Make it faster", "Hızlandırmak için"),
     ("Try ideas on Fast, then repeat the one you like on Best. Scenery from a still picture with a camera move takes "
      "seconds, a video model takes minutes.",
      "Fikirleri Hızlı'da dene, beğendiğini En iyi'de tekrarla. Durağan resme kamera hareketi saniyeler sürer, video "
      "modeli dakikalar.")),
    ("flows", ("Chain things together", "İşleri birbirine bağla"),
     ("Ask for several things at once: draw it, cut it out, make it 3D. Any result can be used in a new request.",
      "Aynı cümlede birkaç iş iste: çiz, arka planını sil, 3B yap. Her sonucu yeni bir istekte kullanabilirsin.")),
    ("mic", ("Clone a voice", "Ses klonla"),
     ("Create a persona, record 10 to 20 seconds, then mention its name. Only clone voices you have permission for; "
      "generated speech carries an inaudible watermark.",
      "Bir persona oluştur, 10-20 saniye kaydet, sonra istekte adını an. Yalnızca izin aldığın sesleri klonla; "
      "üretilen konuşma duyulmayan bir filigran taşır.")),
    ("settings", ("What leaves this computer?", "Bilgisayardan ne çıkar?"),
     ("Your request, and small previews if you allow them in Settings. Full files and the models stay here.",
      "İsteğin ve Ayarlar'da izin verirsen küçük önizlemeler. Dosyaların aslı ve modeller burada kalır.")),
    ("storage", ("Running out of disk?", "Disk mi doluyor?"),
     ("Storage shows when each model was last used and can clean up old ones by itself.",
      "Depolama ekranı her modelin son kullanımını gösterir, eskileri kendiliğinden temizleyebilir.")),
)


class HelpPage(Page):
    def __init__(self, window: "Window"):
        super().__init__(window)
        grid = Grid(330, 124)
        cards = []
        for symbol, title, text in TIPS:
            mark = label(wrap=False)
            mark.setPixmap(theme.pixmap(symbol, theme.HOVER, 24))
            cards.append(Card(column(row(mark, (label(pick(title), "h3"), 1), spacing=10), label(pick(text), "muted"),
                                     1, margins=(18, 16, 18, 12), spacing=8)))
        grid.set_items(cards)
        body = QWidget()
        body.setLayout(column(label(tr("tips_intro"), "h1"), grid, 1, spacing=16, margins=MARGINS))
        self.setLayout(column(scroll(body)))


class Window(QMainWindow):
    node_changed = Signal()
    file_arrived = Signal(str, str)  # sender, path; both come from threads of the node

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.hw = hardware.detect()
        self.candidates: list[Candidate] = []
        self.runs = runs.load_all()
        favorites.begin(self.runs)
        experience.begin(self.runs)
        self.queue: list[runs.Run] = []
        self.notified: runs.Run | None = None  # what the last notification was about
        self.active: runs.Run | None = None
        self.director: runs.Director | None = None
        self.called = False  # whether the user was told that the plan waits for them
        self.release: update.Release | None = None  # newer than this version
        self.job: Job | None = None
        self.smart_models: dict[str, list[str]] = {}  # provider -> models offered to this account
        self.linked = [p for p in PROVIDERS if settings.connected(p)]
        self.history = History()
        self.node: cluster.Node | None = None  # running while this computer helps others
        self.node_changed.connect(lambda: self.computers_page.show_node())
        self.file_arrived.connect(self._file_arrived)
        if settings.share_computer:
            self.share(True)
        self.redos: dict[str, redo.Redo] = {}  # runs that repeat an earlier one with other models
        self.episodes: dict[str, tuple[str, int, str]] = {}  # runs that make an episode of a series
        self.marathon: set[str] = set()  # series whose next episode starts when one is done
        self.staying: set[str] = set()  # runs started from a page that shows their progress itself
        self.plans: dict[str, Plan] = {}  # finished plans from elsewhere, for runs that still wait
        self.bridge: Bridge | None = None  # open while Claude may use the app
        self.open_bridge(settings.mcp)
        self.setWindowTitle(f"Hugging Face Studio {__version__}")
        self.setMinimumSize(1020, 700)
        room = QGuiApplication.primaryScreen().availableGeometry()
        size = QSize(min(1440, round(room.width() * 0.92)), min(940, round(room.height() * 0.92)))
        size = size.expandedTo(self.minimumSize())
        self.setGeometry(QStyle.alignedRect(Qt.LayoutDirection.LeftToRight, Qt.AlignmentFlag.AlignCenter, size, room))
        self._build()
        self.sampler = Sampler(self, self.hw)
        self.sampler.measured.connect(self._measured)
        self.sampler.start()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_look)
        self.auto_prune()

    def _build(self) -> None:
        self.create_page, self.explore_page, self.runs_page = CreatePage(self), ExplorePage(self), RunsPage(self)
        self.models_page, self.storage_page, self.system_page = ModelsPage(self), StoragePage(self), SystemPage(self)
        self.computers_page = ComputersPage(self)
        self.account = button(name="ghost")
        self.settings_page = SettingsPage(self)
        self.pages = {
            "create": self.create_page, "explore": self.explore_page, "hub": HubPage(self),
            "series": SeriesPage(self), "runs": self.runs_page,
            "personas": PersonasPage(self), "knowledge": KnowledgePage(self), "datasets": DataSetsPage(self),
            "models": self.models_page, "storage": self.storage_page, "usage": UsagePage(self),
            "system": self.system_page, "computers": self.computers_page,
            "settings": self.settings_page, "help": HelpPage(self),
        }
        self.stack = QStackedWidget()
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(236)
        menu = column(spacing=2, margins=(12, 16, 12, 12))
        mark = label(wrap=False)
        mark.setPixmap(theme.pixmap("create", theme.GLOW, 24))
        version = label(__version__, "muted", wrap=False)
        menu.addLayout(row(mark, label("HF Studio", "h2", wrap=False), (version, 1), margins=(8, 0, 0, 12)))
        self.nav, group = {}, QButtonGroup(self)
        for number, names in enumerate(SECTIONS):
            if number == len(SECTIONS) - 1:
                menu.addStretch()
            elif number:
                menu.addSpacing(12)
            for name in names:
                item = button(tr(name), name, "nav", color=theme.MUTED)
                item.setCheckable(True)
                group.addButton(item)
                item.clicked.connect(lambda _=False, n=name: self.go(n))
                self.nav[name] = item
                menu.addWidget(item)
                self.stack.addWidget(self.pages[name])
        looks = row(spacing=4)
        for mode, symbol in (("light", "light"), ("", "auto"), ("dark", "dark")):
            item = button(icon=symbol, name="ghost", tip=tr(f"look_{symbol}"))
            item.setCheckable(True)
            item.setChecked(self.settings.theme == mode)
            item.setAutoExclusive(True)
            item.clicked.connect(lambda _=False, m=mode: self.set_look(m))
            looks.addWidget(item, 1)
        self.view = Segments([("simple", tr("view_simple")), ("advanced", tr("view_advanced"))],
                             "advanced" if self.settings.advanced else "simple",
                             {"simple": tr("view_simple_tip"), "advanced": tr("view_advanced_tip")}, style="tag")
        self.view.changed.connect(lambda which: self.set_advanced(which == "advanced"))
        menu.addSpacing(8)
        menu.addWidget(self.view)
        menu.addLayout(looks)
        for name in ADVANCED:
            self.nav[name].setVisible(self.settings.advanced)
        side.setLayout(menu)

        foot = QWidget()
        foot.setObjectName("foot")
        self.state = button(name="ghost")
        self.state.clicked.connect(lambda: self.show_run(self.active) if self.active else self.go("runs"))
        self.progress = QProgressBar(textVisible=False)
        self.progress.setFixedWidth(130)
        self.sparks = [Spark(self.history, name, theme.SERIES[i], text) for name, i, text in
                       (("gpu", 1, "GPU"), ("cpu", 0, "CPU"), ("ram", 2, "RAM"))]
        for spark in self.sparks:
            spark.setToolTip(tr("system"))
            spark.clicked.connect(lambda: self.go("system"))
        self.disk = label(name="small", wrap=False)
        self.net = label("↓ 0 KB/s   ↑ 0 KB/s", "small", wrap=False)
        self.net.setToolTip(tr("net_tip"))
        self.net.setMinimumWidth(self.net.fontMetrics().horizontalAdvance("↓ 88.8 MB/s   ↑ 88.8 MB/s"))  # stays put
        self.account.clicked.connect(lambda: self.go("settings"))
        self.newer = button(icon="save", name="ghost", color=theme.GREEN)
        self.newer.clicked.connect(self.offer_update)
        self.show_release()
        foot.setLayout(row(self.state, self.progress, 1, self.newer, *self.sparks, self.net, self.disk,
                           self.account, spacing=12, margins=(10, 3, 10, 3)))
        center = QWidget()
        center.setLayout(column((row(side, (self.stack, 1), spacing=0), 1), foot, spacing=0))
        self.setCentralWidget(center)
        self.toast = Toast(center)
        self.go("create", fade=False)
        self.account_changed()
        self._status()

    def rebuild(self) -> None:
        """Make every page anew, in the current colors and language. What runs keeps running."""
        if QApplication.activeModalWidget():
            QTimer.singleShot(1500, self.rebuild)
            return
        old = self.centralWidget()
        page = next(n for n, w in self.pages.items() if w is self.stack.currentWidget())
        prompt, files, run = self.create_page.prompt.toPlainText(), self.create_page.files, self.runs_page.run
        flow, picked = self.create_page.flow.flow, self.create_page.flow.picked
        models = self.create_page.models.picked
        place, story = self.create_page.place.currentData(), self.pages["series"].series
        picture, searched = self.grab(), bool(self.models_page.job)
        self.settings_page.cancel.set()
        self.explore_page.drawing = False
        self.runs_page.result.clear()
        for job in old.findChildren(Job):  # their pages are about to go; let them end on their own
            job.blockSignals(True)
            job.setParent(self)
        self.takeCentralWidget()
        theme.apply(QApplication.instance(), self.settings.theme)
        set_language(self.settings.language)
        self._build()
        old.deleteLater()
        self.create_page.prompt.setPlainText(prompt)
        self.create_page.set_files(files)
        self.create_page.flow.choose(flow, picked)
        self.create_page.models.choose(models)
        self.create_page.place.setCurrentIndex(max(0, self.create_page.place.findData(place)))
        if run:
            self.runs_page.open(run)
        if story:
            story.save()
            self.pages["series"].open(story.id)
        self.go(page, fade=False)
        fade_from(picture, self, self.rect())
        if self.candidates and not searched:
            self.models_page.found(self.candidates)
        else:
            self.models_page.search()

    def set_advanced(self, on: bool) -> None:
        self.settings.advanced = on
        self.settings.save()
        self.view.buttons["advanced" if on else "simple"].setChecked(True)
        for name in ADVANCED:
            self.nav[name].setVisible(on)
            if not on and self.stack.currentWidget() is self.pages[name]:
                self.go("create")
        self.runs_page.console.set_advanced(on)
        self.computers_page.show_map()

    # --- Updates ---
    def look_for_update(self, asked: bool = False) -> None:
        """Ask GitHub for a newer release. `asked`: the user wants to know the answer in any case."""
        if not (asked or self.settings.updates):
            return

        def done(release: update.Release | None) -> None:
            self.release = release
            self.show_release()
            if asked:
                self.offer_update() if release else self.notify(tr("update_none", __version__))

        background(self, lambda: update.newest(__version__), done,
                   lambda e: self.notify(tr("update_failed", e)) if asked else None)

    def show_release(self) -> None:
        self.newer.setVisible(bool(self.release))
        if self.release:
            self.newer.setText(tr("update_to", self.release.version))

    def offer_update(self) -> None:
        release = self.release
        if not release:
            return
        box = QMessageBox(QMessageBox.Icon.Information, "Hugging Face Studio", tr("update_ready", release.version),
                          parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setInformativeText(tr("update_how", __version__))
        box.setDetailedText(release.notes)
        now = box.addButton(tr("update_now"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("update_later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not now:
            return
        if self.busy or self.queue or (self.node and self.node.jobs):
            self.notify(tr("update_busy"))
            return
        try:
            update.begin(release, model_store.paths.home())
        except update.UpdateError as e:
            QMessageBox.warning(self, "Hugging Face Studio", tr(e.args[0], *e.args[1:]))
            if e.args[0] == "update_by_hand":
                QDesktopServices.openUrl(QUrl(release.page))
            return
        self.close()

    def tell_outcome(self) -> None:
        """After a restart: did the update work?"""
        if result := update.outcome(model_store.paths.home()):
            if result.get("ok"):
                self.notify(tr("update_done", __version__))
            elif result.get("text") in ("update_failed", "update_changed", "update_by_hand"):
                QMessageBox.warning(self, "Hugging Face Studio", tr(result["text"], str(result.get("detail", ""))))

    def set_look(self, mode: str) -> None:
        if mode != self.settings.theme:
            self.settings.theme = mode
            self.settings.save()
            self.rebuild()

    def _system_look(self) -> None:
        """The system went light or dark; also reported after our own change."""
        light = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
        if not self.settings.theme and light == theme.dark:
            QTimer.singleShot(0, self.rebuild)

    # --- Navigation and status ---
    def go(self, name: str, fade: bool = True) -> None:
        page, before = self.pages[name], self.stack.currentWidget()
        if name != "settings" and (back := self.settings_page.return_to):
            self.settings_page.return_to = ""
            if not self.settings.connected():
                self.settings.provider = back
                self.settings.save()
                self.settings_page.show_provider()
        picture = self.stack.grab() if fade and page is not before and self.isVisible() else None
        self.nav[name].setChecked(True)
        self.stack.setCurrentWidget(page)
        if name == "runs" and self.runs_page.stack.currentIndex() == 0:
            self.runs_page.reload()
        elif name == "storage":
            self.storage_page.reload()
        if picture:
            fade_from(picture, self.stack, self.stack.rect())

    def show_run(self, run: runs.Run) -> None:
        self.go("runs")
        self.runs_page.open(run)

    def use_flow(self, flow: Recipe, start: bool) -> None:
        self.go("create")
        self.create_page.use(flow, start)

    # --- Models from all of Hugging Face ---
    def feel_lucky(self) -> None:
        LuckyDialog(self).open()

    def add_model(self, candidate: Candidate) -> None:
        """Keep a model found on Hugging Face among the ones this app can use."""
        hub.add(candidate, self.hw)
        if peers.load():  # the helpers look at it too, so that they can take over
            background(self, lambda: peers.spread(candidate.model_id, atlas.tag_of(candidate)))
        known = (candidate.task, candidate.model_id)
        self.candidates = hub.arrange([*(c for c in self.candidates if (c.task, c.model_id) != known), candidate])
        self.models_page.found(self.candidates)

    def find_models(self, task: str) -> None:
        """Open the search at the models for a task of this app."""
        page = self.pages["hub"]
        known = next((c for c in self.candidates if c.task == task), None)
        tag = atlas.tag_of(known) if known else task
        page.tag.setCurrentIndex(max(0, page.tag.findData(tag)))
        self.go("hub")
        page.search()

    def try_model(self, candidate: Candidate, start: bool) -> None:
        request = tr("try_request", tag_name(atlas.tag_of(candidate)), candidate.model_id)
        self.go("create")
        page = self.create_page
        page.flow.choose(None)
        page.prompt.setPlainText(request)
        if start:
            page.start()
        else:
            page.prompt.setFocus()

    def open_provider(self, provider: str, message: str) -> None:
        """Connect another provider without changing which one does the planning."""
        page, before = self.settings_page, self.settings.provider
        self.go("settings")
        page.return_to = before if self.settings.connected() else ""
        page.provider.setCurrentIndex(page.provider.findData(provider))
        page.message.setText(message)

    def choose_model(self, provider: str, model: str) -> None:
        self.settings.provider, page = provider, self.settings_page
        self.settings.model = model
        self.settings.save()
        page.provider.blockSignals(True)
        page.provider.setCurrentIndex(page.provider.findData(provider))
        page.provider.blockSignals(False)
        page.show_provider()

    def load_smart_models(self) -> None:
        """What each connected account offers, for the list on the Create page."""
        for provider in self.linked:
            if provider in self.smart_models:
                continue
            connection = (provider, self.settings.methods.get(provider, "key"), get_key(provider))

            def done(names: list[str], p=provider) -> None:
                self.smart_models[p] = names
                self.create_page.show_models()

            background(self, lambda c=connection: connect(*c).list_models(), done)

    def notify(self, text: str) -> None:
        self.toast.say(text)

    def _measured(self, sample) -> None:
        self.history.add(sample)
        self.net.setText(f"↓ {rate(sample.down)}   ↑ {rate(sample.up)}")
        for spark in self.sparks:
            spark.refresh()
        self.system_page.refresh()
        self._status()

    def _status(self) -> None:
        run = self.active
        self.state.setText(run.title[:44] if run else tr("engine_ready"))
        self.state.setIcon(theme.icon("runs" if run else "check", theme.HOVER if run else theme.GREEN))
        self.progress.setVisible(bool(run))
        if run:
            total = run.elapsed + run.remaining
            known = len(run.nodes) > 1 and total > 0
            self.progress.setRange(0, 100 if known else 0)
            self.progress.setValue(round(100 * run.elapsed / total) if known else 0)
        free = psutil.disk_usage(str(model_store.paths.home())).free / 1e9
        self.disk.setText(tr("disk", free))

    def account_changed(self) -> None:
        if not hasattr(self, "pages") or not self.centralWidget():
            return  # the settings page reports while the window is still being built
        settings = self.settings
        connected = settings.connected()
        linked = [p for p in PROVIDERS if p in self.linked and p != settings.provider]
        self.linked = [p for p in PROVIDERS if p in linked or (p == settings.provider and connected)]
        self.smart_models = {p: m for p, m in self.smart_models.items() if p in self.linked}
        self.account.setText(settings.model if connected else tr("connect_account"))
        self.account.setIcon(theme.icon("think", theme.KIND["think"] if connected else theme.AMBER))
        self.create_page.subtitle.setText(tr("sub", settings.model))
        self.create_page.say(tr("using_plan") if settings.uses_chatgpt_plan and connected else "")
        self.create_page.show_models()
        self.load_smart_models()

    @property
    def standard(self) -> list[Candidate]:
        """The one local model used for each job."""
        return hub.standards(self.candidates, self.settings.standards)

    def param_range(self) -> tuple[float, float]:
        return self.settings.min_params_b, self.settings.max_params_b or self.hw.suggested_max_params_b

    def model_for(self, task: str) -> Candidate | None:
        return next((c for c in self.standard if c.task == task), None)

    def auto_prune(self) -> None:
        settings = self.settings
        if not settings.auto_prune:
            return
        stored = model_store.list_models()
        chosen = model_store.select_prune(stored, settings.prune_days, settings.prune_max_gb or None)
        if chosen:
            try:
                self.notify(tr("auto_done", len(chosen), model_store.delete(chosen) / 1e9))
            except (OSError, ValueError) as e:
                self.notify(str(e))
            self.storage_page.reload()

    # --- Runs ---
    @property
    def busy(self) -> bool:
        return self.job is not None

    def smart_model(self) -> tuple[tuple, str]:
        settings = self.settings
        return (settings.provider, settings.method, get_key(settings.provider)), settings.model

    def can_think(self) -> bool:
        if self.settings.connected():
            return True
        self.go("settings")
        self.settings_page.show_provider()
        self.settings_page.message.setText(tr("need_key"))
        return False

    def launch(self, request: str, files: list[Path], speed: str = "", base: str | None = None,
               steps: tuple[str, ...] = (), plan: Plan | None = None, by: str = "", flow: tuple[dict, ...] = (),
               target: str = "", again: redo.Redo | None = None,
               models: dict[str, str] | None = None, stay: bool = False) -> runs.Run | None:
        """Queue a request. With `plan` the smart model is not asked; `by` names a sender outside the app. `again` is
        an earlier run with other models. With `stay` the window does not move to the run when it starts."""
        if problem := hardware.runtime_problem(self.hw):
            if not by:  # somebody who is not in front of the screen would wait for ever
                QMessageBox.warning(self, "Hugging Face Studio", tr(f"runtime_{problem}"))
            return None
        run = runs.create(request, files, speed or self.settings.speed,
                          by if plan else self.settings.model,
                          self.settings.knowledge if base is None else base, steps, flow, target or "", models)
        run.by = by
        if not plan and not again and not (self.settings.learn and experience.recall(run)) and not self.can_think():
            runs.delete(run)
            return None
        if plan:
            self.plans[run.id] = plan
        if again:
            self.redos[run.id] = again
        if stay:
            self.staying.add(run.id)
        self.runs.insert(0, run)
        self.queue.append(run)
        if self.busy:
            self.notify(tr("queued"))
            self.runs_page.reload()
        else:
            self._next()
        return run

    def _next(self) -> None:
        if self.busy or not self.queue:
            return
        run = self.active = self.queue.pop(0)
        run.created = time.time()
        connection, _ = self.smart_model()
        settings, candidates, standards = self.settings, self.candidates, dict(self.settings.standards)
        plan, again = self.plans.pop(run.id, None), self.redos.get(run.id)
        # A known request needs no smart model, so it also works without an account or a connection.
        learned = experience.recall(run) if settings.learn and not (plan or again or run.by) else None
        ask = settings.preview and not run.by  # nobody may be there to answer when Claude sends the work
        self.called = False

        def workers() -> list[Candidate]:
            found = candidates or hub.discover(self.hw, *self.param_range())
            helpers = peers.online() if peers.load() else []
            # A rented computer costs money: it is an option when the user can see the plan or asked for it.
            found = peers.extend(found, [(p, s) for p, s in helpers if ask or not p.rented or p.id == run.target])
            if plan or again:
                return found
            standard = hub.choices(found, standards, run.models)
            wanted = " ".join([run.request, *(s["model_id"] for s in run.flow)])
            return peers.reach(hub.offered(found, standard, wanted), found, helpers, run.target)

        self.job = job = Job(self, lambda emit: self.director.direct(
            None if plan or ((learned or again) and not settings.connected()) else connect(*connection), self.hw,
            workers(), settings.check_result, settings.share_previews, plan, learned, again,
        ))
        self.director = runs.Director(run, lambda: job.event.emit("changed", None), peers.online, ask)
        job.event.connect(self._plan_waits)
        job.event.connect(lambda *_: self.runs_page.update_run() if self.runs_page.run is run else None)
        job.succeeded.connect(lambda _: self._ended(None))
        job.failed.connect(self._ended)
        if run.id in self.staying:
            self.staying.discard(run.id)
            self.runs_page.reload()
        else:
            self.go("runs")
            self.runs_page.open(run)
        job.start()
        self._status()

    def _plan_waits(self, *_) -> None:
        """Call the user back when the plan is ready and they are somewhere else."""
        if self.director and self.director.draft and not self.called:
            self.called = True
            QApplication.alert(self)
            if self.settings.notify and not self.isActiveWindow():
                self.notified = self.active
                notify.send(tr("state_asks"), self.active.title)

    def stop(self) -> None:
        if self.director:
            self.director.cancel()

    def places_for(self, run: runs.Run, step_id: str) -> list[tuple[str, str]]:
        """Computers on which a step can be started again; empty when it is not under way."""
        active = self.director and run is self.active and any(n.id == step_id for n in run.nodes)
        return self.director.places(step_id) if active else []

    def open_bridge(self, on: bool) -> None:
        """Let Claude on this computer use the app, or stop that."""
        if on and not self.bridge:
            self.bridge = Bridge(self)
        elif not on and self.bridge:
            bridge, self.bridge = self.bridge, None
            bridge.stop()
            bridge.deleteLater()

    def remove(self, run: runs.Run) -> None:
        if run in self.queue:
            self.queue.remove(run)
        self.redos.pop(run.id, None)
        self.runs.remove(run)
        runs.delete(run)
        self.runs_page.reload()

    def _ended(self, error: Exception | None) -> None:
        job, self.job, run, self.active, self.director = self.job, None, self.active, None, None
        job.wait()
        job.deleteLater()
        if self.runs_page.run is run:
            self.runs_page.update_run()
        self.runs_page.reload()
        self._status()
        again = self.redos.pop(run.id, None)
        prefer = again.prefer if again and run.state == "done" else {}
        experience.learn(run, self.hw, plans=not again or bool(prefer))
        if prefer:
            for job, (task, before, now) in prefer.items():
                self.settings.standards[job] = now
                experience.prefer(task, before, now)
            self.settings.save()
        if run.state == "done":
            favorites.remember(run)
            names = ", ".join(now.split("/")[-1] for _, _, now in prefer.values())
            self.notify(f"{run.title}: {tr('state_done')}" + (f"  ·  {tr('swap_kept', names)}" if names else ""))
            QApplication.alert(self)
        if self.settings.notify and run.state in ("done", "failed"):
            text = (run.answer or run.error).replace("*", "").replace("#", "").strip().split("\n")[0]
            self.notified = run
            notify.send(f"{tr('state_' + run.state)}: {run.title}", text)
        if isinstance(error, MissingCredentials):
            self.can_think()
            self.settings_page.message.setText(tr("need_key"))
        elif isinstance(error, UsageLimit):
            box = QMessageBox(QMessageBox.Icon.Information, "ChatGPT", tr("limit_title"), parent=self)
            box.setInformativeText(tr("limit_text"))
            manage = box.addButton(tr("manage_usage"), QMessageBox.ButtonRole.AcceptRole)
            box.addButton(tr("cancel"), QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is manage:
                QDesktopServices.openUrl(QUrl(auth.ChatGPT.USAGE_URL))
        self.models_page.search()  # what is installed has changed
        if episode := self.episodes.pop(run.id, None):
            self.pages["series"].ended(run, *episode)
        self._next()

    # --- Other computers on the local network ---
    def share(self, on: bool) -> str:
        """Start or stop helping other computers. Returns what went wrong, if anything."""
        problem = ""
        if self.node and not on:
            node, self.node = self.node, None
            node.stop()
        elif on and not self.node:
            node = cluster.Node(self.hw, lambda: hub.discover(self.hw, *self.param_range()),
                                lambda sender, path: self.file_arrived.emit(sender, str(path)), self.node_changed.emit,
                                public=self.settings.rent)
            try:
                node.start()
                self.node = node
            except OSError as e:
                problem = str(e)
        self.settings.share_computer = bool(self.node)
        if not problem:
            self.settings.save()
        return problem

    def _file_arrived(self, sender: str, path: str) -> None:
        text = tr("cluster_arrived", sender, Path(path).name)
        self.notify(text)
        if self.settings.notify:
            self.notified = None
            notify.send(tr("cluster_arrived_title"), text)

    def notification_clicked(self) -> None:
        """Come to the front and show the run the notification was about."""
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        if self.notified in self.runs:
            self.show_run(self.notified)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, "pages"):
            self.settings_page.check_clipboard()

    def closeEvent(self, event) -> None:
        self.queue.clear()
        self.settings_page.cancel.set()
        self.runs_page.result.clear()
        self.sampler.stop()
        if self.director:
            self.director.cancel()
        if self.node:
            self.node.stop()
        if self.bridge:
            self.bridge.stop()
            self.bridge = None
        runner.WORKERS.stop()
        for job in self.findChildren(Job):
            job.wait(5000)
        super().closeEvent(event)


def main() -> None:
    identity.enter()
    app = QApplication([identity.NAME, *sys.argv[1:]])
    app.setApplicationName(identity.NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(QPixmap.fromImage(theme.app_icon(512))))
    QPixmapCache.setCacheLimit(120_000)
    settings = Settings.load()
    theme.apply(app, settings.theme)
    set_language(settings.language)
    window = Window(settings)
    window.show()
    notify.on_click(window.notification_clicked)
    window.create_page.prompt.setFocus()
    QTimer.singleShot(0, window.models_page.search)
    QTimer.singleShot(1500, window.explore_page.update_community)
    QTimer.singleShot(1000, window.tell_outcome)
    QTimer.singleShot(4000, window.look_for_update)
    daily = QTimer(window, interval=12 * 3600 * 1000)
    daily.timeout.connect(window.look_for_update)
    daily.start()
    code = app.exec()
    # A request to the smart model may still be waiting for its answer; tearing down its thread would abort the process.
    sys.stdout.flush()
    os._exit(code)
