"""HTTP interface for the payments bot.

    GET  /healthz
    GET  /webhook                         Meta verification
    POST /webhook                         inbound chat + payment status
    POST /invoices                        bearer, create a bill and its templates
    GET  /invoices/<id>                   bearer
    POST /refunds                         bearer
    POST /events                          bearer, normalized gateway event
    POST /gateway/razorpay                Razorpay signature
    POST /gateway/cashfree                Cashfree signature
    POST /schedules/run                   bearer, send due templates
    POST /agent/turn                      bearer, the agentic interface
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime

from flask import Flask, jsonify, request

from payment_agent import config
from payment_agent.acapi_lists import fetch_lists, summarize
from payment_agent.agent.runtime import run_turn
from payment_agent.gateways import (
    GatewayError,
    parse_cashfree,
    parse_razorpay,
    verify_cashfree,
    verify_razorpay,
    whatsapp_payment_events,
)
from payment_agent.phone import PhoneError
from payment_agent.service import PaymentError, apply_event, create_invoice, record_refund, run_due
from payment_agent.store import open_store
from payment_agent.timeutil import IST
from payment_agent.whatsapp import CloudClient

log = logging.getLogger(__name__)


def create_app(store=None) -> Flask:
    app = Flask("payment_agent")
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000
    app.extensions["pay_store"] = store if store is not None else open_store()

    @app.get("/healthz")
    def healthz():
        current = app.extensions["pay_store"]
        settings = config.load_settings()
        return jsonify({
            "ok": True,
            "bot": "payments",
            "store": "missing" if current is None else type(current).__name__,
            "send_enabled": settings.send_enabled,
            "session_enabled": settings.session_enabled,
        })

    @app.get("/master/schema")
    def master_schema():
        """Field names from the master lists. Values are not returned."""
        settings = config.load_settings()
        summary = summarize(fetch_lists(settings, limit=100))
        summary["bot_key"] = bool(settings.whatsapp_bot_key)
        code = 200 if summary["ok"] or summary["reason"] == "bot_key_unset" else 502
        return jsonify(summary), code

    @app.get("/webhook")
    def verify():
        settings = config.load_settings()
        mode = request.args.get("hub.mode")
        token = request.args.get("hub.verify_token") or ""
        challenge = request.args.get("hub.challenge", "")
        if (
            mode == "subscribe"
            and settings.verify_token
            and hmac.compare_digest(token, settings.verify_token)
        ):
            return challenge, 200
        return "forbidden", 403

    @app.post("/webhook")
    def webhook():
        raw = request.get_data() or b""
        settings = config.load_settings()
        if not _meta_signature(settings.app_secret, raw, request.headers.get("X-Hub-Signature-256", "")):
            return "forbidden", 401
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            return "bad json", 400
        if not isinstance(payload, dict):
            payload = {}
        return _run_payload(app, payload, settings, "")

    @app.post("/internal/inbound")
    def internal_inbound():
        """The desk forwards a Meta payload here after it has chosen post-sales.

        Closed unless DESK_FORWARD_SECRET is set. The public /webhook still
        checks the Meta signature for the day this bot has its own number.
        """
        settings = config.load_settings()
        if not _forward_authorized(settings.forward_secret, request.headers.get("Authorization", "")):
            return "forbidden", 401
        payload = request.get_json(force=True, silent=True) or {}
        if not isinstance(payload, dict):
            payload = {}
        external = str(request.headers.get("X-Desk-Customer-Id") or "")[:64]
        return _run_payload(app, payload, settings, external)

    @app.post("/invoices")
    def invoices():
        _bearer()
        store = _store(app)
        body = request.get_json(force=True, silent=True) or {}
        result = create_invoice(store, body, now=_now(), settings=config.load_settings())
        code = 201 if result["created"] else 200
        return jsonify({
            "ok": True,
            "created": result["created"],
            "invoice_id": result["invoice"]["invoice_id"],
            "reference_id": result["invoice"]["reference_id"],
            "mode": result["invoice"]["mode"],
            "schedules": [
                {"template_key": row["template_key"], "scheduled_for": row["scheduled_for"], "status": row["status"]}
                for row in result["schedules"]
            ],
        }), code

    @app.get("/invoices/<invoice_id>")
    def invoice(invoice_id: str):
        _bearer()
        store = _store(app)
        row = store.get("pay_invoices", invoice_id)
        if row is None:
            return jsonify({"ok": False, "error": "not_found"}), 404
        return jsonify({
            "ok": True,
            "invoice": row,
            "lines": store.find("pay_invoice_lines", invoice_id=invoice_id),
            "schedules": store.find("pay_schedules", invoice_id=invoice_id),
        })

    @app.post("/refunds")
    def refunds():
        _bearer()
        body = request.get_json(force=True, silent=True) or {}
        result = record_refund(
            _store(app), body, now=_now(), settings=config.load_settings(),
            execute=bool(body.get("execute")),
        )
        return jsonify({"ok": True, **result})

    @app.post("/events")
    def events():
        _bearer()
        body = request.get_json(force=True, silent=True) or {}
        parsed = {
            "kind": body.get("kind"),
            "invoice_id": str(body.get("invoice_id") or ""),
            "external_ref": str(body.get("external_ref") or ""),
            "reference_id": str(body.get("reference_id") or ""),
            "pg_link_id": str(body.get("pg_link_id") or ""),
            "pg_payment_id": str(body.get("pg_payment_id") or ""),
            "pg_refund_id": str(body.get("pg_refund_id") or ""),
            "amount_paise": body.get("amount_paise"),
            "refund_amount_paise": body.get("refund_amount_paise"),
            "dedupe_key": str(body.get("dedupe_key") or ""),
            "event": "normalized",
        }
        if parsed["kind"] not in {"paid", "failed", "expired", "refunded"}:
            raise PaymentError("bad_kind", "kind must be paid, failed, expired, or refunded")
        result = apply_event(_store(app), parsed, now=_now(), settings=config.load_settings(), source="api")
        return jsonify({"ok": True, **result})

    @app.post("/gateway/razorpay")
    def razorpay():
        settings = config.load_settings()
        raw = request.get_data() or b""
        if not verify_razorpay(settings.razorpay_webhook_secret, raw, request.headers.get("X-Razorpay-Signature", "")):
            return jsonify({"ok": False, "error": "unauthorized"}), 401
        try:
            parsed = parse_razorpay(raw)
        except GatewayError as exc:
            raise PaymentError(exc.code, exc.message) from exc
        if parsed is None:
            return jsonify({"ok": True, "matched": False, "ignored": True})
        result = apply_event(_store(app), parsed, now=_now(), settings=settings, source="razorpay")
        return jsonify({"ok": True, **result})

    @app.post("/gateway/cashfree")
    def cashfree():
        settings = config.load_settings()
        raw = request.get_data() or b""
        timestamp = request.headers.get("x-webhook-timestamp", "")
        signature = request.headers.get("x-webhook-signature", "")
        if not verify_cashfree(settings.cashfree_webhook_secret, timestamp, raw, signature):
            return jsonify({"ok": False, "error": "unauthorized"}), 401
        try:
            parsed = parse_cashfree(raw)
        except GatewayError as exc:
            raise PaymentError(exc.code, exc.message) from exc
        if parsed is None:
            return jsonify({"ok": True, "matched": False, "ignored": True})
        result = apply_event(_store(app), parsed, now=_now(), settings=settings, source="cashfree")
        return jsonify({"ok": True, **result})

    @app.post("/schedules/run")
    def schedules_run():
        _bearer()
        settings = config.load_settings()
        result = run_due(_store(app), CloudClient(settings), now=_now(), settings=settings)
        return jsonify({"ok": True, **result})

    @app.post("/agent/turn")
    def agent_turn():
        _bearer()
        body = request.get_json(force=True, silent=True) or {}
        settings = config.load_settings()
        result = run_turn(
            _store(app), body, now=_now(), settings=settings, sender=CloudClient(settings),
        )
        return jsonify({"ok": True, **result})

    @app.errorhandler(PaymentError)
    def _payment_error(exc: PaymentError):
        return jsonify({"ok": False, "error": exc.code, "message": exc.message}), exc.status

    @app.errorhandler(PhoneError)
    def _phone_error(exc: PhoneError):
        return jsonify({"ok": False, "error": "bad_phone", "message": str(exc)}), 400

    return app


def _run_payload(app: Flask, payload: dict, settings, external_customer_id: str):
    store = _store(app)
    sender = CloudClient(settings)
    now = _now()
    payments = []
    for parsed in whatsapp_payment_events(payload):
        payments.append(apply_event(store, parsed, now=now, settings=settings, source="whatsapp"))
    turns = []
    for inbound in _messages(payload):
        if external_customer_id:
            inbound["external_customer_id"] = external_customer_id
        try:
            turns.append(run_turn(store, inbound, now=now, settings=settings, sender=sender))
        except PhoneError:
            turns.append({"ignored": "bad_phone"})
    if not payments and not turns:
        return jsonify({"status": "ignored"}), 200
    return jsonify({"ok": True, "payments": payments, "turns": turns})


def _forward_authorized(secret: str, header: str) -> bool:
    token = header[7:] if header.startswith("Bearer ") else ""
    if not secret or not token or len(token) != len(secret):
        return False
    return hmac.compare_digest(token, secret)


def _meta_signature(secret: str, raw: bytes, header: str) -> bool:
    """Fail closed. Meta sends X-Hub-Signature-256 as sha256=<hex hmac of the raw body>."""
    if not secret or not header.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[len("sha256="):], digest)


def _store(app: Flask):
    store = app.extensions["pay_store"]
    if store is None:
        raise PaymentError("store_unavailable", "Firestore is not configured for the payments bot", 503)
    return store


def _bearer() -> None:
    settings = config.load_settings()
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.startswith("Bearer ") else ""
    if not settings.api_secret or not token or not hmac.compare_digest(token, settings.api_secret):
        raise PaymentError("unauthorized", "bearer token rejected", 401)


def _now():
    return datetime.now(IST)


def _messages(payload: dict) -> list[dict]:
    found = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            contacts = value.get("contacts") or [{}]
            push_name = ""
            if contacts:
                push_name = ((contacts[0].get("profile") or {}).get("name") or "")
            for message in value.get("messages") or []:
                kind = message.get("type")
                text = ""
                button_id = ""
                if kind == "text":
                    text = (message.get("text") or {}).get("body") or ""
                elif kind == "interactive":
                    reply = (message.get("interactive") or {}).get("button_reply") or {}
                    button_id = reply.get("id") or ""
                    text = reply.get("title") or ""
                elif kind == "button":
                    button = message.get("button") or {}
                    button_id = button.get("payload") or ""
                    text = button.get("text") or ""
                else:
                    continue
                found.append({
                    "phone": message.get("from") or "",
                    "text": text,
                    "button_id": button_id,
                    "wa_message_id": message.get("id") or "",
                    "push_name": push_name,
                })
    return found


app = create_app()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app.run(host="0.0.0.0", port=config.PAY_PORT, debug=False)
