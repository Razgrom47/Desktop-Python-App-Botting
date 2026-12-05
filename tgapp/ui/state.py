"""Shared app state: which provider is active right now."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class AppState(QObject):
    provider_changed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._provider = "telegram"

    @property
    def provider(self) -> str:
        return self._provider

    def set_provider(self, provider: str) -> None:
        if provider != self._provider:
            self._provider = provider
            self.provider_changed.emit(provider)
