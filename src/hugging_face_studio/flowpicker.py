"""Under the prompt: which flow to follow, and which computer does the work."""

from PySide6.QtCore import Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QComboBox, QMenu, QWidget

from . import categories, cluster, favorites, hub, peers, pipelines, theme
from .explore import all_flows
from .favorites import Favorite
from .i18n import TEXT, pick, tr
from .live import logo
from .recipes import Recipe
from .schema import TASKS
from .widgets import button, plain, row


def name_of(flow: Recipe | Favorite) -> str:
    return flow.title if isinstance(flow, Favorite) else pick(flow.title)


def job_name(name: str, task: str) -> str:
    """What a model is for, in the words of the interface."""
    own = "job_" + name.split(":")[-1]  # a clearer name where two jobs share a category
    category = categories.of_tasks([task])[0]
    return tr(own) if own in TEXT else pick((category, categories.NAMES[category]))


def safe(text: str) -> str:
    """Menus take & for a shortcut."""
    return " ".join(text.split())[:60].replace("&", "&&")


class FlowPicker(QWidget):
    """Favorites are work that went well before: the same tasks with the same models, for something new."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.flow: Recipe | Favorite | None = None
        self.picked = False  # chosen here, not by a click on a card
        self.knob = button(icon="flows", tip=tr("flow_tip"))
        self.menu = QMenu(self.knob)
        self.menu.aboutToShow.connect(self.fill)
        self.knob.setMenu(self.menu)
        self.about = plain("", "small")
        self.drop = button(icon="close", name="ghost", tip=tr("flow_drop"))
        self.drop.clicked.connect(lambda: self.choose(None))
        self.setLayout(row(self.knob, self.drop, (self.about, 1), spacing=6))
        self.choose(None)

    def choose(self, flow: Recipe | Favorite | None, picked: bool = True) -> None:
        self.flow, self.picked = flow, picked and flow is not None
        self.knob.setText(safe(tr("flow_pick", name_of(flow) if flow else tr("flow_auto"))))
        self.drop.setVisible(flow is not None)
        names = flow.models if isinstance(flow, Favorite) else [t.replace("-", " ") for t in flow.tasks] if flow else []
        self.about.setText("  →  ".join(names[:6]))
        self.changed.emit()

    def fill(self) -> None:
        menu = self.menu
        menu.clear()
        menu.addAction(theme.icon("auto", theme.MUTED), tr("flow_auto"), lambda: self.choose(None))
        known = favorites.load_all()
        menu.addSection(tr("favorites"))
        for item in known[:12]:
            self._add(menu, item)
        if known[12:]:
            more = menu.addMenu(tr("flow_more"))
            for item in known[12:]:
                self._add(more, item)
        if known:
            drop = menu.addMenu(theme.icon("trash", theme.MUTED), tr("favorite_drop"))
            for item in known:
                drop.addAction(safe(item.title), lambda k=item.id: self._forget(k))
        else:
            menu.addAction(tr("favorites_empty")).setEnabled(False)
        menu.addSection(tr("flow_ready"))
        flows = all_flows()
        if own := [f for f in flows if f.source == "mine"]:
            mine = menu.addMenu(tr("flow_mine"))
            for item in own:
                self._add(mine, item)
        for group in categories.GROUPS:
            items = [f for f in flows if f.source != "mine" and f.categories
                     and categories.GROUP_OF[f.categories[0]] == group]
            if items:
                part = menu.addMenu(tr(f"area_{group}"))
                for item in items:
                    self._add(part, item)

    def _add(self, menu: QMenu, flow: Recipe | Favorite) -> None:
        kind = TASKS[flow.tasks[-1]].output if flow.tasks else "data"
        action = menu.addAction(theme.icon(kind, theme.KIND.get(kind, theme.MUTED)), safe(name_of(flow)),
                                lambda: self.choose(flow))
        if isinstance(flow, Favorite):
            action.setToolTip("  →  ".join(flow.models))

    def _forget(self, key: str) -> None:
        favorites.forget(key)
        if isinstance(self.flow, Favorite) and self.flow.id == key:
            self.choose(None)


class ModelPicker(QWidget):
    """Empty: the smart model decides for every request. A click fixes the model of one kind of work."""

    KINDS = ("image", "video", "audio", "model3d", "data")

    def __init__(self, window):
        super().__init__()
        self.window_, self.picked = window, {}
        self.knob = button(icon="models", tip=tr("models_tip"))
        self.menu = QMenu(self.knob)
        self.menu.aboutToShow.connect(self.fill)
        self.knob.setMenu(self.menu)
        self.drop = button(icon="close", name="ghost", tip=tr("models_drop"))
        self.drop.clicked.connect(lambda: self.choose({}))
        self.setLayout(row(self.knob, self.drop, spacing=6))
        self.choose({})

    def choose(self, picked: dict[str, str]) -> None:
        """`picked`: job -> model."""
        self.picked = dict(picked)
        names = [m.split("/")[-1] for m in picked.values()]
        text = ", ".join(names[:2]) + (f" +{len(names) - 2}" if names[2:] else "")
        self.knob.setText(safe(tr("models_pick", text or tr("models_auto"))))
        self.drop.setVisible(bool(picked))

    def fill(self) -> None:
        menu = self.menu
        menu.clear()
        menu.addAction(theme.icon("auto", theme.MUTED), tr("models_auto_long"), lambda: self.choose({}))
        menu.addSeparator()
        jobs: dict[str, list] = {}
        for c in self.window_.candidates:
            if c.mode and not pipelines.is_style(c):
                jobs.setdefault(hub.job(c), []).append(c)
        if not jobs:
            menu.addAction(tr("models_wait")).setEnabled(False)
        for kind in self.KINDS:
            names = sorted((n for n, found in jobs.items() if TASKS[found[0].task].output == kind),
                           key=lambda n: job_name(n, jobs[n][0].task))
            if not names:
                continue
            part = menu.addMenu(theme.icon(kind, theme.KIND.get(kind, theme.MUTED)), tr(f"models_{kind}"))
            for name in names:
                self._job(part.addMenu(safe(job_name(name, jobs[name][0].task))), name, jobs[name])

    def _job(self, menu: QMenu, name: str, found: list) -> None:
        wanted = self.picked.get(name)
        action = menu.addAction(tr("models_auto"), lambda: self._pick(name, ""))
        action.setCheckable(True)
        action.setChecked(not wanted)
        for c in sorted(found, key=lambda c: not c.installed)[:14]:
            mark = tr("installed") if c.installed else f"{c.download_gb:.1f} GB"
            action = menu.addAction(QIcon(logo(c.owner, 20)), f"{c.model_id}   ·   {mark}".replace("&", "&&"),
                                    lambda m=c.model_id: self._pick(name, m))
            action.setCheckable(True)
            action.setChecked(c.model_id == wanted)

    def _pick(self, name: str, model: str) -> None:
        rest = {k: v for k, v in self.picked.items() if k != name}
        self.choose(rest | {name: model} if model else rest)


class PlacePicker(QComboBox):
    """The computer that should do the work. Hidden as long as there is only one."""

    def __init__(self):
        super().__init__(toolTip=tr("place_tip"))
        self.setObjectName("pill")
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.reload()

    def reload(self) -> None:
        chosen, known = self.currentData() or "", peers.load()
        self.clear()
        self.addItem(theme.icon("computers"), tr("place_auto"), "")
        self.addItem(theme.icon("system"), cluster.identity()["name"], peers.HERE)
        for peer in known:
            self.addItem(theme.icon("system", theme.KIND["image"]), peer.title, peer.id)
        self.setCurrentIndex(max(0, self.findData(chosen)))
        self.setVisible(bool(known))
