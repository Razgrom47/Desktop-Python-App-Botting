"""WhatsApp provider: official Meta Cloud API (Graph v21.0).

Requirements: a Meta developer app with WhatsApp enabled, a permanent access
token and a phone number ID. Recipients are phone numbers you add by hand —
there is no contact discovery in this API. Text messages deliver freely inside
the 24-hour customer-service window; outside it Meta requires approved
templates, so this build sends plain text and reports Meta's error otherwise.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from .base import BaseWorker

GRAPH = "https://graph.facebook.com/v21.0"


class WhatsAppHTTPError(RuntimeError):
    def __init__(self, code: int, message: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {code}: {message}")
        self.code = code
        self.retry_after = retry_after


class WhatsAppAPI:
    def __init__(self, token: str, phone_number_id: str) -> None:
        self.token = token.strip()
        self.phone_number_id = str(phone_number_id).strip()

    def request(self, path: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"{GRAPH}/{path}",
            data=json.dumps(payload).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            retry = None
            try:
                data = json.loads(raw)
                error = data.get("error", {})
                message = error.get("message", raw[:200])
                retry = error.get("retry_after")
            except json.JSONDecodeError:
                message = raw[:200]
            raise WhatsAppHTTPError(exc.code, message, retry) from exc
        except urllib.error.URLError as exc:
            raise WhatsAppHTTPError(0, str(exc.reason)) from exc

    def me(self) -> dict:
        request = urllib.request.Request(
            f"{GRAPH}/{self.phone_number_id}",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            raise WhatsAppHTTPError(exc.code, exc.read().decode("utf-8", "replace")[:200]) from exc

    def send_text(self, to_phone: str, body: str) -> dict:
        return self.request(
            f"{self.phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to_phone,
                "type": "text",
                "text": {"body": body[:4096]},
            },
        )


class WhatsAppWorker(BaseWorker):
    PROVIDER = "whatsapp"
    DISPLAY = "WhatsApp"
    DISCOVERY_MODE = "none"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.api: WhatsAppAPI | None = None
        self.number_info: dict = {}

    async def connect_client(self) -> None:
        from .. import db
        token = db.get_setting("wa_token")
        phone_id = db.get_setting("wa_phone_id")
        if not token or not phone_id:
            self.state.emit("unauthorized")
            self.error.emit("Set the WhatsApp Cloud API token and phone number ID on the Sessions page.")
            return
        self.api = WhatsAppAPI(token, phone_id)
        try:
            info = await asyncio.to_thread(self.api.me)
        except WhatsAppHTTPError as exc:
            self.state.emit("unauthorized")
            self.error.emit(f"WhatsApp token rejected: {exc}")
            return
        self.number_info = info
        display = info.get("display_phone_number", "")
        verified = info.get("verified_name", "")
        self.account.emit({
            "id": phone_id,
            "username": display,
            "name": verified or display or "WhatsApp business number",
            "phone": display,
        })
        self.state.emit("ready")
        self.log.emit(f"Connected to number {display} ({verified}).")

    async def disconnect_client(self) -> None:
        self.api = None
        self.state.emit("disconnected")

    async def is_ready(self) -> bool:
        if self.api is None:
            self.state.emit("disconnected")
            self.error.emit("Not connected. Open Sessions and press Connect.")
            return False
        return True

    async def resolve(self, target: dict):
        phone = "".join(ch for ch in str(target.get("phone") or target.get("tg_id") or "") if ch.isdigit())
        if not phone:
            raise ValueError("WhatsApp recipients need a phone number in international format.")
        return phone

    async def deliver(self, entity, text: str, message: dict, options: dict) -> None:
        media_path = message.get("media_path") or ""
        if media_path:
            self.log.emit("WhatsApp: media needs a media-ID upload flow; text delivered this build.")
        try:
            await asyncio.to_thread(self.api.send_text, entity, text)
        except WhatsAppHTTPError as exc:
            if exc.code == 429 or exc.retry_after:
                self.flood_wait.emit(int(exc.retry_after or 5))
                await asyncio.sleep(float(exc.retry_after or 5) + 1)
                await asyncio.to_thread(self.api.send_text, entity, text)
                return
            raise

    def log_stamp(self) -> str:
        from datetime import datetime
        return datetime.now().strftime("%H:%M:%S")
