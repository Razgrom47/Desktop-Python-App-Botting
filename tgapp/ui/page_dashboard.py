"""Dashboard: the landing page with one card per messaging platform."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..providers import PROVIDERS
from .state import AppState
from .widgets import Card, Pill, button, muted


class DashboardPage(QWidget):
    def __init__(self, app: AppState, providers: dict, navigate, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app = app
        self.providers = providers      # provider -> worker
        self.navigate = navigate        # (nav index, provider) callback
        self.cards: dict[str, dict] = {}
        self._build()
        self._wire()
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        head = Card("Platforms", "pick one to work with — every platform runs its own thread")
        grid = QGridLayout()
        grid.setSpacing(12)
        for index, (key, info) in enumerate(PROVIDERS.items()):
            card = Card(f"{info['icon']}  {info['name']}")
            card.body.addWidget(muted(info["blurb"]))
            state_row = QHBoxLayout()
            pill = Pill("offline")
            pill.setObjectName("DashPill")
            state_row.addWidget(pill)
            state_row.addStretch(1)
            account = muted("")
            state_row.addWidget(account)
            card.body.addLayout(state_row)
            actions = QHBoxLayout()
            use_btn = button("Open", "primary")
            use_btn.clicked.connect(lambda _=False, k=key: self.navigate(k, 3))
            settings_btn = button("Sessions")
            settings_btn.clicked.connect(lambda _=False, k=key: self.navigate(k, 6))
            actions.addWidget(use_btn)
            actions.addStretch(1)
            actions.addWidget(settings_btn)
            card.body.addLayout(actions)
            grid.addWidget(card, index // 2, index % 2)
            self.cards[key] = {"pill": pill, "account": account}
        head.body.addLayout(grid)
        root.addWidget(head)

        info_card = Card("How the platforms differ")
        info_card.body.addWidget(muted(
            "Telegram — logs in with your personal account (MTProto). Discovery reads your "
            "chats, groups and channels."
        ))
        info_card.body.addWidget(muted(
            "Discord — uses a bot token. People are discovered from servers the bot is in; "
            "it can DM anyone who shares one of those servers."
        ))
        info_card.body.addWidget(muted(
            "WhatsApp — official Cloud API. No discovery: add phone numbers by hand. Text "
            "messages are free inside the 24-hour customer window."
        ))
        info_card.body.addWidget(muted(
            "Instagram — unofficial client (instagrapi). Discovery lists your followers and "
            "following; same ToS risk class as Telegram."
        ))
        root.addWidget(info_card)
        root.addStretch(1)

    def _wire(self) -> None:
        self._states: dict[str, str] = {}
        for provider, worker in self.providers.items():
            worker.state.connect(
                lambda state, p=provider: self._record_state(p, state)
            )
            worker.account.connect(
                lambda info, p=provider: self._on_account(p, info)
            )

    def _record_state(self, provider: str, state: str) -> None:
        self._states[provider] = state
        self._on_state(provider, state)

    def _on_state(self, provider: str, state: str) -> None:
        labels = {
            "ready": ("online", "ready"),
            "connecting": ("connecting…", "connecting"),
            "unauthorized": ("needs login", "unauthorized"),
            "disconnected": ("offline", "disconnected"),
        }
        text, prop = labels.get(state, (state, "disconnected"))
        self.cards[provider]["pill"].set_state(prop, text)

    def _on_account(self, provider: str, info: dict) -> None:
        handle = info.get("username") or info.get("name") or ""
        self.cards[provider]["account"].setText(handle)

    def refresh(self) -> None:
        for provider, state in self._states.items():
            self._on_state(provider, state)
