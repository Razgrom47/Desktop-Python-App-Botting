"""Main window: sidebar, header with provider switcher, page stack, activity log."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import config, db
from ..providers import PROVIDERS
from ..providers.base import BaseWorker
from ..providers.discord import DiscordWorker
from ..providers.instagram import InstagramWorker
from ..providers.telegram import TelegramWorker
from ..providers.whatsapp import WhatsAppWorker
from . import theme
from .page_dashboard import DashboardPage
from .page_library import MessagesPage, QueriesPage
from .page_people import DiscoverPage, TargetsPage
from .page_send import SendPage
from .page_sessions import SessionsPage
from .state import AppState
from .widgets import Bus, LogView, NavList, PageScroll, Pill, label, muted

NAV = ["Dashboard", "Messages", "Queries", "Audience", "Discover", "Send", "Sessions"]
HINTS = {
    "Dashboard": "All four platforms, one app. Each runs on its own thread.",
    "Messages": "Shared templates for every platform: markdown, links, attachments.",
    "Queries": "An ordered set of messages — one campaign, sent by any platform.",
    "Audience": "People for the active platform, filterable by the group they came from.",
    "Discover": "Mine the active platform's own discovery sources for people.",
    "Send": "Pick a query, tick people, choose threads, press send.",
    "Sessions": "Logins and credentials for the active platform.",
}


class MainWindow(QMainWindow):
    def __init__(self, autoconnect: bool = True) -> None:
        super().__init__()
        theme.apply(QApplication.instance())
        self.setWindowTitle(f"{config.APP_NAME} {config.APP_VERSION}")
        self.resize(1320, 860)
        self.setMinimumSize(1024, 640)

        self.bus = Bus()
        self.app = AppState()
        self.providers: dict[str, BaseWorker] = {
            "telegram": TelegramWorker(),
            "discord": DiscordWorker(),
            "whatsapp": WhatsAppWorker(),
            "instagram": InstagramWorker(),
        }
        for worker in self.providers.values():
            worker.start()

        self._build()
        self._wire()
        self._nav.setCurrentRow(0)
        if autoconnect:
            QTimer.singleShot(200, self._autoconnect)

    # -------------------------------------------------- layout
    def _build(self) -> None:
        root = QWidget(); root.setObjectName("Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = QWidget(); sidebar.setObjectName("Sidebar"); sidebar.setFixedWidth(220)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 16)
        side_layout.setSpacing(2)
        side_layout.addWidget(label(config.APP_NAME, "Brand"))
        side_layout.addWidget(label("telegram · discord · whatsapp · instagram", "BrandSub"))
        side_layout.addSpacing(12)

        self._nav = NavList()
        for title in NAV:
            self._nav.addItem(title)
        side_layout.addWidget(self._nav, 1)
        side_layout.addWidget(muted(f"v{config.APP_VERSION}"))
        layout.addWidget(sidebar)

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        header = QWidget(); header.setObjectName("Header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 14, 24, 14)
        header_layout.setSpacing(12)

        self.title_label = label("", "PageTitle")
        self.hint_label = label("", "PageHint")
        self.hint_label.setWordWrap(True)
        header_layout.addWidget(self.title_label)
        header_layout.addWidget(self.hint_label)
        header_layout.addStretch(1)

        from PyQt6.QtWidgets import QPushButton
        self.provider_buttons: dict[str, QPushButton] = {}
        for provider, info in PROVIDERS.items():
            button = QPushButton(f"{info['icon']} {info['name']}")
            button.setCheckable(True)
            button.setCursor(__import__('PyQt6.QtCore', fromlist=['Qt']).Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, p=provider: self._set_provider(p))
            self.provider_buttons[provider] = button
            header_layout.addWidget(button)

        self.account_label = muted("")
        self.pill = Pill("offline")
        header_layout.addWidget(self.account_label)
        header_layout.addWidget(self.pill)
        main_layout.addWidget(header)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(18, 16, 18, 16)
        body_layout.setSpacing(12)

        self.stack = QStackedWidget()
        pages: list = [
            DashboardPage(self.app, self.providers, self._dashboard_navigate),
            MessagesPage(self.bus),
            QueriesPage(self.bus),
            TargetsPage(self.app, self.providers, self.bus),
            DiscoverPage(self.app, self.providers, self.bus),
            SendPage(self.app, self.providers, self.bus),
            SessionsPage(self.app, self.providers, self.bus),
        ]
        for page in pages:
            self.stack.addWidget(PageScroll(page))
        body_layout.addWidget(self.stack, 1)

        self.log_view = LogView()
        self.log_view.setFixedHeight(128)
        body_layout.addWidget(self.log_view)

        main_layout.addWidget(body, 1)
        layout.addWidget(main, 1)

        self._nav.currentRowChanged.connect(self._on_nav)
        self.app.provider_changed.connect(self._on_provider_changed)
        self._set_provider("telegram", force=True)

    def _set_provider(self, provider: str, force: bool = False) -> None:
        for key, button in self.provider_buttons.items():
            button.setChecked(key == provider)
        if force and self.app.provider == provider:
            return
        self.app.set_provider(provider)

    def _dashboard_navigate(self, provider: str, nav_index: int) -> None:
        self._set_provider(provider)
        self._nav.setCurrentRow(nav_index)

    def _on_provider_changed(self, provider: str) -> None:
        info = PROVIDERS[provider]
        self.pill.set_state("disconnected", f"{info['name']} · offline")
        self.account_label.setText("")
        self.setWindowTitle(f"{config.APP_NAME} · {info['name']}")

    def _on_nav(self, index: int) -> None:
        if index < 0:
            return
        self.stack.setCurrentIndex(index)
        title = NAV[index]
        self.title_label.setText(title)
        self.hint_label.setText(HINTS[title])

    # -------------------------------------------------- wiring
    def _wire(self) -> None:
        for provider, worker in self.providers.items():
            worker.log.connect(lambda text, p=provider: self.log_view.info(f"[{PROVIDERS[p]['name']}] {text}"))
            worker.error.connect(lambda text, p=provider: self.log_view.bad(f"[{PROVIDERS[p]['name']}] {text}"))
            worker.state.connect(lambda state, p=provider: self._on_state(p, state))
            worker.account.connect(lambda info, p=provider: self._on_account(p, info))
            if hasattr(worker, "login_stage"):
                worker.login_stage.connect(
                    lambda stage, message, p=provider: self.log_view.info(f"[{PROVIDERS[p]['name']}] {message}")
                )
            worker.send_finished.connect(
                lambda payload, p=provider: self.log_view.good(
                    f"[{PROVIDERS[p]['name']}] send finished: {payload.get('sent', 0)} delivered, "
                    f"{payload.get('failed', 0)} failed"
                )
            )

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
        if state == "disconnected":
            self.account_label.setText("")

    def _on_account(self, provider: str, info: dict) -> None:
        if provider != self.app.provider:
            return
        handle = info.get("username") or info.get("name", "")
        self.account_label.setText(handle)

    def _autoconnect(self) -> None:
        # Telegram: restore an existing session file if credentials exist.
        api_id, api_hash = config.env_credentials()
        active = db.get_setting("session", config.DEFAULT_SETTINGS["session"])
        session_file = Path(config.session_path(active) + ".session")
        if (api_id.isdigit() and api_hash) or db.get_setting("api_id"):
            self.log_view.info(f"Restoring Telegram session “{active}”…")
            self.providers["telegram"].connect()
        if db.get_setting("discord_token"):
            self.log_view.info("Discord token found — connect manually from Sessions when needed.")
        self.log_view.info(
            "Dashboard: Telegram restored if a session existed; other platforms connect from Sessions."
        )

    # -------------------------------------------------- shutdown
    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        try:
            for worker in self.providers.values():
                worker.shutdown()
        except Exception:
            pass
        super().closeEvent(event)
