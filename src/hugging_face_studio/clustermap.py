"""A living drawing of the cluster: the computer that thinks in the middle, the ones that help as its arms."""

import time
from dataclasses import dataclass, field
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import cluster, theme
from .i18n import tr

ADD = "+"


@dataclass
class Machine:
    id: str
    name: str
    facts: str = ""
    state: str = "unknown"  # ready | busy | away | unknown
    cpu: float = 0.0
    ram: float = 0.0
    jobs: list[dict] = field(default_factory=list)  # title, model_id, state, progress, detail, began, mine


def describe(job: dict) -> str:
    text = tr(f"state_{job['state']}") if job["state"] != "waiting" else tr("state_waiting")
    if job["progress"] >= 0:
        text += f" {job['progress']:.0%}"
    if job["state"] == "downloading" and job["detail"]:
        text += f"  ·  {job['detail']}"
    return text


class Octopus(QWidget):
    """Boxes can be dragged; where they are put is remembered."""

    chosen = Signal(str)
    W, H = 218, 98

    def __init__(self):
        super().__init__()
        self.setObjectName("board")
        self.setMinimumHeight(430)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.machines: list[Machine] = []
        self.current = ""
        saved = cluster.read_json("map.json", {})
        self.places = {k: (float(v[0]), float(v[1])) for k, v in saved.items()} if isinstance(saved, dict) else {}
        self.held, self.grip, self.dragged = "", QPointF(), False
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:
        self.timer.start()

    def hideEvent(self, event) -> None:
        self.timer.stop()

    def show_machines(self, machines: list[Machine]) -> None:
        self.machines = machines
        if self.current not in {m.id for m in machines}:
            self.current = machines[0].id if machines else ""
        self.setAccessibleName(", ".join(f"{m.name}: {tr('map_' + m.state)}" for m in machines))
        self.update()

    def tidy(self) -> None:
        """Back to the arrangement the app makes by itself."""
        self.places = {}
        cluster.write_json("map.json", {})
        self.update()

    def box(self, name: str) -> QRectF:
        names = [m.id for m in self.machines] + [ADD]
        if name in self.places:
            x, y = self.places[name]
        elif name == names[0]:
            x, y = 0.5, 0.5
        else:
            others = names[1:]
            # One helper sits on the right, more of them go around.
            angle = 2 * pi * others.index(name) / len(others)
            x, y = 0.5 + 0.48 * cos(angle), 0.5 + 0.46 * sin(angle)
        wide, high = (150, 48) if name == ADD else (self.W, self.H)
        # Positions are fractions of the free room, so nothing ends up outside when the window shrinks.
        left = 12 + (self.width() - 24 - wide) * min(1.0, max(0.0, x))
        top = 12 + (self.height() - 24 - high) * min(1.0, max(0.0, y))
        return QRectF(left, top, wide, high)

    def _at(self, spot: QPointF) -> str:
        names = [m.id for m in self.machines] + [ADD]
        return next((n for n in reversed(names) if self.box(n).contains(spot)), "")

    # --- Mouse and keys ---
    def mousePressEvent(self, event) -> None:
        self.held, self.dragged = self._at(event.position()), False
        if self.held:
            self.grip = event.position() - self.box(self.held).topLeft()
            if self.held != ADD:
                self.current = self.held
                self.chosen.emit(self.held)

    def mouseMoveEvent(self, event) -> None:
        if not self.held:
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._at(event.position())
                           else Qt.CursorShape.ArrowCursor)
            return
        box = self.box(self.held)
        spot = event.position() - self.grip
        if not self.dragged and (spot - box.topLeft()).manhattanLength() < 5:
            return
        self.dragged = True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.places[self.held] = (
            min(1.0, max(0.0, (spot.x() - 12) / max(1.0, self.width() - 24 - box.width()))),
            min(1.0, max(0.0, (spot.y() - 12) / max(1.0, self.height() - 24 - box.height()))))
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self.dragged:
            cluster.write_json("map.json", {k: list(v) for k, v in self.places.items()})
        elif self.held == ADD:
            self.chosen.emit(ADD)
        self.held, self.dragged = "", False

    def keyPressEvent(self, event) -> None:
        names = [m.id for m in self.machines]
        move = {Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1}.get(event.key())
        if not move or not names:
            super().keyPressEvent(event)
            return
        index = names.index(self.current) if self.current in names else 0
        self.current = names[(index + move) % len(names)]
        self.chosen.emit(self.current)
        self.update()

    # --- Drawing ---
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.SIDE))
        painter.drawRoundedRect(area, 14, 14)
        painter.setPen(QPen(QColor(theme.LINE), 1.6))
        for x in range(22, self.width(), 26):
            for y in range(22, self.height(), 26):
                painter.drawPoint(x, y)
        if self.machines:
            brain = self.box(self.machines[0].id)
            clock = time.monotonic()
            self._arm(painter, brain, self.box(ADD), None, clock, 0)
            for number, machine in enumerate(self.machines[1:], 1):
                self._arm(painter, brain, self.box(machine.id), machine, clock, number)
            self._add(painter)
            for number, machine in enumerate(self.machines):
                self._machine(painter, self.box(machine.id), machine, clock, brain=not number)
        painter.end()

    def _arm(self, painter, a: QRectF, b: QRectF, machine: Machine | None, clock: float, number: int) -> None:
        start, end = a.center(), b.center()
        way = end - start
        length = max(1.0, (way.x() ** 2 + way.y() ** 2) ** 0.5)
        side = QPointF(-way.y() / length, way.x() / length)
        busy = bool(machine and machine.jobs)
        swing = (26 if busy else 13) * sin(clock * (2.4 if busy else 0.9) + number * 1.7)
        path = QPainterPath(start)
        path.cubicTo(start + way * 0.33 + side * (34 + swing), start + way * 0.66 - side * (34 + swing), end)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if machine is None:
            painter.setPen(QPen(QColor(theme.LINE), 2, Qt.PenStyle.DotLine))
            painter.drawPath(path)
            return
        if machine.state in ("away", "unknown"):
            painter.setPen(QPen(QColor(theme.LINE), 3, Qt.PenStyle.DashLine))
            painter.drawPath(path)
            return
        color = QColor(theme.state(machine.jobs[0]["state"]) if busy else theme.HOVER)
        # An arm gets thinner towards its end.
        steps = 26
        points = [path.pointAtPercent(i / steps) for i in range(steps + 1)]
        for i in range(steps):
            shade = QColor(color)
            shade.setAlpha(150 if busy else 85)
            painter.setPen(QPen(shade, 11 - 7.5 * i / steps, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(points[i], points[i + 1])
        painter.setPen(Qt.PenStyle.NoPen)
        if busy:  # work travels out, and results come back once it runs
            back = machine.jobs[0]["state"] == "running"
            for k in range(4):
                part = (clock * 0.45 + k / 4) % 1
                spot = path.pointAtPercent(1 - part if back and k % 2 else part)
                for size, strength in ((9, 45), (4, 255)):
                    glow = QColor(theme.GREEN if back and k % 2 else color)
                    glow.setAlpha(strength)
                    painter.setBrush(glow)
                    painter.drawEllipse(spot, size, size)

    def _add(self, painter) -> None:
        box = self.box(ADD)
        painter.setPen(QPen(QColor(theme.FAINT), 1.4, Qt.PenStyle.DashLine))
        painter.setBrush(QColor(theme.SIDE))
        painter.drawRoundedRect(box, 12, 12)
        painter.setPen(QColor(theme.MUTED))
        painter.setFont(self._font(12, True))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, f"+  {tr('cluster_add')}")

    def _font(self, size: int, bold: bool = False) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(size)
        font.setBold(bold)
        return font

    def _machine(self, painter, box: QRectF, machine: Machine, clock: float, brain: bool) -> None:
        job = machine.jobs[0] if machine.jobs else None
        color = QColor(theme.state(job["state"]) if job else {"ready": theme.GREEN, "busy": theme.AMBER}.get(
            machine.state, theme.FAINT))
        if job or brain:  # a breathing halo
            halo = QColor(color if job else QColor(theme.GLOW))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for grow in range(1, 8):
                halo.setAlpha(round((26 + (20 if job else 8) * sin(clock * 3)) * (1 - grow / 8)))
                painter.setPen(QPen(halo, 2))
                painter.drawRoundedRect(box.adjusted(-grow, -grow, grow, grow), 14 + grow, 14 + grow)
        selected = machine.id == self.current
        if brain:
            edge = QLinearGradient(box.topLeft(), box.bottomRight())
            edge.setColorAt(0, QColor(theme.ACCENT))
            edge.setColorAt(1, QColor(theme.GLOW))
            painter.setPen(QPen(edge, 3 if selected else 2))
        else:
            painter.setPen(QPen(QColor(theme.HOVER) if selected else color if job else QColor(theme.LINE),
                                2 if selected or job else 1))
        painter.setBrush(QColor(theme.RAISED if selected else theme.CARD))
        painter.drawRoundedRect(box, 14, 14)
        left, room = box.left() + 14, round(box.width() - 28)
        painter.drawPixmap(round(left), round(box.top() + 12), theme.pixmap(
            "think" if brain else "system", theme.KIND["think"] if brain else theme.MUTED, 18))

        def write(text: str, top: float, font: QFont, ink: str | QColor, indent: int = 0) -> None:
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(QPointF(left + indent, box.top() + top), QFontMetrics(font).elidedText(
                text, Qt.TextElideMode.ElideRight, room - indent - (18 if top < 30 else 0)))

        write(machine.name, 26, self._font(14, True), theme.TEXT, 25)
        if job:
            write(job["title"] or job["model_id"].split("/")[-1], 48, self._font(12), theme.TEXT)
            write(describe(job), 66, self._font(11), color)
            track = QRectF(left, box.bottom() - 18, room, 5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.LINE))
            painter.drawRoundedRect(track, 2.5, 2.5)
            painter.setBrush(color)
            if job["progress"] >= 0:
                track.setWidth(max(5.0, track.width() * min(1.0, job["progress"])))
            else:
                track = QRectF(track.left() + track.width() * 0.7 * (0.5 + 0.5 * sin(clock * 2.5)), track.top(),
                               track.width() * 0.3, 5)
            painter.drawRoundedRect(track, 2.5, 2.5)
        else:
            write(machine.facts, 48, self._font(11), theme.MUTED)
            write(tr(f"map_{machine.state}"), 66, self._font(11), color)
            if machine.state in ("ready", "busy"):
                write(f"CPU {machine.cpu:.0f}%   RAM {machine.ram:.0f}%", 84, self._font(11), theme.MUTED)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(box.right() - 16, box.top() + 21), 4.5, 4.5)
