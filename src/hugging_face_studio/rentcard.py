"""On the Computers page: let people from the internet use this computer, for credit."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from . import cluster, rent, timing
from .i18n import tr
from .widgets import Card, button, column, label, row, table

PRICES = ("hour", "million_io", "gigabyte", "thousand_tokens")


class RentCard(Card):
    def __init__(self, window):
        super().__init__()
        self.window_, self.shown = window, None
        settings, prices = window.settings, rent.Prices.load()
        self.open = QCheckBox(tr("rent_open"), checked=settings.rent)
        self.open.toggled.connect(self._open)
        self.address = QLineEdit(settings.address, placeholderText=tr("rent_address"))
        self.address.editingFinished.connect(self._keep)
        self.currency = QLineEdit(prices.currency, maxLength=4)
        self.currency.setMaximumWidth(64)
        self.currency.editingFinished.connect(self._keep)
        self.prices, line = {}, row(column(label(tr("rent_currency"), "small"), self.currency, spacing=3), spacing=12)
        for name in PRICES:
            box = self.prices[name] = QDoubleSpinBox(maximum=100_000, decimals=3, singleStep=0.05)
            box.setValue(getattr(prices, name))
            box.editingFinished.connect(self._keep)
            line.addLayout(column(label(tr(f"rent_{name}"), "small"), box, spacing=3), 1)
        self.users = table(*(tr(f"rent_col_{n}") for n in (
            "name", "left", "paid", "steps", "time", "io", "iops", "io_cost", "traffic", "tokens", "each")), stretch=0)
        self.users.setMinimumHeight(190)
        add, more = button(tr("rent_add"), "plus", "primary", color="white"), button(tr("rent_credit"), "plus")
        drop = button(tr("rent_drop"), "trash", "danger")
        add.clicked.connect(self.add_user)
        more.clicked.connect(self.give)
        drop.clicked.connect(self.remove)
        self.inside = QWidget()
        self.inside.setLayout(column(
            label(tr("rent_warning"), "muted"), self.address, line, self.users, row(add, more, drop, 1),
            label(tr("rent_note"), "muted"), spacing=10))
        self.setLayout(column(label(tr("rent"), "h2"), label(tr("rent_hint"), "muted"), self.open, self.inside,
                              margins=(18, 16, 18, 16), spacing=10))
        self.inside.setVisible(settings.rent)
        self.refresh()

    def _open(self, on: bool) -> None:
        if on and QMessageBox.question(self, "Hugging Face Studio", tr("rent_sure", cluster.PORT)
                                       ) != QMessageBox.StandardButton.Yes:
            self.open.blockSignals(True)
            self.open.setChecked(False)
            self.open.blockSignals(False)
            return
        settings = self.window_.settings
        settings.rent = on
        settings.save()
        if self.window_.node:
            self.window_.node.public = on
        self.inside.setVisible(on)
        self.refresh()

    def _keep(self) -> None:
        self.window_.settings.address = self.address.text().strip()
        self.window_.settings.save()
        rent.Prices(self.currency.text().strip() or "$", *(self.prices[n].value() for n in PRICES)).save()
        self.refresh()

    # --- Users ---
    def refresh(self) -> None:
        node = self.window_.node
        ledger = node.ledger if node else rent.Ledger()
        accounts, unit, people = ledger.all(), rent.Prices.load().currency, list(rent.users().values())
        lines = []
        for user in people:
            a = accounts.get(user["id"]) or rent.Account()
            left = node.left(user["id"]) if node else a.left
            counted = a.iops is not None
            each = a.per_thousand_tokens
            lines.append((user["id"], (
                user["name"], rent.money(left, unit), rent.money(a.spent, unit), str(a.steps),
                timing.human(a.seconds) if a.seconds else "–", f"{a.io:,}" if counted else "–",
                f"{a.iops:,.0f}" if counted else "–", rent.money(a.io_cost, unit) if counted else "–",
                f"{a.size / 1e6:,.1f} MB", f"{a.tokens:,}" if a.tokens else "–",
                f"{each:.4f} {unit}" if each is not None else "–")))
        if lines == self.shown:
            return
        chosen = self._chosen()
        self.shown = lines
        self.users.setRowCount(len(lines))
        for y, (key, texts) in enumerate(lines):
            for x, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, key)
                self.users.setItem(y, x, item)
            if key == chosen:
                self.users.selectRow(y)

    def _chosen(self) -> str:
        item = self.users.item(self.users.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def _name(self, key: str) -> str:
        return next((u["name"] for u in rent.users().values() if u["id"] == key), "")

    def add_user(self) -> None:
        host = self.address.text().strip()
        if not rent.valid_host(host):
            self.window_.notify(tr("rent_need_address"))
            self.address.setFocus()
            return
        name, good = QInputDialog.getText(self, tr("rent_add"), tr("rent_col_name"))
        if not good or not name.strip():
            return
        credit, good = QInputDialog.getDouble(self, tr("rent_add"), tr("rent_how_much", name), 5, 0, 1_000_000, 2)
        if not good:
            return
        port = self.window_.node.port if self.window_.node else cluster.PORT
        key = rent.invitation(host, port, cluster.certificate()[1], rent.add_user(name, credit))
        QGuiApplication.clipboard().setText(key)
        self.refresh()
        box = QMessageBox(QMessageBox.Icon.Information, "Hugging Face Studio", tr("rent_key", name), parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDetailedText(key)
        box.open()

    def give(self) -> None:
        if not (key := self._chosen()):
            self.window_.notify(tr("rent_choose"))
            return
        amount, good = QInputDialog.getDouble(self, tr("rent_credit"), tr("rent_how_much", self._name(key)), 5,
                                              -1_000_000, 1_000_000, 2)
        if good and amount:
            rent.grant(key, amount)
            self.refresh()

    def remove(self) -> None:
        if not (key := self._chosen()):
            self.window_.notify(tr("rent_choose"))
            return
        if QMessageBox.question(self, "Hugging Face Studio", tr("rent_drop_ask", self._name(key))
                                ) == QMessageBox.StandardButton.Yes:
            rent.remove_user(key)
            if node := self.window_.node:
                for job in [j for j in list(node.jobs.values()) if j.user == key]:
                    job.cancel()
            self.refresh()
