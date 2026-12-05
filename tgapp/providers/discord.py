"""Discord provider: official Bot REST API v10. DMs to members of the bot's guilds.

No extra dependencies — plain HTTPS via urllib inside the worker's loop.
The bot needs the "Server Members" privileged intent enabled in the Discord
developer portal for member discovery to return anything.
"""

from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.request
from datetime import datetime

from .base import BaseWorker

API = "https://discord.com/api/v10"


class DiscordHTTPError(RuntimeError):
    def __init__(self, code: int, message: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {code}: {message}")
        self.code = code
        self.retry_after = retry_after


class DiscordAPI:
    """Small synchronous REST client, called from the worker's loop via to_thread."""

    def __init__(self, token: str) -> None:
        self.token = token.strip()

    def request(self, method: str, path: str, payload: dict | None = None) -> dict | list:
        body = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            API + path,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bot {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "TelegramStudio (https://example.com, 1.2)",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            retry = None
            try:
                data = json.loads(raw)
                message = data.get("message", raw[:200])
                retry = data.get("retry_after")
            except json.JSONDecodeError:
                message = raw[:200]
            raise DiscordHTTPError(exc.code, message, retry) from exc
        except urllib.error.URLError as exc:
            raise DiscordHTTPError(0, str(exc.reason)) from exc

    # ---- REST wrappers
    def me(self) -> dict:
        return self.request("GET", "/users/@me")

    def guilds(self) -> list:
        return self.request("GET", "/users/@me/guilds?with_counts=true")

    def members(self, guild_id: int, limit: int = 1000, after: int = 0) -> list:
        return self.request(
            "GET", f"/guilds/{guild_id}/members?limit={min(limit, 1000)}&after={after}"
        )

    def create_dm(self, user_id: int) -> dict:
        return self.request("POST", "/users/@me/channels", {"recipient_id": user_id})

    def send(self, channel_id: int, content: str) -> dict:
        return self.request("POST", f"/channels/{channel_id}/messages", {"content": content})


class DiscordWorker(BaseWorker):
    PROVIDER = "discord"
    DISPLAY = "Discord"
    DISCOVERY_MODE = "guilds"

    guilds_ready = __import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal(list)
    members_ready = __import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal(dict)
    members_progress = __import__("PyQt6.QtCore", fromlist=["pyqtSignal"]).pyqtSignal(int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.api: DiscordAPI | None = None
        self.bot_user: dict = {}

    # ------------------------------------------------------------ session
    async def connect_client(self) -> None:
        from .. import db
        token = db.get_setting("discord_token")
        if not token:
            self.state.emit("unauthorized")
            self.error.emit("No Discord bot token. Add one on the Sessions page.")
            return
        self.api = DiscordAPI(token)
        me = await asyncio.to_thread(self.api.me)
        self.bot_user = me
        self.account.emit({
            "id": me.get("id", ""),
            "username": me.get("username", ""),
            "name": me.get("username", "bot"),
            "phone": "",
        })
        self.state.emit("ready")
        self.log.emit(f"Connected as {me.get('username')}.")

    async def disconnect_client(self) -> None:
        self.api = None
        self.state.emit("disconnected")

    async def is_ready(self) -> bool:
        if self.api is None:
            self.state.emit("disconnected")
            self.error.emit("Not connected. Open Sessions and press Connect.")
            return False
        return True

    # ------------------------------------------------------------ discovery
    def discover_guilds(self) -> None:
        self._spawn(self._discover_guilds(), "load servers")

    async def _discover_guilds(self) -> None:
        if not await self.is_ready():
            return
        guilds = await asyncio.to_thread(self.api.guilds)
        out = []
        for guild in guilds:
            members = guild.get("approximate_member_count", 0) or 0
            out.append({
                "tg_id": int(guild["id"]),
                "title": guild.get("name", "Unnamed"),
                "kind": "guild",
                "members": members,
                "username": "",
                "joined": True,
                "listable": True,
            })
        out.sort(key=lambda g: (-g["members"], g["title"].lower()))
        self.log.emit(f"The bot is in {len(out)} server(s).")
        self.guilds_ready.emit(out)

    def discover_members(self, guild_id: int, limit: int = 1000) -> None:
        self._spawn(self._discover_members(int(guild_id), int(limit)), "discover members")

    async def _discover_members(self, guild_id: int, limit: int) -> None:
        if not await self.is_ready():
            return
        found: list[dict] = []
        after = 0
        try:
            while len(found) < limit:
                batch = await asyncio.to_thread(self.api.members, guild_id, 1000, after)
                if not batch:
                    break
                for member in batch:
                    user = member.get("user", {})
                    if user.get("bot") or user.get("system"):
                        continue
                    found.append({
                        "tg_id": int(user["id"]),
                        "username": user.get("username", ""),
                        "first_name": user.get("global_name") or user.get("username", ""),
                        "last_name": "",
                        "access_hash": None,
                    })
                    if len(found) % 50 == 0:
                        self.members_progress.emit(len(found), limit)
                after = int(batch[-1]["user"]["id"])
                if len(batch) < 1000:
                    break
        except DiscordHTTPError as exc:
            if exc.code == 403:
                self.error.emit(
                    "Discord refused the member list. Enable the “Server Members” "
                    "privileged intent for this bot in the developer portal."
                )
                return
            raise
        self.members_progress.emit(len(found), limit)
        guild = next((g for g in (await asyncio.to_thread(self.api.guilds))
                      if int(g["id"]) == guild_id), {})
        self.members_ready.emit({
            "group_tg_id": guild_id,
            "group_title": guild.get("name", "Server"),
            "members": found,
        })

    # ------------------------------------------------------------ sending
    async def resolve(self, target: dict):
        channel = await asyncio.to_thread(self.api.create_dm, int(target["tg_id"]))
        return channel["id"]

    async def deliver(self, entity, text: str, message: dict, options: dict) -> None:
        media_path = message.get("media_path") or ""
        if media_path:
            self.log.emit("Discord: attachments are sent as links-only in this build; text delivered.")
        try:
            await asyncio.to_thread(self.api.send, entity, text[:2000])
        except DiscordHTTPError as exc:
            if exc.code == 429 and exc.retry_after:
                self.flood_wait.emit(int(exc.retry_after))
                await asyncio.sleep(float(exc.retry_after) + 1)
                await asyncio.to_thread(self.api.send, entity, text[:2000])
                return
            raise

    # discovery compat alias so the generic page can call one name
    def discover_chats(self) -> None:
        self.discover_guilds()

    def log_stamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S")

    async def rate_wait(self, seconds: float) -> None:
        await asyncio.sleep(seconds + 1)
