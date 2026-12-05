"""Telethon worker: owns one asyncio loop on a QThread.

The GUI thread never awaits anything. It calls methods here, which schedule a
coroutine on the worker loop, and listens to signals for results. SQLite is
deliberately not touched from this thread.
"""

from __future__ import annotations

import asyncio
import random
import threading
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal
from telethon import TelegramClient, types
from telethon.errors import (
    AuthKeyUnregisteredError,
    ChatAdminRequiredError,
    FloodWaitError,
    SessionPasswordNeededError,
    UserAlreadyParticipantError,
    UserDeactivatedBanError,
)
from telethon.tl.functions.channels import GetFullChannelRequest, JoinChannelRequest
from telethon.tl.functions.contacts import SearchRequest

DEVICE = {"device_model": "Telegram Studio", "system_version": "Windows 11", "app_version": "1.0"}


def render(text: str, target: dict) -> str:
    """Fill {name} / {first_name} / {username} from a target dict."""
    first = (target.get("first_name") or "").strip()
    uname = (target.get("username") or "").strip().lstrip("@")
    fallback = first or uname or "there"
    return (
        text.replace("{name}", fallback)
        .replace("{first_name}", fallback)
        .replace("{username}", f"@{uname}" if uname else fallback)
    )


def typing_duration(text: str) -> float:
    return max(1.0, min(6.0, len(text) * random.uniform(0.05, 0.08)))


class TelegramWorker(QThread):
    log = pyqtSignal(str)
    error = pyqtSignal(str)
    state = pyqtSignal(str)          # disconnected | connecting | ready | unauthorized
    account = pyqtSignal(dict)
    login_stage = pyqtSignal(str, str)
    groups_ready = pyqtSignal(list)
    public_ready = pyqtSignal(list)
    joined = pyqtSignal(dict)
    members_ready = pyqtSignal(dict)
    members_blocked = pyqtSignal(dict)
    target_resolved = pyqtSignal(dict)
    members_progress = pyqtSignal(int, int)
    send_progress = pyqtSignal(dict)
    send_finished = pyqtSignal(dict)
    flood_wait = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._client: TelegramClient | None = None
        self._client_session = ""
        self._api_id = 0
        self._api_hash = ""
        self._session = ""
        self._phone = ""
        self._code_hash = ""
        self._account_id = 0
        self._entities: dict[int, object] = {}
        self._joined_ids: set[int] = set()
        self._cancel = False
        self._sending = False

    # ------------------------------------------------------------ plumbing
    def run(self) -> None:  # noqa: D401 - QThread entry point
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def shutdown(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop).result(5)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self.wait(3000)

    def _spawn(self, coro, label: str):
        if not self._ready.wait(5):
            self.error.emit("Worker thread is not running.")
            return None
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)

        def done(fut):
            try:
                fut.result()
            except FloodWaitError as exc:
                self.error.emit(f"{label}: Telegram rate limit, wait {exc.seconds}s")
            except (AuthKeyUnregisteredError, UserDeactivatedBanError):
                self.state.emit("unauthorized")
                self.error.emit(f"{label}: this session is no longer valid. Log in again.")
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001
                self.error.emit(f"{label}: {type(exc).__name__}: {exc}")

        future.add_done_callback(done)
        return future

    def configure(self, api_id: int | str, api_hash: str, session: str) -> None:
        self._api_id = int(api_id)
        self._api_hash = api_hash
        self._session = session

    async def _ensure_client(self) -> TelegramClient:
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

    async def _authorized(self) -> bool:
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
    def connect(self) -> None:
        self.state.emit("connecting")
        self._spawn(self._connect(), "connect")

    async def _connect(self) -> None:
        client = await self._ensure_client()
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            self.state.emit("unauthorized")
            self.log.emit("Session file exists but is not authorized.")
            return
        await self._publish_account()
        self.state.emit("ready")
        self.log.emit("Connected.")

    def disconnect(self) -> None:
        self._spawn(self._disconnect(), "disconnect")

    async def _disconnect(self) -> None:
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

    async def _publish_account(self) -> None:
        if self._client is None:
            return
        me = await self._client.get_me()
        if me is None:
            self.state.emit("unauthorized")
            return
        self._account_id = me.id
        self.account.emit({
            "id": me.id,
            "username": me.username or "",
            "name": " ".join(p for p in [me.first_name, me.last_name] if p) or "(no name)",
            "phone": me.phone or "",
        })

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
        await self._publish_account()
        self.state.emit("ready")
        self.log.emit("Logged in.")
        self.login_stage.emit("done", "Logged in.")

    # ------------------------------------------------------------ discovery
    def resolve_target(self, name: str) -> None:
        self._spawn(self._resolve_target_name(name), "resolve user")

    async def _resolve_target_name(self, name: str) -> None:
        if not await self._authorized():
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
        if not await self._authorized():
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
        listable = sum(1 for g in out if g["listable"])
        self.log.emit(
            f"Found {len(out)} chats you are in ({listable} with a member list, "
            f"{len(out) - listable} broadcast channels)."
        )
        self.groups_ready.emit(out)

    def search_public(self, query: str) -> None:
        self._spawn(self._search_public(query), "search chats")

    async def _search_public(self, query: str) -> None:
        if not await self._authorized():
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
        if not await self._authorized():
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
        if not await self._authorized():
            return
        entity = self._entities.get(group_tg_id)
        if entity is None:
            entity = await self._client.get_entity(group_tg_id)
            self._entities[group_tg_id] = entity

        # Broadcast channels hide their subscribers. Only accounts that are
        # allowed to view participants (admins) get a list, so check first and
        # explain instead of firing a request Telegram will reject.
        if getattr(entity, "broadcast", False):
            try:
                full = await self._client(GetFullChannelRequest(entity))
            except Exception as exc:  # noqa: BLE001
                self.members_blocked.emit({
                    "title": getattr(entity, "title", "channel"),
                    "reason": f"could not read the channel info ({type(exc).__name__})",
                    "linked_id": 0,
                    "linked_title": "",
                })
                return
            full_chat = full.full_chat
            if not getattr(full_chat, "can_view_participants", False):
                linked_id = int(getattr(full_chat, "linked_chat_id", 0) or 0)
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
                    "linked_id": linked_id,
                    "linked_title": linked_title,
                })
                return

        total = getattr(entity, "participants_count", 0) or 0
        found: list[dict] = []
        seen: set[int] = set()
        try:
            async for user in self._client.iter_participants(entity, limit=limit):
                if getattr(user, "bot", False) or getattr(user, "deleted", False):
                    continue
                if user.id in seen or user.id == self._account_id:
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
        self.log.emit(f"Discovered {len(found)} people in {getattr(entity, 'title', 'group')}.")

    # ------------------------------------------------------------ sending
    def send_plan(self, targets: list[dict], messages: list[dict], options: dict) -> None:
        if self._sending:
            self.error.emit("A send is already running.")
            return
        self._cancel = False
        self._sending = True
        self._spawn(self._send(targets, messages, options), "send")

    def cancel_send(self) -> None:
        self._cancel = True
        self.log.emit("Stopping after the current message…")

    async def _resolve(self, target: dict):
        uname = (target.get("username") or "").strip().lstrip("@")
        if uname:
            return await self._client.get_input_entity(uname)
        access_hash = target.get("access_hash")
        if access_hash:
            return types.InputPeerUser(int(target["tg_id"]), int(access_hash))
        return await self._client.get_entity(int(target["tg_id"]))

    async def _send_one(self, entity, text: str, markdown: bool, silent: bool,
                        media_path: str = "", media_kind: str = ""):
        kwargs = {"silent": silent}
        if media_path:
            path = Path(media_path)
            if not path.is_file():
                raise FileNotFoundError(f"attachment missing: {path.name}")
            # Telegram captions cap at 1024 characters; longer text goes separately.
            caption = text if len(text) <= 1024 else ""
            await self._client.send_file(
                entity,
                str(path),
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
        if markdown:
            try:
                return await self._client.send_message(entity, text, parse_mode="md", **kwargs)
            except Exception as exc:  # noqa: BLE001 - retry as plain text on parse errors
                if "parse" not in str(exc).lower() and "entit" not in str(exc).lower():
                    raise
                self.log.emit("Markdown rejected by Telegram, resending as plain text.")
        return await self._client.send_message(entity, text, **kwargs)

    async def _send(self, targets: list[dict], messages: list[dict], options: dict) -> None:
        sent = failed = 0
        aborted = False
        try:
            if not await self._authorized():
                self.send_finished.emit({"sent": 0, "failed": 0, "aborted": True, "total": 0})
                return
            typing_on = bool(options.get("typing", True))
            markdown = bool(options.get("markdown", True))
            silent = bool(options.get("silent", False))
            dry = bool(options.get("dry_run", False))
            gap_min = float(options.get("gap_min", 6))
            gap_max = max(gap_min, float(options.get("gap_max", 18)))
            query_name = options.get("query_name", "")
            total = len(targets) * len(messages)

            for target in targets:
                if self._cancel:
                    aborted = True
                    break
                label = target.get("username") or f"{target.get('first_name','')} {target.get('tg_id','')}".strip()
                try:
                    entity = await self._resolve(target)
                except Exception as exc:  # noqa: BLE001
                    failed += len(messages)
                    self.log.emit(f"skip {label}: {type(exc).__name__}: {exc}")
                    self.send_progress.emit({"done": sent + failed, "total": total,
                                             "text": f"could not reach {label}"})
                    continue
                for message in messages:
                    if self._cancel:
                        aborted = True
                        break
                    text = render(message.get("body", ""), target)
                    media_path = message.get("media_path") or ""
                    media_kind = message.get("media_kind") or ""
                    try:
                        if dry:
                            extras = ""
                            if media_path:
                                extras += " [+file]"
                            self.log.emit(f"[dry] {label}{extras}: {text[:70]}")
                        else:
                            await asyncio.sleep(random.uniform(gap_min, gap_max))
                            if typing_on and not media_path:
                                async with self._client.action(entity, "typing"):
                                    await asyncio.sleep(typing_duration(text))
                            await self._send_one(
                                entity, text, markdown, silent, media_path, media_kind
                            )
                        sent += 1
                    except FloodWaitError as exc:
                        self.flood_wait.emit(exc.seconds)
                        self.log.emit(f"Rate limited: waiting {exc.seconds}s")
                        try:
                            await asyncio.sleep(exc.seconds + 3)
                            await self._send_one(
                                entity, text, markdown, silent, media_path, media_kind
                            )
                            sent += 1
                        except Exception as exc2:  # noqa: BLE001
                            failed += 1
                            self.log.emit(f"fail {label}: {type(exc2).__name__}")
                    except Exception as exc:  # noqa: BLE001
                        failed += 1
                        self.log.emit(f"fail {label}: {type(exc).__name__}: {exc}")
                    self.send_progress.emit({"done": sent + failed, "total": total,
                                             "text": f"{label}: {text[:50]}"})
                if not dry:
                    self.log.emit(f"finished {label} ({sent} ok, {failed} failed so far)")
        finally:
            self._sending = False
            self.send_finished.emit({
                "sent": sent, "failed": failed, "aborted": aborted,
                "total": len(targets) * len(messages), "query_name": options.get("query_name", ""),
            })
