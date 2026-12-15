"""The Series Builder: write a story in episodes and make videos that go on where the last one ended."""

import time
from dataclasses import asdict

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from . import knowledge, media, planner, series, theme, timing, usage
from .i18n import tr
from .live import fade_from
from .providers import connect
from .schema import SeriesDraft
from .widgets import (
    Card,
    Grid,
    Page,
    ResultView,
    Segments,
    background,
    button,
    clear,
    column,
    label,
    plain,
    row,
    scroll,
)

MARGINS = (30, 24, 30, 20)


def still(item: series.Series, number: int, size: QSize) -> QLabel:
    """Last picture of an episode."""
    widget = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
    widget.setObjectName("frame")
    widget.setFixedSize(size)
    picture = QPixmap(str(item.frame(number))) if item.ready(number) else QPixmap()
    widget.setPixmap(theme.pixmap("video", theme.MUTED, 24) if picture.isNull() else picture.scaled(
        size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    return widget


class SeriesPage(Page):
    def __init__(self, window):
        super().__init__(window)
        self.series: series.Series | None = None
        self.later = QTimer(self, interval=600, singleShot=True)
        self.later.timeout.connect(self._save)
        self.bars: dict[int, tuple[QProgressBar, QLabel]] = {}  # episodes being made, kept up to date
        self.since = 0.0  # when the smart model began to write
        self.ticker = QTimer(self, interval=1000)
        self.ticker.timeout.connect(self._tick)
        self.ticker.start()
        self.views = QStackedWidget()
        self.views.addWidget(self._overview())
        self.views.addWidget(self._detail())
        self.setLayout(column((self.views, 1)))
        self.reload()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.reload()  # a run may have been deleted meanwhile

    # --- All series, and a new one ---
    def _overview(self) -> QWidget:
        self.idea = QPlainTextEdit(placeholderText=tr("series_idea"))
        self.idea.setFixedHeight(84)
        self.count, self.length = QComboBox(), QComboBox()
        for number in (2, 3, 4, 5, 6, 8, 10, series.MAX_AT_ONCE):
            self.count.addItem(str(number), number)
        self.count.setCurrentIndex(self.count.findData(5))
        for seconds in (20, 30, 45, 60, 90):
            self.length.addItem(tr("series_seconds", seconds), seconds)
        self.length.setCurrentIndex(self.length.findData(45))
        self.shape, self.tall = Segments([("tall", tr("series_shape_tall")), ("wide", tr("series_shape_wide"))],
                                         "tall"), True
        self.shape.changed.connect(lambda which: setattr(self, "tall", which == "tall"))
        self.write = button(tr("series_write"), "create", "primary", color="white")
        self.write.clicked.connect(self._write)
        self.message = label(name="muted")
        self.writing = QProgressBar(textVisible=False, minimum=0, maximum=0)
        self.writing.hide()
        form = Card(column(
            self.idea,
            row(label(tr("series_count"), "muted", wrap=False), self.count,
                label(tr("series_length"), "muted", wrap=False), self.length, self.shape, 1, self.write),
            self.writing, self.message, spacing=12, margins=(16, 16, 16, 12)))
        self.none = label(tr("series_none"), "muted")
        self.grid = Grid(250, 190)
        body = QWidget()
        body.setLayout(column(
            label(tr("series_head"), "h1"), label(tr("series_intro"), "muted"), form,
            label(tr("series_mine"), "h2"), self.none, self.grid, 1, spacing=14, margins=MARGINS))
        return scroll(body)

    def reload(self) -> None:
        self.setUpdatesEnabled(False)  # build the page whole before it is drawn, so nothing jumps
        try:
            self._reload()
        finally:
            self.setUpdatesEnabled(True)

    def _reload(self) -> None:
        if self.series:
            self._show()
            return
        self.views.setCurrentIndex(0)
        found = series.load_all()
        self.none.setVisible(not found)
        cards = []
        for item in found:
            ready = [i for i in range(len(item.episodes)) if item.ready(i)]
            card = Card(column(
                still(item, ready[-1] if ready else 0, QSize(70, 104)) if item.episodes else label(),
                plain(item.title, "h3", wrap=False),
                label(tr("series_progress", len(ready), len(item.episodes)), "small"), 1,
                spacing=8, margins=(14, 14, 14, 12)), clickable=True)
            card.clicked.connect(lambda i=item.id: self.open(i))
            cards.append(card)
        self.grid.set_items(cards)

    def _ask(self, idea: str, count: int, seconds: int, before: dict | None, done) -> None:
        window = self.window_
        if not window.can_think():
            return
        connection, model = window.smart_model()
        base = knowledge.load(window.settings.knowledge)
        self._writing(True)

        def work() -> SeriesDraft:
            usage.context.set({"purpose": "series", "title": idea[:60]})
            return planner.draft_series(connect(*connection), model, idea, count, seconds, before,
                                        base.for_model() if base else None)

        def end(draft, text: str = "") -> None:
            self._writing(False)
            for note in (self.message, self.note):
                note.setText(text)
            if draft:
                done(draft)

        background(self, work, end, lambda error: end(None, str(error)))

    def _writing(self, on: bool) -> None:
        """While the smart model writes: a moving bar, the seconds so far, and nothing to press twice."""
        self.since = time.time() if on else 0.0
        for widget in (self.write, self.more, self.idea, self.count, self.length, self.shape):
            widget.setEnabled(not on)
        for bar in (self.writing, self.more_bar):
            bar.setVisible(on)
        if not on and self.series:
            self.more.setEnabled(len(self.series.episodes) < series.MAX_EPISODES)
        self._tick()

    def _tick(self) -> None:
        if self.since:
            text = f"{tr('series_writing')} {timing.human(time.time() - self.since)}"
            for note in (self.message, self.note):
                note.setText(text)
        if not self.isVisible() or not self.series:
            return
        window = self.window_
        for number, (bar, about) in self.bars.items():
            episode = self.series.episodes[number] if number < len(self.series.episodes) else None
            run = window.active if episode and window.active and window.active.id == episode.run else None
            if not run:
                continue
            total = run.elapsed + run.remaining
            known = len(run.nodes) > 1 and total > 0
            bar.setRange(0, 100 if known else 0)
            bar.setValue(round(100 * run.elapsed / total) if known else 0)
            asks = window.director and window.director.run_ is run and window.director.draft
            about.setText(tr("state_asks") if asks else " · ".join(
                [tr("state_running"), *([tr("left", timing.human(run.remaining))] if known else [])]))

    def _write(self) -> None:
        idea = self.idea.toPlainText().strip()
        if not idea:
            self.idea.setFocus()
            return
        seconds, tall = self.length.currentData(), self.tall

        def done(draft: SeriesDraft) -> None:
            self.idea.clear()
            self.open(series.create(draft, idea, seconds, tall).id)

        self._ask(idea, self.count.currentData(), seconds, None, done)

    # --- One series ---
    def _detail(self) -> QWidget:
        back = button(tr("back"), "back", "ghost")
        back.clicked.connect(self.close_series)
        self.title = QLineEdit()
        self.title.textEdited.connect(lambda text: self._edit(self.series, "title", text))
        self.cast, self.look = QPlainTextEdit(), QPlainTextEdit()
        for name, box in (("cast", self.cast), ("look", self.look)):
            box.setFixedHeight(64)
            box.textChanged.connect(lambda n=name, b=box: self._edit(self.series, n, b.toPlainText()))
        self.facts = label(name="small", wrap=False)
        self.all = button(tr("series_all"), "play", "primary", color="white")
        self.all.clicked.connect(self._all)
        self.join = button(tr("series_join"), "video")
        self.join.clicked.connect(self._join)
        remove = button(icon="trash", name="ghost", tip=tr("delete"))
        remove.clicked.connect(self._delete)
        self.note = label(name="muted")
        self.more = button(tr("series_more"), "plus")
        self.more.clicked.connect(self._more)
        self.drop = button(tr("series_drop"), "trash", "ghost")
        self.drop.clicked.connect(self._drop)
        self.more_bar = QProgressBar(textVisible=False, minimum=0, maximum=0)
        self.more_bar.hide()
        self.cards = column(spacing=10)
        left = QWidget()
        left.setLayout(column(label(tr("series_cast"), "muted"), self.cast, label(tr("series_look"), "muted"),
                              self.look, self.cards, row(self.more, self.drop, 1), self.more_bar, 1, spacing=10,
                              margins=(0, 0, 10, 0)))
        self.result = ResultView()
        self.result.said.connect(self.window_.notify)
        formats = QMenu(self)
        formats.aboutToShow.connect(lambda: self.result.fill_formats(formats))
        self.keep = button(tr("save_as"), "save")
        self.keep.setMenu(formats)
        right = QWidget()
        right.setLayout(column((self.result, 1), row(self.keep, 1), spacing=10, margins=(10, 0, 0, 0)))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(scroll(left))
        split.addWidget(right)
        split.setSizes([560, 440])
        split.setChildrenCollapsible(False)
        page = QWidget()
        page.setLayout(column(row(back, (self.title, 1), self.facts, remove), row(self.all, self.join, (self.note, 1)),
                              (split, 1), spacing=12, margins=MARGINS))
        return page

    def _fade(self) -> None:
        """Let the list and one series dissolve into each other instead of jumping."""
        if self.isVisible():
            fade_from(self.views.grab(), self.views, self.views.rect())  # stays above the page that comes next

    def open(self, id: str) -> None:
        if self.views.currentIndex() == 0:
            self._fade()
        self.series = None  # so that filling the boxes is not taken for typing
        item = series.load(id)
        if not item:
            self.reload()
            return
        self.title.setText(item.title)
        self.cast.setPlainText(item.cast)
        self.look.setPlainText(item.look)
        self.note.clear()
        self.result.clear()
        self.series = item
        self.reload()

    def close_series(self) -> None:
        self._fade()
        self._save()
        self.result.clear()
        self.series = None
        self.reload()

    def _edit(self, target, name: str, text: str) -> None:
        if self.series and target:
            setattr(target, name, text)
            self.later.start()

    def _save(self) -> None:
        self.later.stop()
        if self.series:
            self.series.save()

    def _busy(self, number: int) -> bool:
        window, name = self.window_, self.series.episodes[number].run
        return bool(name) and any(r.id == name for r in [window.active, *window.queue] if r)

    def _show(self) -> None:
        item, window = self.series, self.window_
        clear(self.cards)
        self.bars.clear()
        total = len(item.episodes)
        ready = sum(map(item.ready, range(total)))
        busy = any(map(self._busy, range(total)))
        if not busy:  # the waiting run was taken out of the queue
            window.marathon.discard(item.id)
        going = item.id in window.marathon
        self.facts.setText(tr("series_progress", ready, total))
        self.all.setText(tr("series_pause" if going else "series_rest" if ready else "series_all"))
        self.all.setEnabled(going or (ready < total and not busy))
        self.join.setEnabled(ready > 1)
        self.more.setEnabled(total < series.MAX_EPISODES and not self.since)
        self.drop.setEnabled(total > 1 and not self._busy(total - 1))
        for number in range(total):
            self.cards.addWidget(self._card(number))
        self.views.setCurrentIndex(1)
        self._tick()

    def _card(self, number: int) -> Card:
        item, episode = self.series, self.series.episodes[number]
        title = QLineEdit(episode.title)
        title.textEdited.connect(lambda text: self._edit(episode, "title", text))
        story = QPlainTextEdit(episode.story)
        story.setFixedHeight(92)
        story.textChanged.connect(lambda: self._edit(episode, "story", story.toPlainText()))
        ready, busy = item.ready(number), self._busy(number)
        run = next((r for r in self.window_.runs if r.id == episode.run), None)
        note = ""
        if busy:
            note = tr("state_running" if self.window_.active and self.window_.active.id == episode.run
                      else "state_queued")
        elif item.stale(number):
            note = tr("series_stale")
        elif run and run.id != episode.made and run.state in ("done", "failed"):
            note = run.error if run.state == "failed" and run.error else tr("series_no_video")
        elif number and not item.ready(number - 1) and not ready:
            note = tr("series_wait")
        make = button(tr("series_remake" if ready else "series_make"), "again" if ready else "play")
        make.setEnabled(not busy and (not number or item.ready(number - 1)))
        make.clicked.connect(lambda: self.make(number))
        watch = button(tr("series_watch"), "play", "ghost")
        watch.setVisible(ready)
        watch.clicked.connect(lambda: self.watch(number))
        process = button(icon="runs", name="ghost", tip=tr("series_process"))
        process.setVisible(bool(run))
        process.clicked.connect(lambda: self.window_.show_run(run))
        size = QSize(70, 124) if item.tall else QSize(124, 70)
        about = plain(note, "small")
        about.setVisible(bool(note))
        bar = QProgressBar(textVisible=False, minimum=0, maximum=0)
        bar.setVisible(busy)
        if busy:
            self.bars[number] = (bar, about)
        return Card(row(
            column(still(item, number, size), 1),
            (column(row(label(f"{number + 1}", "h3", wrap=False), (title, 1)), story, bar, about,
                    row(make, watch, process, 1), spacing=8), 1),
            spacing=14, margins=(14, 14, 14, 12)))

    def watch(self, number: int) -> None:
        self.result.show_output(series.output(self.series.video(number), number + 1), play=True)

    def _more(self) -> None:
        item = self.series
        before = {k: v for k, v in asdict(item).items() if k in ("title", "idea", "cast", "look")}
        before["episodes"] = [{"title": e.title, "story": e.told or e.story} for e in item.episodes]

        def done(draft: SeriesDraft) -> None:
            series.extend(item, draft)
            self.reload()

        self._ask(item.idea or item.title, 1, item.seconds, before, done)

    def _drop(self) -> None:
        self.result.clear()
        self.series.episodes.pop()
        self._save()
        self._show()

    def _delete(self) -> None:
        answer = QMessageBox.question(self, self.series.title, tr("series_delete"))
        if answer == QMessageBox.StandardButton.Yes:
            self.later.stop()
            self.result.clear()
            self.window_.marathon.discard(self.series.id)
            series.delete(self.series)
            self.series = None
            self.reload()

    def _join(self) -> None:
        item = self.series
        self.result.clear()  # Windows does not replace a file that is being played
        self.join.setEnabled(False)
        self.note.setText(tr("series_joining"))

        def done(path) -> None:
            self.join.setEnabled(True)
            self.note.clear()
            if self.series is item:
                self.result.show_output(series.output(path, "s"), play=True)

        def failed(error) -> None:
            self.join.setEnabled(True)
            self.note.setText(str(error))

        background(self, lambda: series.whole(item), done, failed)

    # --- Making episodes ---
    def _all(self) -> None:
        marathon, item = self.window_.marathon, self.series
        if item.id in marathon:
            marathon.discard(item.id)
            self._show()
        elif (number := item.following()) is not None:
            if self.make(number):
                marathon.add(item.id)
            self._show()

    def make(self, number: int, item: series.Series | None = None) -> bool:
        self._save()
        item = item or self.series
        run = self.window_.launch(series.request(item, number), series.attachments(item, number), stay=True)
        if run:
            self.adopt(item, number, run)
        return bool(run)

    def adopt(self, item: series.Series, number: int, run, after: str | None = None) -> None:
        """The result of this run will be this episode."""
        before = item.episodes[number - 1].made if number else ""
        self.window_.episodes[run.id] = (item.id, number, before if after is None else after)
        item.episodes[number].run = run.id
        item.save()
        self.reload()

    def repeated(self, old, run) -> None:
        """An episode was started again from the list of processes, perhaps with other models."""
        for item in [self.series] if self.series else []:
            if self._repeat(item, old, run):
                return
        for item in series.load_all():
            if self._repeat(item, old, run):
                return

    def _repeat(self, item: series.Series, old, run) -> bool:
        number = next((i for i, e in enumerate(item.episodes) if old.id in (e.made, e.run)), None)
        if number is None:
            return False
        episode = item.episodes[number]
        self.adopt(item, number, run, episode.after if old.id == episode.made else None)
        return True

    def ended(self, run, id: str, number: int, after: str) -> None:
        item = self.series if self.series and self.series.id == id else series.load(id)
        if not item or number >= len(item.episodes):
            self.window_.marathon.discard(id)
            return
        self.result.clear()
        try:
            made = run.state == "done" and series.finish(item, number, run, after)
        except (OSError, ValueError, media.MediaError) as error:
            made = False
            self.window_.notify(str(error))
        following = item.following()
        if id in self.window_.marathon and not (made and following is not None and self.make(following, item)):
            self.window_.marathon.discard(id)
        self.reload()
