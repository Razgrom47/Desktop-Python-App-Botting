"""Provider registry. The UI iterates PROVIDERS; each maps to its worker."""

from __future__ import annotations

from .. import config

PROVIDERS: dict[str, dict] = {
    "telegram": {
        "name": "Telegram",
        "icon": "✈",
        "accent": "#5b8cff",
        "blurb": "User-account sending over MTProto. Chats, groups, channels.",
    },
    "discord": {
        "name": "Discord",
        "icon": "🎮",
        "accent": "#8b5cf6",
        "blurb": "Bot-token DMs. The bot must share a server with the recipient.",
    },
    "whatsapp": {
        "name": "WhatsApp",
        "icon": "💬",
        "accent": "#3fb950",
        "blurb": "Official Cloud API. Business token + phone number ID, recipients by phone.",
    },
    "instagram": {
        "name": "Instagram",
        "icon": "📸",
        "accent": "#f2555a",
        "blurb": "Unofficial client login. Discovery from your followers / following.",
    },
}

DEFAULT_PROVIDER = "telegram"


def configured(provider: str) -> bool:
    """Whether the minimum credentials for this provider exist."""
    if provider == "telegram":
        api_id, api_hash = config.env_credentials()
        from .. import db
        return bool(db.get_setting("api_id", api_id) and db.get_setting("api_hash"))
    from .. import db
    if provider == "discord":
        return bool(db.get_setting("discord_token"))
    if provider == "whatsapp":
        return bool(db.get_setting("wa_token") and db.get_setting("wa_phone_id"))
    if provider == "instagram":
        return bool(db.get_setting("ig_username") and db.get_setting("ig_password"))
    return False


def status_line(provider: str) -> str:
    return "configured" if configured(provider) else "not configured"
