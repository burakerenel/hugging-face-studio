"""Page that joins computers on the local network: share this one, add others, send files."""

import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from . import cluster, paths, peers, rent, runs, theme, timing
from .clustermap import ADD, Machine, Octopus, describe
from .i18n import tr
from .rentcard import RentCard
from .schema import TASKS
from .widgets import Card, Job, Page, background, button, clear, column, label, plain, row, scroll, table

MARGINS = (30, 24, 30, 20)
LOOK_EVERY = 3000
ROLES = ("image", "video", "audio", "model3d", "data")


class ComputersPage(Page):
    def __init__(self, window):
        super().__init__(window)
        self.asking = self.sending = False
        self.found: list[dict] = []
        # This computer helps others
        self.share = QCheckBox(tr("cluster_share"), checked=window.settings.share_computer)
        self.share.toggled.connect(self._share)
        self.code, self.address = label(name="code", wrap=False), QWidget()
        self.address.setLayout(column(spacing=4))
        copy = button(tr("copy"), "save", "ghost", tr("copy_code"))
        copy.clicked.connect(lambda: self._copy(self.code.text()))
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        renew = button(icon="again", name="ghost", tip=tr("cluster_new_code"))
        renew.clicked.connect(lambda: window.node and window.node.renew())
        self.guests = QWidget()
        self.guests.setLayout(column(spacing=4))
        self.sharing = QWidget()
        self.sharing.setLayout(column(label(tr("cluster_code_hint"), "muted"), row(self.code, copy, renew, 1),
                                      self.address, self.guests, spacing=8))
        # Others help this computer
        look = button(tr("cluster_find"), "search")
        look.clicked.connect(self.find)
        self.finder = look
        self.places = QWidget()
        self.places.setLayout(column(spacing=6))
        self.host = QLineEdit(placeholderText=tr("cluster_address"))
        self.entry = QLineEdit(placeholderText=tr("cluster_code"))
        self.entry.setMaximumWidth(170)
        self.entry.returnPressed.connect(self.join)
        self.add = button(tr("cluster_join"), "plus", "primary", color="white")
        self.add.clicked.connect(self.join)
        self.message = label(name="muted")
        received = button(tr("cluster_received"), "folder", "ghost")
        received.clicked.connect(self._open_received)
        # The map, and what is known about the computer chosen on it
        self.states: list[tuple[peers.Peer, dict | None]] = [(p, None) for p in peers.load()]
        self.known = False  # whether the helpers were asked since the page was made
        self.map = Octopus()
        self.map.chosen.connect(self._picked)
        tidy = button(tr("map_tidy"), "auto", "ghost")
        tidy.clicked.connect(self.map.tidy)
        self.who = label(name="h2", wrap=False)
        self.who.setTextFormat(Qt.TextFormat.PlainText)
        self.name = QLineEdit(placeholderText=tr("map_rename"), maxLength=40)
        self.name.setMaximumWidth(260)
        self.name.editingFinished.connect(self._rename)
        self.about = label(name="muted")
        self.about.setTextFormat(Qt.TextFormat.PlainText)
        self.send_files = button(tr("cluster_send"), "attach")
        self.send_files.clicked.connect(lambda: self._peer() and self.send(self._peer()))
        self.drop = button(icon="trash", name="ghost", tip=tr("cluster_forget"))
        self.drop.clicked.connect(lambda: self._peer() and self._forget(self._peer()))
        self.now, self.history = QWidget(), QWidget()
        self.now.setLayout(column(spacing=8))
        self.history.setLayout(column(spacing=6))
        self.drawn: dict[str, object] = {}
        margins = (18, 16, 18, 16)
        detail = Card(column(
            row(self.who, self.name, (self.about, 1), self.send_files, self.drop, spacing=12),
            row((column(label(tr("map_now"), "h3"), self.now, 1, spacing=8), 1),
                (column(label(tr("map_history"), "h3"), self.history, 1, spacing=8), 1), spacing=24),
            margins=margins, spacing=14))
        # Who does what
        self.roles = QWidget()
        self.roles.setLayout(column())
        self.matrix = table(tr("col_model"), stretch=0)
        self.matrix.cellClicked.connect(self._fetch)
        self.matrix.setMinimumHeight(360)
        self.who_runs = QWidget()
        self.who_runs.setLayout(column(label(tr("map_models"), "h2"), label(tr("map_models_hint"), "muted"),
                                       self.matrix, spacing=10))
        self.rent = RentCard(window)
        self.joining = Card(column(
            row(label(tr("cluster_add"), "h2", wrap=False), 1, look), label(tr("cluster_add_hint"), "muted"),
            self.places, row((self.host, 1), self.entry, self.add), 1, margins=margins, spacing=10))
        body = QWidget()
        body.setLayout(column(
            row((label(tr("computers"), "h1"), 1), tidy, received), label(tr("map_hint"), "muted"), self.map,
            self.message, detail,
            row((Card(column(label(tr("cluster_this"), "h2"), self.share, self.sharing, 1, margins=margins,
                             spacing=10)), 1), (self.joining, 1), spacing=14),
            self.rent, self.roles, self.who_runs, 1, spacing=14, margins=MARGINS))
        self.area = scroll(body)
        self.setLayout(column(self.area))
        self.timer = QTimer(self, interval=LOOK_EVERY)
        self.timer.timeout.connect(self.refresh)
        self.pulse = QTimer(self, interval=500)  # what this app knows by itself is shown sooner
        self.pulse.timeout.connect(self.show_map)
        self.show_node()
        self.show_map()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.timer.start()
        self.pulse.start()
        self.refresh()
        if not self.found:
            self.find()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.timer.stop()
        self.pulse.stop()

    # --- This computer ---
    def _share(self, on: bool) -> None:
        problem = self.window_.share(on)
        if problem:
            self.share.blockSignals(True)
            self.share.setChecked(False)
            self.share.blockSignals(False)
            QMessageBox.warning(self, "Hugging Face Studio", tr("cluster_port", cluster.PORT, problem))
        self.show_node()

    def show_node(self) -> None:
        node = self.window_.node
        self.sharing.setVisible(bool(node))
        self.rent.setVisible(bool(node))
        clear(self.guests.layout())
        if not node:
            return
        self.code.setText(node.code)
        clear(self.address.layout())
        for address in cluster.addresses():
            name = f"{address}  ·  {tr('tailscale' if cluster.is_tailscale(address) else 'local_network')}"
            copy = button(tr("copy"), "save", "ghost", tr("copy_address"))
            extra = "" if node.port == cluster.PORT else f":{node.port}"
            copy.clicked.connect(lambda _=False, a=address + extra: self._copy(a))
            self.address.layout().addLayout(row(label(name, wrap=False), copy, 1))
        self.address.layout().addWidget(plain(tr("cluster_here", node.me["name"], node.port), "muted"))
        for key, guest in node.guests.items():
            drop = button(icon="trash", name="ghost", tip=tr("cluster_forget"))
            drop.clicked.connect(lambda _=False, k=key: node.forget(k))
            name = label(tr("cluster_guest", guest["name"]))
            name.setTextFormat(Qt.TextFormat.PlainText)
            self.guests.layout().addLayout(row((name, 1), drop))

    def _copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.window_.notify(tr("copied", text))

    @staticmethod
    def _open_received() -> None:
        place = paths.home() / "received"
        place.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(place)))

    # --- Adding one ---
    def find(self) -> None:
        self.finder.setEnabled(False)
        self.message.setText(tr("cluster_looking"))

        def done(found: list[dict]) -> None:
            known = {p.id for p in peers.load()}
            self.found = [f for f in found if f["id"] not in known]
            self.finder.setEnabled(True)
            self.message.setText("" if self.found else tr("cluster_nothing"))
            clear(self.places.layout())
            for place in self.found:
                choose = button(f"{place['name']}  ·  {place['host']}", "system")
                choose.clicked.connect(lambda _=False, p=place: self._choose(p))
                self.places.layout().addWidget(choose)
            if len(self.found) == 1 and not self.host.text():
                self._choose(self.found[0], focus=False)

        background(self, peers.find, done, lambda e: done([]))

    def _choose(self, place: dict, focus: bool = True) -> None:
        extra = "" if place["port"] == cluster.PORT else f":{place['port']}"
        self.host.setText(f"{place['host']}{extra}")
        if focus:
            self.entry.setFocus()

    def join(self) -> None:
        rented = next((t for t in (self.host.text().strip(), self.entry.text().strip())
                       if t.startswith(rent.PREFIX)), "")
        host, _, port = self.host.text().strip().partition(":")
        code = self.entry.text().strip()
        if not rented and (not host or not code or (port and not port.isdecimal())):
            self.message.setText(tr("cluster_need_both"))
            return
        if not rented and not cluster.is_local(host):
            self.message.setText(tr("cluster_not_local"))
            return
        self.add.setEnabled(False)
        self.message.setText(tr("cluster_joining"))

        def done(peer: peers.Peer) -> None:
            self.add.setEnabled(True)
            self.entry.clear()
            self.host.clear()
            self.message.setText(tr("cluster_joined", peer.name))
            self.found = [f for f in self.found if f["id"] != peer.id]
            clear(self.places.layout())
            self.refresh()

        def failed(error: Exception) -> None:
            self.add.setEnabled(True)
            if isinstance(error, peers.WrongCode) or str(error) == "key":
                text = tr("rent_wrong_key" if rented else "cluster_wrong")
            elif isinstance(error, peers.Lost):
                text = tr("cluster_no_answer")
            else:
                text = {"version": tr("cluster_version"), "self": tr("cluster_self")}.get(str(error), str(error))
            self.message.setText(text)

        background(self, lambda: peers.connect_rented(rented) if rented else
                   peers.connect(host, int(port or cluster.PORT), code), done, failed)

    # --- The map ---
    def refresh(self) -> None:
        if self.asking or self.sending:
            return
        self.asking = True

        def done(states) -> None:
            self.asking, self.known, self.states = False, True, states
            self.show_map()

        background(self, peers.survey, done, lambda e: done([(p, None) for p in peers.load()]))

    def _peer(self) -> peers.Peer | None:
        return next((p for p, _ in self.states if p.id == self.map.current), None)

    def machines(self) -> list[Machine]:
        """This computer first. The run of this app is followed live; the rest is what the helpers reported."""
        window, run = self.window_, self.window_.active
        mine: dict[str, list[dict]] = {}
        for node in list(run.nodes) if run else ():
            if node.state in runs.ACTIVE and node.state != "waiting":
                mine.setdefault(node.place, []).append({
                    "title": node.title or tr("thinks" if node.id == "think0" else "looks"), "model_id": node.subtitle,
                    "state": node.state, "progress": node.progress, "began": node.started, "step": node.id,
                    "detail": "" if node.state == "thinking" else node.detail, "for": "",
                    "prompt": (node.step or {}).get("prompt", "")})
        guests = window.node.doing() if window.node else []
        hw = window.hw
        found = [Machine(peers.HERE, cluster.identity()["name"], f"{hw.gpu or hw.cpu}  ·  {hw.ram_gb:.0f} GB", "ready",
                         window.history.last.cpu or 0, window.history.last.ram or 0, [*mine.get("", []), *guests])]
        for peer, state in self.states:
            if not state:
                found.append(Machine(peer.id, peer.title, peer.host, "away" if self.known else "unknown",
                                     jobs=mine.get(peer.title, [])))
                continue
            box = state["hardware"]
            own = mine.get(peer.title, [])
            jobs = own + [j for j in state.get("jobs", []) if not (own and j["yours"] and j["task"] != "download")]
            found.append(Machine(
                peer.id, peer.title, f"{box['gpu'] or box['cpu']}  ·  {box['vram_gb'] or box['ram_gb']:.0f} GB",
                "busy" if state["busy"] else "ready", state["cpu"], state["ram"], jobs))
        return found

    def show_map(self) -> None:
        machines = self.machines()
        self.map.show_machines(machines)
        chosen = next(m for m in machines if m.id == self.map.current)
        self._detail(chosen)
        self._roles()
        self._matrix()
        if self.window_.settings.rent and self.rent.isVisible():
            self.rent.refresh()

    def _changed(self, part: str, value) -> bool:
        """Rebuild a part of the page only when there is something new, so that nothing flickers or loses focus."""
        if self.drawn.get(part) == value:
            return False
        self.drawn[part] = value
        return True

    def _picked(self, name: str) -> None:
        if name == ADD:
            self.area.ensureWidgetVisible(self.joining)
            self.host.setFocus()
            return
        self.show_map()

    def _detail(self, machine: Machine) -> None:
        peer = self._peer()
        account = next((s.get("account") for p, s in self.states if s and p.id == machine.id), None)
        if self._changed("head", (machine.id, machine.name, machine.facts, machine.state, account)):
            self.who.setText(machine.name)
            self.who.setVisible(not peer)
            self.name.setVisible(bool(peer))
            if peer and not self.name.hasFocus():
                self.name.setText(peer.title)
            state = next((s for p, s in self.states if peer and p.id == peer.id), None)
            if state:
                box = state["hardware"]
                self.about.setText(tr("cluster_facts", box["gpu"] or box["cpu"], box["vram_gb"] or box["ram_gb"],
                                      len(state["models"]), sum(not m["missing_gb"] for m in state["models"]),
                                      state["free_gb"]) + self._account(peer, state))
            else:
                self.about.setText(f"{machine.facts}  ·  {tr('map_' + machine.state)}")
            self.send_files.setVisible(bool(peer) and not peer.rented)
            self.send_files.setEnabled(bool(state))
            self.drop.setVisible(bool(peer))
        # Times and percentages change all the time: the labels stay, only their text is new.
        advanced, window = self.window_.settings.advanced, self.window_
        shape = [(j.get("step"), j["title"], j["model_id"], j.get("prompt"), j["state"] == "waiting")
                 for j in machine.jobs]
        if self._changed("now", (machine.id, advanced, shape)):
            clear(self.now.layout())
            self.lines = []
            for job in machine.jobs:
                title = plain(job["title"] or job["model_id"], "h3")
                line = label(name="small")
                parts = [title, line]
                if advanced and job["model_id"]:
                    parts.append(plain(job["model_id"], "small"))
                if advanced and job.get("prompt"):
                    parts.append(plain(job["prompt"][:400], "muted"))
                if job.get("for"):
                    parts.append(plain(tr("map_for", job["for"]), "small"))
                actions = []
                if step := job.get("step"):
                    show = button(tr("map_show"), "runs", "ghost")
                    show.clicked.connect(lambda _=False, s=step: self._show(window.active, s))
                    actions.append(show)
                    if window.places_for(window.active, step):
                        actions.append(self._mover(step))
                self.now.layout().addLayout(column(*parts, row(*actions, 1), spacing=3))
                self.lines.append(line)
            if not machine.jobs:
                self.now.layout().addWidget(label(tr("map_idle"), "muted"))
        for line, job in zip(self.lines, machine.jobs, strict=True):
            spent = f"  ·  {timing.human(time.time() - job['began'])}" if job.get("began") else ""
            line.setText(describe(job) + spent)
            line.setStyleSheet(f"color: {theme.state(job['state'])}")
        place = peer.title if peer else ""
        done = [(run, node) for run in window.runs[:60] for node in run.nodes
                if node.step and node.place == place and node.state in ("done", "failed")][:7]
        if self._changed("history", (machine.id, [(r.id, n.id) for r, n in done])):
            clear(self.history.layout())
            for run, node in done:
                name = plain("  ·  ".join(t for t in (node.title, run.title) if t))
                facts = [time.strftime("%d.%m. %H:%M", time.localtime(node.started or run.created)),
                         timing.human(node.seconds), node.subtitle]
                show = button(tr("map_show"), "runs", "ghost")
                show.clicked.connect(lambda _=False, r=run, n=node.id: self._show(r, n))
                dot = label("●", wrap=False)
                dot.setStyleSheet(f"color: {theme.state(node.state)}")
                self.history.layout().addLayout(row(
                    dot, (column(name, plain("  ·  ".join(f for f in facts if f), "small"), spacing=1), 1), show))
            if not done:
                self.history.layout().addWidget(label(tr("map_no_history"), "muted"))

    @staticmethod
    def _account(peer: peers.Peer, state: dict) -> str:
        """What a rented computer has cost, and what is left."""
        if not peer.rented or not (account := state.get("account")):
            return ""
        unit = str(account["prices"]["currency"])[:4]
        return "  ·  " + tr("rent_mine", rent.money(account["left"], unit), rent.money(account["spent"], unit))

    def _mover(self, step: str):
        knob = button(tr("interrupt"), "again", "ghost")
        menu = QMenu(knob)
        for key, name in self.window_.places_for(self.window_.active, step):
            menu.addAction(theme.icon("system", theme.MUTED), tr("restart_on", name),
                           lambda k=key: self.window_.director and self.window_.director.interrupt(step, k))
        knob.setMenu(menu)
        return knob

    def _show(self, run: runs.Run, step: str) -> None:
        """Result, prompt and log of one step."""
        self.window_.show_run(run)
        self.window_.runs_page.graph.select(step)
        self.window_.runs_page.select(step)

    def _rename(self) -> None:
        peer = self._peer()
        if peer and self.name.text().strip() not in ("", peer.title):
            peers.rename(peer, self.name.text())
            fresh = {p.id: p for p in peers.load()}
            self.states = [(fresh.get(p.id, p), s) for p, s in self.states]
            self.drawn = {}
            self.show_map()

    # --- Who does what ---
    def _roles(self) -> None:
        helpers, given = [(p.id, p.title) for p, _ in self.states], peers.roles()
        self.roles.setVisible(bool(helpers))
        if not helpers or not self._changed("roles", (helpers, given)):
            return
        clear(self.roles.layout())
        line = row(spacing=14)
        for kind in ROLES:
            choice = QComboBox()
            for key, name in (("", tr("map_auto")), (peers.HERE, cluster.identity()["name"]), *helpers):
                choice.addItem(name, key)
            choice.setCurrentIndex(max(0, choice.findData(given.get(kind, ""))))
            choice.activated.connect(lambda _=0, k=kind, c=choice: peers.give_role(k, c.currentData()))
            mark = label(wrap=False)
            mark.setPixmap(theme.pixmap(kind, theme.KIND[kind], 18))
            line.addLayout(column(row(mark, label(tr(f"role_{kind}"), "h3", wrap=False), 1), choice, spacing=6), 1)
        self.roles.layout().addWidget(Card(column(
            label(tr("map_roles"), "h2"), label(tr("map_roles_hint", helpers[0][1]), "muted"), line,
            margins=(18, 16, 18, 16), spacing=10)))

    def _matrix(self) -> None:
        """Which computer can run which model."""
        window = self.window_
        self.who_runs.setVisible(window.settings.advanced and bool(self.states))
        if not self.who_runs.isVisibleTo(self):
            return
        offers = [(p, {(m["task"], m["model_id"]): m for m in s["models"]}) for p, s in self.states if s]
        here = {(c.task, c.model_id): c for c in window.candidates}
        wanted = [(c.task, c.model_id) for c in window.standard]
        wanted += [k for k, c in here.items() if k not in wanted and (c.installed or not c.mode)]
        wanted = [k for k in dict.fromkeys(wanted) if (k in here and here[k].mode) or any(k in o for _, o in offers)]
        cells = []
        for key in wanted:
            mine = here.get(key)
            line = [(mine.peak_gb, not mine.missing_gb) if mine and mine.mode else None]
            for _, offer in offers:
                item = offer.get(key)
                line.append((item["peak_gb"], not item["missing_gb"]) if item else None)
            cells.append(line)
        names = [p.title for p, _ in offers]
        if not self._changed("matrix", (names, wanted, cells)):
            return
        self.rows, self.columns = wanted, [p for p, _ in offers]
        self.matrix.setColumnCount(2 + len(names))
        self.matrix.setHorizontalHeaderLabels([tr("col_model"), cluster.identity()["name"], *names])
        self.matrix.setRowCount(len(wanted))
        for y, (task, model) in enumerate(wanted):
            twice = sum(m == model for _, m in wanted) > 1
            item = QTableWidgetItem(theme.icon(TASKS[task].output, theme.KIND[TASKS[task].output]),
                                    f"{model}  ·  {task}" if twice else model)
            item.setToolTip(task)
            self.matrix.setItem(y, 0, item)
            for x, cell in enumerate(cells[y], 1):
                item = QTableWidgetItem(f"{'●' if cell[1] else '↓'}  {cell[0]:.1f} GB" if cell else "–")
                item.setForeground(QColor(theme.FAINT if not cell else theme.GREEN if cell[1] else theme.AMBER))
                self.matrix.setItem(y, x, item)
        self.matrix.resizeColumnsToContents()
        self.matrix.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

    def _fetch(self, line: int, place: int) -> None:
        if place < 2 or "↓" not in self.matrix.item(line, place).text() or self.columns[place - 2].rented:
            return
        (task, model), peer = self.rows[line], self.columns[place - 2]
        question = tr("map_fetch", model, peer.title)
        if QMessageBox.question(self, "Hugging Face Studio", question) != QMessageBox.StandardButton.Yes:
            return
        background(self, lambda: peers.ask(peer, "POST", "/fetch", {"task": task, "model_id": model}),
                   lambda _: (self.message.setText(tr("map_fetching", peer.title, model)), self.refresh()),
                   lambda e: self.message.setText(str(e)))

    def _forget(self, peer: peers.Peer) -> None:
        question = tr("cluster_forget_ask", peer.title)
        if QMessageBox.question(self, "Hugging Face Studio", question) == QMessageBox.StandardButton.Yes:
            peers.forget(peer)
            self.states = [(p, s) for p, s in self.states if p.id != peer.id]
            self.show_map()

    def send(self, peer: peers.Peer) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, tr("cluster_send"))
        if not names or self.sending:
            return
        self.sending = True

        def work(emit) -> None:
            for name in names:
                path = Path(name)
                peers.send_file(peer, path, lambda done, total, n=path.name: emit("sent", (n, done, total)))

        def progress(_kind: str, data) -> None:
            name, sent, total = data
            self.message.setText(tr("cluster_sending", name, 100 * sent / max(1, total)))

        def end(text: str) -> None:
            self.sending = False
            self.message.setText(text)
            self.refresh()

        job = Job(self, work)
        job.event.connect(progress)
        job.succeeded.connect(lambda _: end(tr("cluster_sent", len(names), peer.title)))
        job.failed.connect(lambda e: end(tr("cluster_send_failed", e)))
        job.finished.connect(job.deleteLater)
        job.start()
