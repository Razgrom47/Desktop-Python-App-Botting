"""Telegram provider: MTProto user account via Telethon."""

from __future__ import annotations

import asyncio
import random
from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from telethon import TelegramClient, types
from telethon.errors import (
    ChatAdminRequiredError,
    SessionPasswordNeededError,
    UserAlreadyParticipantError,
)
from telethon.tl.functions.channels import GetFullChannelRequest, JoinChannelRequest
from telethon.tl.functions.contacts import SearchRequest

from .base import BaseWorker

DEVICE = {"device_model": "Telegram Studio", "system_version": "Windows 11", "app_version": "1.2"}


def typing_duration(text: str) -> float:
    return max(1.0, min(6.0, len(text) * random.uniform(0.05, 0.08)))


class TelegramWorker(BaseWorker):
    PROVIDER = "telegram"
    DISPLAY = "Telegram"
    CAN_LOGIN = True
    DISCOVERY_MODE = "chats"

    login_stage = pyqtSignal(str, str)
    groups_ready = pyqtSignal(list)
    public_ready = pyqtSignal(list)
    joined = pyqtSignal(dict)
    members_ready = pyqtSignal(dict)
    members_blocked = pyqtSignal(dict)
    members_progress = pyqtSignal(int, int)
    target_resolved = pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._client: TelegramClient | None = None
        self._client_session = ""
        self._api_id = 0
        self._api_hash = ""
        self._session = ""
        self._phone = ""
        self._code_hash = ""
        self._entities: dict[int, object] = {}
        self._joined_ids: set[int] = set()

    # ------------------------------------------------------------ config
    def configure(self, api_id: int | str, api_hash: str, session: str) -> None:
        self._api_id = int(api_id)
        self._api_hash = api_hash
        self._session = session

    async def _ensure_client(self) -> TelegramClient:
        # Self-configure from settings on first use so any entry point works.
        if not self._api_id or not self._api_hash or not self._session:
            from .. import config, db
            from . import configured
            if configured("telegram"):
                from ..ui.page_sessions import current_credentials
                api_id, api_hash = current_credentials()
                self.configure(
                    api_id, api_hash,
                    config.session_path(db.get_setting("session", config.DEFAULT_SETTINGS["session"])),
                )
        if self._client is not None and self._client_session == self._session:
            return self._client
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self._client = TelegramClient(self._session, self._api_id, self._api_hash, **DEVICE)
        self._client_session = self._session
        return self._client

    async def is_ready(self) -> bool:
        if self._client is None or not self._client.is_connected():
            self.state.emit("disconnected")
            self.error.emit("Not connected. Open Sessions and press Connect.")
            return False
        if not await self._client.is_user_authorized():
            self.state.emit("unauthorized")
            self.error.emit("Session is not authorized. Log in again.")
            return False
        return True

    # ------------------------------------------------------------ session
    async def connect_client(self) -> None:
        client = await self._ensure_client()
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            self.state.emit("unauthorized")
            self.log.emit("Session file exists but is not authorized.")
            return
        me = await client.get_me()
        if me is None:
            self.state.emit("unauthorized")
            return
        self.account.emit({
            "id": me.id,
            "username": me.username or "",
            "name": " ".join(p for p in [me.first_name, me.last_name] if p) or "(no name)",
            "phone": me.phone or "",
        })
        self.state.emit("ready")
        self.log.emit("Connected.")

    async def disconnect_client(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass
        self.state.emit("disconnected")

    def logout(self) -> None:
        self._spawn(self._logout(), "logout")

    async def _logout(self) -> None:
        if self._client is not None:
            try:
                await self._client.log_out()
            except Exception:
                pass
            try:
                await self._client.disconnect()
            except Exception:
                pass
        self.state.emit("disconnected")
        self.log.emit("Logged out. Session invalidated on Telegram's side.")

    # ------------------------------------------------------------ login
    def request_code(self, phone: str) -> None:
        self.state.emit("connecting")
        self._spawn(self._request_code(phone), "send code")

    async def _request_code(self, phone: str) -> None:
        client = await self._ensure_client()
        if not client.is_connected():
            await client.connect()
        self._phone = phone
        sent = await client.send_code_request(phone)
        self._code_hash = sent.phone_code_hash
        self.login_stage.emit("code", "Enter the login code Telegram just sent you.")

    def submit_code(self, code: str) -> None:
        self._spawn(self._submit_code(code), "login")

    async def _submit_code(self, code: str) -> None:
        if self._client is None:
            raise RuntimeError("Request a code first.")
        try:
            await self._client.sign_in(phone=self._phone, code=code, phone_code_hash=self._code_hash)
        except SessionPasswordNeededError:
            self.login_stage.emit("password", "Two-step verification is on. Enter your password.")
            return
        await self._finish_login()

    def submit_password(self, password: str) -> None:
        self._spawn(self._submit_password(password), "login")

    async def _submit_password(self, password: str) -> None:
        if self._client is None:
            raise RuntimeError("Request a code first.")
        await self._client.sign_in(password=password)
        await self._finish_login()

    async def _finish_login(self) -> None:
        await self.connect_client()
        self.login_stage.emit("done", "Logged in.")

    # ------------------------------------------------------------ discovery
    def resolve_target(self, name: str) -> None:
        self._spawn(self._resolve_target_name(name), "resolve user")

    async def _resolve_target_name(self, name: str) -> None:
        if not await self.is_ready():
            return
        entity = await self._client.get_entity(name.strip())
        if not isinstance(entity, types.User):
            self.error.emit(f"{name} is not a person's account.")
            return
        self.target_resolved.emit({
            "tg_id": entity.id,
            "username": entity.username or "",
            "first_name": entity.first_name or "",
            "last_name": entity.last_name or "",
            "access_hash": entity.access_hash,
        })

    def discover_groups(self) -> None:
        self._spawn(self._discover_groups(), "load chats")

    async def _discover_groups(self) -> None:
        if not await self.is_ready():
            return
        self.log.emit("Reading your chat list…")
        dialogs = await self._client.get_dialogs()
        self._joined_ids.clear()
        out = []
        for dialog in dialogs:
            entity = dialog.entity
            if not isinstance(entity, (types.Chat, types.Channel)):
                continue
            if getattr(entity, "left", False):
                continue
            broadcast = bool(getattr(entity, "broadcast", False))
            megagroup = bool(getattr(entity, "megagroup", False))
            kind = "channel" if broadcast else ("supergroup" if megagroup else "group")
            self._entities[entity.id] = entity
            self._joined_ids.add(entity.id)
            out.append({
                "tg_id": entity.id,
                "title": dialog.name or "Unnamed",
                "kind": kind,
                "members": getattr(entity, "participants_count", 0) or 0,
                "username": getattr(entity, "username", "") or "",
                "joined": True,
                "listable": not broadcast,
            })
        out.sort(key=lambda g: (not g["listable"], -g["members"], g["title"].lower()))
        self.log.emit(f"Found {len(out)} chats you are in.")
        self.groups_ready.emit(out)

    def search_public(self, query: str) -> None:
        self._spawn(self._search_public(query), "search chats")

    async def _search_public(self, query: str) -> None:
        if not await self.is_ready():
            return
        result = await self._client(SearchRequest(q=query, limit=50))
        out = []
        for chat in result.chats:
            broadcast = bool(getattr(chat, "broadcast", False))
            megagroup = bool(getattr(chat, "megagroup", False))
            kind = "channel" if broadcast else ("supergroup" if megagroup else "group")
            self._entities[chat.id] = chat
            out.append({
                "tg_id": chat.id,
                "title": getattr(chat, "title", "Unnamed"),
                "kind": kind,
                "members": getattr(chat, "participants_count", 0) or 0,
                "username": getattr(chat, "username", "") or "",
                "joined": chat.id in self._joined_ids,
                "listable": not broadcast,
            })
        out.sort(key=lambda g: (-g["members"], g["title"].lower()))
        self.log.emit(f"{len(out)} public chats found for “{query}”.")
        self.public_ready.emit(out)

    def join_group(self, tg_id: int) -> None:
        self._spawn(self._join(tg_id), "join chat")

    async def _join(self, tg_id: int) -> None:
        if not await self.is_ready():
            return
        entity = self._entities.get(int(tg_id))
        if entity is None:
            entity = await self._client.get_entity(int(tg_id))
        if isinstance(entity, types.Chat):
            self.error.emit("Public basic groups cannot be joined this way, only channels and supergroups.")
            return
        try:
            await self._client(JoinChannelRequest(entity))
        except UserAlreadyParticipantError:
            pass
        self._joined_ids.add(int(tg_id))
        self.log.emit(f"Joined {getattr(entity, 'title', tg_id)}.")
        self.joined.emit({"tg_id": int(tg_id), "title": getattr(entity, "title", "")})

    def discover_members(self, group_tg_id: int, limit: int = 500) -> None:
        self._spawn(self._discover_members(int(group_tg_id), int(limit)), "discover members")

    async def _discover_members(self, group_tg_id: int, limit: int) -> None:
        if not await self.is_ready():
            return
        entity = self._entities.get(group_tg_id)
        if entity is None:
            entity = await self._client.get_entity(group_tg_id)
            self._entities[group_tg_id] = entity

        if getattr(entity, "broadcast", False):
            try:
                full = await self._client(GetFullChannelRequest(entity))
            except Exception as exc:  # noqa: BLE001
                self.members_blocked.emit({
                    "title": getattr(entity, "title", "channel"),
                    "reason": f"could not read the channel info ({type(exc).__name__})",
                    "linked_id": 0, "linked_title": "",
                })
                return
            if not getattr(full.full_chat, "can_view_participants", False):
                linked_id = int(getattr(full.full_chat, "linked_chat_id", 0) or 0)
                linked_title = ""
                if linked_id:
                    try:
                        linked = await self._client.get_entity(linked_id)
                        linked_title = getattr(linked, "title", "") or ""
                        self._entities[linked_id] = linked
                    except Exception:  # noqa: BLE001
                        linked_title = ""
                self.members_blocked.emit({
                    "title": getattr(entity, "title", "this channel"),
                    "reason": "Telegram hides the subscriber list of broadcast channels",
                    "linked_id": linked_id, "linked_title": linked_title,
                })
                return

        total = getattr(entity, "participants_count", 0) or 0
        found: list[dict] = []
        seen: set[int] = set()
        me_id = 0
        try:
            me = await self._client.get_me()
            me_id = me.id if me else 0
        except Exception:
            pass
        try:
            async for user in self._client.iter_participants(entity, limit=limit):
                if getattr(user, "bot", False) or getattr(user, "deleted", False):
                    continue
                if user.id in seen or user.id == me_id:
                    continue
                seen.add(user.id)
                found.append({
                    "tg_id": user.id,
                    "username": user.username or "",
                    "first_name": user.first_name or "",
                    "last_name": user.last_name or "",
                    "access_hash": getattr(user, "access_hash", None),
                })
                if len(found) % 20 == 0:
                    self.members_progress.emit(len(found), total)
        except ChatAdminRequiredError:
            self.error.emit("Telegram will not let this account list that chat's members.")
            return
        self.members_progress.emit(len(found), total)
        self.members_ready.emit({
            "group_tg_id": group_tg_id,
            "group_title": getattr(entity, "title", "Group"),
            "members": found,
        })

    # ------------------------------------------------------------ sending
    async def resolve(self, target: dict):
        uname = (target.get("username") or "").strip().lstrip("@")
        if uname:
            return await self._client.get_input_entity(uname)
        access_hash = target.get("access_hash")
        if access_hash:
            return types.InputPeerUser(int(target["tg_id"]), int(access_hash))
        return await self._client.get_entity(int(target["tg_id"]))

    async def deliver(self, entity, text: str, message: dict, options: dict) -> None:
        markdown = bool(options.get("markdown", True))
        silent = bool(options.get("silent", False))
        media_path = message.get("media_path") or ""
        media_kind = message.get("media_kind") or ""
        kwargs = {"silent": silent}

        if media_path:
            path = Path(media_path)
            if not path.is_file():
                raise FileNotFoundError(f"attachment missing: {path.name}")
            caption = text if len(text) <= 1024 else ""
            await self._client.send_file(
                entity, str(path),
                caption=caption or None,
                parse_mode="md" if (markdown and caption) else None,
                force_document=(media_kind == "document"),
                supports_streaming=(media_kind == "video"),
                **kwargs,
            )
            if not caption:
                await self._client.send_message(
                    entity, text, parse_mode="md" if markdown else None, silent=silent
                )
            return

        if bool(options.get("typing", True)):
            async with self._client.action(entity, "typing"):
                await asyncio.sleep(typing_duration(text))

        if markdown:
            try:
                return await self._client.send_message(entity, text, parse_mode="md", **kwargs)
            except Exception as exc:  # noqa: BLE001 - plain text retry on parse errors
                if "parse" not in str(exc).lower() and "entit" not in str(exc).lower():
                    raise
                self.log.emit("Markdown rejected by Telegram, resending as plain text.")
        return await self._client.send_message(entity, text, **kwargs)
