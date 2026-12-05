"""Sessions and settings, provider-aware."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import config, db
from ..providers import PROVIDERS
from .state import AppState
from .widgets import Bus, Card, Pill, button, combo_box, muted


def current_credentials() -> tuple[str, str]:
    """Telegram credentials: settings first, then the .env fallback."""
    env_id, env_hash = config.env_credentials()
    return (
        db.get_setting("api_id", env_id),
        db.get_setting("api_hash", env_hash),
    )


def configure_telegram(worker, session: str | None = None) -> bool:
    api_id, api_hash = current_credentials()
    name = session or db.get_setting("session", config.DEFAULT_SETTINGS["session"])
    if not api_id.isdigit() or not api_hash:
        return False
    worker.configure(int(api_id), api_hash, config.session_path(name))
    return True


class LoginDialog(QDialog):
    """Phone -> code -> 2FA, driven by the Telegram worker."""

    def __init__(self, worker, session_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.worker = worker
        self.session_name = session_name
        self.setWindowTitle(f"Log in to Telegram · {session_name}")
        self.setModal(True)
        self.resize(430, 280)
        self._build()
        worker.login_stage.connect(self._on_stage)
        worker.state.connect(self._on_state)
        worker.error.connect(self._on_error)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        title = QLabel("Sign in to Telegram")
        title.setObjectName("H1")
        layout.addWidget(title)
        hint = muted(
            "Your number only receives the login code. The session file keeps you "
            "signed in, so this dialog appears once per session."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack)

        phone_page = QWidget(); phone_layout = QVBoxLayout(phone_page); phone_layout.setContentsMargins(0, 0, 0, 0)
        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("+4915112345678")
        self.phone_edit.setText(db.get_setting("phone", ""))
        phone_layout.addWidget(self.phone_edit)
        send_btn = button("Send login code", "primary")
        send_btn.clicked.connect(self._send_code)
        phone_layout.addWidget(send_btn)
        self.stack.addWidget(phone_page)

        code_page = QWidget(); code_layout = QVBoxLayout(code_page); code_layout.setContentsMargins(0, 0, 0, 0)
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("12345")
        code_layout.addWidget(self.code_edit)
        code_btn = button("Confirm code", "primary")
        code_btn.clicked.connect(self._submit_code)
        code_layout.addWidget(code_btn)
        self.stack.addWidget(code_page)

        pw_page = QWidget(); pw_layout = QVBoxLayout(pw_page); pw_layout.setContentsMargins(0, 0, 0, 0)
        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_edit.setPlaceholderText("Two-step verification password")
        pw_layout.addWidget(self.pw_edit)
        pw_btn = button("Sign in", "primary")
        pw_btn.clicked.connect(self._submit_password)
        pw_layout.addWidget(pw_btn)
        self.stack.addWidget(pw_page)

        self.status = muted("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def _send_code(self) -> None:
        phone = self.phone_edit.text().strip()
        if not phone:
            self.status.setText("Enter your phone number with the country code.")
            return
        db.set_setting("phone", phone)
        if not configure_telegram(self.worker, self.session_name):
            self.status.setText("Set the Telegram api_id and api_hash below first.")
            return
        self.status.setText("Requesting a login code…")
        self.worker.request_code(phone)

    def _submit_code(self) -> None:
        code = self.code_edit.text().strip()
        if code:
            self.worker.submit_code(code)

    def _submit_password(self) -> None:
        password = self.pw_edit.text()
        if password:
            self.worker.submit_password(password)

    def _on_stage(self, stage: str, message: str) -> None:
        if stage == "code":
            self.stack.setCurrentIndex(1); self.code_edit.setFocus()
        elif stage == "password":
            self.stack.setCurrentIndex(2); self.pw_edit.setFocus()
        elif stage == "done":
            self.accept(); return
        self.status.setText(message)

    def _on_state(self, state: str) -> None:
        if state == "ready":
            self.accept()

    def _on_error(self, message: str) -> None:
        self.status.setText(message)

    def done(self, result: int) -> None:
        for signal in (self.worker.login_stage, self.worker.state, self.worker.error):
            try:
                signal.disconnect(self)
            except TypeError:
                pass
        super().done(result)


class SessionsPage(QWidget):
    def __init__(self, app: AppState, providers: dict, bus: Bus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.providers = providers
        self.bus = bus
        self._build()
        self._wire()
        app.provider_changed.connect(self._on_provider)
        self._load_settings()

    @property
    def worker(self):
        return self.providers[self.app.provider]

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        account = Card("Account", "active platform's connection")
        row = QHBoxLayout()
        self.account_name = QLabel("Not connected")
        self.account_name.setObjectName("H1")
        self.account_handle = muted("")
        info = QVBoxLayout(); info.setSpacing(2)
        info.addWidget(self.account_name)
        info.addWidget(self.account_handle)
        row.addLayout(info, 1)
        self.pill = Pill("offline")
        row.addWidget(self.pill)
        self.connect_btn = button("Connect", "primary")
        self.connect_btn.clicked.connect(self._connect)
        self.disconnect_btn = button("Disconnect")
        self.disconnect_btn.clicked.connect(lambda: self.worker.disconnect())
        self.login_btn = button("Log in")
        self.login_btn.clicked.connect(self._login)
        row.addWidget(self.connect_btn)
        row.addWidget(self.disconnect_btn)
        row.addWidget(self.login_btn)
        account.body.addLayout(row)
        root.addWidget(account)

        # ---- per-provider settings
        settings = Card("Credentials and defaults")
        self.settings_stack = QStackedWidget()
        settings.body.addWidget(self.settings_stack)

        def grid_card(fields: list[tuple[str, QWidget, str]]) -> QWidget:
            page = QWidget(); grid = QGridLayout(page)
            grid.setHorizontalSpacing(10); grid.setVerticalSpacing(8)
            for index, (label, widget, key) in enumerate(fields):
                grid.addWidget(muted(label), index // 2 * 2, (index % 2) * 2)
                grid.addWidget(widget, index // 2 * 2 + 1, (index % 2) * 2 + 1)
            grid.setColumnStretch(1, 1); grid.setColumnStretch(3, 1)
            setattr(page, "_keys", [k for _, _, k in fields])
            setattr(page, "_widgets", [w for _, w, _ in fields])
            return page

        self.api_id_edit = QLineEdit(); self.api_id_edit.setPlaceholderText("1234567")
        self.api_hash_edit = QLineEdit(); self.api_hash_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_hash_edit.setPlaceholderText("32 hex characters")
        self.session_edit = QLineEdit(); self.session_edit.setPlaceholderText("session name, e.g. default")
        self.member_limit = QLineEdit(); self.member_limit.setPlaceholderText("500")
        self.flood_policy = combo_box()
        self.flood_policy.addItem("Wait and continue", "wait")
        self.flood_policy.addItem("Stop the run", "abort")
        self.settings_stack.addWidget(grid_card([
            ("api_id", self.api_id_edit, "api_id"),
            ("api_hash", self.api_hash_edit, "api_hash"),
            ("session", self.session_edit, "session"),
            ("members to scan", self.member_limit, "member_limit"),
            ("rate limit policy", self.flood_policy, "flood_policy"),
        ]))

        self.discord_token = QLineEdit(); self.discord_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.discord_token.setPlaceholderText("bot token from the developer portal")
        self.settings_stack.addWidget(grid_card([
            ("bot token", self.discord_token, "discord_token"),
        ]))

        self.wa_token = QLineEdit(); self.wa_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.wa_phone_id = QLineEdit()
        self.settings_stack.addWidget(grid_card([
            ("access token", self.wa_token, "wa_token"),
            ("phone number id", self.wa_phone_id, "wa_phone_id"),
        ]))

        self.ig_username = QLineEdit()
        self.ig_password = QLineEdit(); self.ig_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.settings_stack.addWidget(grid_card([
            ("username", self.ig_username, "ig_username"),
            ("password", self.ig_password, "ig_password"),
        ]))

        save_row = QHBoxLayout()
        save_row.addWidget(muted("stored locally, never sent anywhere but the platform"), 1)
        save_btn = button("Save settings", "primary")
        save_btn.clicked.connect(self._save_settings)
        save_row.addWidget(save_btn)
        settings.body.addLayout(save_row)
        root.addWidget(settings)

        if self.app.provider == "telegram":
            self.sessions_table = QTableWidget(0, 4)
            self.sessions_table.setHorizontalHeaderLabels(["Session", "Size", "Modified", "Status"])
            self.sessions_table.verticalHeader().setVisible(False)
            self.sessions_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.sessions_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.sessions_table.setAlternatingRowColors(True)
            header = self.sessions_table.horizontalHeader()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            sessions_card = Card("Telegram sessions", "one login, reused forever")
            sessions_card.body.addWidget(self.sessions_table, 1)
            srow = QHBoxLayout()
            new_btn = button("New session…", "primary")
            new_btn.clicked.connect(self._new_session)
            use_btn = button("Use selected")
            use_btn.clicked.connect(self._use_selected)
            reauth_btn = button("Re-login")
            reauth_btn.clicked.connect(self._login)
            logout_btn = button("Log out", "danger")
            logout_btn.clicked.connect(self._logout)
            srow.addWidget(new_btn); srow.addWidget(use_btn); srow.addWidget(reauth_btn)
            srow.addStretch(1); srow.addWidget(logout_btn)
            sessions_card.body.addLayout(srow)
            root.addWidget(sessions_card, 1)
        else:
            root.addWidget(Card("Other platforms", "their connections are shown above"))

    # -------------------------------------------------- wiring
    def _wire(self) -> None:
        for provider, worker in self.providers.items():
            worker.state.connect(
                lambda state, p=provider: self._on_state(p, state)
            )
            worker.account.connect(
                lambda info, p=provider: self._on_account(p, info)
            )
        self.bus.session_changed.connect(self._load_settings)

    def _on_provider(self, provider: str) -> None:
        index = list(PROVIDERS).index(provider)
        self.settings_stack.setCurrentIndex(index)
        self.login_btn.setVisible(self.worker.CAN_LOGIN if hasattr(self.worker, "CAN_LOGIN") else False)
        if hasattr(self, "sessions_table"):
            self.sessions_table.parent().setVisible(provider == "telegram")
        self._load_settings()
        self.refresh_sessions()

    # -------------------------------------------------- settings
    def _load_settings(self) -> None:
        values = {
            "api_id": current_credentials()[0],
            "api_hash": current_credentials()[1],
            "session": db.get_setting("session", config.DEFAULT_SETTINGS["session"]),
            "member_limit": db.get_setting("member_limit", "500"),
            "discord_token": db.get_setting("discord_token", ""),
            "wa_token": db.get_setting("wa_token", ""),
            "wa_phone_id": db.get_setting("wa_phone_id", ""),
            "ig_username": db.get_setting("ig_username", ""),
            "ig_password": db.get_setting("ig_password", ""),
        }
        for index in range(self.settings_stack.count()):
            page = self.settings_stack.widget(index)
            for widget, key in zip(page._widgets, page._keys):
                if widget is self.flood_policy:
                    widget.setCurrentIndex(max(0, widget.findData(values.get(key, "wait"))))
                elif isinstance(widget, QLineEdit):
                    widget.setText(values.get(key, ""))

    def _save_settings(self) -> None:
        page = self.settings_stack.currentWidget()
        updates: dict[str, str] = {}
        for widget, key in zip(page._widgets, page._keys):
            if isinstance(widget, QLineEdit):
                updates[key] = widget.text().strip()
            else:
                updates[key] = widget.currentData()
        if "api_id" in updates and updates.get("api_id") and not updates["api_id"].isdigit():
            QMessageBox.warning(self, "Bad api_id", "api_id must be only digits.")
            return
        for key, value in updates.items():
            db.set_setting(key, value)
        self.bus.session_changed.emit()
        QMessageBox.information(self, "Saved", "Settings saved.")

    # -------------------------------------------------- sessions table
    def refresh_sessions(self) -> None:
        if not hasattr(self, "sessions_table"):
            return
        active = db.get_setting("session", config.DEFAULT_SETTINGS["session"])
        self.sessions_table.setRowCount(0)
        for path in config.list_sessions():
            stat = path.stat()
            index = self.sessions_table.rowCount()
            self.sessions_table.insertRow(index)
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
            name_item = QTableWidgetItem(path.stem)
            name_item.setData(Qt.ItemDataRole.UserRole, path.stem)
            self.sessions_table.setItem(index, 0, name_item)
            self.sessions_table.setItem(index, 1, QTableWidgetItem(f"{stat.st_size // 1024} KB"))
            self.sessions_table.setItem(index, 2, QTableWidgetItem(modified))
            self.sessions_table.setItem(
                index, 3, QTableWidgetItem("● active" if path.stem == active else "")
            )

    def _selected_session(self) -> str | None:
        if not hasattr(self, "sessions_table"):
            return None
        rows = {index.row() for index in self.sessions_table.selectedIndexes()}
        if not rows:
            return None
        item = self.sessions_table.item(sorted(rows)[0], 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # -------------------------------------------------- actions
    def _connect(self) -> None:
        provider = self.app.provider
        if provider == "telegram" and not db.get_setting("api_id"):
            env_id, env_hash = config.env_credentials()
            if env_id and env_hash:
                db.set_setting("api_id", env_id)
                db.set_setting("api_hash", env_hash)
        self.worker.connect()

    def _login(self) -> None:
        provider = self.app.provider
        if provider == "telegram":
            name = self._selected_session() or db.get_setting("session", "default")
            dialog = LoginDialog(self.worker, name, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                db.set_setting("session", name)
                self.bus.session_changed.emit()
                self.refresh_sessions()
        elif provider == "instagram":
            self._save_settings()
            self.worker.connect()
        else:
            QMessageBox.information(
                self, "No interactive login",
                f"{PROVIDERS[provider]['name']} uses tokens/credentials — set them above, "
                "save, then press Connect.",
            )

    def _new_session(self) -> None:
        name, ok = QInputDialog.getText(self, "New session", "Name for the session file:")
        if not ok or not name.strip():
            return
        name = name.strip().replace(" ", "_")
        dialog = LoginDialog(self.worker, name, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            db.set_setting("session", name)
            self.bus.session_changed.emit()
            self.refresh_sessions()
            QTimer.singleShot(400, self.worker.connect)

    def _use_selected(self) -> None:
        name = self._selected_session()
        if not name:
            return
        db.set_setting("session", name)
        self.bus.session_changed.emit()
        self.refresh_sessions()
        if configure_telegram(self.worker, name):
            self.worker.connect()

    def _logout(self) -> None:
        if self.app.provider != "telegram":
            return
        name = self._selected_session() or db.get_setting("session", "default")
        if QMessageBox.question(
            self, "Log out",
            f"This invalidates “{name}” on Telegram's servers and deletes the local file.",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.worker.logout()

        def cleanup() -> None:
            Path(config.session_path(name) + ".session").unlink(missing_ok=True)
            self.bus.session_changed.emit()
            self.refresh_sessions()

        QTimer.singleShot(1800, cleanup)

    # -------------------------------------------------- worker signals
    def _on_state(self, provider: str, state: str) -> None:
        if provider != self.app.provider:
            return
        labels = {
            "ready": ("online", "ready"),
            "connecting": ("connecting…", "connecting"),
            "unauthorized": ("session expired", "unauthorized"),
            "disconnected": ("offline", "disconnected"),
        }
        text, prop = labels.get(state, (state, "disconnected"))
        self.pill.set_state(prop, text)
        self.connect_btn.setEnabled(state not in ("ready", "connecting"))
        self.disconnect_btn.setEnabled(state in ("ready", "connecting"))

    def _on_account(self, provider: str, info: dict) -> None:
        if provider != self.app.provider:
            return
        self.account_name.setText(info.get("name") or "Connected")
        handle = f"@{info['username']}" if info.get("username") else info.get("phone", "")
        self.account_handle.setText(f"{handle}   id {info.get('id', '')}".strip())
