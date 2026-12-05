"""Instagram provider via the unofficial instagrapi library.

Risks mirror the Telegram user-account story: it violates Meta's ToS, accounts
can get actioned, and login challenges (2FA, checkpoints) sometimes need manual
attention. Requires:  pip install instagrapi
Discovery lists the account's followers and following.
"""

from __future__ import annotations

import asyncio

from .base import BaseWorker


def client_available() -> bool:
    try:
        import instagrapi  # noqa: F401
        return True
    except ImportError:
        return False


class InstagramWorker(BaseWorker):
    PROVIDER = "instagram"
    DISPLAY = "Instagram"
    CAN_LOGIN = True
    DISCOVERY_MODE = "contacts"

    contacts_ready = __import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal(list)
    target_resolved = __import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.client = None          # instagrapi Client, created on connect
        self._user_cache: dict[int, dict] = {}

    async def connect_client(self) -> None:
        from .. import db
        if not client_available():
            self.state.emit("unauthorized")
            self.error.emit("instagrapi is not installed. Run: pip install instagrapi")
            return
        username = db.get_setting("ig_username")
        password = db.get_setting("ig_password")
        if not username or not password:
            self.state.emit("unauthorized")
            self.error.emit("Set an Instagram username and password on the Sessions page.")
            return

        def login():
            from instagrapi import Client
            client = Client()
            client.login(username, password)
            return client

        try:
            self.client = await asyncio.to_thread(login)
        except Exception as exc:  # noqa: BLE001 - instagrapi raises many types
            self.state.emit("unauthorized")
            self.error.emit(f"Instagram login failed: {type(exc).__name__}: {exc}")
            return
        user_id = await asyncio.to_thread(self.client.user_id_from_username, username)
        info = await asyncio.to_thread(self.client.user_info_by_username, username)
        self.account.emit({
            "id": user_id,
            "username": username,
            "name": info.full_name or username,
            "phone": "",
        })
        self.state.emit("ready")
        self.log.emit(f"Instagram connected as @{username}.")

    async def disconnect_client(self) -> None:
        self.client = None
        self.state.emit("disconnected")

    async def is_ready(self) -> bool:
        if self.client is None:
            self.state.emit("disconnected")
            self.error.emit("Not connected. Open Sessions and press Connect.")
            return False
        return True

    # ------------------------------------------------------------ discovery
    def resolve_target(self, username: str) -> None:
        self._spawn(self._resolve_target(username), "resolve user")

    async def _resolve_target(self, username: str) -> None:
        if not await self.is_ready():
            return
        name = username.strip().lstrip("@")
        info = await asyncio.to_thread(self.client.user_info_by_username, name)
        self.target_resolved.emit({
            "tg_id": int(info.pk),
            "username": info.username,
            "first_name": info.full_name or info.username,
            "last_name": "",
            "access_hash": None,
        })

    def discover_contacts(self) -> None:
        self._spawn(self._discover_contacts(), "load contacts")

    async def _discover_contacts(self) -> None:
        if not await self.is_ready():
            return
        me = await asyncio.to_thread(self.client.account_info)
        me_id = me.pk
        followers = await asyncio.to_thread(
            lambda: self.client.user_followers(me_id, amount=0)
        )
        following = await asyncio.to_thread(
            lambda: self.client.user_following(me_id, amount=0)
        )
        out = []
        seen: set[int] = set()
        for user_id, short in {**following, **followers}.items():
            if user_id in seen:
                continue
            seen.add(user_id)
            self._user_cache[user_id] = {
                "tg_id": int(user_id),
                "username": short.username,
                "first_name": short.full_name or short.username,
                "last_name": "",
                "access_hash": None,
                "source": "following" if user_id in following else "followers",
            }
            out.append(self._user_cache[user_id])
        out.sort(key=lambda u: (u["source"], u["username"].lower()))
        self.log.emit(f"{len(out)} contacts from your followers/following.")
        self.contacts_ready.emit(out)

    # ------------------------------------------------------------ sending
    async def resolve(self, target: dict):
        user_id = int(target["tg_id"])
        if user_id in self._user_cache:
            return user_id
        username = target.get("username")
        if username:
            user_id = await asyncio.to_thread(self.client.user_id_from_username, username)
            self._user_cache[int(user_id)] = {**target, "tg_id": int(user_id)}
        return int(user_id)

    async def deliver(self, entity, text: str, message: dict, options: dict) -> None:
        media_path = message.get("media_path") or ""

        def send():
            if media_path:
                return self.client.direct_send_photo(
                    path=media_path, user_ids=[entity], caption=None
                )
            return self.client.direct_send(text=text, user_ids=[entity])

        try:
            await asyncio.to_thread(send)
        except Exception as exc:  # noqa: BLE001
            message_text = str(exc)
            if "rate limit" in message_text.lower() or "429" in message_text:
                self.flood_wait.emit(30)
                await asyncio.sleep(31)
                await asyncio.to_thread(send)
                return
            raise
