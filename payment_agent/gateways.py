"""Payment-gateway signatures and the small part of each payload we trust.

Razorpay amounts are already paise. Cashfree amounts are rupees and are
converted with Decimal, never binary float. Raw webhook bodies are not stored;
they can contain a phone number and an email.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation


class GatewayError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def razorpay_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify_razorpay(secret: str, body: bytes, header: str) -> bool:
    if not secret or not header:
        return False
    return hmac.compare_digest(razorpay_signature(secret, body), header.strip())


def cashfree_signature(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), timestamp.encode("utf-8") + body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_cashfree(secret: str, timestamp: str, body: bytes, header: str) -> bool:
    if not secret or not timestamp or not header:
        return False
    return hmac.compare_digest(cashfree_signature(secret, timestamp, body), header.strip())


def rupees_to_paise(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, int):
            quant = Decimal(value)
        else:
            quant = Decimal(str(value))
        quant = quant.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return int(quant * 100)


def _loads(body: bytes) -> dict:
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GatewayError("bad_json", "webhook body is not JSON") from exc
    if not isinstance(payload, dict):
        raise GatewayError("bad_json", "webhook body must be an object")
    return payload


def parse_razorpay(body: bytes) -> dict | None:
    payload = _loads(body)
    event = str(payload.get("event") or "")
    kinds = {
        "payment_link.paid": "paid",
        "payment.captured": "paid",
        "payment_link.expired": "expired",
        "payment_link.cancelled": "expired",
        "payment.failed": "failed",
        "refund.processed": "refunded",
    }
    kind = kinds.get(event)
    if not kind:
        return None
    inner = payload.get("payload") or {}
    link = ((inner.get("payment_link") or {}).get("entity") or {})
    payment = ((inner.get("payment") or {}).get("entity") or {})
    refund = ((inner.get("refund") or {}).get("entity") or {})
    notes = link.get("notes") or payment.get("notes") or {}
    if not isinstance(notes, dict):
        notes = {}
    amount = payment.get("amount")
    if not isinstance(amount, int):
        amount = link.get("amount") if isinstance(link.get("amount"), int) else None
    refund_amount = refund.get("amount") if isinstance(refund.get("amount"), int) else None
    dedupe = str(payload.get("id") or f"rzp:{event}:{payment.get('id') or link.get('id') or ''}")
    return {
        "kind": kind,
        "invoice_id": str(notes.get("invoice_id") or ""),
        "external_ref": str(notes.get("external_ref") or ""),
        "pg_link_id": str(link.get("id") or ""),
        "payment_link": str(link.get("short_url") or ""),
        "pg_payment_id": str(payment.get("id") or refund.get("payment_id") or ""),
        "pg_refund_id": str(refund.get("id") or ""),
        "amount_paise": amount,
        "refund_amount_paise": refund_amount,
        "dedupe_key": dedupe[:80],
        "event": event,
    }


def parse_cashfree(body: bytes) -> dict | None:
    payload = _loads(body)
    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return None
    order = data.get("order") or {}
    notes = {}
    for source in (order.get("order_tags"), data.get("link_notes"), data.get("notes")):
        if isinstance(source, dict):
            notes = source
            break
    payment = data.get("payment") or {}
    raw_status = str(payment.get("payment_status") or data.get("link_status") or "").upper()
    if raw_status in {"SUCCESS", "PAID"}:
        kind = "paid"
    elif raw_status in {"EXPIRED", "CANCELLED", "CANCELED"}:
        kind = "expired"
    elif raw_status in {"FAILED", "USER_DROPPED"}:
        kind = "failed"
    else:
        return None
    amount = rupees_to_paise(payment.get("payment_amount"))
    link_id = str(data.get("link_id") or data.get("cf_link_id") or "")
    pay_id = str(payment.get("cf_payment_id") or "")
    return {
        "kind": kind,
        "invoice_id": str(notes.get("invoice_id") or ""),
        "external_ref": str(notes.get("external_ref") or ""),
        "pg_link_id": link_id,
        "pg_payment_id": pay_id,
        "pg_refund_id": "",
        "amount_paise": amount,
        "refund_amount_paise": None,
        "dedupe_key": str(payload.get("event_id") or f"cf:{kind}:{pay_id or link_id}")[:80],
        "event": str(payload.get("type") or raw_status),
    }


def whatsapp_payment_events(payload: dict) -> list[dict]:
    """Meta payment-status webhooks from Payment Gateway deep integration."""
    found = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            for status in value.get("statuses") or []:
                payment = status.get("payment") or {}
                if status.get("type") != "payment" and not payment:
                    continue
                txn = payment.get("transaction") or {}
                raw = str(txn.get("status") or status.get("status") or "").lower()
                if raw in {"success", "captured", "completed"}:
                    kind = "paid"
                elif raw in {"failed", "failure"}:
                    kind = "failed"
                else:
                    continue
                amount = (payment.get("amount") or {}).get("value")
                found.append({
                    "kind": kind,
                    "invoice_id": "",
                    "external_ref": "",
                    "reference_id": str(payment.get("reference_id") or ""),
                    "pg_link_id": "",
                    "pg_payment_id": str(txn.get("pg_transaction_id") or txn.get("id") or ""),
                    "pg_refund_id": "",
                    "amount_paise": amount if isinstance(amount, int) else None,
                    "refund_amount_paise": None,
                    "dedupe_key": ("wa:" + str(status.get("id") or ""))[:80],
                    "event": "whatsapp." + raw,
                })
    return found


def mint_razorpay_link(settings, *, amount_paise: int, description: str, phone: str,
                       name: str, invoice_id: str, external_ref: str, expire_by: int,
                       poster=None) -> dict:
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise GatewayError("razorpay_unset", "PAY_RAZORPAY_KEY_ID and PAY_RAZORPAY_KEY_SECRET are required to mint a link")
    payload = {
        "amount": amount_paise,
        "currency": "INR",
        "accept_partial": False,
        "description": description[:200],
        "customer": {"name": (name or "Customer")[:50], "contact": phone},
        "notify": {"sms": False, "email": False},
        "reminder_enable": False,
        "notes": {"invoice_id": invoice_id, "external_ref": external_ref},
        "expire_by": expire_by,
    }
    send = poster or _post_json
    result = send(
        "https://api.razorpay.com/v1/payment_links",
        (settings.razorpay_key_id, settings.razorpay_key_secret),
        payload,
    )
    if not result.get("ok"):
        raise GatewayError("razorpay_rejected", f"Razorpay payment link failed with status {result.get('status')}")
    data = result.get("data") or {}
    short_url = str(data.get("short_url") or "")
    link_id = str(data.get("id") or "")
    if not short_url or not link_id:
        raise GatewayError("razorpay_rejected", "Razorpay did not return a short_url")
    return {"payment_link": short_url, "pg_link_id": link_id}


def _post_json(url: str, auth: tuple[str, str], payload: dict) -> dict:
    import requests

    try:
        response = requests.post(url, auth=auth, json=payload, timeout=15)
    except requests.RequestException:
        return {"ok": False, "status": 0}
    if response.status_code >= 400:
        return {"ok": False, "status": response.status_code}
    try:
        return {"ok": True, "data": response.json()}
    except ValueError:
        return {"ok": False, "status": response.status_code}
