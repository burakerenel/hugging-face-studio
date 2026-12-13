"""The moving parts of the interface: glowing backdrop, cover cards, live graphs, page transitions."""

from collections import deque
from math import cos, sin
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QThread,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPixmapCache,
    QRadialGradient,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QSizePolicy, QToolTip, QWidget

from . import brands, theme
from .monitor import Monitor, Sample


class Backdrop(QWidget):
    """Slowly drifting lights behind the main prompt. Stands still while the window is in the background."""

    def __init__(self):
        super().__init__()
        self.phase = 0.0
        self.timer = QTimer(self, interval=66)
        self.timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:
        self.timer.start()

    def hideEvent(self, event) -> None:
        self.timer.stop()

    def _tick(self) -> None:
        if self.window().isActiveWindow():
            self.phase += 0.016
            self.update()

    def paintEvent(self, event) -> None:
        # The lights are soft, so they are drawn small and enlarged; that costs a fraction of the power.
        w, h, strength = max(1, self.width() // 8), max(1, self.height() // 8), 120 if theme.dark else 105
        small = QPixmap(w, h)
        small.fill(QColor(theme.CARD if theme.dark else "#e9ecff"))
        painter = QPainter(small)
        for i, color in enumerate((theme.ACCENT, theme.GLOW, "#06b6d4", "#ec4899")):
            x = w * (0.16 + 0.24 * i + 0.09 * sin(self.phase * (1 + i * 0.17) + i * 2))
            y = h * (0.45 + 0.42 * cos(self.phase * (0.8 + i * 0.13) + i * 1.7))
            light = QRadialGradient(QPointF(x, y), w * 0.3)
            strong, gone = QColor(color), QColor(color)
            strong.setAlpha(strength)
            gone.setAlpha(0)
            light.setColorAt(0, strong)
            light.setColorAt(1, gone)
            painter.fillRect(small.rect(), light)
        painter.end()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), 22, 22)
        painter.setClipPath(shape)
        painter.drawPixmap(self.rect(), small)
        painter.end()


class Cover(QWidget):
    """Picture on top of a card; it moves closer while the pointer is over the card."""

    def __init__(self, path: Path | None, icon: str, color: str, height: int = 124):
        super().__init__()
        self.path, self.symbol, self.color, self.zoom = path, icon, color, 1.0
        self.setFixedHeight(height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.animation = QVariantAnimation(self, duration=260, easingCurve=QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._zoom)

    def _zoom(self, value) -> None:
        self.zoom = value
        self.update()

    def near(self, on: bool) -> None:
        self.animation.stop()
        self.animation.setStartValue(self.zoom)
        self.animation.setEndValue(1.09 if on else 1.0)
        self.animation.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()  # round at the top only
        shape.addRoundedRect(QRectF(1, 1, self.width() - 2, self.height() + 20), 13, 13)
        painter.setClipPath(shape)
        picture = QPixmap()
        if self.path:
            key = f"{self.path}:{self.path.stat().st_mtime_ns if self.path.exists() else 0}"
            if not (found := QPixmapCache.find(key)):
                found = QPixmap(str(self.path))
                QPixmapCache.insert(key, found)
            picture = found
        if picture.isNull():
            shade = QLinearGradient(0, 0, self.width(), self.height())
            shade.setColorAt(0, QColor(self.color))
            shade.setColorAt(1, QColor(theme.ACCENT))
            painter.fillRect(self.rect(), shade)
            size = round(44 * self.zoom)
            painter.drawPixmap((self.width() - size) // 2, (self.height() - size) // 2, size, size,
                               theme.pixmap(self.symbol, "#ffffff", 44))
        else:
            size = QSize(picture.size()).scaled(self.size() * self.zoom, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            painter.drawPixmap(QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                                     size.width(), size.height()), picture)
        painter.end()


def logo(owner: str, size: int = 18) -> QPixmap:
    """The publisher's logo, or its first letter while there is none."""
    key = f"logo:{owner}:{size}:{theme.dark}:{bool(brands.logo(owner))}"
    if found := QPixmapCache.find(key):
        return found
    ratio = 2
    result = QPixmap(size * ratio, size * ratio)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(result.rect()), size * 0.5, size * 0.5)
    painter.setClipPath(shape)
    picture = QPixmap()
    if path := brands.logo(owner):
        picture.load(str(path))
    if picture.isNull():
        painter.fillRect(result.rect(), QColor(theme.RAISED))
        painter.setPen(QColor(theme.MUTED))
        font = painter.font()
        font.setPixelSize(round(size * ratio * 0.55))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(result.rect(), Qt.AlignmentFlag.AlignCenter, brands.name(owner)[:1].upper())
    else:
        painter.fillRect(result.rect(), QColor("white"))
        painter.drawPixmap(result.rect(), picture)
    painter.end()
    result.setDevicePixelRatio(ratio)
    QPixmapCache.insert(key, result)
    return result


class Sampler(QThread):
    """Measures the computer once a second and a half."""

    measured = Signal(object)

    def __init__(self, parent, hw):
        super().__init__(parent)
        self.monitor, self.running = Monitor(hw), True

    def run(self) -> None:
        while self.running:
            self.measured.emit(self.monitor.sample())
            self.msleep(1500)

    def stop(self) -> None:
        self.running = False
        self.wait(4000)


class History:
    """The last minutes of every measurement."""

    def __init__(self, size: int = 120):
        self.values: dict[str, deque] = {k: deque(maxlen=size) for k in ("cpu", "gpu", "ram")}
        self.last = Sample()

    def add(self, sample: Sample) -> None:
        self.last = sample
        for name, values in self.values.items():
            values.append(getattr(sample, name) or 0.0)


class Spark(QWidget):
    """A load in percent, as a line of the last minutes. The last point glides to its new place."""

    clicked = Signal()

    def __init__(self, history: History, name: str, color: str, text: str, small: bool = True):
        super().__init__()
        self.history, self.name, self.color, self.text, self.small = history, name, color, text, small
        self.shown = 0.0
        self.animation = QVariantAnimation(self, duration=900, easingCurve=QEasingCurve.Type.InOutSine)
        self.animation.valueChanged.connect(self._move)
        if small:
            self.setFixedSize(138, 26)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setMinimumHeight(130)
            self.setMouseTracking(True)

    def refresh(self) -> None:
        if not self.isVisible():
            return
        values = self.history.values[self.name]
        self.animation.stop()
        self.animation.setStartValue(self.shown)
        self.animation.setEndValue(float(values[-1]) if values else 0.0)
        self.animation.start()

    def _move(self, value) -> None:
        self.shown = value
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        self.clicked.emit()

    def mouseMoveEvent(self, event) -> None:
        if self.small:
            return
        values = list(self.history.values[self.name])
        back = round((self.width() - event.position().x()) / max(1, self.width()) * (self._count() - 1))
        if 0 <= back < len(values):
            QToolTip.showText(event.globalPosition().toPoint(), f"{values[-1 - back]:.0f}%  (-{round(back * 1.5)} s)",
                              self)

    def _count(self) -> int:
        return 24 if self.small else 120

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect())
        if self.small:
            font = painter.font()
            font.setPixelSize(11)
            painter.setFont(font)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(area.adjusted(0, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             f"{self.text} {self.shown:.0f}%")
            area = QRectF(66, 4, self.width() - 68, self.height() - 8)
        else:
            painter.setPen(QPen(QColor(theme.LINE), 1))
            for part in (0.0, 0.5, 1.0):
                y = area.top() + 2 + (area.height() - 4) * part
                painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        values = list(self.history.values[self.name])[-self._count() :]
        if len(values) < 2:
            return
        values[-1] = self.shown
        step = area.width() / (self._count() - 1)
        points = [QPointF(area.right() - (len(values) - 1 - i) * step,
                          area.bottom() - 2 - min(100.0, v) / 100 * (area.height() - 4)) for i, v in enumerate(values)]
        line = QPainterPath(points[0])
        for point in points[1:]:
            line.lineTo(point)
        fill = QPainterPath(line)
        fill.lineTo(points[-1].x(), area.bottom())
        fill.lineTo(points[0].x(), area.bottom())
        shade = QLinearGradient(0, area.top(), 0, area.bottom())
        strong, gone = QColor(self.color), QColor(self.color)
        strong.setAlpha(90)
        gone.setAlpha(8)
        shade.setColorAt(0, strong)
        shade.setColorAt(1, gone)
        painter.fillPath(fill, shade)
        painter.setPen(QPen(QColor(self.color), 1.5 if self.small else 2))
        painter.drawPath(line)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(points[-1], 2 if self.small else 4, 2 if self.small else 4)
        painter.end()


class Cores(QWidget):
    """One bar per processor core."""

    def __init__(self):
        super().__init__()
        self.values: list[float] = []
        self.setFixedHeight(46)

    def show_values(self, values: list[float]) -> None:
        old = self.values if len(self.values) == len(values) else values
        self.values = [a * 0.4 + b * 0.6 for a, b in zip(old, values, strict=True)]
        self.update()

    def paintEvent(self, event) -> None:
        if not self.values:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        width = min(26.0, self.width() / len(self.values) - 4)
        for i, value in enumerate(self.values):
            x = i * (width + 4)
            painter.setBrush(QColor(theme.RAISED))
            painter.drawRoundedRect(QRectF(x, 0, width, self.height()), 4, 4)
            height = max(3.0, self.height() * min(100.0, value) / 100)
            painter.setBrush(QColor(theme.SERIES[0]))
            painter.drawRoundedRect(QRectF(x, self.height() - height, width, height), 4, 4)
        painter.end()


class Bars(QWidget):
    """Stacked columns over time, with a tooltip per column. `days` is [(label, {series: value})]."""

    def __init__(self, names: dict[str, str], human):
        super().__init__()
        self.names, self.human = names, human
        self.days: list[tuple[str, dict[str, float]]] = []
        self.grown, self.over = 1.0, -1
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.animation = QVariantAnimation(self, duration=500, easingCurve=QEasingCurve.Type.OutCubic, startValue=0.0,
                                           endValue=1.0)
        self.animation.valueChanged.connect(self._grow)

    def _grow(self, value) -> None:
        self.grown = value
        self.update()

    def show_days(self, days) -> None:
        self.days = days
        self.animation.stop()
        self.animation.start()

    def _plot(self) -> QRectF:
        return QRectF(58, 30, self.width() - 66, self.height() - 56)

    def mouseMoveEvent(self, event) -> None:
        plot = self._plot()
        index = int((event.position().x() - plot.left()) / plot.width() * len(self.days)) if self.days else -1
        self.over = index if 0 <= index < len(self.days) and event.position().x() >= plot.left() else -1
        self.update()
        if self.over >= 0:
            day, values = self.days[index]
            lines = [f"{self.names[k]}: {self.human(v)}" for k, v in values.items()]
            QToolTip.showText(event.globalPosition().toPoint(), "\n".join([day, *lines]), self)

    def leaveEvent(self, event) -> None:
        self.over = -1
        self.update()

    def paintEvent(self, event) -> None:
        from .labs import nice_ticks

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        metrics, plot = QFontMetrics(font), self._plot()
        x = plot.left()
        for name, color in zip(self.names.values(), theme.SERIES, strict=False):  # legend
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(QRectF(x, 5, 10, 10), 3, 3)
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QPointF(x + 15, 14), name)
            x += 34 + metrics.horizontalAdvance(name)
        top = max((sum(v.values()) for _, v in self.days), default=0) or 1
        ticks = nice_ticks(0, top, 3)
        for tick in ticks:
            y = plot.bottom() - tick / ticks[-1] * plot.height()
            painter.setPen(QPen(QColor(theme.LINE), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(QRectF(0, y - 8, plot.left() - 8, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.human(tick))
        if not self.days:
            return
        slot = plot.width() / len(self.days)
        width = min(34.0, max(2.0, slot * 0.66))
        shown = max(1, -(-len(self.days) * 46 // round(plot.width())))
        for i, (day, values) in enumerate(self.days):
            left, bottom = plot.left() + slot * i + (slot - width) / 2, plot.bottom()
            if i == self.over:
                painter.fillRect(QRectF(plot.left() + slot * i, plot.top(), slot, plot.height()), QColor(theme.RAISED))
            parts = [(v, c) for v, c in zip(values.values(), theme.SERIES, strict=False) if v > 0]
            for k, (value, color) in enumerate(parts):
                height = value / ticks[-1] * plot.height() * self.grown
                box = QRectF(left, bottom - height, width, max(1.0, height - (2 if k < len(parts) - 1 else 0)))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                if k == len(parts) - 1 and height > 5:
                    painter.drawRoundedRect(box, 4, 4)
                    painter.drawRect(box.adjusted(0, min(4.0, height / 2), 0, 0))
                else:
                    painter.drawRect(box)
                bottom -= height
            if i % shown == 0:
                painter.setPen(QColor(theme.MUTED))
                painter.drawText(QRectF(left - 30, plot.bottom() + 6, width + 60, 14),
                                 Qt.AlignmentFlag.AlignCenter, day)
        painter.end()


def fade_from(picture: QPixmap, parent: QWidget, area: QRect) -> None:
    """Let the old page dissolve over the new one."""
    old = QLabel(parent)
    old.setPixmap(picture)
    old.setGeometry(area)
    old.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    effect = QGraphicsOpacityEffect(old)
    old.setGraphicsEffect(effect)
    old.show()
    animation = QPropertyAnimation(effect, b"opacity", old, duration=190, startValue=1.0, endValue=0.0)
    animation.finished.connect(old.deleteLater)
    animation.start()


class Toast(QLabel):
    """A short message that slides in at the bottom of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setMaximumWidth(460)
        self.hide()
        self.animation = QVariantAnimation(self, duration=260, easingCurve=QEasingCurve.Type.OutBack)
        self.animation.valueChanged.connect(lambda y: self.move(self._x(), round(y)))
        self.timer = QTimer(self, singleShot=True, interval=6000)
        self.timer.timeout.connect(self.hide)

    def _x(self) -> int:
        return self.parentWidget().width() - self.width() - 24

    def say(self, text: str) -> None:
        self.setText(text)
        self.adjustSize()
        self.raise_()
        self.show()
        end = self.parentWidget().height() - self.height() - 60
        self.animation.stop()
        self.animation.setStartValue(float(end + 70))
        self.animation.setEndValue(float(end))
        self.animation.start()
        self.timer.start()

    def mouseReleaseEvent(self, event) -> None:
        self.hide()
