"""Invoice, reminder, and gateway-event operations.

Customer-facing template sends happen here, not inside the sales graph.
Session replies live in payment_agent.agent.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timedelta

from payment_agent.gateways import GatewayError, mint_razorpay_link
from payment_agent.money import MoneyError, require_paise
from payment_agent.phone import PhoneError, mask, to_e164
from payment_agent.schedule_plan import REMINDER_KEYS, plan_reminders
from payment_agent.store import StoreError
from payment_agent.templates import PG_DEEP, TemplateError, match_prefix, template_message
from payment_agent.timeutil import (
    TimeError,
    in_window,
    next_send_time,
    parse_when,
    to_utc_iso,
)

log = logging.getLogger(__name__)

_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_WA_REF = re.compile(r"^[A-Za-z0-9._-]{1,35}$")


class PaymentError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def create_invoice(store, body: dict, *, now: datetime, settings, poster=None) -> dict:
    if not isinstance(body, dict):
        raise PaymentError("bad_json", "body must be an object")
    external_ref = str(body.get("external_ref") or "").strip()
    if not _REF.match(external_ref):
        raise PaymentError("bad_external_ref", "external_ref must be 1–64 letters, numbers, . _ : -")
    existing = _invoice_by_ref(store, external_ref)
    if existing:
        return {"invoice": existing, "created": False, "schedules": _schedules(store, existing["invoice_id"])}

    try:
        phone = to_e164(str(body.get("phone") or ""))
    except PhoneError as exc:
        raise PaymentError("bad_phone", str(exc)) from exc

    try:
        amount = require_paise(body.get("amount_paise"), "amount_paise")
        tax = require_paise(body.get("tax_paise", 0), "tax_paise", allow_zero=True)
    except MoneyError as exc:
        raise PaymentError("bad_amount", str(exc)) from exc
    if tax > amount:
        raise PaymentError("bad_amount", "tax_paise cannot exceed amount_paise")
    subtotal = amount - tax

    description = " ".join(str(body.get("description") or "").split())[:200]
    if not description:
        raise PaymentError("bad_description", "description is required")
    try:
        due = parse_when(str(body.get("due_at") or ""))
    except TimeError as exc:
        raise PaymentError("bad_due_at", str(exc)) from exc

    link = str(body.get("payment_link") or "").strip()
    configuration = str(body.get("configuration_name") or "").strip()
    pg = str(body.get("pg") or "").strip().lower()
    invoice_id = str(uuid.uuid4())

    if body.get("mint_link") and not link:
        if pg and pg != "razorpay":
            raise PaymentError("bad_pg", "mint_link only supports razorpay")
        pg = "razorpay"
        try:
            minted = mint_razorpay_link(
                settings,
                amount_paise=amount,
                description=description,
                phone=phone,
                name=str(body.get("display_name") or "Customer"),
                invoice_id=invoice_id,
                external_ref=external_ref,
                expire_by=int((due + timedelta(days=settings.link_expire_days)).timestamp()),
                poster=poster,
            )
        except GatewayError as exc:
            status = 503 if exc.code == "razorpay_unset" else 502
            raise PaymentError(exc.code, exc.message, status) from exc
        link = minted["payment_link"]
        pg_link_id = minted["pg_link_id"]
    else:
        pg_link_id = str(body.get("pg_link_id") or "")

    prefix_match = match_prefix(link) if link else None
    if link and prefix_match is None and str(body.get("mode") or "epl") == "epl" and not configuration:
        raise PaymentError(
            "link_prefix",
            "EPL needs a direct Razorpay, PayU, or Cashfree link. Wrapped or redirected links will not render.",
        )
    if prefix_match and prefix_match[0] and pg and pg != prefix_match[0]:
        raise PaymentError("bad_pg", f"pg {pg} does not match the payment link")
    if prefix_match and not pg:
        pg = prefix_match[0]
    if prefix_match and prefix_match[1] != settings.epl_prefix and _wants_epl(body, configuration):
        raise PaymentError(
            "link_prefix",
            f"set PAY_EPL_URL_PREFIX to {prefix_match[1]} so the template matches this link",
        )

    mode = _mode(body, prefix_match, configuration, pg, link, settings)
    if mode in {"order_details", "both"}:
        _require_importer(settings)
    if mode in {"epl", "both"} and not pg_link_id:
        raise PaymentError(
            "pg_link_id_required",
            "epl needs pg_link_id so a paid callback can find this bill",
        )

    lines = _lines(body.get("lines"), description, subtotal, invoice_id)
    reference = _unique_reference(store, external_ref)
    now_iso = to_utc_iso(now)
    customer = store.ensure_customer(phone, " ".join(str(body.get("display_name") or "").split())[:80], now_iso)
    if int(customer.get("opted_out") or 0):
        raise PaymentError("opted_out", "this number has stopped reminders; they can reply START", 409)

    invoice = {
        "invoice_id": invoice_id,
        "customer_id": customer["customer_id"],
        "external_ref": external_ref,
        "reference_id": reference,
        "wa_reference_id": "",
        "order_details_sends": 0,
        "currency": "INR",
        "amount_paise": amount,
        "subtotal_paise": subtotal,
        "tax_paise": tax,
        "description": description,
        "due_at": to_utc_iso(due),
        "status": "open",
        "mode": mode,
        "pg": pg,
        "payment_link": link,
        "link_prefix": prefix_match[1] if prefix_match else "",
        "link_suffix": prefix_match[2] if prefix_match else "",
        "pg_link_id": pg_link_id,
        "pg_payment_id": "",
        "configuration_name": configuration,
        "goods_type": "digital-goods",
        "created_at": now_iso,
        "updated_at": now_iso,
        "paid_at": "",
    }
    slots = plan_reminders(
        invoice, now=now, phone=phone, hour=settings.reminder_hour,
        quiet_start=settings.quiet_start, quiet_end=settings.quiet_end,
        jitter=settings.jitter_seconds,
    )
    schedules = [
        _schedule_row(invoice_id, key, when, now_iso)
        for key, when in slots
        if settings.template_names.get(key)
    ]
    if not schedules:
        raise PaymentError("no_template", "every template name for this mode is blank")
    event = _event(invoice_id, "api", "invoice_created", amount, f"create:{external_ref}", now_iso)
    created = store.create_bundle(customer, invoice, lines, schedules, event, {
        "reference_id": reference,
        "invoice_id": invoice_id,
    })
    if created == "duplicate_reference":
        raise PaymentError("reference_taken", "reference_id is already in use", 409)
    if created != "created":
        winner = _invoice_by_ref(store, external_ref)
        return {"invoice": winner, "created": False, "schedules": _schedules(store, winner["invoice_id"])}
    log.info("invoice created ref=%s id=%s mode=%s", external_ref, invoice_id, mode)
    return {"invoice": invoice, "created": True, "schedules": schedules}


def apply_event(store, parsed: dict, *, now: datetime, settings, source: str) -> dict:
    invoice = _resolve_invoice(store, parsed)
    if invoice is None:
        return {"matched": False}
    now_iso = to_utc_iso(now)
    kind = parsed["kind"]
    dedupe = str(parsed.get("dedupe_key") or "")
    # A refund that arrives before payment must stay replayable.
    if kind == "refunded" and invoice["status"] not in {"paid", "partially_refunded"}:
        return {
            "matched": True,
            "invoice_id": invoice["invoice_id"],
            "status": invoice["status"],
            "refund_waiting": True,
        }
    applied_key = f"{dedupe}:applied" if dedupe else ""
    if applied_key and _event_exists(store, applied_key):
        return {"matched": True, "duplicate": True, "invoice_id": invoice["invoice_id"]}
    if dedupe and kind != "refunded":
        store.append_event(_event(
            invoice["invoice_id"], source, kind, parsed.get("amount_paise"),
            dedupe, now_iso, extra={"event": parsed.get("event") or ""},
        ))
    if kind == "paid":
        result = _mark_paid(store, invoice, parsed, now, settings, now_iso)
    elif kind == "failed":
        result = _mark_failed(store, invoice, parsed, now, settings, now_iso)
    elif kind == "expired":
        result = _mark_expired(store, invoice, now_iso)
    elif kind == "refunded":
        amount = parsed.get("refund_amount_paise")
        if not isinstance(amount, int) or isinstance(amount, bool):
            amount = parsed.get("amount_paise")
        result = record_refund(store, {
            "invoice_id": invoice["invoice_id"],
            "amount_paise": amount if isinstance(amount, int) and not isinstance(amount, bool) else invoice["amount_paise"],
            "pg_refund_id": parsed.get("pg_refund_id") or "",
            "reason": "gateway",
        }, now=now, settings=settings, execute=False, dedupe_key=dedupe)
    else:
        result = {"matched": True, "invoice_id": invoice["invoice_id"], "ignored": kind}
    if applied_key:
        store.append_event(_event(
            invoice["invoice_id"], source, f"{kind}_applied", parsed.get("amount_paise"),
            applied_key, now_iso,
        ))
    return result


def record_refund(store, body: dict, *, now: datetime, settings, execute: bool = False,
                  dedupe_key: str = "", poster=None) -> dict:
    invoice = store.get("pay_invoices", str(body.get("invoice_id") or ""))
    if invoice is None:
        raise PaymentError("not_found", "invoice not found", 404)
    try:
        amount = require_paise(body.get("amount_paise"), "amount_paise")
    except MoneyError as exc:
        raise PaymentError("bad_amount", str(exc)) from exc
    now_iso = to_utc_iso(now)
    pg_refund_id = str(body.get("pg_refund_id") or "")
    prior = _refund_by_pg(store, invoice["invoice_id"], pg_refund_id)
    if prior:
        _finish_refund(store, invoice, now, settings, now_iso)
        fresh = store.get("pay_invoices", invoice["invoice_id"]) or invoice
        return {
            "refund_id": prior["refund_id"],
            "status": fresh["status"],
            "invoice_id": invoice["invoice_id"],
            "duplicate": True,
        }
    if invoice["status"] not in {"paid", "partially_refunded"}:
        raise PaymentError("not_paid", "refunds are recorded only after the invoice is paid", 409)
    if execute:
        pg_refund_id = _execute_razorpay_refund(settings, invoice, amount, poster) or pg_refund_id
        prior = _refund_by_pg(store, invoice["invoice_id"], pg_refund_id)
        if prior:
            _finish_refund(store, invoice, now, settings, now_iso)
            fresh = store.get("pay_invoices", invoice["invoice_id"]) or invoice
            return {
                "refund_id": prior["refund_id"],
                "status": fresh["status"],
                "invoice_id": invoice["invoice_id"],
                "duplicate": True,
            }
    already = sum(int(row["amount_paise"]) for row in store.find("pay_refunds", invoice_id=invoice["invoice_id"]))
    if already + amount > int(invoice["amount_paise"]):
        raise PaymentError("bad_amount", "refund exceeds the amount still held")
    refund_id = str(uuid.uuid4())
    store.insert("pay_refunds", {
        "refund_id": refund_id,
        "invoice_id": invoice["invoice_id"],
        "amount_paise": amount,
        "status": "processed",
        "pg_refund_id": pg_refund_id,
        "reason": str(body.get("reason") or "")[:200],
        "created_at": now_iso,
        "processed_at": now_iso,
    })
    store.append_event(_event(
        invoice["invoice_id"], "api", "refund", amount, dedupe_key or f"refund:{refund_id}", now_iso,
    ))
    fresh = _finish_refund(store, invoice, now, settings, now_iso)
    return {"refund_id": refund_id, "status": fresh["status"], "invoice_id": invoice["invoice_id"]}


def run_due(store, sender, *, now: datetime, settings) -> dict:
    now_iso = to_utc_iso(now)
    stale_before = to_utc_iso(now - timedelta(seconds=settings.stale_claim_seconds))
    for row in store.stale_sending(stale_before, settings.send_batch):
        store.update("pay_schedules", row["schedule_id"], {"status": "pending", "last_error": "stale_claim"})
    due = store.due_schedules(now_iso, settings.send_batch)
    if not settings.send_enabled or not settings.wa_token or not settings.wa_phone_id:
        reason = "send_disabled" if not settings.send_enabled else "whatsapp_unset"
        return {"delivered": 0, "failed": 0, "skipped": reason, "due": len(due)}
    delivered = 0
    failed = 0
    for row in due:
        if not store.claim_schedule(row["schedule_id"], now_iso):
            continue
        ok = _deliver_schedule(store, sender, row, now, settings, now_iso)
        if ok:
            delivered += 1
        else:
            failed += 1
    return {"delivered": delivered, "failed": failed, "due": len(due)}


def send_template_now(store, sender, invoice: dict, template_key: str, *, now: datetime,
                      settings, deliver: bool) -> dict:
    """Used by the agent when the customer asks for the pay message again."""
    customer = store.get("pay_customers", invoice["customer_id"])
    lines = store.find("pay_invoice_lines", invoice_id=invoice["invoice_id"])
    reference = _allocate_reference(store, invoice) if template_key == "order_details" else None
    prepared = template_message(
        template_key, invoice, customer, lines, settings, reference=reference,
    )
    if not deliver:
        return {"ok": False, "delivered": False, "name": prepared["name"], "template_key": template_key}
    result = sender.send_template(customer["phone_e164"], prepared["name"], prepared["lang"], prepared["components"])
    if result.get("ok") and template_key == "order_details":
        _note_order_send(store, invoice, prepared["components"], to_utc_iso(now))
    return {
        "ok": bool(result.get("ok")),
        "delivered": bool(result.get("ok")),
        "name": prepared["name"],
        "template_key": template_key,
        "wa_message_id": result.get("id") or "",
    }


def _deliver_schedule(store, sender, row: dict, now: datetime, settings, now_iso: str) -> bool:
    schedule_id = row["schedule_id"]
    invoice = store.get("pay_invoices", row["invoice_id"])
    if invoice is None:
        store.update("pay_schedules", schedule_id, {"status": "failed", "last_error": "invoice_missing"})
        return False
    key = row["template_key"]
    if key == "order_status" and str(schedule_id).endswith(":paid") and invoice.get("status") == "refunded":
        store.update("pay_schedules", schedule_id, {"status": "skipped", "last_error": "replaced_by_refund"})
        return False
    if key in REMINDER_KEYS and invoice["status"] != "open":
        store.update("pay_schedules", schedule_id, {"status": "skipped", "last_error": invoice["status"]})
        return False
    customer = store.get("pay_customers", invoice["customer_id"])
    if customer is None:
        store.update("pay_schedules", schedule_id, {"status": "failed", "last_error": "customer_missing"})
        return False
    if int(customer.get("opted_out") or 0) and key in REMINDER_KEYS | {"failed", "failed_notice"}:
        store.update("pay_schedules", schedule_id, {"status": "skipped_opt_out"})
        return False
    if not in_window(now, settings.quiet_start, settings.quiet_end):
        deferred = next_send_time(
            now, customer["phone_e164"], start=settings.quiet_start,
            end=settings.quiet_end, jitter=settings.jitter_seconds,
        )
        store.update("pay_schedules", schedule_id, {
            "status": "pending",
            "scheduled_for": to_utc_iso(deferred),
            "last_error": "quiet_hours",
        })
        return False
    lines = store.find("pay_invoice_lines", invoice_id=invoice["invoice_id"])
    try:
        notice = int(row.get("notice_amount_paise") or 0) or None
        reference = _allocate_reference(store, invoice) if key == "order_details" else None
        prepared = template_message(
            key, invoice, customer, lines, settings,
            notice_amount_paise=notice, reference=reference,
        )
    except TemplateError as exc:
        store.update("pay_schedules", schedule_id, {"status": "failed", "last_error": exc.code})
        log.warning("template %s failed for %s: %s", key, invoice["invoice_id"], exc.code)
        return False
    result = sender.send_template(
        customer["phone_e164"], prepared["name"], prepared["lang"], prepared["components"],
    )
    if result.get("ok"):
        store.update("pay_schedules", schedule_id, {
            "status": "sent",
            "sent_at": now_iso,
            "wa_message_id": result.get("id") or "",
            "components_json": json.dumps(prepared["components"])[:8000],
            "last_error": "",
        })
        if key == "order_details":
            _note_order_send(store, invoice, prepared["components"], now_iso)
        log.info("sent %s invoice=%s phone=%s", key, invoice["invoice_id"], mask(customer["phone_e164"]))
        return True
    attempt = int(row.get("attempt_count") or 0) + 1
    if result.get("transient") and attempt < settings.max_attempts:
        retry_at = next_send_time(
            now + timedelta(minutes=settings.retry_minutes), customer["phone_e164"],
            start=settings.quiet_start, end=settings.quiet_end, jitter=settings.jitter_seconds,
        )
        store.update("pay_schedules", schedule_id, {
            "status": "pending",
            "attempt_count": attempt,
            "scheduled_for": to_utc_iso(retry_at),
            "last_error": "transient",
        })
    else:
        store.update("pay_schedules", schedule_id, {
            "status": "failed",
            "attempt_count": attempt,
            "last_error": str(result.get("error") or "send_failed")[:300],
        })
    return False


def _mark_paid(store, invoice, parsed, now, settings, now_iso: str) -> dict:
    amount = parsed.get("amount_paise")
    matches = isinstance(amount, int) and not isinstance(amount, bool) and amount == int(invoice["amount_paise"])
    if not matches:
        log.warning("amount mismatch invoice=%s", invoice["invoice_id"])
        return {
            "matched": True,
            "invoice_id": invoice["invoice_id"],
            "status": invoice["status"],
            "amount_mismatch": True,
        }
    fields = {"status": "paid", "paid_at": now_iso, "updated_at": now_iso}
    if parsed.get("pg_payment_id"):
        fields["pg_payment_id"] = parsed["pg_payment_id"]
    if parsed.get("pg_link_id"):
        fields["pg_link_id"] = parsed["pg_link_id"]
    if parsed.get("reference_id"):
        fields["wa_reference_id"] = str(parsed["reference_id"])[:35]
    # A dispute only stops reminders. The link can still be paid.
    # Refunded and expired bills stay where they are.
    updated = store.transition(
        "pay_invoices", invoice["invoice_id"], "status", {"open", "disputed"}, fields,
    )
    fresh = updated or store.get("pay_invoices", invoice["invoice_id"]) or invoice
    if fresh.get("status") != "paid":
        return {
            "matched": True,
            "invoice_id": invoice["invoice_id"],
            "status": fresh.get("status"),
            "ignored": True,
        }
    _cancel_pending(store, invoice["invoice_id"])
    _enqueue_named(store, fresh, "order_status", now, settings, now_iso, notice_id="paid")
    _enqueue_named(store, fresh, "received", now, settings, now_iso)
    return {
        "matched": True,
        "invoice_id": invoice["invoice_id"],
        "status": "paid",
        "already_settled": updated is None,
    }


def _mark_failed(store, invoice, parsed, now, settings, now_iso: str) -> dict:
    if invoice.get("status") != "open":
        return {
            "matched": True,
            "invoice_id": invoice["invoice_id"],
            "status": invoice["status"],
            "ignored": True,
        }
    fields = {"updated_at": now_iso}
    if parsed.get("pg_payment_id") and not invoice.get("pg_payment_id"):
        fields["pg_payment_id"] = parsed["pg_payment_id"]
    if parsed.get("pg_link_id") and not invoice.get("pg_link_id"):
        fields["pg_link_id"] = parsed["pg_link_id"]
    if len(fields) > 1:
        store.update("pay_invoices", invoice["invoice_id"], fields)
    _enqueue_named(store, invoice, _failed_key(invoice), now, settings, now_iso)
    return {"matched": True, "invoice_id": invoice["invoice_id"], "status": "open"}


def _mark_expired(store, invoice, now_iso: str) -> dict:
    updated = store.transition(
        "pay_invoices", invoice["invoice_id"], "status", {"open"},
        {"status": "expired", "updated_at": now_iso},
    )
    if updated is None:
        fresh = store.get("pay_invoices", invoice["invoice_id"]) or invoice
        return {
            "matched": True,
            "invoice_id": invoice["invoice_id"],
            "status": fresh.get("status"),
            "ignored": True,
        }
    _cancel_pending(store, invoice["invoice_id"])
    return {"matched": True, "invoice_id": invoice["invoice_id"], "status": "expired"}


def _enqueue_named(store, invoice, key: str, now, settings, now_iso: str,
                   notice_amount_paise: int = 0, notice_id: str = "") -> None:
    if not settings.template_names.get(key):
        return
    schedule_id = _event_schedule_id(invoice["invoice_id"], key, notice_id)
    if store.get("pay_schedules", schedule_id):
        return
    customer = store.get("pay_customers", invoice["customer_id"])
    phone = customer["phone_e164"] if customer else ""
    when = next_send_time(
        now, phone, start=settings.quiet_start, end=settings.quiet_end, jitter=settings.jitter_seconds,
    )
    row = _schedule_row(invoice["invoice_id"], key, to_utc_iso(when), now_iso)
    row["schedule_id"] = schedule_id
    row["notice_amount_paise"] = int(notice_amount_paise or 0)
    try:
        store.insert("pay_schedules", row)
    except StoreError:
        return


def _failed_key(invoice: dict) -> str:
    if invoice.get("link_suffix"):
        return "failed"
    return "failed_notice"


def _drop_unsent_paid_status(store, invoice_id: str) -> None:
    """A paid-status row still waiting would also read the refund and send it twice."""
    schedule_id = _event_schedule_id(invoice_id, "order_status", "paid")
    row = store.get("pay_schedules", schedule_id)
    if row and row.get("status") == "pending":
        store.update("pay_schedules", schedule_id, {
            "status": "cancelled",
            "last_error": "replaced_by_refund",
        })


def _cancel_pending(store, invoice_id: str) -> None:
    for row in store.find("pay_schedules", invoice_id=invoice_id):
        if row.get("status") == "pending" and row.get("template_key") in REMINDER_KEYS:
            store.update("pay_schedules", row["schedule_id"], {"status": "cancelled"})


def _event_schedule_id(invoice_id: str, key: str, notice_id: str = "") -> str:
    raw = f"{invoice_id}:{key}:{notice_id}" if notice_id else f"{invoice_id}:{key}"
    return raw[:80]


def _event_exists(store, dedupe_key: str) -> bool:
    return bool(store.find("pay_events", dedupe_key=dedupe_key))


def _refund_by_pg(store, invoice_id: str, pg_refund_id: str) -> dict | None:
    if not pg_refund_id:
        return None
    for row in store.find("pay_refunds", invoice_id=invoice_id):
        if row.get("pg_refund_id") == pg_refund_id:
            return row
    return None


def _finish_refund(store, invoice, now, settings, now_iso: str) -> dict:
    rows = store.find("pay_refunds", invoice_id=invoice["invoice_id"])
    total = sum(int(row["amount_paise"]) for row in rows)
    full = total >= int(invoice["amount_paise"])
    status = "refunded" if full else "partially_refunded"
    updated = store.transition(
        "pay_invoices", invoice["invoice_id"], "status",
        {"paid", "partially_refunded"},
        {"status": status, "updated_at": now_iso},
    )
    fresh = updated or store.get("pay_invoices", invoice["invoice_id"]) or invoice
    if full:
        _cancel_pending(store, invoice["invoice_id"])
    for row in rows:
        _enqueue_named(
            store, fresh, "refund", now, settings, now_iso,
            notice_amount_paise=int(row["amount_paise"]),
            notice_id=str(row.get("pg_refund_id") or row["refund_id"]),
        )
    if full:
        _drop_unsent_paid_status(store, invoice["invoice_id"])
        _enqueue_named(store, fresh, "order_status", now, settings, now_iso, notice_id="refunded")
    return fresh


def _execute_razorpay_refund(settings, invoice, amount: int, poster) -> str:
    payment_id = invoice.get("pg_payment_id") or ""
    if not payment_id:
        raise PaymentError("razorpay_unset", "invoice has no pg_payment_id to refund", 409)
    if (invoice.get("pg") or "") != "razorpay":
        raise PaymentError("bad_pg", "execute is implemented for Razorpay only", 400)
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise PaymentError("razorpay_unset", "Razorpay keys are not set", 503)
    from payment_agent.gateways import _post_json

    send = poster or _post_json
    result = send(
        f"https://api.razorpay.com/v1/payments/{payment_id}/refund",
        (settings.razorpay_key_id, settings.razorpay_key_secret),
        {"amount": amount},
    )
    if not result.get("ok"):
        raise PaymentError("razorpay_rejected", f"Razorpay refund failed with status {result.get('status')}", 502)
    return str((result.get("data") or {}).get("id") or "")


def _note_order_send(store, invoice, components, now_iso: str) -> None:
    reference = ""
    for component in components:
        if component.get("sub_type") != "order_details":
            continue
        action = (((component.get("parameters") or [{}])[0].get("action") or {}).get("order_details") or {})
        reference = action.get("reference_id") or ""
    if reference:
        existing = store.get("pay_order_refs", reference)
        if existing is None:
            try:
                store.insert("pay_order_refs", {
                    "reference_id": reference,
                    "invoice_id": invoice["invoice_id"],
                })
            except StoreError:
                pass
    fresh = store.get("pay_invoices", invoice["invoice_id"]) or invoice
    store.update("pay_invoices", invoice["invoice_id"], {
        "wa_reference_id": reference,
        "order_details_sends": int(fresh.get("order_details_sends") or 0) + 1,
        "updated_at": now_iso,
    })


def _wants_epl(body: dict, configuration: str) -> bool:
    requested = str(body.get("mode") or "").strip().lower()
    if requested == "order_details":
        return False
    if requested in {"epl", "both"}:
        return True
    return not configuration


def _mode(body, prefix_match, configuration, pg, link, settings) -> str:
    requested = str(body.get("mode") or "").strip().lower()
    epl_ok = bool(prefix_match) and prefix_match[1] == settings.epl_prefix
    gateway_ok = bool(configuration) and pg in PG_DEEP
    https_ok = link.startswith("https://")
    if requested and requested not in {"epl", "order_details", "both"}:
        raise PaymentError("bad_mode", "mode must be epl, order_details, or both")
    if not requested:
        if epl_ok and gateway_ok:
            return "both"
        if gateway_ok and not link:
            return "order_details"
        if epl_ok:
            return "epl"
        if https_ok or gateway_ok:
            return "order_details"
        raise PaymentError("no_payment_rail", "provide a payment_link or a payment configuration_name")
    if requested == "epl" and not epl_ok:
        raise PaymentError("link_prefix", "epl mode needs a direct link whose prefix equals PAY_EPL_URL_PREFIX")
    if requested == "both" and not epl_ok:
        raise PaymentError("link_prefix", "both mode needs a direct link whose prefix equals PAY_EPL_URL_PREFIX")
    if requested == "order_details" and not (gateway_ok or https_ok):
        raise PaymentError("no_payment_rail", "order_details needs a configuration_name or an https link")
    if gateway_ok is False and configuration and pg not in PG_DEEP:
        raise PaymentError("bad_pg", "configuration_name is only used with razorpay, payu, billdesk, or zaakpay")
    return requested


def _require_importer(settings) -> None:
    missing = [
        name for name, value in (
            ("PAY_IMPORTER_NAME", settings.importer_name),
            ("PAY_IMPORTER_ADDRESS", settings.importer_address),
            ("PAY_IMPORTER_CITY", settings.importer_city),
            ("PAY_IMPORTER_POSTAL", settings.importer_postal),
        ) if not str(value or "").strip()
    ]
    if missing:
        raise PaymentError("importer_unset", "order details needs " + ", ".join(missing))


def _lines(raw, description: str, subtotal: int, invoice_id: str) -> list[dict]:
    if not raw:
        return [_line(invoice_id, 1, description[:60], "rent", 1, subtotal)]
    if not isinstance(raw, list) or len(raw) > 20:
        raise PaymentError("bad_lines", "lines must be a list of at most 20")
    lines = []
    total = 0
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise PaymentError("bad_lines", "each line must be an object")
        name = " ".join(str(item.get("name") or "").split())[:60]
        if not name:
            raise PaymentError("bad_lines", "each line needs a name")
        try:
            qty = require_paise(item.get("qty", 1), "qty")
            unit = require_paise(item.get("unit_amount_paise"), "unit_amount_paise")
        except MoneyError as exc:
            raise PaymentError("bad_amount", str(exc)) from exc
        if qty > 99:
            raise PaymentError("bad_lines", "qty must be 1–99")
        total += qty * unit
        lines.append(_line(invoice_id, index, name, str(item.get("retailer_id") or "rent")[:40], qty, unit))
    if total != subtotal:
        raise PaymentError("bad_amount", "line totals must equal amount_paise - tax_paise")
    return lines


def _line(invoice_id: str, number: int, name: str, retailer: str, qty: int, unit: int) -> dict:
    return {
        "line_id": str(uuid.uuid4()),
        "invoice_id": invoice_id,
        "line_no": number,
        "name": name,
        "retailer_id": retailer,
        "qty": qty,
        "unit_amount_paise": unit,
    }


def _reference_taken(store, candidate: str, invoice_id: str = "") -> bool:
    mapped = store.get("pay_order_refs", candidate)
    if mapped and mapped.get("invoice_id") != invoice_id:
        return True
    return any(
        row.get("invoice_id") != invoice_id
        for row in store.find("pay_invoices", reference_id=candidate)
    )


def _unique_reference(store, external_ref: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]", "", external_ref)[:35]
    if not base:
        base = uuid.uuid4().hex[:32]
    candidate = base
    for number in range(2, 12):
        if _WA_REF.match(candidate) and not _reference_taken(store, candidate):
            return candidate
        suffix = f"-{number}"
        candidate = base[: 35 - len(suffix)] + suffix
    return uuid.uuid4().hex[:32]


def _allocate_reference(store, invoice: dict) -> str:
    base = str(invoice.get("reference_id") or "")
    number = int(invoice.get("order_details_sends") or 0) + 1
    for _ in range(20):
        if number == 1:
            candidate = base
        else:
            suffix = f"-{number}"
            candidate = base[: 35 - len(suffix)] + suffix
        if _WA_REF.match(candidate) and not _reference_taken(store, candidate, invoice["invoice_id"]):
            return candidate
        number += 1
    return uuid.uuid4().hex[:32]


def _schedule_row(invoice_id: str, key: str, when: str, now_iso: str) -> dict:
    return {
        "schedule_id": str(uuid.uuid4()),
        "invoice_id": invoice_id,
        "template_key": key,
        "scheduled_for": when,
        "status": "pending",
        "attempt_count": 0,
        "claimed_at": "",
        "sent_at": "",
        "wa_message_id": "",
        "last_error": "",
        "components_json": "",
        "notice_amount_paise": 0,
        "created_at": now_iso,
    }


def _event(invoice_id: str, source: str, event_type: str, amount, dedupe_key: str,
           now_iso: str, extra: dict | None = None) -> dict:
    payload = {"kind": event_type}
    if extra:
        payload.update(extra)
    return {
        "event_id": str(uuid.uuid4()),
        "invoice_id": invoice_id,
        "source": source,
        "event_type": event_type,
        "amount_paise": amount if isinstance(amount, int) else None,
        "dedupe_key": dedupe_key,
        "payload_json": json.dumps(payload),
        "created_at": now_iso,
    }


def _invoice_by_ref(store, external_ref: str) -> dict | None:
    ref = store.get("pay_invoice_refs", external_ref)
    if not ref:
        found = store.find("pay_invoices", external_ref=external_ref)
        return found[0] if found else None
    return store.get("pay_invoices", ref["invoice_id"])


def _schedules(store, invoice_id: str) -> list[dict]:
    return store.find("pay_schedules", invoice_id=invoice_id)


def _resolve_invoice(store, parsed: dict) -> dict | None:
    invoice_id = parsed.get("invoice_id") or ""
    if invoice_id:
        found = store.get("pay_invoices", invoice_id)
        if found:
            return found
    if parsed.get("reference_id"):
        mapped = store.get("pay_order_refs", parsed["reference_id"])
        if mapped:
            found = store.get("pay_invoices", mapped["invoice_id"])
            if found:
                return found
        found = store.find("pay_invoices", reference_id=parsed["reference_id"])
        if not found:
            found = store.find("pay_invoices", wa_reference_id=parsed["reference_id"])
        if found:
            return found[0]
    if parsed.get("pg_payment_id"):
        found = store.find("pay_invoices", pg_payment_id=parsed["pg_payment_id"])
        if found:
            return found[0]
    if parsed.get("pg_link_id"):
        found = store.find("pay_invoices", pg_link_id=parsed["pg_link_id"])
        if found:
            return found[0]
    if parsed.get("payment_link"):
        found = store.find("pay_invoices", payment_link=parsed["payment_link"])
        if found:
            return found[0]
    if parsed.get("external_ref"):
        return _invoice_by_ref(store, parsed["external_ref"])
    return None


def open_invoices(store, customer_id: str) -> list[dict]:
    return [row for row in store.find("pay_invoices", customer_id=customer_id) if row.get("status") == "open"]


def customer_by_phone(store, phone: str) -> dict | None:
    found = store.find("pay_customers", phone_e164=phone)
    return found[0] if found else None
