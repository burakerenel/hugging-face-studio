"""Building blocks of the interface: cards, players, viewers and the pipeline drawing."""

import json
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import auth, export, media, theme, timing, usage
from .i18n import TEXT, tr
from .providers import MissingCredentials
from .runner import Cancelled
from .schema import Output


def table(*columns: str, stretch: int) -> QTableWidget:
    widget = QTableWidget(0, len(columns))
    widget.setHorizontalHeaderLabels(columns)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.verticalHeader().hide()
    widget.setShowGrid(False)
    widget.setAlternatingRowColors(True)
    header = widget.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return widget


class Page(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("page")


class Job(QThread):
    """Runs a function off the interface thread. `function(emit)` may report with emit(kind, data)."""

    event = Signal(str, object)
    succeeded = Signal(object)
    failed = Signal(object)

    def __init__(self, parent: QObject, function):
        super().__init__(parent)
        self._function = function

    def run(self) -> None:
        try:
            result = self._function(self.event.emit)
        except Exception as e:
            if not isinstance(e, (Cancelled, MissingCredentials, auth.LoginCancelled)):
                traceback.print_exc()
            self.failed.emit(e)
        else:
            self.succeeded.emit(result)


def background(parent: QObject, function, done=None, failed=None) -> Job:
    """Run function() in the background and call done(result) or failed(error) in the interface thread."""
    job = Job(parent, lambda emit: function())
    job.succeeded.connect(lambda result: done(result) if done else None)
    job.failed.connect(lambda error: failed(error) if failed else None)
    job.finished.connect(job.deleteLater)
    job.start()
    return job


def label(text: str = "", name: str = "", wrap: bool = True) -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def plain(text: str, name: str = "", wrap: bool = True):
    """A label for text written by strangers: never read as HTML."""
    widget = label(text, name, wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(text: str = "", icon: str = "", name: str = "", tip: str = "", color: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        widget.setIcon(theme.icon(icon, color))
        widget.setIconSize(QSize(18, 18))
    if tip:
        widget.setToolTip(tip)
        widget.setAccessibleName(tip)
    return widget


def row(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    return _fill(QHBoxLayout(), items, spacing, margins)


def column(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    return _fill(QVBoxLayout(), items, spacing, margins)


def _fill(layout, items, spacing, margins):
    """Items may be widgets, layouts, numbers (stretch) or (item, stretch)."""
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        item, stretch = item if isinstance(item, tuple) else (item, 0)
        if isinstance(item, int):
            layout.addStretch(item)
        elif isinstance(item, QLayout):
            layout.addLayout(item, stretch)
        else:
            layout.addWidget(item, stretch)
    return layout


def scroll(widget: QWidget) -> QScrollArea:
    area = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


def closer(dialog) -> QPushButton:
    """macOS shows a dialog that belongs to a window without a title bar, so it needs a way out of its own."""
    knob = button(icon="close", name="ghost", tip=tr("close"))
    knob.setAutoDefault(False)
    knob.clicked.connect(dialog.reject)
    return knob


def let_go(parent: QWidget | None) -> None:
    """Take the focus from what is about to be removed. Qt would hand it on, and the page would scroll after it."""
    focused = QApplication.focusWidget()
    if parent and focused and parent.isAncestorOf(focused):
        focused.clearFocus()


def clear(layout: QLayout) -> None:
    let_go(layout.parentWidget())
    while item := layout.takeAt(0):
        if widget := item.widget():
            widget.hide()
            widget.deleteLater()
        elif item.layout():
            clear(item.layout())


class Card(QFrame):
    clicked = Signal()

    def __init__(self, layout: QLayout | None = None, clickable: bool = False, name: str = "card"):
        super().__init__()
        self.setObjectName(name)
        self.clickable = clickable
        if clickable:
            self.setProperty("hover", True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if layout:
            self.setLayout(layout)

    def mouseReleaseEvent(self, event) -> None:
        if self.clickable and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:
        if self.clickable and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class Grid(QWidget):
    """Equal cards in as many columns as fit."""

    def __init__(self, minimum: int = 250, height: int = 0, spacing: int = 14):
        super().__init__()
        self.minimum, self.fixed, self.spacing = minimum, height, spacing
        self.items: list[QWidget] = []

    def set_items(self, items: list[QWidget]) -> None:
        let_go(self)
        for old in self.items:
            old.hide()
            old.deleteLater()
        self.items = items
        for item in items:
            item.setParent(self)
            item.show()
        self._arrange()

    def show_more(self, items: list[QWidget], keep: list[QWidget]) -> None:
        """Replace everything except the cards in `keep`, which stay in front."""
        for old in self.items:
            if old not in keep:
                old.hide()
                old.deleteLater()
        self.items = [*keep, *items]
        for item in items:
            item.setParent(self)
            item.show()
        self._arrange()

    def replace(self, index: int, item: QWidget) -> None:
        old, self.items[index] = self.items[index], item
        item.setParent(self)
        item.setGeometry(old.geometry())
        item.show()
        old.hide()
        old.deleteLater()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        if not self.items:
            self.setFixedHeight(0)
            return
        columns = max(1, (self.width() + self.spacing) // (self.minimum + self.spacing))
        width = (self.width() - self.spacing * (columns - 1)) // columns
        y = 0
        for start in range(0, len(self.items), columns):
            line = self.items[start : start + columns]
            height = self.fixed or max(i.heightForWidth(width) if i.hasHeightForWidth() else i.sizeHint().height()
                                       for i in line)
            for i, item in enumerate(line):
                item.setGeometry(i * (width + self.spacing), y, width, height)
            y += height + self.spacing
        if self.height() != y:
            self.setFixedHeight(y)


class Ghost(QWidget):
    """The shape of a card that is still loading, with a light moving over it."""

    def __init__(self, picture: bool = False):
        super().__init__()
        self.picture = picture
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:
        self.timer.start()

    def hideEvent(self, event) -> None:
        self.timer.stop()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(theme.LINE), 1))
        painter.setBrush(QColor(theme.CARD))
        painter.drawRoundedRect(area, 14, 14)
        # The same clock for all of them, so the light crosses the whole page.
        spot = (time.monotonic() % 1.6) / 1.6 * 3 - 1 - self.x() / max(1, self.parentWidget().width()) * 0.6
        shine = QLinearGradient(area.width() * (spot - 0.35), 0, area.width() * (spot + 0.35), 0)
        for place, color in ((0, theme.RAISED), (0.5, theme.LINE), (1, theme.RAISED)):
            shine.setColorAt(place, QColor(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shine)
        w, h = area.width() - 28, area.height()
        top = round(h * 0.6) if self.picture else 0
        if top:
            painter.drawRoundedRect(QRectF(14, 14, w, top - 8), 9, 9)
        for i, part in enumerate((0.45, 0.85, 0.65) if not top else (0.8, 0.45)):
            painter.drawRoundedRect(QRectF(14, top + 18 + i * 24, w * part, 11), 5, 5)
        painter.end()


class Segments(QWidget):
    """A few choices of which one is active."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, tips: dict[str, str] | None = None,
                 style: str = "chip", icons: dict[str, str] | None = None):
        super().__init__()
        self.buttons = {}
        layout = row(spacing=6)
        for key, text in options:
            icon = (icons or {}).get(key, "")
            item = button(text, icon, style, (tips or {}).get(key, ""), theme.KIND.get(icon, ""))
            item.setCheckable(True)
            item.setAutoExclusive(True)
            item.setChecked(key == value)
            bold = item.font()
            bold.setBold(True)
            item.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(text) + 36)  # the chosen one turns bold
            item.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.buttons[key] = item
            layout.addWidget(item)
        self.setLayout(layout)


class ImageView(QWidget):
    """A picture that fits its box. With `before`, dragging the handle compares the two."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(180)
        self.after, self.before, self.split = QPixmap(), QPixmap(), 0.5

    def show_image(self, path: Path, before: Path | None = None) -> None:
        self.after, self.before = QPixmap(str(path)), QPixmap(str(before)) if before else QPixmap()
        self.setCursor(Qt.CursorShape.SplitHCursor if before else Qt.CursorShape.ArrowCursor)
        self.update()

    def _area(self) -> QRectF:
        size = QSize(self.after.size()).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(),
                      size.height())

    def paintEvent(self, event) -> None:
        if self.after.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        area = self._area()
        painter.setClipRect(area)
        if self.after.hasAlpha():  # checkerboard behind transparency
            for y in range(int(area.top()), int(area.bottom()) + 1, 14):
                for x in range(int(area.left()), int(area.right()) + 1, 14):
                    odd = (x // 14 + y // 14) % 2
                    painter.fillRect(x, y, 14, 14, QColor(theme.SQUARE1 if odd else theme.SQUARE2))
        painter.drawPixmap(area, self.after, QRectF(self.after.rect()))
        if not self.before.isNull():
            x = area.left() + area.width() * self.split
            painter.setClipRect(QRectF(area.left(), area.top(), x - area.left(), area.height()))
            painter.drawPixmap(area, self.before, QRectF(self.before.rect()))
            painter.setClipRect(area)
            painter.setPen(QPen(QColor("white"), 2))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            painter.setBrush(QColor("white"))
            painter.drawEllipse(QPointF(x, area.center().y()), 11, 11)

    def mousePressEvent(self, event) -> None:
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self.before.isNull():
            area = self._area()
            self.split = min(1.0, max(0.0, (event.position().x() - area.left()) / max(1.0, area.width())))
            self.update()


class Waveform(QWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(110)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.peaks: list[float] = [0.04] * 160
        self.position = 0.0

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        step, middle = self.width() / len(self.peaks), self.height() / 2
        for i, value in enumerate(self.peaks):
            played = i / len(self.peaks) < self.position
            painter.setBrush(QColor(theme.KIND["audio"] if played else theme.FAINT))
            height = max(3.0, value * self.height() * 0.88)
            painter.drawRoundedRect(QRectF(i * step, middle - height / 2, max(1.5, step * 0.62), height), 1.5, 1.5)

    def mousePressEvent(self, event) -> None:
        self.seek.emit(min(1.0, max(0.0, event.position().x() / max(1, self.width()))))


class Screen(QWidget):
    """Paints video frames itself: QVideoWidget's native surface stays black next to the 3D viewer on macOS."""

    def __init__(self, sink: QVideoSink):
        super().__init__()
        self.image = QImage()
        self.setWindowTitle("Hugging Face Studio")
        sink.videoFrameChanged.connect(self._show)

    def _show(self, frame) -> None:
        if frame.isValid():  # the last picture stays when the player stops
            self.image = frame.toImage()
            self.update()

    def clear(self) -> None:
        self.image = QImage()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("black"))
        if not self.image.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
            painter.drawImage(QRect(QPoint((self.width() - size.width()) // 2, (self.height() - size.height()) // 2),
                                    size), self.image)
        painter.end()

    def mouseDoubleClickEvent(self, event) -> None:
        if self.isWindow():
            self.close()

    def keyPressEvent(self, event) -> None:
        if self.isWindow() and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_F, Qt.Key.Key_Space):
            self.close()
        else:
            super().keyPressEvent(event)


class Player(QWidget):
    """Video and sound player with the usual controls."""

    def __init__(self, compact: bool = False):
        super().__init__()
        self.output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.video = Screen(self.sink)
        self.large: Screen | None = None
        self.video.setMinimumHeight(60 if compact else 200)
        self.wave = Waveform()
        self.wave.seek.connect(lambda part: self.player.setPosition(round(part * self.player.duration())))
        self.screen = QStackedWidget()
        self.screen.addWidget(self.video)
        self.screen.addWidget(self.wave)
        self.toggle = button(icon="play", name="ghost", tip=tr("play"))
        self.toggle.clicked.connect(self.play_or_pause)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time = label("0:00", "small", wrap=False)
        self.loop = button(icon="again", name="ghost", tip=tr("loop"))
        self.loop.setCheckable(True)
        self.loop.toggled.connect(self._set_loop)
        self.volume = QSlider(Qt.Orientation.Horizontal, value=80, maximum=100)
        self.volume.setFixedWidth(80)
        self.volume.valueChanged.connect(lambda v: self.output.setVolume(v / 100))
        self.output.setVolume(0.8)
        self.full = button(icon="full", name="ghost", tip=tr("fullscreen"))
        self.full.clicked.connect(self._fullscreen)
        sound = QLabel(pixmap=theme.pixmap("sound", theme.MUTED, 16))
        controls = row(self.toggle, (self.slider, 1), self.time, self.loop, sound, self.volume, self.full)
        self.setLayout(column((self.screen, 1), controls))
        self.player.positionChanged.connect(self._moved)
        self.player.durationChanged.connect(lambda d: self.slider.setMaximum(max(1, d)))
        self.player.playbackStateChanged.connect(self._state)

    def open(self, path: Path, video: bool, play: bool = False) -> None:
        self.screen.setCurrentWidget(self.video if video else self.wave)
        self.full.setVisible(video)
        self.loop.setChecked(video)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        if not video:
            self.wave.peaks, self.wave.position = [0.04] * 160, 0.0

            def show(values):
                self.wave.peaks = values
                self.wave.update()

            background(self, lambda: media.peaks(path), show)
        if play:
            self.player.play()
        elif video:
            self.player.pause()  # shows the first frame

    def hideEvent(self, event) -> None:
        """A looping video nobody sees only wastes power."""
        self.player.pause()

    def stop(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())
        self.video.clear()
        if self.large:
            self.large.close()

    def _fullscreen(self) -> None:
        if self.large is None:
            self.large = Screen(self.sink)
        self.large.image = self.video.image
        self.large.showFullScreen()

    def play_or_pause(self) -> None:
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.player.pause() if playing else self.player.play()

    def _set_loop(self, on: bool) -> None:
        self.player.setLoops(QMediaPlayer.Loops.Infinite if on else QMediaPlayer.Loops.Once)

    def _state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.toggle.setIcon(theme.icon("pause" if playing else "play"))

    def _moved(self, position: int) -> None:
        if not self.slider.isSliderDown():
            self.slider.setValue(position)
        total = max(1, self.player.duration())
        self.wave.position = position / total
        self.wave.update()
        self.time.setText(f"{position // 60000}:{position // 1000 % 60:02} / {total // 60000}:{total // 1000 % 60:02}")


class DataView(QWidget):
    """Labels as bars, found objects on the picture, transcripts as text."""

    def __init__(self):
        super().__init__()
        self.image = ImageView()
        self.body = QVBoxLayout()
        self.body.setSpacing(7)
        holder = QWidget()
        holder.setLayout(self.body)
        self.list = scroll(holder)
        self.text = QPlainTextEdit(readOnly=True)
        self.cells = QTableWidget(editTriggers=QTableWidget.EditTrigger.NoEditTriggers)
        self.cells.verticalHeader().hide()
        self.cells.setShowGrid(False)
        self.cells.setAlternatingRowColors(True)
        self.setLayout(row((self.image, 3), (self.list, 2), (column(self.text, (self.cells, 2)), 3), spacing=14))

    def _table(self, rows: list[dict]) -> None:
        names = list(dict.fromkeys(k for r in rows[:200] for k in r))
        self.cells.setColumnCount(len(names))
        self.cells.setHorizontalHeaderLabels(names)
        self.cells.setRowCount(min(200, len(rows)))
        for line, item in enumerate(rows[:200]):
            for place, name in enumerate(names):
                cell = QTableWidgetItem(str(item.get(name, "")))
                cell.setToolTip(cell.text())
                self.cells.setItem(line, place, cell)
        self.cells.resizeColumnsToContents()
        for place in range(len(names)):
            self.cells.setColumnWidth(place, min(260, self.cells.columnWidth(place)))

    def show_output(self, output: Output) -> None:
        data = output.data
        clear(self.body)
        marked = output.path.with_name(output.path.stem + "-marked.png")
        picture = marked if marked.is_file() else (output.previews[0] if output.previews else None)
        self.image.setVisible(bool(picture))
        if picture:
            self.image.show_image(picture)
        text, rows = data.get("text"), data.get("rows") or data.get("examples") or data.get("first_rows")
        rows = rows if isinstance(rows, list) else None
        self.cells.setVisible(bool(rows))
        self.text.setVisible(text is not None)
        self.list.setVisible(text is None and (not rows or bool(data.get("labels"))))
        if rows:
            self._table(rows)
        if text is not None:
            lines = [f"{int(c['start']) // 60}:{int(c['start']) % 60:02}  {c['text']}" for c in data.get("chunks", [])]
            self.text.setPlainText("\n".join(lines) or text)
            return
        if objects := data.get("objects"):
            counts: dict[str, int] = {}
            for item in objects:
                counts[item["label"]] = counts.get(item["label"], 0) + 1
            for name, count in sorted(counts.items(), key=lambda c: -c[1]):
                self.body.addLayout(row(label(name, "h3"), 1, label(str(count), "badge")))
        for item in data.get("labels", []):
            bar = QProgressBar(maximum=1000, value=round(item["score"] * 1000), textVisible=False)
            self.body.addLayout(column(row(label(item["label"]), 1, label(f"{item['score']:.0%}", "muted")), bar,
                                       spacing=4))
        if not data.get("objects") and not data.get("labels") and not rows:
            self.body.addWidget(label(tr("nothing_found"), "muted"))
        self.body.addStretch()


class ModelView(QWidget):
    """3D viewer: drag to turn, scroll to zoom."""

    def __init__(self):
        super().__init__()
        self.setLayout(column())
        self.view = None
        self.hint = label(tr("drag_3d"), "small")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def open(self, output: Output) -> None:
        if self.view is None:
            try:
                from PySide6.QtQuickWidgets import QQuickWidget

                self.view = QQuickWidget()
                self.view.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
                self.view.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("viewer3d.qml"))))
                if not self.view.rootObject():
                    raise RuntimeError("; ".join(e.toString() for e in self.view.errors()))
            except (ImportError, RuntimeError) as e:
                print(f"3D viewer: {e}", flush=True)
                self.view = ImageView()
            self.layout().addWidget(self.view, 1)
            self.layout().addWidget(self.hint)
        if isinstance(self.view, ImageView):
            if output.previews:
                self.view.show_image(output.previews[0])
        else:
            self.view.rootObject().setProperty("back", QColor(theme.SIDE))
            self.view.rootObject().setProperty("source", QUrl.fromLocalFile(str(output.path)))
            self.view.rootObject().setProperty("spin", True)


class ResultView(QStackedWidget):
    """Shows any kind of output with the right viewer."""

    said = Signal(str)  # how saving went

    def __init__(self):
        super().__init__()
        self.empty = label(tr("result_here"), "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image, self.player, self.model, self.data = ImageView(), Player(), ModelView(), DataView()
        self.movie = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        for widget in (self.empty, self.image, self.player, self.model, self.data, self.movie):
            self.addWidget(widget)
        self.path: Path | None = None
        self.output: Output | None = None

    def clear(self) -> None:
        self.player.stop()
        self.path = self.output = None
        self.setCurrentWidget(self.empty)

    def show_output(self, output: Output, before: Path | None = None, play: bool = False) -> None:
        self.player.stop()
        self.path, self.output = output.path, output
        if not output.path.exists():
            self.clear()
        elif output.path.suffix.lower() == ".gif":
            from PySide6.QtGui import QMovie

            movie = QMovie(str(output.path), parent=self)
            self.movie.setMovie(movie)
            movie.start()
            self.setCurrentWidget(self.movie)
        elif output.kind == "image":
            self.image.show_image(output.path, before)
            self.setCurrentWidget(self.image)
        elif output.kind in ("video", "audio"):
            self.player.open(output.path, output.kind == "video", play)
            self.setCurrentWidget(self.player)
        elif output.kind == "model3d":
            self.setCurrentWidget(self.model)
            self.model.open(output)
        else:
            self.data.show_output(output)
            self.setCurrentWidget(self.data)

    def fill_formats(self, menu: QMenu) -> None:
        """The formats this result can be saved in."""
        menu.clear()
        if not self.output:
            return
        for number, suffix in enumerate(export.formats(self.output)):
            name = suffix[1:].upper()
            known = f"format_{suffix[1:]}"
            about = tr(known) if known in TEXT else ""
            if self.output.kind == "video" and suffix in export.AUDIO:
                about = tr("format_sound")
            elif not number:
                about = ", ".join(t for t in (about, tr("format_own")) if t)
            menu.addAction(f"{name}  –  {about}" if about else name, lambda s=suffix: self.save_as(s))

    def save_as(self, suffix: str) -> None:
        output = self.output
        if not output:
            return
        start = Path.home() / "Downloads" / f"{output.path.stem}{suffix}"
        name, _ = QFileDialog.getSaveFileName(self, tr("save_as"), str(start), f"*{suffix}")
        if not name:
            return
        target = Path(name)
        if target.suffix.lower() != suffix:
            target = target.with_name(target.name + suffix)
        self.said.emit(tr("saving_as", target.name))
        background(self, lambda: export.save(output, target), lambda _: self.said.emit(tr("saved_as", target.name)),
                   lambda e: self.said.emit(tr("not_saved", e)))

    def reveal(self) -> None:
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))


class Pipeline(QWidget):
    """Draws a run as connected boxes, left to right, live."""

    selected = Signal(str)
    swap = Signal(str)  # the user wants another model for this step
    W, H, GAP, LANE = 212, 92, 54, 18

    def __init__(self):
        super().__init__()
        self.run, self.current = None, ""
        self.boxes: dict[str, QRect] = {}
        self.swappable: set[str] = set()  # steps whose model can be changed
        self.swaps: dict[str, str] = {}  # step -> name of the model it gets next time
        self.phase = 0
        self.scale = 1.0  # `boxes` are in full size; only drawing and the mouse know about this
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._tick)

    def show_run(self, run) -> None:
        self.run = run
        self._arrange()
        active = run.state == "running"
        self.timer.start() if active else self.timer.stop()
        self.update()

    def _tick(self) -> None:
        self.phase += 1
        self.update()

    def _arrange(self) -> None:
        depth: dict[str, int] = {}
        for node in self.run.nodes:
            depth[node.id] = max((depth.get(i, -1) for i in node.inputs), default=-1) + 1
        lanes: dict[int, int] = {}
        sizes = {d: sum(v == d for v in depth.values()) for d in set(depth.values())}
        tallest = max(sizes.values(), default=1)
        self.boxes = {}
        for node in self.run.nodes:
            d = depth[node.id]
            lane = lanes.get(d, 0)
            lanes[d] = lane + 1
            offset = (tallest - sizes[d]) * (self.H + self.LANE) / 2
            self.boxes[node.id] = QRect(12 + d * (self.W + self.GAP), round(12 + offset + lane * (self.H + self.LANE)),
                                        self.W, self.H)
        self.setMinimumSize(self.full_size() * self.scale)

    def full_size(self) -> QSize:
        return QSize(max((b.right() for b in self.boxes.values()), default=200) + 14,
                     max((b.bottom() for b in self.boxes.values()), default=100) + 14)

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setMinimumSize(self.full_size() * scale)
        self.update()

    def _spot(self, event) -> QPoint:
        return (event.position() / self.scale).toPoint()

    def box_at(self, event) -> str:
        return next((name for name, box in self.boxes.items() if box.contains(self._spot(event))), "")

    def mousePressEvent(self, event) -> None:
        if name := self.box_at(event):
            self.select(name)
            self.selected.emit(name)
            if name in self.swappable and self.knob(name).contains(self._spot(event)):
                self.swap.emit(name)

    def knob(self, name: str) -> QRect:
        """Where the sign for another model is in a box."""
        box = self.boxes[name]
        return QRect(box.right() - 34, box.bottom() - 34, 28, 28)

    def mouseMoveEvent(self, event) -> None:
        spot = self._spot(event)
        knob = any(n in self.boxes and self.knob(n).contains(spot) for n in self.swappable)
        self.setToolTip(tr("swap") if knob else "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.box_at(event) else Qt.CursorShape.ArrowCursor)

    def keyPressEvent(self, event) -> None:
        names = list(self.boxes)
        move = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(event.key())
        if not move or not names:
            super().keyPressEvent(event)
            return
        index = names.index(self.current) + move if self.current in names else 0
        self.select(names[index % len(names)])
        self.selected.emit(self.current)

    def select(self, name: str) -> None:
        self.current = name
        self.update()

    def paintEvent(self, event) -> None:
        if not self.run:
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.scale(self.scale, self.scale)
        # The run grows in another thread, so draw only the boxes that are already laid out.
        nodes = {n.id: n for n in list(self.run.nodes) if n.id in self.boxes}
        for node in nodes.values():
            real = [i for i in node.inputs if i in nodes and nodes[i].kind != "think"]
            # A line from the planner only where nothing else leads into the step.
            for source in real or [i for i in node.inputs if i in nodes]:
                self._line(painter, self.boxes[source], self.boxes[node.id], node)
        for node in nodes.values():
            self._box(painter, self.boxes[node.id], node)
        painter.end()

    def _line(self, painter, a: QRect, b: QRect, node) -> None:
        start, end = QPointF(a.right() + 1, a.center().y()), QPointF(b.left() - 1, b.center().y())
        bend = max(24.0, (end.x() - start.x()) / 2)
        path = QPainterPath(start)
        path.cubicTo(start + QPointF(bend, 0), end - QPointF(bend, 0), end)
        active = node.state in ("running", "loading", "downloading", "thinking")
        pen = QPen(QColor(theme.state(node.state) if active or node.state == "done" else theme.LINE), 2)
        if active:
            pen.setDashPattern([4, 4])
            pen.setDashOffset(-self.phase / 2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        if active:  # results travel along the line
            painter.setPen(Qt.PenStyle.NoPen)
            for k in range(3):
                spot = path.pointAtPercent((self.phase / 45 + k / 3) % 1)
                for size, strength in ((7, 50), (3.5, 255)):
                    glow = QColor(theme.state(node.state))
                    glow.setAlpha(strength)
                    painter.setBrush(glow)
                    painter.drawEllipse(spot, size, size)

    def _box(self, painter, box: QRect, node) -> None:
        state, kind = QColor(theme.state(node.state)), theme.KIND.get(node.kind, theme.MUTED)
        waiting = node.state in ("waiting", "cancelled")
        painter.setBrush(QColor(theme.RAISED if node.id == self.current else theme.CARD))
        live = node.state in ("running", "loading", "downloading", "thinking")
        if live:  # a breathing halo
            halo = QColor(state)
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for grow in range(1, 6):
                halo.setAlpha(round((34 + 24 * _wave(self.phase)) * (1 - grow / 6)))
                painter.setPen(QPen(halo, 2))
                painter.drawRoundedRect(QRectF(box).adjusted(-grow, -grow, grow, grow), 11 + grow, 11 + grow)
            painter.restore()
        painter.setPen(QPen(QColor(theme.HOVER) if node.id == self.current else state if live else QColor(theme.LINE),
                            2 if live or node.id == self.current else 1))
        painter.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 11, 11)
        symbol = theme.pixmap(node.kind, theme.MUTED if waiting else kind, 18)
        painter.drawPixmap(box.left() + 12, box.top() + 12, symbol)
        font = painter.font()
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.MUTED if waiting else theme.TEXT))
        title = node.title or tr("thinks" if node.id == "think0" else "looks")
        metrics = QFontMetrics(font)
        painter.drawText(box.left() + 38, box.top() + 26,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, box.width() - 62))
        font.setBold(False)
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        painter.setPen(QColor(theme.MUTED))
        name = node.subtitle or tr("tool")
        if new := self.swaps.get(node.id):
            name = f"→ {new}"
            painter.setPen(QColor(theme.GLOW))
        elif node.place:
            name = f"{node.place}  ·  {name}"
        painter.drawText(box.left() + 14, box.top() + 49,
                         metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, box.width() - 28))
        text = tr(f"state_{node.state}")
        if node.state == "waiting":
            text = ("" if node.measured else "~") + timing.human(node.estimate)
        elif node.state == "downloading" and node.detail:
            text = node.detail
        elif node.state == "thinking" and node.detail:
            text = tr("writing_plan", node.detail) if node.detail.isdecimal() else node.detail
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, box.width() - 80)
        elif node.state == "done":
            text = timing.human(node.seconds) + (f"  ·  {usage.human(node.tokens)} token" if node.tokens else "")
        elif live and node.progress >= 0:
            text = f"{text}  {node.progress:.0%}"
        painter.setPen(state if not waiting else QColor(theme.MUTED))
        painter.drawText(box.left() + 14, box.top() + 70, text)
        if live and node.started:
            spent = timing.human(node.elapsed)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(box.right() - 14 - metrics.horizontalAdvance(spent), box.top() + 70, spent)
        painter.setPen(Qt.PenStyle.NoPen)
        if node.id in self.swappable:
            knob = self.knob(node.id)
            painter.setBrush(QColor(theme.LINE))
            painter.drawRoundedRect(knob, 7, 7)
            painter.drawPixmap(knob.left() + 6, knob.top() + 6,
                               theme.pixmap("swap", theme.GLOW if node.id in self.swaps else theme.TEXT, 16))
        painter.setBrush(state)
        painter.drawEllipse(QPoint(box.right() - 14, box.top() + 20), 4, 4)
        if live:
            track = QRectF(box.left() + 14, box.bottom() - 11, box.width() - 28, 4)
            painter.setBrush(QColor(theme.LINE))
            painter.drawRoundedRect(track, 2, 2)
            painter.setBrush(state)
            if node.progress >= 0:
                track.setWidth(max(4.0, track.width() * node.progress))
            else:
                width = track.width() * 0.3
                track = QRectF(track.left() + (track.width() - width) * (0.5 + 0.5 * _wave(self.phase)), track.top(),
                               width, 4)
            painter.drawRoundedRect(track, 2, 2)


class Board(QScrollArea):
    """The pipeline with zoom: buttons, Ctrl or ⌘ with the wheel, two fingers on a trackpad, + - 0 on the keyboard.

    Until the user picks a size it shrinks by itself so that everything fits, but never until it is unreadable."""

    SMALLEST, READABLE, LARGEST = 0.2, 0.6, 2.0

    def __init__(self, graph: Pipeline):
        super().__init__(widgetResizable=True)
        self.graph, self.auto, self.grip, self.dragging = graph, True, None, False
        self.setWidget(graph)
        self.knobs = QWidget(self)
        self.knobs.setObjectName("zoom")
        out, into = button(icon="minus", name="ghost", tip=tr("zoom_out")), button(icon="plus", name="ghost",
                                                                                   tip=tr("zoom_in"))
        self.size_ = button("100%", name="ghost", tip=tr("zoom_full"))
        self.size_.setFixedWidth(62)
        fit = button(icon="fit", name="ghost", tip=tr("zoom_fit"))
        out.clicked.connect(lambda: self.zoom(self.graph.scale / 1.2))
        into.clicked.connect(lambda: self.zoom(self.graph.scale * 1.2))
        self.size_.clicked.connect(lambda: self.zoom(1.0))
        fit.clicked.connect(self.fit)
        self.knobs.setLayout(row(out, self.size_, into, fit, spacing=0, margins=(2, 2, 2, 2)))
        graph.installEventFilter(self)

    def show_run(self, run) -> None:
        self.graph.show_run(run)
        self._adapt()

    def see(self, name: str) -> None:
        box, scale = self.graph.boxes[name], self.graph.scale
        self.ensureVisible(round(box.right() * scale), round(box.center().y() * scale), 60, 40)

    def _fitting(self, least: float) -> float:
        room, size = self.maximumViewportSize(), self.graph.full_size()
        return max(least, min(1.0, room.width() / size.width(), room.height() / size.height()))

    def _adapt(self) -> None:
        if self.auto and self.graph.run:
            self._apply(self._fitting(self.READABLE))

    def _apply(self, scale: float) -> None:
        if abs(scale - self.graph.scale) > 0.001:
            self.graph.set_scale(scale)
            self.size_.setText(f"{scale:.0%}")

    def fit(self) -> None:
        """Everything at once, however small."""
        self.auto = False
        self._apply(self._fitting(self.SMALLEST))

    def zoom(self, scale: float, around: QPointF | None = None) -> None:
        """`around` is the point of the view that stays where it is."""
        self.auto = False
        around = around or QPointF(self.viewport().rect().center())
        bars, old = (self.horizontalScrollBar(), self.verticalScrollBar()), self.graph.scale
        spots = (around.x(), around.y())
        held = [(bar.value() + spot) / old for bar, spot in zip(bars, spots, strict=True)]
        self._apply(max(self.SMALLEST, min(self.LARGEST, scale)))
        QApplication.sendPostedEvents(self.graph.parentWidget(), QEvent.Type.LayoutRequest)
        for bar, spot, point in zip(bars, spots, held, strict=True):
            bar.setValue(round(point * self.graph.scale - spot))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.knobs.adjustSize()
        self.knobs.move(self.width() - self.knobs.width() - 18, 8)
        self.knobs.raise_()
        self._adapt()

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            spot = QPointF(self.graph.mapTo(self.viewport(), event.position().toPoint()))
            self.zoom(self.graph.scale * 1.0015 ** (event.angleDelta().y() or event.pixelDelta().y()), spot)
            return True
        if kind == QEvent.Type.NativeGesture and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            spot = QPointF(self.graph.mapTo(self.viewport(), event.position().toPoint()))
            self.zoom(self.graph.scale * (1 + event.value()), spot)
            return True
        if kind == QEvent.Type.KeyPress and event.text() in ("+", "-", "0"):
            if event.text() == "0":
                self.fit()
            else:
                self.zoom(self.graph.scale * (1.2 if event.text() == "+" else 1 / 1.2))
            return True
        # Hold an empty place and drag to move around.
        # Hold anywhere, on a box too, and drag to move around; a press that does not move still picks the box.
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.grip = (event.globalPosition(), self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.dragging = False
        elif kind == QEvent.Type.MouseMove and self.grip and event.buttons() & Qt.MouseButton.LeftButton:
            start, x, y = self.grip
            moved = event.globalPosition() - start
            if not self.dragging and moved.manhattanLength() > QApplication.styleHints().startDragDistance():
                self.dragging = True
                self.graph.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self.dragging:
                self.horizontalScrollBar().setValue(round(x - moved.x()))
                self.verticalScrollBar().setValue(round(y - moved.y()))
                return True
        elif kind == QEvent.Type.MouseButtonRelease and self.grip:
            self.grip = None
            if self.dragging:
                self.dragging = False
                self.graph.unsetCursor()
                return True
        return super().eventFilter(watched, event)


def _wave(phase: int) -> float:
    from math import sin

    return sin(phase / 12)


def thumbnail(output: Output | None, size: QSize, kind: str = "data") -> QLabel:
    """Small picture for lists, or the icon of the kind when there is none."""
    widget = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
    widget.setFixedSize(size)
    widget.setObjectName("frame")
    picture = QPixmap(str(output.previews[0])) if output and output.previews else QPixmap()
    if picture.isNull():
        widget.setPixmap(theme.pixmap(output.kind if output else kind, theme.MUTED, 24))
    else:
        widget.setPixmap(picture.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))
    return widget


def pretty(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False)


def expanding(widget: QWidget) -> QWidget:
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    return widget
