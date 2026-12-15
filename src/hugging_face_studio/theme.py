"""Colors for the light and the dark look, icons and the style sheet."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QLinearGradient, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

LOOKS = {
    "dark": {
        "BG": "#0c0f17", "SIDE": "#090b12", "CARD": "#151a26", "RAISED": "#1f2636", "LINE": "#293246",
        "TEXT": "#eef1f8", "MUTED": "#97a3b8", "FAINT": "#5c6a82", "ACCENT": "#5468ff", "HOVER": "#7384ff",
        "GLOW": "#a855f7", "GREEN": "#2fce85", "AMBER": "#f5b544", "RED": "#f56a6a", "STRIPE": "#181e2c",
        "GLASS": "rgba(14, 18, 28, 205)",
        "OFF": "#2a3358", "OFF_TEXT": "#8b99c9", "SQUARE1": "#2a3340", "SQUARE2": "#222a35",
        "KIND": {"think": "#b08bff", "image": "#38bdf8", "video": "#f472b6", "audio": "#fbbf24",
                 "model3d": "#34d399", "data": "#97a3b8", "table": "#2dd4bf", "text": "#c4b5fd"},
        "SERIES": ("#338ced", "#0aac23", "#d28e05"),
    },
    "light": {
        "BG": "#f4f5fb", "SIDE": "#ffffff", "CARD": "#ffffff", "RAISED": "#eceffa", "LINE": "#dce1ee",
        "TEXT": "#171b28", "MUTED": "#5a6579", "FAINT": "#97a1b5", "ACCENT": "#4658f5", "HOVER": "#3346e6",
        "GLOW": "#9333ea", "GREEN": "#0c8f55", "AMBER": "#b26a00", "RED": "#d13b3b", "STRIPE": "#f8f9fd",
        "GLASS": "rgba(255, 255, 255, 225)",
        "OFF": "#c9d0f5", "OFF_TEXT": "#ffffff", "SQUARE1": "#e4e7ef", "SQUARE2": "#f3f4f8",
        "KIND": {"think": "#7c3aed", "image": "#0284c7", "video": "#db2777", "audio": "#b45309",
                 "model3d": "#047857", "data": "#5a6579", "table": "#0f766e", "text": "#6d28d9"},
        "SERIES": ("#257de0", "#008a17", "#f2a600"),
    },
}
BG = SIDE = CARD = RAISED = LINE = TEXT = MUTED = FAINT = ACCENT = HOVER = GLOW = GREEN = AMBER = RED = ""
GLASS = STRIPE = OFF = OFF_TEXT = SQUARE1 = SQUARE2 = ""
KIND: dict[str, str] = {}
SERIES: tuple[str, ...] = ()
dark = True


def state(name: str) -> str:
    return {"thinking": KIND["think"], "downloading": AMBER, "loading": AMBER, "running": ACCENT, "done": GREEN,
            "failed": RED}.get(name, FAINT)


def _style() -> str:
    folder = Path(__file__).parent.as_posix()
    main = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT}, stop:1 {GLOW})"
    return f"""
* {{ font-size: 13px; color: {TEXT}; outline: none; }}
QMainWindow, QDialog, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; border: none; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 6px; }}
QLabel {{ background: transparent; }}
QLabel#h0 {{ font-size: 30px; font-weight: 800; }}
QLabel#h1 {{ font-size: 25px; font-weight: 700; }}
QLabel#h2 {{ font-size: 17px; font-weight: 700; }}
QLabel#h3 {{ font-size: 14px; font-weight: 600; }}
QLabel#big {{ font-size: 24px; font-weight: 700; }}
QLabel#code {{ font-size: 30px; font-weight: 700; letter-spacing: 4px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#small {{ color: {MUTED}; font-size: 11px; }}
QLabel#badge {{ color: {MUTED}; background: {RAISED}; border-radius: 8px; padding: 2px 8px; font-size: 11px; }}
QLabel#glow {{ color: white; background: {main}; border-radius: 8px; padding: 2px 8px; font-size: 11px;
  font-weight: 600; }}
QLabel#toast {{ color: {TEXT}; background: {RAISED}; border: 1px solid {HOVER}; border-radius: 12px;
  padding: 12px 18px; font-size: 13px; }}
QLabel#frame {{ background: {SIDE}; border-radius: 8px; }}
QWidget#side {{ background: {SIDE}; border-right: 1px solid {LINE}; }}
QWidget#foot {{ background: {SIDE}; border-top: 1px solid {LINE}; }}
QWidget#zoom {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 9px; }}
QWidget#zoom QPushButton {{ padding: 5px 7px; }}
QScrollArea#board, QWidget#board {{ background: {SIDE}; border-radius: 12px; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 9px; padding: 8px 14px; }}
QPushButton:hover {{ background: {LINE}; }}
QPushButton:focus {{ border-color: {HOVER}; }}
QPushButton:disabled {{ color: {FAINT}; background: {CARD}; }}
QPushButton#primary {{ background: {main}; border: none; color: white; font-weight: 700; padding: 9px 18px; }}
QPushButton#primary:hover {{ background: {HOVER}; }}
QPushButton#primary:disabled {{ background: {OFF}; color: {OFF_TEXT}; }}
QPushButton#danger {{ color: {RED}; }}
QPushButton#ghost {{ background: transparent; border-color: transparent; padding: 6px 9px; }}
QPushButton#ghost:hover {{ background: {RAISED}; }}
QPushButton#ghost:focus {{ border-color: {HOVER}; }}
QPushButton#ghost:checked {{ background: {RAISED}; }}
QPushButton#nav {{ background: transparent; border: none; text-align: left; padding: 9px 12px; border-radius: 9px;
  color: {MUTED}; font-size: 14px; }}
QPushButton#nav:hover {{ background: {RAISED}; color: {TEXT}; }}
QPushButton#nav:checked {{ background: {RAISED}; color: {TEXT}; font-weight: 600; }}
QPushButton#nav:focus {{ border: 1px solid {HOVER}; }}
QPushButton#chip {{ border-radius: 15px; padding: 6px 14px; background: transparent; color: {MUTED}; }}
QPushButton#chip:hover {{ color: {TEXT}; background: {RAISED}; }}
QPushButton#chip:checked {{ background: {main}; border-color: transparent; color: white; font-weight: 600; }}
QPushButton#tag {{ border-radius: 12px; padding: 4px 11px; background: {RAISED}; color: {MUTED}; font-size: 12px;
  border-color: transparent; }}
QPushButton#tag:hover {{ color: {TEXT}; border-color: {HOVER}; }}
QPushButton#tag:checked {{ color: {TEXT}; border-color: {HOVER}; background: {CARD}; font-weight: 600; }}
QFrame#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; }}
QFrame#card[hover="true"]:hover {{ border-color: {HOVER}; }}
QFrame#hero {{ background: {GLASS}; border: 1px solid {LINE}; border-radius: 18px; }}
QPlainTextEdit, QTextBrowser, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
  background: {CARD}; border: 1px solid {LINE}; border-radius: 9px; padding: 7px 9px;
  selection-background-color: {ACCENT}; selection-color: white; }}
QPlainTextEdit:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
  border-color: {HOVER}; }}
QPlainTextEdit#prompt {{ background: transparent; border: none; font-size: 16px; }}
QPlainTextEdit#log {{ font-family: Menlo, Consolas, monospace; font-size: 11px; color: {MUTED}; background: {SIDE}; }}
QTextBrowser#console {{ background: {SIDE}; font-size: 12px; }}
QComboBox#pill {{ background: {RAISED}; border-color: transparent; border-radius: 14px; padding: 5px 12px; }}
QComboBox#pill:hover {{ border-color: {HOVER}; }}
QComboBox QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE};
  selection-background-color: {ACCENT}; selection-color: white; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{folder}/down.svg"); width: 12px; height: 12px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
  border: none; background: transparent; width: 18px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{folder}/up.svg"); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{folder}/down.svg"); width: 10px; height: 10px; }}
QTableWidget {{ background: {CARD}; alternate-background-color: {STRIPE}; border: 1px solid {LINE};
  border-radius: 12px; gridline-color: {LINE}; selection-background-color: {RAISED}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 6px; }}
QHeaderView::section {{ background: {CARD}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
  padding: 9px 6px; }}
QGroupBox {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; margin-top: 26px; padding: 14px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 4px; top: 2px; font-weight: 600; }}
QProgressBar {{ background: {RAISED}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {main}; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; border: 1px solid {LINE}; width: 13px; height: 13px;
  margin: -6px 0; border-radius: 7px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {LINE}; border-radius: 5px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
  background: none; border: none; width: 0; height: 0; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
QSplitter::handle {{ background: transparent; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border: 1px solid {FAINT}; border-radius: 5px; background: {CARD}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{folder}/check.svg"); }}
QTableWidget::indicator {{ width: 16px; height: 16px; border: 1px solid {FAINT}; border-radius: 4px; }}
QTableWidget::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{folder}/check.svg"); }}
"""


# 24x24 line icons.
PATHS = {
    "create": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16v4M17 18h4",
    "series": "M3 6h11v9H3zM17 9h4v10H8v-1M7 8.500l4 2-4 2z",
    "runs": "M3 7a3 3 0 1 0 6 0a3 3 0 1 0-6 0M15 17a3 3 0 1 0 6 0a3 3 0 1 0-6 0M9 7h4a3 3 0 0 1 3 3v4.2",
    "personas": "M8 8a4 4 0 1 0 8 0a4 4 0 1 0-8 0M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
    "datasets": "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 "
                "3.6 3 8 3s8-1.3 8-3",
    "models": "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10",
    "storage": "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
    "settings": "M4 7h10M18 7h2M4 17h2M10 17h10M14 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0M6 17a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    "help": "M12 21a9 9 0 1 0 0-18a9 9 0 1 0 0 18M9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1 1-1.1 1.8M12 17h.01",
    "mic": "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v3",
    "attach": "M20 11.5l-8.5 8.5a5 5 0 0 1-7-7L13 4.500a3.500 3.500 0 0 1 5 5L9.500 18a2 2 0 0 1-3-3l7.500-7.500",
    "play": "M7 4l13 8-13 8z", "pause": "M8 5v14M16 5v14", "stop": "M6 6h12v12H6z",
    "folder": "M3 6h6l2 2h10v11H3z", "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "back": "M15 5l-7 7 7 7", "again": "M4 12a8 8 0 1 1 2.500 5.800M4 20v-4.500h4.500",
    "sound": "M4 9v6h4l5 4V5L8 9zM16.500 9a4 4 0 0 1 0 6M19 6.500a8 8 0 0 1 0 11",
    "full": "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", "save": "M12 3v12M7 11l5 5 5-5M4 20h16",
    "image": "M3 5h18v14H3zM8 11a1.500 1.500 0 1 0 0-3a1.500 1.500 0 1 0 0 3M21 16l-5-5-9 8",
    "video": "M3 6h13v12H3zM16 10l5-3v10l-5-3z", "audio": "M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4",
    "model3d": "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10",
    "data": "M4 5h16v14H4zM4 10h16M10 10v9", "think": "M12 3l1.900 5.100L19 10l-5.100 1.900L12 17l-1.900-5.100L5 "
    "10l5.100-1.900zM19 16v4M17 18h4",
    "explore": "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M15.500 8.500l-2 5-5 2 2-5z",
    "flows": "M4 5h6v5H4zM14 14h6v5h-6zM7 10v3a3 3 0 0 0 3 3h4", "usage": "M4 20V10M10 20V4M16 20v-7M21 20H3",
    "knowledge": "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h11M9 8h6",
    "computers": "M3 4h11v8H3zM6 16h5M8.5 12v4M15 9h6v6h-6zM16.5 19h3M18 15v4",
    "system": "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
    "light": "M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8M12 2v2M12 20v2M4.900 4.900l1.400 1.400M17.700 17.700l1.400 1.400M2 12h2"
             "M20 12h2M4.900 19.100l1.400-1.400M17.700 6.300l1.400-1.400",
    "dark": "M20 14a8.500 8.500 0 1 1-10-10a7 7 0 0 0 10 10z", "auto": "M3 5h18v11H3zM8 20h8M12 16v4",
    "table": "M4 5h16v14H4zM4 10h16M4 14.500h16M10 5v14", "text": "M6 3h9l4 4v14H6zM9 12h7M9 16h7M9 8h3",
    "swap": "M8 4L4 8l4 4M4 8h16M16 12l4 4-4 4M20 16H4",
    "share": "M12 15V4M8 8l4-4 4 4M5 12v8h14v-8",
    "search": "M10.500 4a6.500 6.500 0 1 0 0 13a6.500 6.500 0 1 0 0-13M15.500 15.500L21 21",
    "star": "M12 3l2.700 5.800 6.300.8-4.600 4.400 1.200 6.300L12 17.200 6.400 20.300l1.200-6.300L3 9.600l6.300-.8z",
    "dice": "M4 7a3 3 0 0 1 3-3h10a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3zM8.500 8.500h.01M15.500 8.500h.01"
            "M12 12h.01M8.500 15.500h.01M15.500 15.500h.01",
    "hub": "M12 21a9 9 0 1 0 0-18a9 9 0 1 0 0 18M3 12h18M12 3c2.500 2.500 3.800 5.500 3.800 9s-1.300 6.500-3.800 9"
           "c-2.500-2.500-3.800-5.500-3.800-9S9.500 5.500 12 3z",
    "close": "M6 6l12 12M18 6L6 18", "plus": "M12 5v14M5 12h14", "minus": "M5 12h14",
    "fit": "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5", "check": "M5 12.500l4.500 4.500L19 7.500",
    "warn": "M12 4l9 16H3zM12 10v4M12 17h.01", "clock": "M12 21a9 9 0 1 0 0-18a9 9 0 1 0 0 18M12 7v5l3 2",
}


@lru_cache(maxsize=512)
def pixmap(name: str, color: str, size: int = 20) -> QPixmap:
    ratio = 2
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>')
    image = QPixmap(size * ratio, size * ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * ratio, size * ratio))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


def icon(name: str, color: str = "") -> QIcon:
    result = QIcon(pixmap(name, color or TEXT, 20))
    result.addPixmap(pixmap(name, FAINT, 20), QIcon.Mode.Disabled)
    return result


def app_icon(size: int = 1024) -> QImage:
    """The spark on the brand colours, with the margin macOS expects around an icon."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    edge, inner = size * 0.1, size * 0.8
    colors = QLinearGradient(edge, edge, edge + inner, edge + inner)
    colors.setColorAt(0, QColor("#4f5bff"))
    colors.setColorAt(1, QColor("#a855f7"))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="white" '
           f'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="{PATHS["create"]}"/></svg>')
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colors)
    painter.drawRoundedRect(QRectF(edge, edge, inner, inner), inner * 0.225, inner * 0.225)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(size * 0.24, size * 0.24, size * 0.52, size * 0.52))
    painter.end()
    return image


def apply(app, mode: str = "") -> None:
    """mode: 'light', 'dark' or '' to follow the system."""
    global dark
    scheme = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(mode, Qt.ColorScheme.Unknown)
    hints = QGuiApplication.styleHints()
    hints.setColorScheme(scheme)  # title bar and native dialogs
    dark = mode == "dark" or (not mode and hints.colorScheme() != Qt.ColorScheme.Light)
    globals().update(LOOKS["dark" if dark else "light"])
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, BG), (QPalette.ColorRole.Base, CARD), (QPalette.ColorRole.Button, RAISED),
        (QPalette.ColorRole.WindowText, TEXT), (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.Highlight, ACCENT), (QPalette.ColorRole.PlaceholderText, FAINT),
        (QPalette.ColorRole.Link, HOVER), (QPalette.ColorRole.AlternateBase, STRIPE),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(_style())


globals().update(LOOKS["dark"])
