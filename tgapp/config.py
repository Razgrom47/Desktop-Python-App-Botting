"""Paths, defaults and credential lookup for Telegram Studio."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "Telegram Studio"
APP_VERSION = "1.0.0"


def _app_root() -> Path:
    """Folder that holds the app's data.

    Frozen (PyInstaller onefile) runs unpack into a temp dir that is deleted on
    exit, so data must live next to the .exe instead of next to the sources.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = _app_root()
DATA_DIR = ROOT / "data"
SESSIONS_DIR = DATA_DIR / "sessions"
DB_PATH = DATA_DIR / "studio.db"
ENV_PATH = ROOT / ".env"

DEFAULT_SETTINGS = {
    "api_id": "",
    "api_hash": "",
    "session": "default",
    "gap_min": "6",
    "gap_max": "18",
    "typing": "1",
    "markdown": "1",
    "flood_policy": "wait",
    "member_limit": "500",
}

PLACEHOLDERS = ("{name}", "{first_name}", "{username}")


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


def session_path(name: str) -> str:
    """Telethon appends '.session'; keep the bare path as the handle."""
    return str(SESSIONS_DIR / name.strip())


def list_sessions() -> list[Path]:
    if not SESSIONS_DIR.is_dir():
        return []
    return sorted(SESSIONS_DIR.glob("*.session"))


def migrate_legacy_session() -> str | None:
    """Adopt a session created by the earlier command line scripts, once."""
    legacy = ROOT / "fishing.session"
    target = SESSIONS_DIR / "default.session"
    if not legacy.is_file() or target.exists():
        return None
    try:
        shutil.copy2(legacy, target)
    except OSError:
        return None
    return "default"


def read_env_file() -> dict[str, str]:
    """Minimal .env reader so existing TELEGRAM_API_* values are picked up."""
    found: dict[str, str] = {}
    if not ENV_PATH.is_file():
        return found
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip().strip("'\"")
    return found


def env_credentials() -> tuple[str, str]:
    env = read_env_file()
    api_id = env.get("TELEGRAM_API_ID") or os.getenv("TELEGRAM_API_ID", "")
    api_hash = env.get("TELEGRAM_API_HASH") or os.getenv("TELEGRAM_API_HASH", "")
    return api_id.strip(), api_hash.strip()
