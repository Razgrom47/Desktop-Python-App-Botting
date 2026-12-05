#!/usr/bin/env python3
"""Telegram Studio - one app, no scripts to juggle.

    python app.py              start the app
    python app.py --selftest   build every screen, then exit (smoke test)
"""

from __future__ import annotations

import sys
import traceback
from datetime import datetime

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from tgapp import config, db
from tgapp.ui import theme
from tgapp.ui.main_window import MainWindow


def _install_crash_log() -> None:
    """Windowed builds have no console, so write tracebacks next to the app."""

    def hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            with (config.DATA_DIR / "error.log").open("a", encoding="utf-8") as handle:
                handle.write(f"\n=== {datetime.now().isoformat()} ===\n{text}\n")
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv

    config.ensure_dirs()
    _install_crash_log()
    db.init(config.DB_PATH)

    selftest = "--selftest" in argv
    if not selftest:
        migrated = config.migrate_legacy_session()
        if migrated and not db.get_setting("session"):
            db.set_setting("session", migrated)

    app = QApplication(argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setStyle("Fusion")
    theme.apply(app)

    window = MainWindow(autoconnect=not selftest)
    window.show()

    if selftest:
        QTimer.singleShot(600, app.quit)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
