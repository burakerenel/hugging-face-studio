"""Explore: everything the app can do, the community's picks and the user's own flows."""

from dataclasses import replace

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLineEdit, QMessageBox, QPlainTextEdit, QWidget

from . import brands, categories, covers, flows, knowledge, planner, theme, timing
from .i18n import pick, tr
from .live import Cover, logo
from .providers import connect
from .recipes import RECIPES, Recipe
from .schema import TASKS, Candidate
from .settings import get_key
from .widgets import Card, Grid, Page, Segments, background, button, clear, column, label, row, scroll

MARGINS = (30, 24, 30, 20)
TYPICAL = {"text-to-image": 8, "image-to-image": 12, "text-to-video": 128, "image-to-video": 400, "text-to-music": 30,
           "text-to-speech": 150, "speech-recognition": 60, "audio-classification": 10, "video-to-video": 80}


def chosen_models(tasks, candidates: list[Candidate]) -> list[Candidate]:
    """The model each task would most likely use."""
    found = []
    for task in dict.fromkeys(tasks):
        if model := next((c for c in candidates if c.task == task and c.mode), None):
            found.append(model)
    return found


def estimate(tasks, candidates: list[Candidate], hw) -> tuple[float, float, bool]:
    """(seconds, gigabytes to download first, possible on this computer) for a typical use of these tasks."""
    seconds, missing, possible = 25.0, {}, True
    for task in tasks:
        model = next((c for c in candidates if c.task == task and c.mode), None)
        if TASKS[task].model:
            if not model:
                possible = False
                continue
            for item in model.downloads if not model.installed else []:
                missing[item.repo] = item.size / 1e9
        seconds += timing.estimate(task, model.model_id if model else "", TYPICAL.get(task, 1), hw.backend)[0]
    return seconds, sum(missing.values()), possible


def all_flows() -> list[Recipe]:
    """In the order they are shown: the user's own, the community's from top to bottom, then the built-in ones."""
    return [*flows.mine(), *flows.community(), *RECIPES]


class FlowCard(Card):
    """Cover, what it does, how long it takes, whose models do the work."""

    def __init__(self, window, flow: Recipe, actions: bool = True):
        self.flow = flow
        models = chosen_models(flow.tasks, window.standard)
        possible, facts = True, []
        if window.candidates:
            seconds, missing, possible = estimate(flow.tasks, window.standard, window.hw)
            if possible:
                facts = ["~" + timing.human(seconds), tr("first_download", missing) if missing > 0.05
                         else f"<span style='color:{theme.GREEN}'>● {tr('ready_to_go')}</span>"]
            else:
                facts = [tr("not_here")]
        if flow.needs:
            facts.append(tr(f"needs_{flow.needs}"))
        kind = TASKS[flow.tasks[-1]].output if flow.tasks else "think"
        self.cover = Cover(covers.find(flow), kind, theme.KIND.get(kind, theme.ACCENT))
        badges = row(spacing=5)
        if flow.source:
            badges.addWidget(label(tr(f"source_{flow.source}"), "glow", wrap=False))
        shown = flow.categories[:1 if flow.source else 2]
        if sum(len(categories.NAMES[c]) for c in shown) > 32:
            shown = shown[:1]
        for category in shown:
            badges.addWidget(label(pick((category, categories.NAMES[category])), "badge", wrap=False))
        badges.addStretch()
        owners = list(dict.fromkeys(m.owner for m in models if brands.trusted(m.owner)))[:5]
        for owner in owners:
            mark = label(wrap=False)
            mark.setPixmap(logo(owner, 18))
            mark.setToolTip(tr("trusted_by", brands.name(owner)))
            badges.addWidget(mark)
        title = label(pick(flow.title), "h3")
        about = label(pick(flow.about), "muted")
        text = [badges, title, about, 1, label("  ·  ".join(facts), "small")]
        if actions:
            begin = button(tr("start"), "play", "ghost")
            begin.setEnabled(possible)
            begin.clicked.connect(lambda: window.use_flow(flow, True))
            edit = button(tr("edit"), name="ghost")
            edit.clicked.connect(lambda: window.use_flow(flow, False))
            share = button(icon="share", name="ghost", tip=tr("share_flow"))
            share.clicked.connect(lambda: window.explore_page.share(flow))
            buttons = row(begin, edit, 1, spacing=2)
            if flow.source == "mine":
                change = button(icon="flows", name="ghost", tip=tr("change_flow"))
                change.clicked.connect(lambda: window.explore_page.write(flow))
                remove = button(icon="trash", name="ghost", tip=tr("delete"))
                remove.clicked.connect(lambda: window.explore_page.remove(flow))
                buttons.addWidget(change)
                buttons.addWidget(share)
                buttons.addWidget(remove)
            text.append(buttons)
        super().__init__(column(self.cover, (column(*text, margins=(14, 8, 12, 8), spacing=6), 1), spacing=0),
                         clickable=possible)
        self.setToolTip(pick(flow.prompt))
        self.clicked.connect(lambda: window.use_flow(flow, True))

    def enterEvent(self, event) -> None:
        self.cover.near(True)

    def leaveEvent(self, event) -> None:
        self.cover.near(False)


class ExplorePage(Page):
    def __init__(self, window):
        super().__init__(window)
        self.source, self.group, self.category = "", "", ""
        self.drawing = False
        new = button(tr("new_flow"), "plus", "primary", color="white")
        new.clicked.connect(lambda: self.write(None))
        self.art = button(tr("draw_covers"), "image", tip=tr("draw_covers_tip"))
        self.art.clicked.connect(self.draw_covers)
        self.search = QLineEdit(placeholderText=tr("search_flows"), clearButtonEnabled=True)
        self.search.setMaximumWidth(300)
        self.search.textChanged.connect(lambda: self.delay.start())
        self.delay = QTimer(self, interval=180, singleShot=True)
        self.delay.timeout.connect(self.refresh)
        self.sources = Segments([("", tr("all")), ("mine", tr("source_mine")), ("community", tr("source_community")),
                                 ("ready", tr("only_ready")), ("trusted", tr("only_trusted"))], "")
        self.sources.changed.connect(lambda s: self._filter(source=s))
        self.groups = Segments([("", tr("every_area")), *((g, tr(f"area_{g}")) for g in categories.GROUPS)], "",
                               style="tag")
        self.groups.changed.connect(lambda g: self._filter(group=g, category=""))
        self.tags = QWidget()
        self.tags.setLayout(column(spacing=6))
        self.message = label(name="muted")
        self.message.setOpenExternalLinks(True)
        self.message.hide()
        self.grid = Grid(248, 318)
        body = QWidget()
        body.setLayout(column(
            row((column(label(tr("explore"), "h1"), label(tr("explore_intro"), "muted"), spacing=4), 1), self.art, new),
            row(self.sources, 1, (self.search, 2)), row(self.groups, 1), self.tags, self.message, self.grid, 1,
            spacing=13, margins=MARGINS,
        ))
        self.setLayout(column(scroll(body)))
        self._show_tags()
        self.refresh()

    def _filter(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self, name, value)
        if "group" in changes:
            self._show_tags()
        self.refresh()

    def _show_tags(self) -> None:
        """Every Hugging Face category of the chosen area, as chips that wrap."""
        clear(self.tags.layout())
        self.tags.setVisible(bool(self.group))
        if not self.group:
            return
        names = list(categories.TREE[self.group])
        count = {name: sum(name in f.categories for f in all_flows()) for name in names}
        line, width = None, 0
        for name in ["", *names]:
            text = tr("all") if not name else f"{pick((name, categories.NAMES[name]))}  {count[name]}"
            chip = button(text, name="tag", tip=name)
            chip.setCheckable(True)
            chip.setChecked(name == self.category)
            chip.clicked.connect(lambda _=False, n=name: self._choose_tag(n))
            need = chip.sizeHint().width() + 6
            if line is None or width + need > max(640, self.width() - 80):
                line, width = row(spacing=6), 0
                self.tags.layout().addLayout(line)
            line.addWidget(chip)
            width += need
        for i in range(self.tags.layout().count()):
            self.tags.layout().itemAt(i).layout().addStretch()

    def _choose_tag(self, name: str) -> None:
        self.category = name
        self._show_tags()
        self.refresh()

    def refresh(self) -> None:
        window, words = self.window_, self.search.text().lower().split()
        shown = []
        for flow in all_flows():
            own = flow.categories
            if self.source in ("mine", "community") and flow.source != self.source:
                continue
            if self.group and not any(categories.GROUP_OF[c] == self.group for c in own):
                continue
            if self.category and self.category not in own:
                continue
            text = " ".join([*flow.title, *flow.about, *flow.prompt, *own, *flow.tasks, flow.by]).lower()
            if not all(w in text for w in words):
                continue
            shown.append(flow)
        if window.candidates:
            cost = {id(f): estimate(f.tasks, window.standard, window.hw) for f in shown}
            if self.source == "ready":
                shown = [f for f in shown if cost[id(f)][2] and cost[id(f)][1] <= 0.05]
            elif self.source == "trusted":
                shown = [f for f in shown if any(brands.trusted(m.owner)
                                                 for m in chosen_models(f.tasks, window.standard))]
            # Own and community flows keep their order; of the rest, those whose models are here come first.
            shown.sort(key=lambda f: 0 if f.source else 1 + (cost[id(f)][1] > 0.05) + 2 * (not cost[id(f)][2]))
        self.grid.set_items([FlowCard(window, f) for f in shown])
        self.say("" if shown else tr("no_flows"))
        self.art.setEnabled(not self.drawing)

    def say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    # --- Own flows ---
    def write(self, flow: Recipe | None) -> None:
        dialog = FlowDialog(self.window_, flow)
        dialog.exec()
        if saved := dialog.saved:
            self.refresh()
            if dialog.run:
                self.window_.use_flow(saved, True)

    def remove(self, flow: Recipe) -> None:
        question = tr("delete_flow", pick(flow.title))
        if QMessageBox.question(self, "Hugging Face Studio", question) == QMessageBox.StandardButton.Yes:
            flows.delete(flow)
            covers.forget(flow)
            self.refresh()

    def share(self, flow: Recipe) -> None:
        QApplication.clipboard().setText(flows.to_markdown(flow))
        repo = self.window_.settings.community
        if not repo:
            QMessageBox.information(self, tr("share_flow"), tr("share_no_repo"))
            return
        box = QMessageBox(QMessageBox.Icon.Information, tr("share_flow"), tr("share_copied", repo), parent=self)
        go = box.addButton(tr("open_github"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is go:
            QDesktopServices.openUrl(QUrl(flows.edit_url(repo)))

    def update_community(self, force: bool = False) -> None:
        repo = self.window_.settings.community
        if not repo:
            return

        def done(new: bool) -> None:
            if new or force:
                self.refresh()

        background(self, lambda: flows.refresh(repo, force), done, lambda e: self.say(tr("community_failed", e)))

    # --- Covers ---
    def draw_covers(self) -> None:
        window = self.window_
        if not get_key("gemini"):
            window.open_provider("gemini", tr("covers_need_gemini"))
            return
        todo = [c.flow for c in self.grid.items]
        if QMessageBox.question(self, "Gemini", tr("covers_ask", len(todo))) != QMessageBox.StandardButton.Yes:
            return
        self.drawing = True
        self.art.setEnabled(False)

        def step(number: int) -> None:
            if number >= len(todo) or not self.drawing:
                self.drawing = False
                self.art.setEnabled(True)
                self.say("")
                self.refresh()
                window.create_page.refresh()
                return
            self.say(tr("covers_progress", number + 1, len(todo)))

            def work() -> None:
                from . import usage

                usage.context.set({"purpose": "cover", "title": todo[number].title[0]})
                covers.draw_with_gemini(connect("gemini", "key", get_key("gemini")), todo[number])

            def done(_) -> None:
                for card in self.grid.items:
                    if card.flow.key == todo[number].key:
                        card.cover.path = covers.find(card.flow)
                        card.cover.update()
                step(number + 1)

            def failed(error) -> None:
                self.drawing = False
                self.art.setEnabled(True)
                self.say(str(error))

            background(self, work, done, failed)

        step(0)


class FlowDialog(QDialog):
    """Write a flow in plain words; the smart model turns it into a title, clear steps and the tools it needs."""

    def __init__(self, window, flow: Recipe | None):
        super().__init__(window)
        self.window_, self.flow, self.saved, self.run = window, flow, None, False
        self.setWindowTitle(tr("new_flow" if flow is None else "change_flow"))
        self.resize(720, 660)
        self.idea = QPlainTextEdit(placeholderText=tr("flow_idea"))
        self.idea.setFixedHeight(96)
        self.draft = button(tr("flow_draft"), "create", "primary", color="white")
        self.draft.clicked.connect(self.ask)
        self.message = label(name="muted")
        self.title = QLineEdit(placeholderText=tr("flow_title"))
        self.about = QLineEdit(placeholderText=tr("flow_about"))
        self.prompt = QPlainTextEdit(placeholderText=tr("flow_prompt"))
        self.needs = QComboBox()
        for kind in flows.NEEDS:
            self.needs.addItem(tr(f"needs_{kind}") if kind else tr("needs_nothing"), kind)
        self.steps = label(name="small")
        self.tasks: tuple[str, ...] = flow.tasks if flow else ()
        self.picture = flow.art if flow else ""
        save = button(tr("save_flow"), "save")
        save.clicked.connect(lambda: self.finish(False))
        self.go = button(tr("save_and_run"), "play", "primary", color="white")
        self.go.clicked.connect(lambda: self.finish(True))
        self.setLayout(column(
            label(tr("flow_head"), "h2"), label(tr("flow_hint"), "muted"), self.idea,
            row(self.draft, (self.message, 1)),
            self.title, self.about, (self.prompt, 1), row(label(tr("flow_needs"), "muted", wrap=False), self.needs, 1),
            self.steps, row(1, save, self.go), spacing=12, margins=(22, 20, 22, 18),
        ))
        if flow:
            self.title.setText(pick(flow.title))
            self.about.setText(pick(flow.about))
            self.prompt.setPlainText(pick(flow.prompt))
            self.needs.setCurrentIndex(max(0, self.needs.findData(flow.needs)))
        self._show_steps()

    def _show_steps(self) -> None:
        self.steps.setText("  →  ".join(self.tasks))

    def ask(self) -> None:
        idea = self.idea.toPlainText().strip()
        if not idea:
            self.idea.setFocus()
            return
        if not self.window_.settings.connected():
            self.message.setText(tr("need_key"))
            return
        connection, model = self.window_.smart_model()
        base = knowledge.load(self.window_.settings.knowledge)
        self.draft.setEnabled(False)
        self.message.setText(tr("flow_thinking"))

        def work():
            from . import usage

            usage.context.set({"purpose": "flow", "title": idea[:60]})
            return planner.draft_flow(connect(*connection), model, idea, base.for_model() if base else None)

        def done(draft) -> None:
            self.draft.setEnabled(True)
            self.message.clear()
            self.title.setText(draft.title)
            self.about.setText(draft.about)
            self.prompt.setPlainText(draft.prompt)
            self.needs.setCurrentIndex(max(0, self.needs.findData(draft.needs)))
            self.tasks, self.picture = tuple(draft.tasks), draft.art
            self._show_steps()

        def failed(error) -> None:
            self.draft.setEnabled(True)
            self.message.setText(str(error))

        self.job = background(self.window_, work, done, failed)

    def finish(self, run: bool) -> None:
        prompt = self.prompt.toPlainText().strip() or self.idea.toPlainText().strip()
        if not prompt:
            self.idea.setFocus()
            return
        title = self.title.text().strip() or prompt[:48]
        about = self.about.text().strip() or prompt[:110]
        base = self.flow or Recipe(flows.new_key(title), "", ("", ""), ("", ""), ("", ""), ())
        self.saved = replace(base, art=self.picture, title=(title, title), about=(about, about),
                             prompt=(prompt, prompt),
                             tasks=self.tasks, needs=self.needs.currentData(), source="mine")
        flows.save(self.saved)
        self.run = run
        self.accept()

    def done(self, result: int) -> None:
        job = getattr(self, "job", None)
        try:
            if job and job.isRunning():  # its answer is no longer wanted
                for signal in (job.succeeded, job.failed):
                    signal.disconnect()
        except RuntimeError:
            pass  # already deleted
        super().done(result)
