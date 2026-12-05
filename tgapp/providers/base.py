"""Provider abstraction: one worker thread per messaging platform.

Every provider owns an asyncio loop on its own QThread, so Telegram, Discord,
WhatsApp and Instagram can all be sending at the same time. The send engine
here is shared: resolve target, then walk the message list, with a concurrency
cap across targets.
"""

from __future__ import annotations

import asyncio
import random
import threading

from PyQt6.QtCore import QThread, pyqtSignal


class BaseWorker(QThread):
    log = pyqtSignal(str)
    error = pyqtSignal(str)
    state = pyqtSignal(str)          # disconnected | connecting | ready | unauthorized
    account = pyqtSignal(dict)
    send_progress = pyqtSignal(dict)
    send_finished = pyqtSignal(dict)
    flood_wait = pyqtSignal(int)

    PROVIDER = "base"
    DISPLAY = "Base"
    CAN_DISCOVER = False
    CAN_LOGIN = False                 # needs an interactive login dialog
    DISCOVERY_MODE = "none"           # none | chats | guilds | contacts

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._cancel = False
        self._sending = False

    # ------------------------------------------------------------ thread
    def run(self) -> None:  # noqa: D401
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def shutdown(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self._teardown(), self._loop).result(5)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self.wait(3000)

    async def _teardown(self) -> None:
        try:
            await self.disconnect_client()
        except Exception:
            pass

    def _spawn(self, coro, label: str) -> None:
        if not self._ready.wait(5):
            self.error.emit("Worker thread is not running.")
            return
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)

        def done(fut):
            try:
                fut.result()
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001
                self.error.emit(f"{label}: {type(exc).__name__}: {exc}")

        future.add_done_callback(done)

    # ------------------------------------------------------------ to override
    async def connect_client(self) -> None:
        raise NotImplementedError

    async def disconnect_client(self) -> None:
        pass

    async def is_ready(self) -> bool:
        """True when a send could start right now."""
        raise NotImplementedError

    async def resolve(self, target: dict):
        """Provider-specific object to address the recipient."""
        raise NotImplementedError

    async def deliver(self, entity, text: str, message: dict, options: dict) -> None:
        """Send ONE rendered message to ONE recipient."""
        raise NotImplementedError

    async def pre_send_check(self, entity) -> None:
        """Optional per-target hook (typing indicator etc.)."""

    # ------------------------------------------------------------ shared send
    def send_plan(self, targets: list[dict], messages: list[dict], options: dict) -> None:
        if self._sending:
            self.error.emit("A send is already running on this provider.")
            return
        self._cancel = False
        self._sending = True
        self._spawn(self._send(targets, messages, options), "send")

    def cancel_send(self) -> None:
        self._cancel = True
        self.log.emit("Stopping after the current message…")

    def _gap(self, options: dict) -> float:
        low = float(options.get("gap_min", 6))
        high = max(low, float(options.get("gap_max", 18)))
        return random.uniform(low, high)

    def _render(self, text: str, target: dict) -> str:
        first = (target.get("first_name") or "").strip()
        handle = (target.get("username") or "").strip().lstrip("@")
        fallback = first or handle or target.get("phone") or "there"
        return (
            text.replace("{name}", fallback)
            .replace("{first_name}", fallback)
            .replace("{username}", f"@{handle}" if handle else fallback)
        )

    async def _send(self, targets: list[dict], messages: list[dict], options: dict) -> None:
        sent = failed = 0
        total = len(targets) * len(messages)
        aborted = False
        concurrency = max(1, min(8, int(options.get("concurrent", 2))))
        semaphore = asyncio.Semaphore(concurrency)
        dry = bool(options.get("dry_run", False))
        lock = asyncio.Lock()

        self.log.emit(
            f"{self.DISPLAY}: sending {len(messages)} message(s) to {len(targets)} recipient(s) "
            f"with up to {concurrency} parallel thread(s)."
        )

        async def one_target(target: dict) -> None:
            nonlocal sent, failed, aborted
            async with semaphore:
                if self._cancel:
                    aborted = True
                    return
                label = (
                    target.get("username")
                    or target.get("phone")
                    or f"{target.get('first_name', '')} {target.get('tg_id', '')}".strip()
                )
                try:
                    entity = await self.resolve(target)
                except Exception as exc:  # noqa: BLE001
                    async with lock:
                        failed += len(messages)
                    self.log.emit(f"skip {label}: {type(exc).__name__}: {exc}")
                    self._progress(sent, failed, total, f"could not reach {label}")
                    return
                for message in messages:
                    if self._cancel:
                        aborted = True
                        break
                    text = self._render(message.get("body", ""), target)
                    try:
                        if dry:
                            suffix = " [+file]" if message.get("media_path") else ""
                            self.log.emit(f"[dry] {label}{suffix}: {text[:70]}")
                        else:
                            await asyncio.sleep(self._gap(options))
                            await self.pre_send_check(entity)
                            await self.deliver(entity, text, message, options)
                        async with lock:
                            sent += 1
                    except Exception as exc:  # noqa: BLE001
                        async with lock:
                            failed += 1
                        self.log.emit(f"fail {label}: {type(exc).__name__}: {exc}")
                    self._progress(sent, failed, total, f"{label}: {text[:50]}")

        try:
            if not dry and not await self.is_ready():
                self.send_finished.emit({"sent": 0, "failed": 0, "aborted": True,
                                         "total": total, "provider": self.PROVIDER})
                return
            await asyncio.gather(*(one_target(t) for t in targets))
        except Exception as exc:  # noqa: BLE001
            self.error.emit(f"send: {type(exc).__name__}: {exc}")
        finally:
            self._sending = False
            self.send_finished.emit({
                "sent": sent, "failed": failed, "aborted": aborted,
                "total": total, "provider": self.PROVIDER,
                "query_name": options.get("query_name", ""),
            })

    def _progress(self, sent: int, failed: int, total: int, text: str) -> None:
        self.send_progress.emit({"done": sent + failed, "total": total, "text": text})

    # ------------------------------------------------------------ placeholder API
    def connect(self) -> None:
        self.state.emit("connecting")
        self._spawn(self._connect(), "connect")

    async def _connect(self) -> None:
        await self.connect_client()

    def disconnect(self) -> None:
        self._spawn(self._disconnect(), "disconnect")

    async def _disconnect(self) -> None:
        await self.disconnect_client()
        self.state.emit("disconnected")
