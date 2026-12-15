"""Pages for all of Hugging Face: search every model, see what runs here, and draw a surprise."""

import contextlib

from PySide6.QtCore import QLocale, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QLineEdit, QWidget

from . import atlas, brands, categories, hub, peers, theme, timing
from .explore import TYPICAL
from .i18n import pick, tr
from .live import logo
from .schema import TASKS, Candidate
from .widgets import Card, Ghost, Grid, Job, Page, background, button, closer, column, label, plain, row, scroll

MARGINS = (30, 24, 30, 20)


def tag_name(tag: str) -> str:
    """Name of a Hugging Face task in the interface language."""
    if tag in atlas.BASES:
        return tr(tag.replace("-", "_"))
    found = next((c for c in categories.NAMES if c.lower().replace(" ", "-") == tag), None)
    return pick((found, categories.NAMES[found])) if found else tag.replace("-", " ").capitalize()


def kind_of(tag: str) -> str:
    if tag in atlas.BASES:
        return "image"
    rules = atlas.RULES.get(tag)
    return TASKS[rules[0].task if rules else tag].output if rules or tag in TASKS else "data"


def short(number: float) -> str:
    return f"{number / 1e6:.1f}M" if number >= 1e6 else f"{number / 1e3:.0f}K" if number >= 1e4 else f"{number:,.0f}"


class FoundCard(Card):
    def __init__(self, page: "HubPage", found: atlas.Found):
        window, kind = page.window_, kind_of(found.tag)
        mark = label(wrap=False)
        mark.setPixmap(logo(found.owner, 22) if brands.trusted(found.owner) else theme.pixmap(
            kind if kind in theme.PATHS else "data", theme.KIND.get(kind, theme.MUTED), 22))
        name = plain(found.repo.split("/")[-1], "h3")
        name.setMaximumHeight(40)
        size = f"{found.params_b:.1f} B" if found.params_b >= 1 else f"{found.params_b * 1000:.0f} M"
        facts = ([tr("hub_params", size)] if found.params_b else []) + ([tr("hub_needs", found.need_gb)]
                                                                        if found.need_gb else [])
        if found.mode:
            seconds, _ = timing.estimate(found.task, found.repo, TYPICAL.get(found.task, 1), window.hw.backend)
            facts.append("~" + timing.human(seconds))
        color = theme.GREEN if not found.why else theme.AMBER if found.why == "big" else theme.FAINT
        state = label(f"● {tr('hub_' + (found.why or 'runs'))}", "small")
        state.setStyleSheet(f"color: {color}")
        state.setToolTip(tr("hub_memory", window.hw.budget_gb))
        elsewhere = found.why == "big" and bool(peers.load())  # a helper may have more memory
        tried = button(tr("hub_helpers" if elsewhere else "hub_try"), "system" if elsewhere else "play", "ghost")
        tried.setEnabled(not found.why or elsewhere)
        tried.clicked.connect(lambda: page.adopt(found, tried))
        link = button(icon="share", name="ghost", tip=tr("hub_open"))
        link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"https://huggingface.co/{found.repo}")))
        likes = label(f"♥ {short(found.likes)}  ·  ↓ {short(found.downloads)}", "small", wrap=False)
        head = row(mark, (plain(found.owner, "small", wrap=False), 1), label(tag_name(found.tag), "badge", wrap=False),
                   spacing=8)
        super().__init__(column(head, name, label("  ·  ".join(facts), "small"), state, 1, row(tried, link, 1, likes),
                                margins=(16, 14, 14, 8), spacing=7))
        self.setToolTip(f"{found.repo}\n{found.license}")


LANGUAGES = ("ar az bg bn ca cs da de el en es et eu fa fi fr he hi hr hu hy id it ja ka kk ko ku lt lv mk ms nl no pl "
             "pt ro ru sk sl sq sr sv sw ta te th tr uk ur uz vi zh").split()


def _language(code: str) -> str:
    """Its name in that language, with the code, which is what people know from model names."""
    name = QLocale(code).nativeLanguageName() or code
    return f"{name[0].upper()}{name[1:]}  ({code})"


class HubPage(Page):
    def __init__(self, window):
        super().__init__(window)
        self.next, self.turn, self.looked = "", 0, 0
        self.tag = QComboBox()
        self.tag.addItem(tr("hub_all_tasks"), "")
        for tag in sorted(atlas.TAGS, key=tag_name):
            kind = kind_of(tag)
            self.tag.addItem(theme.icon(kind, theme.KIND.get(kind, theme.MUTED)), tag_name(tag), tag)
        self.tag.setMinimumWidth(230)
        self.tag.activated.connect(lambda: self.search())
        self.language = QComboBox()
        self.language.addItem(tr("hub_any_language"), "")
        own = tr("language_code")
        for code in sorted(LANGUAGES, key=lambda c: (c != own, _language(c).casefold())):
            self.language.addItem(_language(code), code)
        self.language.setToolTip(tr("hub_language_tip"))
        self.language.activated.connect(lambda: self.search())
        self.sort = QComboBox()
        for sort in atlas.SORTS:
            self.sort.addItem(tr(f"hub_{sort}"), sort)
        self.sort.activated.connect(lambda: self.search())
        self.words = QLineEdit(placeholderText=tr("hub_words"), clearButtonEnabled=True)
        self.words.addAction(theme.icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.typing = QTimer(self, singleShot=True, interval=450)
        self.typing.timeout.connect(self.search)
        self.words.textEdited.connect(lambda: self.typing.start())
        self.runs = QCheckBox(tr("hub_only"), checked=True)
        self.runs.toggled.connect(lambda: self.search())
        luck = button(tr("lucky"), "dice", "primary", color="white")
        luck.clicked.connect(window.feel_lucky)
        self.info = label(name="muted")
        self.grid = Grid(272, 176)
        self.more = button(tr("more"), "again")
        self.more.clicked.connect(lambda: self.search(more=True))
        self.more.hide()
        body = QWidget()
        body.setLayout(column(self.grid, row(1, self.more, 1), 1, spacing=16))
        self.setLayout(column(
            row((label(tr("hub"), "h1"), 1), luck), label(tr("hub_intro", window.hw.budget_gb), "muted"),
            row((self.words, 1), self.runs, spacing=14), row(self.tag, self.language, self.sort, 1, spacing=10),
            self.info, (scroll(body), 1),
            spacing=14, margins=MARGINS))
        self.fresh = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.fresh:
            self.search()

    def search(self, more: bool = False) -> None:
        self.fresh = False
        self.typing.stop()
        self.turn += 1
        turn, window = self.turn, self.window_
        self.looked = self.looked if more else 0
        kept = [w for w in self.grid.items if isinstance(w, FoundCard)] if more else []
        self.grid.show_more([Ghost() for _ in range(8 if more else 16)], keep=kept)
        self.more.hide()
        self.info.setText(tr("hub_looking"))
        query = {"tag": self.tag.currentData(), "words": self.words.text(), "sort": self.sort.currentData(),
                 "runs": self.runs.isChecked(), "language": self.language.currentData(),
                 "url": self.next if more else ""}

        def look():
            result = atlas.browse(window.hw, **query)
            if query["language"] and query["tag"] == "text-to-speech" and not (more or query["words"].strip()):
                # One small voice for nearly every language, but the models do not name theirs.
                language = QLocale(query["language"]).language()
                code = QLocale.languageToCode(language, QLocale.LanguageCodeType.ISO639Part3)
                with contextlib.suppress(hub.HubError):
                    result[0].insert(0, atlas.find(f"facebook/mms-tts-{code}", query["tag"], window.hw))
            brands.fetch(f.owner for f in result[0])
            return result

        def done(result) -> None:
            if turn != self.turn:
                return
            found, self.next, looked = result
            self.looked += looked
            self.grid.show_more([FoundCard(self, f) for f in found], keep=kept)
            count = len(self.grid.items)
            self.info.setText(tr("hub_found", f"{self.looked:,}", count) if count else tr("hub_nothing"))
            self.more.setVisible(bool(self.next))

        def failed(error) -> None:
            if turn == self.turn:
                self.grid.show_more([], keep=kept)
                self.info.setText(str(error))
                self.more.setVisible(bool(self.next and more))

        background(self, look, done, failed)

    def adopt(self, found: atlas.Found, knob) -> None:
        """Measure the model, remember it and prepare a request that uses it."""
        knob.setEnabled(False)
        self.info.setText(tr("hub_measuring", found.repo))
        window = self.window_

        def measure() -> tuple[Candidate, bool]:
            candidate = atlas.build(found, window.hw)
            if candidate.mode or not peers.load():
                return candidate, bool(candidate.mode)
            peers.spread(found.repo, found.tag)
            return candidate, bool(peers.extend([candidate], peers.online())[0].mode)

        def done(result: tuple[Candidate, bool]) -> None:
            knob.setEnabled(True)
            candidate, usable = result
            if not usable:
                self.info.setText(tr("hub_nowhere", candidate.peak_gb) if peers.load() else
                                  tr("hub_too_big", candidate.peak_gb, window.hw.budget_gb))
                return
            self.info.setText("")
            window.add_model(candidate)
            window.try_model(candidate, start=False)

        def failed(error) -> None:
            knob.setEnabled(True)
            self.info.setText(tr("hub_unusable", error))

        background(self, measure, done, failed)


class LuckyDialog(QDialog):
    """Spins through Hugging Face and stops at something this computer can run."""

    seen: set[str] = set()

    def __init__(self, window):
        super().__init__(window)
        self.window_, self.candidate, self.job = window, None, None
        self.setWindowTitle(tr("lucky"))
        self.setFixedSize(520, 330)
        self.mark = label(wrap=False)
        self.kind = label(name="glow", wrap=False)
        self.name = plain("", "h1")
        self.about, self.facts = label(name="muted"), label(name="small")
        self.again = button(tr("lucky_again"), "dice")
        self.again.clicked.connect(self.draw)
        self.go = button(tr("lucky_go"), "play", "primary", color="white")
        self.go.clicked.connect(self.start)
        self.setLayout(column(row(self.mark, self.kind, 1, closer(self)), self.name, self.about, self.facts, 1,
                              row(self.again, 1, self.go), spacing=12, margins=(28, 26, 28, 22)))
        self.spin = QTimer(self, interval=90)
        self.spin.timeout.connect(self._spin)
        self.ticks = self.looked = 0
        self.draw()

    def _spin(self) -> None:
        self.ticks += 1
        tag = atlas.TAGS[self.ticks * 7 % len(atlas.TAGS)]
        kind = kind_of(tag)
        self.mark.setPixmap(theme.pixmap(kind, theme.KIND.get(kind, theme.MUTED), 30))
        self.name.setText(tag_name(tag) + " …")

    def draw(self) -> None:
        self.again.setEnabled(False)
        self.go.setEnabled(False)
        self.kind.hide()
        self.about.setText(tr("lucky_looking"))
        self.facts.setText("")
        self.spin.start()
        hw, seen = self.window_.hw, set(self.seen)
        self.job = job = Job(self, lambda emit: atlas.lucky(hw, seen, lambda n: emit("looked", n)))
        job.event.connect(lambda _, n: self.facts.setText(tr("lucky_count", n)))
        # A moment of suspense, even when the first try fits.
        job.succeeded.connect(lambda c: QTimer.singleShot(700, self, lambda: self._show(c)))
        job.failed.connect(self._failed)
        job.finished.connect(job.deleteLater)
        job.start()

    def _show(self, c: Candidate) -> None:
        self.spin.stop()
        self.candidate = c
        self.seen.add(c.model_id)
        tag = atlas.tag_of(c)
        kind = TASKS[c.task].output
        self.mark.setPixmap(theme.pixmap(kind, theme.KIND.get(kind, theme.MUTED), 30))
        self.kind.setText(tag_name(tag))
        self.kind.show()
        self.name.setText(c.model_id.split("/")[-1])
        self.about.setText(tr("lucky_about", c.owner))
        seconds, _ = timing.estimate(c.task, c.model_id, TYPICAL.get(c.task, 1), self.window_.hw.backend, c.missing_gb)
        self.facts.setText("  ·  ".join([tr("first_download", c.missing_gb) if c.missing_gb > 0.05 else tr("installed"),
                                         tr("hub_needs", c.peak_gb), "~" + timing.human(seconds), c.license]))
        self.again.setEnabled(True)
        self.go.setEnabled(True)

    def _failed(self, error) -> None:
        self.spin.stop()
        self.name.setText(tr("lucky_none"))
        self.about.setText(str(error))
        self.again.setEnabled(True)

    def start(self) -> None:
        window, candidate = self.window_, self.candidate
        self.accept()
        window.add_model(candidate)
        window.try_model(candidate, start=True)

    def done(self, result: int) -> None:
        self.spin.stop()
        if self.job:
            try:
                self.job.blockSignals(True)
                self.job.setParent(self.window_)  # it may still be asking; let it end on its own
            except RuntimeError:
                pass  # already gone
        super().done(result)
