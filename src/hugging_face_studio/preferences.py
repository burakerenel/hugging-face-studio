"""Settings and storage screens."""

import html
import re
import threading
import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__, auth, compatible, connect_claude, experience, flows, hub, notify, paths, store
from .i18n import TEXT, tr
from .providers import PROVIDERS, add_service, connect
from .settings import HUB, get_key, hub_token, set_key
from .widgets import Job, background, button, closer, column, label, row, scroll, table


class StoragePage(QWidget):
    """`docker image prune` for models: pick by last use, see what is freed, delete."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("page")
        self.models: list[store.StoredModel] = []
        settings = window.settings

        self.total = label(name="muted")
        self.days = QSpinBox(minimum=0, maximum=3650, value=30, suffix=tr("days"))
        self.days.valueChanged.connect(self.select_old)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("unused_for")))
        row.addWidget(self.days)
        row.addStretch()
        self.delete = QPushButton()
        self.delete.setObjectName("danger")
        self.delete.clicked.connect(self.delete_checked)
        row.addWidget(self.delete)
        self.table = table(tr("col_model"), tr("col_size"), tr("col_last"), tr("col_state"), stretch=0)
        self.table.itemChanged.connect(lambda _: self.update_button())

        group = QGroupBox(tr("auto_clean"))
        self.enabled = QCheckBox(tr("auto_enable"), checked=settings.auto_prune)
        self.auto_days = QSpinBox(minimum=1, maximum=3650, value=settings.prune_days, suffix=tr("days"))
        self.cap = QSpinBox(minimum=0, maximum=10_000, value=settings.prune_max_gb, suffix=" GB", singleStep=10)
        self.cap.setSpecialValueText(tr("no_cap"))
        form = QFormLayout(group, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.addRow(self.enabled)
        form.addRow(tr("auto_days"), self.auto_days)
        form.addRow(tr("auto_cap"), self.cap)
        self.enabled.toggled.connect(self.save)
        self.auto_days.valueChanged.connect(self.save)
        self.cap.valueChanged.connect(self.save)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(12)
        layout.addWidget(label(tr("storage"), "h1"))
        layout.addWidget(self.total)
        layout.addLayout(row)
        layout.addWidget(self.table, 1)
        layout.addWidget(group)
        self.reload()

    def save(self) -> None:
        settings = self.window_.settings
        settings.auto_prune = self.enabled.isChecked()
        settings.prune_days = self.auto_days.value()
        settings.prune_max_gb = self.cap.value()
        self.auto_days.setEnabled(settings.auto_prune)
        self.cap.setEnabled(settings.auto_prune)
        settings.save()

    def reload(self) -> None:
        self.auto_days.setEnabled(self.enabled.isChecked())
        self.cap.setEnabled(self.enabled.isChecked())
        self.models = store.list_models()
        size = sum(m.size for m in self.models) / 1e9
        self.total.setText(
            tr("storage_total", len(self.models), size, paths.models_dir()) if self.models else tr("empty_storage")
        )
        self.table.setRowCount(len(self.models))
        self.select_old()

    def select_old(self) -> None:
        old = store.select_prune(self.models, older_than_days=self.days.value()) if self.days.value() else self.models
        self.table.blockSignals(True)
        for line, model in enumerate(self.models):
            first = QTableWidgetItem(model.repo)
            first.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            first.setCheckState(Qt.CheckState.Checked if model in old else Qt.CheckState.Unchecked)
            age = int((time.time() - model.last_used) // store.DAY)
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(model.last_used))
            last = QTableWidgetItem(tr("days_ago", age) if age > 0 else tr("today"))
            last.setToolTip(when)
            self.table.setItem(line, 0, first)
            self.table.setItem(line, 1, QTableWidgetItem(f"{model.size / 1e9:.2f} GB"))
            self.table.setItem(line, 2, last)
            self.table.setItem(line, 3, QTableWidgetItem(tr("state_ready" if model.complete else "state_partial")))
        self.table.blockSignals(False)
        self.update_button()

    def checked(self) -> list[store.StoredModel]:
        return [m for r, m in enumerate(self.models) if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def update_button(self) -> None:
        chosen = self.checked()
        self.delete.setEnabled(bool(chosen))
        size = sum(m.size for m in chosen) / 1e9
        self.delete.setText(tr("delete_selected", len(chosen), size) if chosen else tr("delete_none"))

    def delete_checked(self) -> None:
        if self.window_.busy:
            QMessageBox.information(self, "Hugging Face Studio", tr("busy"))
            return
        chosen = self.checked()
        question = tr("confirm_delete", len(chosen), sum(m.size for m in chosen) / 1e9)
        if QMessageBox.question(self, "Hugging Face Studio", question) != QMessageBox.StandardButton.Yes:
            return
        try:
            freed = store.delete(chosen)
            self.window_.notify(tr("freed", freed / 1e9))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Hugging Face Studio", str(e))
        self.reload()
        self.window_.models_page.search()


class ShareDialog(QDialog):
    """Shows the report word for word. The user can change it, and sends it on GitHub with their own account."""

    def __init__(self, page: "SettingsPage"):
        super().__init__(page)
        self.setWindowTitle(tr("experience_share"))
        self.setMinimumSize(720, 560)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.text = QPlainTextEdit(experience.report(page.window_.hw))
        copy, send = button(tr("copy"), "save"), button(tr("experience_open"), "hub", "primary", color="white")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        send.clicked.connect(self.send)
        self.setLayout(column(row((label(tr("experience_share"), "h2"), 1), closer(self)),
                              label(tr("experience_hint"), "muted"),
                              (self.text, 1), row(1, copy, send), margins=(22, 20, 22, 18), spacing=10))

    def send(self) -> None:
        QDesktopServices.openUrl(QUrl.fromEncoded(experience.issue_url(self.text.toPlainText()).encode()))
        self.accept()


class ServiceDialog(QDialog):
    """Every service from the catalog that OpenCode uses, or an address of one's own."""

    def __init__(self, page: "SettingsPage", add):
        super().__init__(page)
        self.add, self.items = add, {}
        self.setWindowTitle(tr("service_add"))
        self.setMinimumSize(620, 560)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.search = QLineEdit(placeholderText=tr("service_search"))
        self.search.textChanged.connect(self.show_items)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self.take())
        self.note = label(tr("service_loading"), "muted")
        take = button(tr("service_take"), "plus", "primary", color="white")
        take.clicked.connect(self.take)
        self.name = QLineEdit(placeholderText=tr("service_name"))
        self.url = QLineEdit(placeholderText="http://192.168.1.20:11434")
        own = button(tr("service_take"), "plus")
        own.clicked.connect(self.take_own)
        self.setLayout(column(
            row((label(tr("service_add"), "h2"), 1), closer(self)),
            label(tr("service_hint"), "muted"), self.search, (self.list, 1),
            row((self.note, 1), take), label(tr("service_own"), "h3"), row((self.name, 1), (self.url, 2), own),
            margins=(22, 20, 22, 18), spacing=10))
        background(self, compatible.catalog, self.loaded, lambda e: self.note.setText(str(e)))

    def loaded(self, items: dict[str, dict]) -> None:
        self.items = {k: v for k, v in items.items() if k not in compatible.OWN}
        self.note.setText(tr("service_count", len(self.items)))
        self.show_items()

    def show_items(self) -> None:
        wanted = self.search.text().strip().casefold()
        self.list.clear()
        for key, item in sorted(self.items.items(), key=lambda i: i[1]["name"].casefold()):
            if wanted in f"{key} {item['name']} {item['url']}".casefold():
                line = QListWidgetItem(f"{item['name']}   ·   {item['url']}")
                line.setData(Qt.ItemDataRole.UserRole, key)
                self.list.addItem(line)
        self.list.setCurrentRow(0)

    def take(self) -> None:
        if line := self.list.currentItem():
            key = line.data(Qt.ItemDataRole.UserRole)
            item = self.items[key]
            page = item["doc"] if item["doc"].startswith("https://") else ""
            self.add(key, {"name": item["name"], "url": item["url"], "env": item["env"], "page": page, "local": False})
            self.accept()

    def take_own(self) -> None:
        try:
            url = compatible.read_url(self.url.text())
        except ValueError:
            self.note.setText(tr("service_bad_url"))
            return
        host = compatible.urlsplit(url).hostname or ""
        name = self.name.text().strip()[:40] or host
        key = "own-" + (re.sub(r"[^a-z0-9]+", "-", f"{name} {host}".lower()).strip("-") or "service")
        self.add(key, {"name": name, "url": url, "env": "", "page": "", "local": compatible.near(host)})
        self.accept()


class SettingsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("page")
        self.job: Job | None = None
        self.cancel = threading.Event()
        self.waiting_for_key = False
        settings = window.settings

        self.return_to = ""  # provider to go back to after connecting another one

        self.provider = QComboBox()
        for provider, info in PROVIDERS.items():
            self.provider.addItem(info.name, provider)
        self.provider.setCurrentIndex(self.provider.findData(settings.provider))
        more = button(tr("service_add"), "plus", "ghost")
        more.clicked.connect(self.add_service)
        self.state = label()
        self.about = label(name="muted")
        self.about.setOpenExternalLinks(True)
        self.login = QPushButton()
        self.login.setObjectName("primary")
        self.login.clicked.connect(lambda: self.sign_in())
        self.other = QPushButton(tr("other_account"), flat=True)
        self.other.clicked.connect(lambda: self.sign_in(another_account=True))
        self.get_key = QPushButton(tr("get_key"))
        self.get_key.clicked.connect(self.open_key_page)
        self.disconnect_button = QPushButton(tr("disconnect"))
        self.disconnect_button.clicked.connect(self.sign_out)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.clicked.connect(self.stop_waiting)
        buttons = QHBoxLayout()
        for widget in (self.login, self.get_key, self.other, self.disconnect_button, self.cancel_button):
            buttons.addWidget(widget)
        buttons.addStretch()
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText=tr("or_key"))
        self.save_button = QPushButton(tr("save_key"))
        self.save_button.clicked.connect(lambda: self.save_key(self.key.text()))
        self.key.returnPressed.connect(self.save_button.click)
        self.model = QComboBox(editable=True)
        self.model.setMinimumWidth(300)
        self.refresh = QPushButton(tr("refresh"))
        self.refresh.clicked.connect(self.load_models)
        self.message = label(name="muted")

        self.about.setMinimumWidth(620)
        smart = QGroupBox(tr("smart_model"))
        form = QFormLayout(smart, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setVerticalSpacing(12)
        form.addRow(tr("provider"), self._row(self.provider, more))
        form.addRow("", self.state)
        form.addRow("", self.about)
        form.addRow("", buttons)
        self.key_row = QWidget()
        key_layout = self._row(self.key, self.save_button)
        key_layout.setContentsMargins(0, 0, 0, 0)
        self.key_row.setLayout(key_layout)
        form.addRow("", self.key_row)
        form.addRow(tr("model"), self._row(self.model, self.refresh))
        form.addRow("", self.message)

        self.hub_key = QLineEdit(echoMode=QLineEdit.EchoMode.Password, placeholderText=tr("hub_paste"))
        self.hub_save = button(tr("save_key"))
        self.hub_save.clicked.connect(self.save_hub_token)
        self.hub_key.returnPressed.connect(self.hub_save.click)
        self.hub_get = button(tr("hub_get"), "share", "ghost")
        self.hub_get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://huggingface.co/settings/tokens")))
        self.hub_remove = button(tr("hub_remove"), "trash", "ghost")
        self.hub_remove.clicked.connect(self.remove_hub_token)
        self.hub_message = label(name="muted")
        self.hub_message.setMinimumWidth(620)
        hugging = QGroupBox(tr("hub_account"))
        form = QFormLayout(hugging, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setVerticalSpacing(10)
        form.addRow("", self._note("hub_note"))
        form.addRow("Token", self._row(self.hub_key, self.hub_save, self.hub_get, self.hub_remove))
        form.addRow("", self.hub_message)
        self.show_hub_token()

        self.check = QCheckBox(tr("check_result"), checked=settings.check_result)
        self.share = QCheckBox(tr("share_previews"), checked=settings.share_previews)
        self.language = QComboBox()
        for name, code in (("Auto", ""), ("English", "en"), ("Türkçe", "tr")):
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.language)))
        other = QGroupBox(tr("behavior"))
        form = QFormLayout(other, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.addRow("", self.check)
        form.addRow("", self._note("check_note"))
        form.addRow("", self.share)
        form.addRow("", self._note("share_note"))
        form.addRow(tr("language"), self.language)
        self.notify = QCheckBox(tr("notify"), checked=settings.notify)
        test = button(tr("notify_test"), name="ghost")
        test.clicked.connect(lambda: notify.send("Hugging Face Studio", tr("notify_sample")))
        line = QHBoxLayout()
        line.addWidget(self.notify)
        line.addWidget(test)
        line.addStretch()
        form.addRow("", line)
        self.preview = QCheckBox(tr("preview_always"), checked=settings.preview)
        form.addRow("", self.preview)
        self.updates = QCheckBox(tr("update_check"), checked=settings.updates)
        look = button(tr("update_look"), "again", "ghost")
        look.clicked.connect(lambda: self.window_.look_for_update(True))
        line = QHBoxLayout()
        line.addWidget(self.updates)
        line.addWidget(look)
        line.addWidget(label(tr("update_version", __version__), "muted"))
        line.addStretch()
        form.addRow("", line)
        self.community = QLineEdit(settings.community, placeholderText="owner/repository")
        form.addRow(tr("community_repo"), self.community)
        form.addRow("", self._note("community_note"))

        claude = QGroupBox(tr("mcp"))
        form = QFormLayout(claude, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setVerticalSpacing(10)
        self.mcp = QCheckBox(tr("mcp_allow"), checked=settings.mcp)
        self.desktop = button(tr("mcp_desktop"), "plus")
        self.desktop.clicked.connect(self.add_to_claude)
        copy = button(tr("mcp_code"), "save")
        copy.clicked.connect(self.copy_command)
        self.mcp_message = label(name="muted")
        self.mcp_message.setMinimumWidth(620)
        form.addRow("", self._note("mcp_note"))
        form.addRow("", self.mcp)
        line = QHBoxLayout()
        line.addWidget(self.desktop)
        line.addWidget(copy)
        line.addStretch()
        form.addRow("", line)
        form.addRow("", self.mcp_message)

        learned = QGroupBox(tr("experience"))
        form = QFormLayout(learned, fieldGrowthPolicy=QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setVerticalSpacing(10)
        self.learn = QCheckBox(tr("experience_use"), checked=settings.learn)
        self.learned = label(name="muted", wrap=False)
        share = button(tr("experience_share"), "share")
        share.clicked.connect(lambda: ShareDialog(self).open())
        forget = button(tr("experience_forget"), "trash", "ghost")
        forget.clicked.connect(self.forget_experience)
        form.addRow("", self._note("experience_note"))
        form.addRow("", self.learn)
        form.addRow("", self.learned)
        line = QHBoxLayout()
        line.addWidget(share)
        line.addWidget(forget)
        line.addStretch()
        form.addRow("", line)

        body = QWidget()
        self.setLayout(column(scroll(body)))
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.addWidget(label(tr("settings"), "h1"))
        layout.addWidget(smart)
        layout.addWidget(hugging)
        layout.addWidget(claude)
        layout.addWidget(learned)
        layout.addWidget(other)
        layout.addStretch()

        self.show_provider()
        self.provider.currentIndexChanged.connect(self.change_provider)
        self.model.currentTextChanged.connect(self.save)
        self.check.toggled.connect(self.save)
        self.share.toggled.connect(self.save)
        self.notify.toggled.connect(self.save)
        self.preview.toggled.connect(self.save)
        self.updates.toggled.connect(self.save)
        self.learn.toggled.connect(self.save)
        self.mcp.toggled.connect(self.allow_claude)
        self.language.currentIndexChanged.connect(self.change_language)
        self.community.editingFinished.connect(self.change_community)

    @staticmethod
    def _note(key: str) -> QLabel:
        widget = label(tr(key), "muted")
        widget.setMinimumWidth(620)
        return widget

    @staticmethod
    def _row(*widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        for i, widget in enumerate(widgets):
            row.addWidget(widget, 0 if i else 1)
        return row

    def show_provider(self, models: list[str] = ()) -> None:
        """Bring every control in line with the settings and the sign-in state."""
        settings = self.window_.settings
        info = PROVIDERS[settings.provider]
        connected, waiting = settings.connected(), bool(self.job) or self.waiting_for_key
        if not connected:
            self.state.setText(tr("not_connected"))
        elif settings.uses_chatgpt_plan:
            email = auth.chatgpt.account().get("email")
            self.state.setText(tr("connected_plan", f" ({email})" if email else ""))
        elif info.local:
            self.state.setText(tr("connected_local", info.name))
        else:
            self.state.setText(tr("connected_login" if settings.method == "login" else "connected_key"))
        known = f"about_{settings.provider}"
        self.about.setText(tr(known) if known in TEXT else tr("about_service", html.escape(info.url)))
        self.login.setText(tr(info.login) if info.login else "")
        self.login.setVisible(bool(info.login) and not connected and not waiting)
        self.get_key.setVisible(bool(info.key_url) and not connected and not waiting)
        returning = settings.provider == "openai" and bool(auth.chatgpt.account().get("client_id"))
        self.other.setVisible(returning and not waiting)
        self.disconnect_button.setVisible(connected and not waiting)
        self.cancel_button.setVisible(waiting)
        self.key_row.setVisible(bool(info.key_url or (info.url and not info.local)) and not connected)
        self.provider.setEnabled(not waiting)
        self.refresh.setEnabled(connected and not waiting)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(models or [settings.model])
        self.model.setCurrentText(settings.model)
        self.model.blockSignals(False)
        self.window_.account_changed()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        known = experience.load()
        self.learned.setText(tr("experience_count", len(known["plans"]), len(known["lessons"])))

    def show_hub_token(self, text: str = "") -> None:
        saved = bool(hub_token())
        self.hub_remove.setVisible(saved)
        self.hub_get.setVisible(not saved)
        self.hub_message.setText(text or tr("hub_saved" if saved else "hub_none"))

    def save_hub_token(self) -> None:
        """Ask Hugging Face first, so that a mistyped token is noticed here and not in a download."""
        token = self.hub_key.text().strip()
        if not token:
            return

        def work() -> str:
            if name := hub.owner(token):
                set_key(HUB, token)
            return name

        def done(name: str) -> None:
            self.hub_save.setEnabled(True)
            if name:
                self.hub_key.clear()
            self.show_hub_token(tr("hub_works", name) if name else tr("hub_refused"))

        def failed(error: Exception) -> None:
            self.hub_save.setEnabled(True)
            self.hub_message.setText(str(error))

        self.hub_save.setEnabled(False)
        self.hub_message.setText(tr("hub_checking"))
        background(self, work, done, failed)

    def remove_hub_token(self) -> None:
        try:
            set_key(HUB, "")
        except Exception as e:  # keyring backends raise their own, undocumented types
            self.hub_message.setText(str(e))
            return
        self.show_hub_token()

    def forget_experience(self) -> None:
        if QMessageBox.question(self, "Hugging Face Studio", tr("experience_sure")) == QMessageBox.StandardButton.Yes:
            experience.forget()
            self.learned.setText(tr("experience_count", 0, 0))

    def add_service(self) -> None:
        """Pick one of the services in the catalog, or type an address."""
        def add(key: str, service: dict) -> None:
            settings = self.window_.settings
            settings.services[key] = service
            add_service(key, **service)
            if self.provider.findData(key) < 0:
                self.provider.addItem(service["name"], key)
            self.provider.setCurrentIndex(self.provider.findData(key))
            settings.save()

        ServiceDialog(self, add).open()

    def change_provider(self) -> None:
        self.window_.settings.provider = self.provider.currentData()
        self.window_.settings.save()
        self.message.clear()
        self.key.clear()
        self.show_provider()

    def save(self) -> None:
        settings = self.window_.settings
        if name := self.model.currentText().strip():
            settings.model = name
        settings.check_result = self.check.isChecked()
        settings.share_previews = self.share.isChecked()
        settings.language = self.language.currentData()
        settings.notify = self.notify.isChecked()
        settings.preview, settings.updates = self.preview.isChecked(), self.updates.isChecked()
        settings.learn = self.learn.isChecked()
        settings.save()

    # --- Claude uses the app ---
    def allow_claude(self, on: bool) -> None:
        self.window_.settings.mcp = on
        self.window_.settings.save()
        self.window_.open_bridge(on)

    def add_to_claude(self) -> None:
        try:
            copy = connect_claude.add_to_desktop()
        except FileNotFoundError:
            self.mcp_message.setText(tr("mcp_missing"))
        except (OSError, ValueError) as e:
            self.mcp_message.setText(tr("mcp_failed", e))
        else:
            self.mcp.setChecked(True)
            self.mcp_message.setText(tr("mcp_added") + (f"\n{tr('mcp_copy', copy.name)}" if copy else ""))

    def copy_command(self) -> None:
        QApplication.clipboard().setText(connect_claude.code_command())
        self.mcp.setChecked(True)
        self.mcp_message.setText(tr("mcp_copied"))

    def change_language(self) -> None:
        self.save()
        self.window_.rebuild()

    def change_community(self) -> None:
        repo = self.community.text().strip().removeprefix("https://github.com/").strip("/")
        if repo and not flows.valid_repo(repo):
            self.message.setText(tr("community_bad"))
            return
        if repo != self.window_.settings.community:
            self.window_.settings.community = repo
            self.window_.settings.save()
            self.window_.explore_page.update_community(force=True)

    def _run(self, function, done, text: str) -> None:
        """Run one background task at a time; `done(result)` follows on success."""
        if self.job:
            return
        self.cancel.clear()
        self.message.setText(text)
        self.job = job = Job(self, lambda emit: function())

        def end(result, error: Exception | None) -> None:
            self.job = None
            job.wait()
            job.deleteLater()
            self.message.setText("" if error is None or isinstance(error, auth.LoginCancelled) else str(error))
            self.show_provider()
            if error is None:
                done(result)

        job.succeeded.connect(lambda result: end(result, None))
        job.failed.connect(lambda error: end(None, error))
        job.start()
        self.show_provider()

    def stop_waiting(self) -> None:
        self.cancel.set()
        if self.waiting_for_key:
            self.waiting_for_key = False
            self.message.clear()
            self.show_provider()

    def sign_in(self, another_account: bool = False) -> None:
        provider = self.window_.settings.provider
        if PROVIDERS[provider].local:  # nothing to sign in to: it only has to be open and have a model
            def found(models: list[str]) -> None:
                self.connected("local") if models else self.message.setText(tr("local_empty"))

            self._run(lambda: connect(provider, "local", None).list_models(), found, tr("local_looking"))
            return

        def work():
            if provider == "openai":
                return auth.chatgpt.sign_in(self.cancel, another_account)
            if provider == "claude":
                return auth.claude_console.sign_in(self.cancel)
            key = auth.openrouter_sign_in(self.cancel)
            set_key(provider, key)
            return None

        def done(first_time) -> None:
            self.connected("login")
            if provider == "openai" and first_time:
                box = QMessageBox(QMessageBox.Icon.Information, "ChatGPT", tr("plan_welcome"), parent=self)
                box.setInformativeText(tr("plan_welcome_text"))
                box.addButton(tr("got_it"), QMessageBox.ButtonRole.AcceptRole)
                box.exec()

        self._run(work, done, tr("waiting_login"))

    def connected(self, method: str) -> None:
        settings = self.window_.settings
        settings.methods[settings.provider] = method
        settings.save()
        self.key.clear()
        self.window_.raise_()
        self.window_.activateWindow()
        back, self.return_to = self.return_to, ""
        if back:  # only connected for its pictures; keep planning with the one chosen before
            settings.provider = back
            settings.save()
            self.provider.blockSignals(True)
            self.provider.setCurrentIndex(self.provider.findData(back))
            self.provider.blockSignals(False)
            self.show_provider()
            self.window_.go("explore")
            return
        self.show_provider()
        self.load_models()

    def sign_out(self) -> None:
        settings = self.window_.settings
        provider, method = settings.provider, settings.method

        def work() -> bool:
            if method == "login" and provider == "openai":
                return auth.chatgpt.sign_out()
            if method == "login" and provider == "claude":
                auth.claude_console.sign_out()
            elif method != "local":
                set_key(provider, "")
            return True

        def done(confirmed: bool) -> None:
            settings.methods.pop(provider, None)
            settings.save()
            self.show_provider()
            if not confirmed:
                self.message.setText(tr("not_revoked"))

        self._run(work, done, "")

    def open_key_page(self) -> None:
        self.waiting_for_key = True
        self.message.setText(tr("waiting_key"))
        self.show_provider()
        QDesktopServices.openUrl(QUrl(PROVIDERS[self.window_.settings.provider].key_url))

    def check_clipboard(self) -> None:
        """Called when the window becomes active again. Looks at the clipboard only while waiting for a key."""
        if not self.waiting_for_key:
            return
        text = QApplication.clipboard().text().strip()
        if re.fullmatch(PROVIDERS[self.window_.settings.provider].key_pattern, text):
            QApplication.clipboard().clear()
            self.save_key(text)

    def save_key(self, text: str) -> None:
        if not (key := text.strip()):
            return
        try:
            set_key(self.window_.settings.provider, key)
        except Exception as e:  # keyring backends raise their own, undocumented types
            self.message.setText(str(e))
            return
        self.waiting_for_key = False
        self.connected("key")

    def load_models(self) -> None:
        settings = self.window_.settings
        provider, method, key = settings.provider, settings.method, get_key(settings.provider)

        def done(models: list[str]) -> None:
            if models and settings.model not in models:
                settings.model = models[0]
                settings.save()
            self.show_provider(models)

        self._run(lambda: connect(provider, method, key).list_models(), done, "")
