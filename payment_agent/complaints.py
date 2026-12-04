"""Store a product complaint and, when configured, tell RentBasket's API."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def notify(settings, phone: str, summary: str, external_customer_id: str, poster=None) -> None:
    url = getattr(settings, "complaint_api_url", "") or ""
    if not url:
        return
    headers = {"Content-Type": "application/json"}
    key = getattr(settings, "complaint_api_key", "") or ""
    if key:
        headers["Authorization-Key"] = key
    body = {
        "phone": phone,
        "summary": summary[:500],
        "external_customer_id": (external_customer_id or "")[:64],
    }
    send = poster or _post
    try:
        send(url, body, headers)
    except Exception as exc:
        log.warning("complaint api failed: %s", type(exc).__name__)


def _post(url: str, body: dict, headers: dict) -> None:
    import requests

    requests.post(url, json=body, headers=headers, timeout=4)
