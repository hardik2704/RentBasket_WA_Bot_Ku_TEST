"""Execute a tool call. This is the only place session replies are phrased."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from payment_agent.agent import copy
from payment_agent.agent.policy import DeterministicPolicy, LlmPolicy, Observation, ToolCall
from payment_agent.complaints import notify as notify_complaint
from payment_agent.phone import mask, to_e164
from payment_agent.schedule_plan import REMINDER_KEYS, pay_template_for
from payment_agent.service import (
    open_invoices,
    send_template_now,
)
from payment_agent.templates import TemplateError
from payment_agent.timeutil import IST, next_send_time, to_utc_iso

log = logging.getLogger(__name__)


def run_turn(store, inbound: dict, *, now: datetime, settings, sender=None,
             deliver_session: bool | None = None, deliver_templates: bool | None = None,
             complete=None) -> dict:
    if deliver_session is None:
        deliver_session = bool(settings.session_enabled)
    if deliver_templates is None:
        deliver_templates = bool(settings.send_enabled)
    phone = to_e164(str(inbound.get("phone") or ""))
    now_iso = to_utc_iso(now)
    if inbound.get("wa_message_id"):
        fresh = store.append_event({
            "event_id": str(uuid.uuid4()),
            "invoice_id": "",
            "source": "whatsapp",
            "event_type": "inbound",
            "amount_paise": None,
            "dedupe_key": "wa-in:" + str(inbound["wa_message_id"]),
            "payload_json": "{}",
            "created_at": now_iso,
        })
        if not fresh:
            return {"duplicate": True, "messages": [], "delivered": False}

    customer = store.ensure_customer(
        phone, " ".join(str(inbound.get("push_name") or "").split())[:80], now_iso,
    )
    external = str(inbound.get("external_customer_id") or "")[:64]
    if external and external != str(customer.get("external_customer_id") or ""):
        customer = store.update("pay_customers", customer["customer_id"], {
            "external_customer_id": external, "updated_at": now_iso,
        })
    session = _session(store, customer, now_iso)
    _message(store, session, customer, "in", "text", "", str(inbound.get("text") or "")[:1000],
             str(inbound.get("wa_message_id") or ""), "received", now_iso)

    button = str(inbound.get("button_id") or "")
    invoices = open_invoices(store, customer["customer_id"])
    if button.startswith("inv:"):
        chosen = button[4:]
        known = {row["invoice_id"] for row in invoices}
        call = ToolCall("explain_invoice", invoice_id=chosen if chosen in known else "")
    else:
        obs = Observation(
            text=str(inbound.get("text") or ""),
            button_id=button,
            invoices=invoices,
            opted_out=bool(int(customer.get("opted_out") or 0)),
        )
        call = DeterministicPolicy().decide(obs)
        if call.name == "clarify" and settings.use_llm and not obs.opted_out and obs.invoices:
            fallback = LlmPolicy(complete or _default_complete(settings)).decide(obs)
            if fallback is not None:
                call = fallback

    messages, stage = _execute(
        store, customer, invoices, call, now, settings, sender, bool(deliver_templates),
    )
    store.update("pay_sessions", session["session_id"], {"stage": stage, "updated_at": now_iso})
    delivered_any = False
    for message in messages:
        delivery = "held"
        wa_id = ""
        if deliver_session and message["kind"] in {"text", "buttons"} and sender is not None:
            if message["kind"] == "text":
                result = sender.send_text(phone, message["body"])
            else:
                result = sender.send_buttons(phone, message["body"], message["buttons"])
            delivery = "sent" if result.get("ok") else "failed"
            wa_id = result.get("id") or ""
            delivered_any = delivered_any or bool(result.get("ok"))
        elif message["kind"] == "template":
            delivery = "sent" if message.get("delivered") else "held"
            wa_id = message.get("wa_message_id") or ""
            delivered_any = delivered_any or bool(message.get("delivered"))
        _message(store, session, customer, "out", message["kind"], message.get("template_key") or "",
                 message["body"][:1000], wa_id, delivery, now_iso)
    log.info("agent tool=%s phone=%s", call.name, mask(phone))
    return {
        "duplicate": False,
        "tool": call.name,
        "invoice_id": call.invoice_id,
        "stage": stage,
        "messages": messages,
        "delivered": delivered_any,
    }


def _execute(store, customer, invoices, call: ToolCall, now, settings, sender, deliver_templates: bool):
    support = settings.support_phone
    if call.name == "stale_invoice":
        return [_text(copy.bill_closed())], "open"
    if call.name == "raise_complaint":
        return _raise_complaint(store, customer, call, now, settings)
    if call.name == "opt_out":
        store.update("pay_customers", customer["customer_id"], {"opted_out": 1, "updated_at": to_utc_iso(now)})
        _cancel_customer(store, customer["customer_id"])
        return [_text(copy.opt_out())], "opted_out"
    if call.name == "opt_in":
        store.update("pay_customers", customer["customer_id"], {"opted_out": 0, "updated_at": to_utc_iso(now)})
        _revive(store, customer, invoices, now, settings)
        return [_text(copy.opt_in())], "open"
    if int(customer.get("opted_out") or 0):
        return [_text(copy.reminders_off())], "opted_out"
    if call.name == "no_open_invoice" or not invoices and call.name != "hand_to_human":
        return [_text(copy.no_invoice(support))], "open"
    if call.name == "hand_to_human" and not call.invoice_id and len(invoices) != 1:
        _cancel_customer(store, customer["customer_id"])
        return [_text(copy.human(support))], "handed_off"

    invoice = _pick(invoices, call.invoice_id)
    if invoice is None and call.name in {
        "explain_invoice", "resend_payment_template", "snooze_reminder",
        "note_customer_claims_paid", "open_dispute",
    }:
        return [_buttons(copy.which(invoices), _invoice_buttons(invoices))], "choosing"

    if call.name == "explain_invoice":
        return [_buttons(copy.explain(invoice), copy.action_buttons(invoice["invoice_id"]))], "open"
    if call.name == "note_customer_claims_paid":
        store.append_event({
            "event_id": str(uuid.uuid4()),
            "invoice_id": invoice["invoice_id"],
            "source": "agent",
            "event_type": "customer_claims_paid",
            "amount_paise": None,
            "dedupe_key": "",
            "payload_json": "{}",
            "created_at": to_utc_iso(now),
        })
        return [_text(copy.claim_paid(invoice))], "customer_claims_paid"
    if call.name == "open_dispute":
        store.update("pay_invoices", invoice["invoice_id"], {
            "status": "disputed", "updated_at": to_utc_iso(now),
        })
        _cancel_invoice(store, invoice["invoice_id"])
        return [_text(copy.dispute(invoice, support))], "disputed"
    if call.name == "hand_to_human":
        _cancel_invoice(store, invoice["invoice_id"])
        return [_text(copy.human(support))], "handed_off"
    if call.name == "snooze_reminder":
        label = _snooze(store, customer, invoice, now, settings, call.snooze_days)
        return [_text(copy.snoozed(label))], "snoozed"
    if call.name == "resend_payment_template":
        return _resend(store, sender, invoice, now, settings, deliver_templates), "open"
    only = invoices[0]["invoice_id"] if len(invoices) == 1 else ""
    return [_buttons(copy.clarify(), copy.action_buttons(only))], "open"


def _raise_complaint(store, customer, call, now, settings):
    summary = " ".join(str(call.note or "").split())[:500]
    if len(summary) < 12:
        return [_text(copy.complaint_ask())], "open"
    now_iso = to_utc_iso(now)
    external = str(customer.get("external_customer_id") or "")[:64]
    store.insert("pay_complaints", {
        "complaint_id": str(uuid.uuid4()),
        "customer_id": customer["customer_id"],
        "external_customer_id": external,
        "summary": summary,
        "status": "open",
        "created_at": now_iso,
    })
    notify_complaint(settings, customer["phone_e164"], summary, external)
    return [_text(copy.complaint_noted(settings.support_phone))], "complaint_open"


def _resend(store, sender, invoice, now, settings, deliver_templates: bool):
    key = pay_template_for(invoice["mode"])
    if key == "order_details" and not (invoice.get("configuration_name") or invoice.get("payment_link")):
        key = "due" if invoice.get("link_suffix") else ""
    if not key:
        return [_text(copy.cannot_pay(settings.support_phone))]
    try:
        result = send_template_now(
            store, sender, invoice, key, now=now, settings=settings, deliver=deliver_templates and sender is not None,
        )
    except TemplateError:
        return [_text(copy.cannot_pay(settings.support_phone))]
    body = result["name"]
    return [{
        "kind": "template",
        "body": body,
        "template_key": key,
        "delivered": result.get("delivered", False),
        "wa_message_id": result.get("wa_message_id") or "",
        "buttons": [],
    }]


def _snooze(store, customer, invoice, now, settings, days: int) -> str:
    target = next_send_time(
        now.astimezone(IST) + timedelta(days=days),
        customer["phone_e164"],
        start=settings.quiet_start,
        end=settings.quiet_end,
        jitter=settings.jitter_seconds,
    )
    # Land on the reminder hour when the request was "tomorrow", not "now plus 24h".
    target = target.replace(hour=settings.reminder_hour, minute=0, second=0, microsecond=0)
    target = next_send_time(
        target, customer["phone_e164"], start=settings.quiet_start,
        end=settings.quiet_end, jitter=settings.jitter_seconds,
    )
    when_iso = to_utc_iso(target)
    pending = [
        row for row in store.find("pay_schedules", invoice_id=invoice["invoice_id"])
        if row.get("status") == "pending" and row.get("template_key") in REMINDER_KEYS
    ]
    for row in pending:
        store.update("pay_schedules", row["schedule_id"], {"status": "cancelled"})
    store.insert("pay_schedules", {
        "schedule_id": str(uuid.uuid4()),
        "invoice_id": invoice["invoice_id"],
        "template_key": pay_template_for(invoice["mode"]),
        "scheduled_for": when_iso,
        "status": "pending",
        "attempt_count": 0,
        "claimed_at": "",
        "sent_at": "",
        "wa_message_id": "",
        "last_error": "",
        "components_json": "",
        "notice_amount_paise": 0,
        "created_at": to_utc_iso(now),
    })
    return target.astimezone(IST).strftime("%d %b %Y")


def _revive(store, customer, invoices, now, settings) -> None:
    for invoice in invoices:
        rows = store.find("pay_schedules", invoice_id=invoice["invoice_id"])
        pending = [row for row in rows if row.get("status") == "pending"]
        if pending:
            continue
        skipped = [row for row in rows if row.get("status") == "skipped_opt_out"]
        when = next_send_time(
            now, customer["phone_e164"], start=settings.quiet_start,
            end=settings.quiet_end, jitter=settings.jitter_seconds,
        )
        if skipped:
            store.update("pay_schedules", skipped[0]["schedule_id"], {
                "status": "pending",
                "scheduled_for": to_utc_iso(when),
            })
        else:
            store.insert("pay_schedules", {
                "schedule_id": str(uuid.uuid4()),
                "invoice_id": invoice["invoice_id"],
                "template_key": pay_template_for(invoice["mode"]),
                "scheduled_for": to_utc_iso(when),
                "status": "pending",
                "attempt_count": 0,
                "claimed_at": "",
                "sent_at": "",
                "wa_message_id": "",
                "last_error": "",
                "components_json": "",
                "created_at": to_utc_iso(now),
            })


def _cancel_customer(store, customer_id: str) -> None:
    for invoice in open_invoices(store, customer_id):
        _cancel_invoice(store, invoice["invoice_id"])


def _cancel_invoice(store, invoice_id: str) -> None:
    for row in store.find("pay_schedules", invoice_id=invoice_id):
        if row.get("status") == "pending" and row.get("template_key") in REMINDER_KEYS:
            store.update("pay_schedules", row["schedule_id"], {"status": "cancelled"})


def _pick(invoices: list[dict], invoice_id: str) -> dict | None:
    if invoice_id:
        for row in invoices:
            if row["invoice_id"] == invoice_id:
                return row
        return None
    if len(invoices) == 1:
        return invoices[0]
    return None


def _invoice_buttons(invoices: list[dict]) -> list[dict]:
    buttons = []
    for row in invoices[:3]:
        buttons.append({"id": "inv:" + row["invoice_id"], "title": row["external_ref"][:20]})
    return buttons


def _text(body: str) -> dict:
    return {"kind": "text", "body": body, "buttons": [], "template_key": ""}


def _buttons(body: str, buttons) -> dict:
    return {"kind": "buttons", "body": body, "buttons": list(buttons), "template_key": ""}


def _session(store, customer: dict, now_iso: str) -> dict:
    found = store.find("pay_sessions", customer_id=customer["customer_id"])
    if found:
        return found[0]
    return store.insert("pay_sessions", {
        "session_id": str(uuid.uuid4()),
        "customer_id": customer["customer_id"],
        "stage": "open",
        "opened_at": now_iso,
        "updated_at": now_iso,
    })


def _message(store, session, customer, direction, kind, template_key, body, wa_id, delivery, now_iso) -> None:
    store.insert("pay_messages", {
        "message_id": str(uuid.uuid4()),
        "session_id": session["session_id"],
        "customer_id": customer["customer_id"],
        "direction": direction,
        "kind": kind,
        "template_key": template_key,
        "body": body,
        "wa_message_id": wa_id,
        "delivery": delivery,
        "created_at": now_iso,
    })


def _default_complete(settings):
    def complete(prompt: str) -> str:
        import requests

        response = requests.post(
            settings.openai_base + "/chat/completions",
            headers={"Authorization": "Bearer " + settings.openai_key},
            json={
                "model": settings.openai_model,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=20,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]

    return complete
