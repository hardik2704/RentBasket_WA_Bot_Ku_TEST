"""Direct Meta WhatsApp Cloud API client for the payments bot.

Uses PAY_PHONE_NUMBER_ID and PAY_ACCESS_TOKEN, never Ku's credentials.
"""

from __future__ import annotations

import logging
from typing import Any

import requests

log = logging.getLogger(__name__)


class CloudClient:
    def __init__(self, settings) -> None:
        self.settings = settings

    def send_template(self, to: str, name: str, lang: str, components: list) -> dict:
        return self._post({
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "template",
            "template": {
                "name": name,
                "language": {"code": lang},
                "components": components,
            },
        })

    def send_text(self, to: str, body: str) -> dict:
        return self._post({
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"body": body, "preview_url": False},
        })

    def send_buttons(self, to: str, body: str, buttons: list[dict]) -> dict:
        entries = [
            {"type": "reply", "reply": {"id": button["id"][:256], "title": button["title"][:20]}}
            for button in buttons[:3]
        ]
        return self._post({
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body[:1024]},
                "action": {"buttons": entries},
            },
        })

    def _post(self, payload: dict) -> dict:
        if not self.settings.wa_token or not self.settings.wa_phone_id:
            return {"ok": False, "error": "whatsapp_unset", "transient": False}
        url = (
            f"https://graph.facebook.com/{self.settings.wa_version}/"
            f"{self.settings.wa_phone_id}/messages"
        )
        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.settings.wa_token}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=15,
            )
        except requests.RequestException:
            return {"ok": False, "error": "network", "transient": True}
        if response.status_code >= 400:
            log.warning("payments WA send failed status=%s", response.status_code)
            return {
                "ok": False,
                "error": f"status={response.status_code}",
                "transient": response.status_code >= 500 or response.status_code == 429,
            }
        try:
            data: dict[str, Any] = response.json()
        except ValueError:
            return {"ok": False, "error": "bad_response", "transient": True}
        message_id = ""
        try:
            message_id = (data.get("messages") or [{}])[0].get("id") or ""
        except (AttributeError, IndexError, TypeError):
            message_id = ""
        return {"ok": True, "id": message_id, "transient": False}
