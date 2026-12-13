"""Settings and storage screens."""

import re
import threading
import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import auth, connect_claude, flows, notify, paths, store
from .i18n import tr
from .providers import PROVIDERS, connect
from .settings import get_key, set_key
from .widgets import Job, button, column, label, scroll, table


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
        for row, model in enumerate(self.models):
            first = QTableWidgetItem(model.repo)
            first.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            first.setCheckState(Qt.CheckState.Checked if model in old else Qt.CheckState.Unchecked)
            age = int((time.time() - model.last_used) // store.DAY)
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(model.last_used))
            last = QTableWidgetItem(tr("days_ago", age) if age > 0 else tr("today"))
            last.setToolTip(when)
            self.table.setItem(row, 0, first)
            self.table.setItem(row, 1, QTableWidgetItem(f"{model.size / 1e9:.2f} GB"))
            self.table.setItem(row, 2, last)
            self.table.setItem(row, 3, QTableWidgetItem(tr("state_ready" if model.complete else "state_partial")))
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
        form.addRow(tr("provider"), self.provider)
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

        body = QWidget()
        self.setLayout(column(scroll(body)))
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.addWidget(label(tr("settings"), "h1"))
        layout.addWidget(smart)
        layout.addWidget(claude)
        layout.addWidget(other)
        layout.addStretch()

        self.show_provider()
        self.provider.currentIndexChanged.connect(self.change_provider)
        self.model.currentTextChanged.connect(self.save)
        self.check.toggled.connect(self.save)
        self.share.toggled.connect(self.save)
        self.notify.toggled.connect(self.save)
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
        else:
            self.state.setText(tr("connected_login" if settings.method == "login" else "connected_key"))
        self.about.setText(tr(f"about_{settings.provider}"))
        self.login.setText(tr(info.login) if info.login else "")
        self.login.setVisible(bool(info.login) and not connected and not waiting)
        self.get_key.setVisible(bool(info.key_url) and not connected and not waiting)
        returning = settings.provider == "openai" and bool(auth.chatgpt.account().get("client_id"))
        self.other.setVisible(returning and not waiting)
        self.disconnect_button.setVisible(connected and not waiting)
        self.cancel_button.setVisible(waiting)
        self.key_row.setVisible(bool(info.key_url) and not connected)
        self.provider.setEnabled(not waiting)
        self.refresh.setEnabled(connected and not waiting)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(models or [settings.model])
        self.model.setCurrentText(settings.model)
        self.model.blockSignals(False)
        self.window_.account_changed()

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
            else:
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
