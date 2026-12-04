"""Payments bot: templates, invoices, quiet hours, gateway events, agent tools."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from pathlib import Path

import pytest

from payment_agent import config
from payment_agent.agent.policy import Observation, ToolCall, parse_tool_json
from payment_agent.agent.runtime import run_turn
from payment_agent.gateways import (
    cashfree_signature,
    parse_cashfree,
    parse_razorpay,
    razorpay_signature,
    verify_razorpay,
)
from payment_agent.money import MoneyError, format_inr, require_paise
from payment_agent.mysql_export import to_sql
from payment_agent.server import create_app
from payment_agent.service import (
    PaymentError,
    apply_event,
    create_invoice,
    record_refund,
    run_due,
    send_template_now,
)
from payment_agent.store import FirestoreStore, MemoryStore, StoreError
from payment_agent.template_definitions import definition
from payment_agent.templates import body_params, build_components, match_prefix
from payment_agent.timeutil import IST

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=IST)
NIGHT = datetime(2026, 11, 13, 21, 30, tzinfo=IST)
ROOT = Path(__file__).resolve().parents[1]


def settings(**overrides):
    current = config.load_settings()
    for key, value in overrides.items():
        setattr(current, key, value)
    return current


def bill(**overrides):
    body = {
        "phone": "9800000001",
        "external_ref": "RENT-1",
        "display_name": "Asha",
        "description": "November rent",
        "amount_paise": 199900,
        "tax_paise": 0,
        "due_at": "2026-12-01",
        "payment_link": "https://rzp.io/i/abc123XYZ",
        "pg_link_id": "plink_test",
        "pg": "razorpay",
    }
    body.update(overrides)
    return body


class FakeSender:
    def __init__(self):
        self.templates = []
        self.texts = []
        self.buttons = []

    def send_template(self, to, name, lang, components):
        self.templates.append({"to": to, "name": name, "lang": lang, "components": components})
        return {"ok": True, "id": "wamid.TEST", "transient": False}

    def send_text(self, to, body):
        self.texts.append({"to": to, "body": body})
        return {"ok": True, "id": "wamid.TEXT", "transient": False}

    def send_buttons(self, to, body, buttons):
        self.buttons.append({"to": to, "body": body, "buttons": buttons})
        return {"ok": True, "id": "wamid.BUTTONS", "transient": False}


def test_inr_grouping_uses_integer_paise():
    assert format_inr(199900) == "1,999.00"
    assert format_inr(10000000) == "1,00,000.00"
    assert format_inr(100) == "1.00"


def test_known_prefixes_and_rejects_a_wrapped_link():
    assert match_prefix("https://rzp.io/i/abc123XYZ") == ("razorpay", "https://rzp.io/i/", "abc123XYZ")
    assert match_prefix("https://rzp.io/rzp/abc")[1] == "https://rzp.io/rzp/"
    assert match_prefix("https://payments.cashfree.com/links/abc")[1] == "https://payments.cashfree.com/links/"
    assert match_prefix("https://rentbasket.example/pay/abc") is None


def test_epl_definition_has_one_dynamic_url_and_no_header():
    payload = definition("due", "rb_pay_due", "https://rzp.io/i/")
    assert payload["category"] == "UTILITY"
    kinds = [component["type"] for component in payload["components"]]
    assert "HEADER" not in kinds
    buttons = [c for c in payload["components"] if c["type"] == "BUTTONS"]
    assert len(buttons) == 1
    assert buttons[0]["buttons"] == [{
        "type": "URL",
        "text": "Pay now",
        "url": "https://rzp.io/i/{{1}}",
        "example": ["abc123XYZ"],
    }]


def test_epl_invoice_schedules_three_templates():
    store = MemoryStore()
    result = create_invoice(store, bill(), now=NOW, settings=settings())
    keys = {row["template_key"] for row in result["schedules"]}
    assert keys == {"upcoming", "due", "overdue"}
    assert result["invoice"]["link_suffix"] == "abc123XYZ"
    for row in result["schedules"]:
        local = datetime.fromisoformat(row["scheduled_for"].replace("Z", "+00:00")).astimezone(IST)
        assert 9 <= local.hour < 20


def test_late_invoice_gets_one_pay_template():
    store = MemoryStore()
    result = create_invoice(store, bill(due_at="2026-10-01"), now=NOW, settings=settings())
    assert [row["template_key"] for row in result["schedules"]] == ["due"]


def test_order_details_ladder_and_payload():
    store = MemoryStore()
    current = settings(
        importer_name="RentBasket",
        importer_address="One BKC",
        importer_city="Mumbai",
        importer_zone="MH",
        importer_postal="400051",
    )
    result = create_invoice(store, bill(
        mode="order_details",
        payment_link="https://billing.example/inv/1",
        pg="razorpay",
        configuration_name="rentbasket-razorpay",
    ), now=NOW, settings=current)
    assert {row["template_key"] for row in result["schedules"]} == {
        "upcoming_notice", "order_details", "overdue_notice",
    }
    invoice = result["invoice"]
    lines = store.find("pay_invoice_lines", invoice_id=invoice["invoice_id"])
    components = build_components("order_details", invoice, {"display_name": "Asha"}, lines, current)
    assert all(component.get("type") != "header" for component in components)
    action = components[-1]["parameters"][0]["action"]["order_details"]
    assert action["total_amount"] == {"offset": 100, "value": 199900}
    assert action["payment_settings"][0]["payment_gateway"]["configuration_name"] == "rentbasket-razorpay"
    assert action["order"]["subtotal"]["value"] + action["order"]["tax"]["value"] == 199900


def test_both_mode_uses_epl_around_an_order_details_due_date():
    store = MemoryStore()
    current = settings(
        importer_name="RentBasket",
        importer_address="One BKC",
        importer_city="Mumbai",
        importer_postal="400051",
    )
    result = create_invoice(store, bill(mode="both", configuration_name="rentbasket-razorpay"), now=NOW, settings=current)
    assert [row["template_key"] for row in sorted(result["schedules"], key=lambda row: row["scheduled_for"])][1] == "order_details"
    keys = {row["template_key"] for row in result["schedules"]}
    assert keys == {"upcoming", "order_details", "overdue"}


def test_float_amount_is_rejected():
    store = MemoryStore()
    with pytest.raises(PaymentError) as caught:
        create_invoice(store, bill(amount_paise=1999.0), now=NOW, settings=settings())
    assert caught.value.code == "bad_amount"


def test_wrapped_link_is_rejected_for_epl_and_accepted_for_order_details():
    store = MemoryStore()
    with pytest.raises(PaymentError) as caught:
        create_invoice(store, bill(payment_link="https://rentbasket.example/pay/abc"), now=NOW, settings=settings())
    assert caught.value.code == "link_prefix"
    current = settings(
        importer_name="RentBasket",
        importer_address="One BKC",
        importer_city="Mumbai",
        importer_postal="400051",
    )
    created = create_invoice(
        store,
        bill(mode="order_details", payment_link="https://billing.example/inv/9", pg=""),
        now=NOW,
        settings=current,
    )
    assert created["invoice"]["mode"] == "order_details"


def test_idempotent_external_ref():
    store = MemoryStore()
    first = create_invoice(store, bill(), now=NOW, settings=settings())
    second = create_invoice(store, bill(), now=NOW, settings=settings())
    assert first["created"] is True
    assert second["created"] is False
    assert second["invoice"]["invoice_id"] == first["invoice"]["invoice_id"]
    assert len(store.find("pay_invoices", external_ref="RENT-1")) == 1


def test_reminder_hour_outside_the_window_moves_to_morning():
    store = MemoryStore()
    result = create_invoice(
        store, bill(due_at="2026-11-14"), now=NOW, settings=settings(reminder_hour=21),
    )
    due = next(row for row in result["schedules"] if row["template_key"] == "due")
    local = datetime.fromisoformat(due["scheduled_for"].replace("Z", "+00:00")).astimezone(IST)
    assert 9 <= local.hour < 20
    assert local.date().isoformat() == "2026-11-15"


def test_run_due_sends_a_template_and_stays_quiet_at_night():
    store = MemoryStore()
    current = settings(send_enabled=True, wa_token="token", wa_phone_id="phone")
    create_invoice(store, bill(due_at="2026-10-01"), now=NOW, settings=current)
    sender = FakeSender()
    quiet = run_due(store, sender, now=NIGHT, settings=current)
    assert quiet["delivered"] == 0
    assert sender.templates == []
    row = store.find("pay_schedules", invoice_id=store.dump()["pay_invoices"][0]["invoice_id"])[0]
    assert row["status"] == "pending"
    assert row["last_error"] == "quiet_hours"

    sent = run_due(store, sender, now=NOW, settings=current)
    # The night pass pushed the slot to the next morning, so midday the same day is not due.
    assert sent["delivered"] == 0


def test_run_due_delivers_inside_the_window():
    store = MemoryStore()
    current = settings(send_enabled=True, wa_token="token", wa_phone_id="phone")
    created = create_invoice(store, bill(due_at="2026-10-01"), now=NOW, settings=current)
    sender = FakeSender()
    result = run_due(store, sender, now=NOW, settings=current)
    assert result["delivered"] == 1
    assert sender.templates[0]["name"] == "rb_pay_due"
    assert all(component.get("type") != "header" for component in sender.templates[0]["components"])
    button = sender.templates[0]["components"][-1]
    assert button["sub_type"] == "url"
    assert button["parameters"][0]["text"] == "abc123XYZ"
    saved = store.get("pay_schedules", created["schedules"][0]["schedule_id"])
    assert saved["status"] == "sent"


def test_disabled_send_does_not_call_whatsapp():
    store = MemoryStore()
    current = settings(send_enabled=False, wa_token="token", wa_phone_id="phone")
    create_invoice(store, bill(due_at="2026-10-01"), now=NOW, settings=current)
    sender = FakeSender()
    result = run_due(store, sender, now=NOW, settings=current)
    assert result["skipped"] == "send_disabled"
    assert sender.templates == []


def test_opted_out_schedule_is_skipped():
    store = MemoryStore()
    current = settings(send_enabled=True, wa_token="token", wa_phone_id="phone")
    created = create_invoice(store, bill(due_at="2026-10-01"), now=NOW, settings=current)
    store.update("pay_customers", created["invoice"]["customer_id"], {"opted_out": 1})
    sender = FakeSender()
    run_due(store, sender, now=NOW, settings=current)
    assert sender.templates == []
    assert store.get("pay_schedules", created["schedules"][0]["schedule_id"])["status"] == "skipped_opt_out"


def test_razorpay_paid_cancels_reminders_and_queues_status_templates():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    body = json.dumps({
        "id": "evt_1",
        "event": "payment_link.paid",
        "payload": {
            "payment_link": {"entity": {"id": "plink_1", "amount": 199900, "notes": {"invoice_id": invoice_id}}},
            "payment": {"entity": {"id": "pay_1", "amount": 199900, "status": "captured"}},
        },
    }).encode()
    parsed = parse_razorpay(body)
    assert verify_razorpay("hook-secret", body, razorpay_signature("hook-secret", body))
    first = apply_event(store, parsed, now=NOW, settings=current, source="razorpay")
    second = apply_event(store, parsed, now=NOW, settings=current, source="razorpay")
    assert first["status"] == "paid"
    assert second["duplicate"] is True
    assert store.get("pay_invoices", invoice_id)["status"] == "paid"
    statuses = {row["template_key"]: row["status"] for row in store.find("pay_schedules", invoice_id=invoice_id)}
    assert statuses["upcoming"] == "cancelled"
    assert statuses["order_status"] == "pending"
    assert statuses["received"] == "pending"


def test_amount_mismatch_does_not_mark_paid():
    store = MemoryStore()
    created = create_invoice(store, bill(), now=NOW, settings=settings())
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid",
        "invoice_id": invoice_id,
        "amount_paise": 100,
        "dedupe_key": "evt-short",
        "pg_payment_id": "pay_x",
        "pg_link_id": "",
        "event": "payment.captured",
    }, now=NOW, settings=settings(), source="razorpay")
    assert store.get("pay_invoices", invoice_id)["status"] == "open"


def test_sql_export_keeps_paise_as_integers():
    store = MemoryStore()
    create_invoice(store, bill(), now=NOW, settings=settings())
    sql = to_sql(store.dump())
    assert "INSERT INTO pay_invoices" in sql
    assert "199900" in sql
    assert "199900.0" not in sql
    for row in store.dump()["pay_invoices"]:
        assert isinstance(row["amount_paise"], int)
        assert all(not isinstance(value, (dict, list)) for value in row.values())


def test_agent_does_not_mark_a_claim_as_paid_and_resends_a_template():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    sender = FakeSender()
    claimed = run_turn(store, {"phone": "9800000001", "text": "I already paid"}, now=NOW, settings=current, sender=sender,
                       deliver_session=True, deliver_templates=True)
    assert claimed["tool"] == "note_customer_claims_paid"
    assert store.get("pay_invoices", created["invoice"]["invoice_id"])["status"] == "open"
    assert sender.templates == []

    resent = run_turn(store, {"phone": "9800000001", "text": "send the link", "wa_message_id": "wamid.IN2"},
                      now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True)
    assert resent["tool"] == "resend_payment_template"
    assert sender.templates[0]["name"] == "rb_pay_due"
    assert "https://" not in sender.texts[0]["body"] if sender.texts else True


def test_agent_stop_cancels_and_two_bills_ask_which():
    store = MemoryStore()
    current = settings()
    create_invoice(store, bill(), now=NOW, settings=current)
    create_invoice(store, bill(external_ref="RENT-2"), now=NOW, settings=current)
    sender = FakeSender()
    which = run_turn(store, {"phone": "9800000001", "text": "pay"}, now=NOW, settings=current, sender=sender,
                     deliver_session=True, deliver_templates=True)
    assert which["tool"] == "resend_payment_template"
    assert which["messages"][0]["kind"] == "buttons"
    stopped = run_turn(store, {"phone": "9800000001", "text": "stop", "wa_message_id": "wamid.STOP"},
                       now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True)
    assert stopped["tool"] == "opt_out"
    pending = [
        row for row in store.dump()["pay_schedules"]
        if row["status"] == "pending" and row["template_key"] in {"upcoming", "due", "overdue"}
    ]
    assert pending == []


def test_llm_fallback_can_only_return_a_tool():
    store = MemoryStore()
    current = settings(use_llm=True)
    create_invoice(store, bill(), now=NOW, settings=current)

    def complete(_prompt: str) -> str:
        return '{"tool":"snooze_reminder","invoice_id":"","snooze_days":2}'

    result = run_turn(
        store, {"phone": "9800000001", "text": "please postpone this by two days"},
        now=NOW, settings=current, sender=FakeSender(), complete=complete,
        deliver_session=True, deliver_templates=False,
    )
    assert result["tool"] == "snooze_reminder"
    garbage = parse_tool_json("not json", Observation("x", "", [], False))
    assert garbage is None
    rejected = parse_tool_json(
        '{"tool":"delete_database","invoice_id":""}',
        Observation("x", "", [], False),
    )
    assert rejected is None


def test_dispute_pauses_reminders():
    store = MemoryStore()
    created = create_invoice(store, bill(), now=NOW, settings=settings())
    run_turn(store, {"phone": "9800000001", "text": "wrong amount"}, now=NOW, settings=settings(),
             sender=FakeSender(), deliver_session=True, deliver_templates=False)
    assert store.get("pay_invoices", created["invoice"]["invoice_id"])["status"] == "disputed"
    assert all(row["status"] != "pending" for row in store.find("pay_schedules", invoice_id=created["invoice"]["invoice_id"])
               if row["template_key"] in {"upcoming", "due", "overdue"})


def test_http_invoice_and_razorpay_webhook():
    store = MemoryStore()
    app = create_app(store)
    app.config["TESTING"] = True
    saved = {
        "secret": config.PAY_API_SECRET,
        "hook": config.PAY_RAZORPAY_WEBHOOK_SECRET,
    }
    config.PAY_API_SECRET = "test-secret"
    config.PAY_RAZORPAY_WEBHOOK_SECRET = "hook-secret"
    try:
        client = app.test_client()
        denied = client.post("/invoices", json=bill())
        assert denied.status_code == 401
        created = client.post("/invoices", json=bill(), headers={"Authorization": "Bearer test-secret"})
        assert created.status_code == 201
        invoice_id = created.get_json()["invoice_id"]
        raw = json.dumps({
            "id": "evt_http",
            "event": "payment_link.paid",
            "payload": {
                "payment": {"entity": {"id": "pay_http", "amount": 199900}},
                "payment_link": {"entity": {"id": "plink_http", "notes": {"invoice_id": invoice_id}, "amount": 199900}},
            },
        }).encode()
        bad = client.post("/gateway/razorpay", data=raw, headers={"X-Razorpay-Signature": "nope"})
        assert bad.status_code == 401
        signature = hmac.new(b"hook-secret", raw, hashlib.sha256).hexdigest()
        paid = client.post("/gateway/razorpay", data=raw, headers={"X-Razorpay-Signature": signature})
        assert paid.status_code == 200
        assert store.get("pay_invoices", invoice_id)["status"] == "paid"
        turn = client.post(
            "/agent/turn",
            json={"phone": "9800000001", "text": "how much"},
            headers={"Authorization": "Bearer test-secret"},
        )
        assert turn.status_code == 200
        # The bill is already paid, so there is no open invoice to explain.
        assert turn.get_json()["tool"] == "no_open_invoice"
    finally:
        config.PAY_API_SECRET = saved["secret"]
        config.PAY_RAZORPAY_WEBHOOK_SECRET = saved["hook"]


def test_cashfree_signature_and_paid_amount_in_paise():
    body = json.dumps({
        "type": "PAYMENT_LINK_EVENT",
        "data": {
            "link_id": "cf_1",
            "link_status": "PAID",
            "link_notes": {"invoice_id": "inv"},
            "payment": {"payment_status": "SUCCESS", "cf_payment_id": "p1", "payment_amount": "1999.00"},
        },
    }).encode()
    signature = cashfree_signature("cf-secret", "1700000000", body)
    parsed = parse_cashfree(body)
    assert parsed["amount_paise"] == 199900
    assert signature


def test_sources_do_not_import_the_sales_bot():
    banned = ("graph_nodes", "graph_state", "webhook_server", "cart_builder", "firestore_store", "followup_scheduler")
    for path in ROOT.rglob("*.py"):
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            for name in banned:
                assert not stripped.startswith(f"import {name}")
                assert not stripped.startswith(f"from {name} ")
                assert not stripped.startswith(f"from {name}.")


def test_policy_tool_call_has_no_customer_text():
    call = ToolCall("resend_payment_template", invoice_id="abc")
    assert not hasattr(call, "say")


def test_paise_cap_matches_signed_mysql_int():
    assert require_paise(2_147_483_647, "amount_paise") == 2_147_483_647
    with pytest.raises(MoneyError):
        require_paise(2_147_483_648, "amount_paise")


def test_epl_without_pg_link_id_is_rejected():
    with pytest.raises(PaymentError) as caught:
        create_invoice(MemoryStore(), bill(pg_link_id=""), now=NOW, settings=settings())
    assert caught.value.code == "pg_link_id_required"


def test_missing_amount_does_not_mark_paid_and_retry_is_a_duplicate():
    store = MemoryStore()
    created = create_invoice(store, bill(), now=NOW, settings=settings())
    invoice_id = created["invoice"]["invoice_id"]
    parsed = {
        "kind": "paid",
        "invoice_id": invoice_id,
        "amount_paise": None,
        "dedupe_key": "evt-blank",
        "pg_payment_id": "pay_blank",
        "event": "payment.captured",
    }
    first = apply_event(store, parsed, now=NOW, settings=settings(), source="razorpay")
    second = apply_event(store, parsed, now=NOW, settings=settings(), source="razorpay")
    assert first["amount_mismatch"] is True
    assert second["duplicate"] is True
    assert store.get("pay_invoices", invoice_id)["status"] == "open"


def test_second_paid_event_does_not_queue_another_receipt():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    base = {
        "kind": "paid",
        "invoice_id": invoice_id,
        "amount_paise": 199900,
        "pg_payment_id": "pay_1",
        "event": "payment.captured",
    }
    apply_event(store, {**base, "dedupe_key": "evt-a"}, now=NOW, settings=current, source="razorpay")
    again = apply_event(store, {**base, "dedupe_key": "evt-b"}, now=NOW, settings=current, source="razorpay")
    assert again["already_settled"] is True
    received = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "received"]
    assert len(received) == 1


def test_failed_after_paid_does_not_ask_again_or_replace_the_payment_id():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_good", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    failed = apply_event(store, {
        "kind": "failed", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-fail", "pg_payment_id": "pay_old", "event": "payment.failed",
    }, now=NOW, settings=current, source="razorpay")
    assert failed["ignored"] is True
    assert store.get("pay_invoices", invoice_id)["pg_payment_id"] == "pay_good"
    failed_rows = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "failed"]
    assert failed_rows == []


def test_refund_before_payment_is_not_consumed():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    waiting = apply_event(store, {
        "kind": "refunded", "invoice_id": invoice_id, "refund_amount_paise": 199900,
        "dedupe_key": "rf-1", "pg_refund_id": "rfnd_1", "pg_payment_id": "pay_1", "event": "refund.processed",
    }, now=NOW, settings=current, source="razorpay")
    assert waiting["refund_waiting"] is True
    assert store.find("pay_refunds", invoice_id=invoice_id) == []
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_1", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    done = apply_event(store, {
        "kind": "refunded", "invoice_id": invoice_id, "refund_amount_paise": 199900,
        "dedupe_key": "rf-1", "pg_refund_id": "rfnd_1", "pg_payment_id": "pay_1", "event": "refund.processed",
    }, now=NOW, settings=current, source="razorpay")
    assert done["status"] == "refunded"
    assert len(store.find("pay_refunds", invoice_id=invoice_id)) == 1


def test_paid_after_refund_does_not_reopen_the_bill():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_1", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    record_refund(store, {
        "invoice_id": invoice_id, "amount_paise": 199900, "pg_refund_id": "rfnd_full", "reason": "test",
    }, now=NOW, settings=current)
    later = apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-again", "pg_payment_id": "pay_1", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    assert later["ignored"] is True
    assert store.get("pay_invoices", invoice_id)["status"] == "refunded"


def test_refund_matches_pg_payment_id_and_does_not_double_count():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_lookup", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    first = apply_event(store, {
        "kind": "refunded", "pg_payment_id": "pay_lookup", "refund_amount_paise": 5000,
        "dedupe_key": "rf-a", "pg_refund_id": "rfnd_partial", "event": "refund.processed",
    }, now=NOW, settings=current, source="razorpay")
    second = apply_event(store, {
        "kind": "refunded", "pg_payment_id": "pay_lookup", "refund_amount_paise": 5000,
        "dedupe_key": "rf-b", "pg_refund_id": "rfnd_partial", "event": "refund.processed",
    }, now=NOW, settings=current, source="razorpay")
    assert first["status"] == "partially_refunded"
    assert second["duplicate"] is True
    assert len(store.find("pay_refunds", invoice_id=invoice_id)) == 1
    notice = next(row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "refund")
    assert notice["notice_amount_paise"] == 5000
    invoice = store.get("pay_invoices", invoice_id)
    customer = store.get("pay_customers", invoice["customer_id"])
    assert body_params("refund", invoice, customer, 5000)[1] == format_inr(5000)
    status_rows = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "order_status"]
    # The paid receipt is one order_status. A partial refund does not add a second.
    assert len(status_rows) == 1


def test_plink_id_alone_matches_the_bill():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    result = apply_event(store, {
        "kind": "paid", "pg_link_id": "plink_test", "amount_paise": 199900,
        "dedupe_key": "evt-plink", "pg_payment_id": "pay_plink", "event": "payment_link.paid",
    }, now=NOW, settings=current, source="razorpay")
    assert result["invoice_id"] == invoice_id
    assert result["status"] == "paid"


def test_older_order_reference_still_resolves():
    store = MemoryStore()
    current = settings(
        importer_name="RentBasket", importer_address="One BKC",
        importer_city="Mumbai", importer_postal="400051",
    )
    created = create_invoice(store, bill(
        mode="order_details", payment_link="https://billing.example/inv/1",
        configuration_name="rentbasket-razorpay", pg_link_id="",
    ), now=NOW, settings=current)
    invoice = created["invoice"]
    sender = FakeSender()
    send_template_now(store, sender, invoice, "order_details", now=NOW, settings=current, deliver=True)
    invoice = store.get("pay_invoices", invoice["invoice_id"])
    send_template_now(store, sender, invoice, "order_details", now=NOW, settings=current, deliver=True)
    first_ref = sender.templates[0]["components"][-1]["parameters"][0]["action"]["order_details"]["reference_id"]
    second_ref = sender.templates[1]["components"][-1]["parameters"][0]["action"]["order_details"]["reference_id"]
    assert first_ref != second_ref
    result = apply_event(store, {
        "kind": "paid", "reference_id": first_ref, "amount_paise": 199900,
        "dedupe_key": "evt-old-ref", "event": "payment.captured",
    }, now=NOW, settings=current, source="whatsapp")
    assert result["invoice_id"] == invoice["invoice_id"]
    assert result["status"] == "paid"


def test_snooze_leaves_one_future_reminder():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    run_turn(store, {"phone": "9800000001", "text": "remind me tomorrow"}, now=NOW, settings=current,
             sender=FakeSender(), deliver_session=True, deliver_templates=False)
    pending = [
        row for row in store.find("pay_schedules", invoice_id=created["invoice"]["invoice_id"])
        if row["status"] == "pending" and row["template_key"] in {"upcoming", "due", "overdue"}
    ]
    assert len(pending) == 1


def test_pay_button_names_the_bill_it_belongs_to():
    store = MemoryStore()
    current = settings()
    first = create_invoice(store, bill(), now=NOW, settings=current)["invoice"]
    create_invoice(store, bill(external_ref="RENT-2", pg_link_id="plink_2"), now=NOW, settings=current)
    sender = FakeSender()
    explained = run_turn(
        store, {"phone": "9800000001", "text": "", "button_id": f"inv:{first['invoice_id']}", "wa_message_id": "wamid.E"},
        now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True,
    )
    assert explained["messages"][0]["buttons"][0]["id"] == f"pay_now|{first['invoice_id']}"
    resent = run_turn(
        store, {
            "phone": "9800000001", "text": "", "button_id": f"pay_now|{first['invoice_id']}",
            "wa_message_id": "wamid.P",
        },
        now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True,
    )
    assert resent["tool"] == "resend_payment_template"
    assert sender.templates[0]["name"] == "rb_pay_due"


def test_one_phone_gets_one_customer():
    store = MemoryStore()
    first = create_invoice(store, bill(), now=NOW, settings=settings())
    second = create_invoice(store, bill(external_ref="RENT-2", pg_link_id="plink_2"), now=NOW, settings=settings())
    assert first["invoice"]["customer_id"] == second["invoice"]["customer_id"]
    assert len(store.dump()["pay_customers"]) == 1


def test_whatsapp_webhook_requires_the_app_secret():
    store = MemoryStore()
    app = create_app(store)
    app.config["TESTING"] = True
    saved = config.PAY_APP_SECRET
    raw = b'{"object":"whatsapp_business_account","entry":[]}'
    try:
        config.PAY_APP_SECRET = ""
        client = app.test_client()
        assert client.post("/webhook", data=raw).status_code == 401
        config.PAY_APP_SECRET = "app-secret"
        unsigned = client.post("/webhook", data=raw, headers={"X-Hub-Signature-256": "sha256=00"})
        assert unsigned.status_code == 401
        digest = hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
        signed = client.post("/webhook", data=raw, headers={"X-Hub-Signature-256": f"sha256={digest}"})
        assert signed.status_code == 200
    finally:
        config.PAY_APP_SECRET = saved


def test_disputed_bill_can_still_be_paid():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    run_turn(store, {"phone": "9800000001", "text": "wrong amount"}, now=NOW, settings=current,
             sender=FakeSender(), deliver_session=True, deliver_templates=False)
    assert store.get("pay_invoices", invoice_id)["status"] == "disputed"
    result = apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-after-dispute", "pg_payment_id": "pay_dispute", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    assert result["status"] == "paid"
    assert store.get("pay_invoices", invoice_id)["pg_payment_id"] == "pay_dispute"
    received = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "received"]
    assert len(received) == 1


def test_full_refund_queues_its_own_order_status():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_1", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    paid_status = next(row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "order_status")
    store.update("pay_schedules", paid_status["schedule_id"], {"status": "sent"})
    record_refund(store, {
        "invoice_id": invoice_id, "amount_paise": 199900, "pg_refund_id": "rfnd_full", "reason": "test",
    }, now=NOW, settings=current)
    statuses = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "order_status"]
    assert {row["status"] for row in statuses} == {"sent", "pending"}
    assert len(statuses) == 2


def test_unsent_paid_status_is_replaced_by_the_refund():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    apply_event(store, {
        "kind": "paid", "invoice_id": invoice_id, "amount_paise": 199900,
        "dedupe_key": "evt-paid", "pg_payment_id": "pay_1", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    record_refund(store, {
        "invoice_id": invoice_id, "amount_paise": 199900, "pg_refund_id": "rfnd_full", "reason": "test",
    }, now=NOW, settings=current)
    statuses = [row for row in store.find("pay_schedules", invoice_id=invoice_id) if row["template_key"] == "order_status"]
    pending = [row for row in statuses if row["status"] == "pending"]
    assert len(pending) == 1
    assert pending[0]["schedule_id"].endswith(":refunded")
    assert any(row["status"] == "cancelled" for row in statuses)


def test_old_pay_button_does_not_select_another_open_bill():
    store = MemoryStore()
    current = settings()
    first = create_invoice(store, bill(), now=NOW, settings=current)["invoice"]
    second = create_invoice(store, bill(external_ref="RENT-2", pg_link_id="plink_2"), now=NOW, settings=current)["invoice"]
    apply_event(store, {
        "kind": "paid", "invoice_id": first["invoice_id"], "amount_paise": 199900,
        "dedupe_key": "evt-a", "pg_payment_id": "pay_a", "event": "payment.captured",
    }, now=NOW, settings=current, source="razorpay")
    sender = FakeSender()
    result = run_turn(
        store, {
            "phone": "9800000001", "text": "", "button_id": f"pay_now|{first['invoice_id']}",
            "wa_message_id": "wamid.OLD",
        },
        now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True,
    )
    assert result["tool"] == "stale_invoice"
    assert sender.templates == []
    claims = [
        row for row in store.dump()["pay_events"]
        if row.get("event_type") == "customer_claims_paid" and row.get("invoice_id") == second["invoice_id"]
    ]
    assert claims == []
    claimed = run_turn(
        store, {
            "phone": "9800000001", "text": "", "button_id": f"already_paid|{first['invoice_id']}",
            "wa_message_id": "wamid.OLD2",
        },
        now=NOW, settings=current, sender=sender, deliver_session=True, deliver_templates=True,
    )
    assert claimed["tool"] == "stale_invoice"
    assert store.get("pay_invoices", second["invoice_id"])["status"] == "open"


def test_firestore_duplicate_order_ref_is_a_store_error():
    class AlreadyExists(Exception):
        pass

    class Doc:
        def create(self, _data):
            raise AlreadyExists("already exists")

    class Collection:
        def document(self, _key):
            return Doc()

    class Database:
        def collection(self, _name):
            return Collection()

    store = FirestoreStore(Database())
    with pytest.raises(StoreError):
        store.insert("pay_order_refs", {"reference_id": "RENT-1", "invoice_id": "inv"})


def test_product_complaint_is_stored_and_leaves_the_bill_open():
    store = MemoryStore()
    current = settings()
    created = create_invoice(store, bill(), now=NOW, settings=current)
    invoice_id = created["invoice"]["invoice_id"]
    result = run_turn(
        store, {
            "phone": "9800000001",
            "text": "the fridge is not working",
            "wa_message_id": "wamid.C1",
            "external_customer_id": "C-9",
        },
        now=NOW, settings=current, sender=FakeSender(), deliver_session=True, deliver_templates=False,
    )
    assert result["tool"] == "raise_complaint"
    assert result["stage"] == "complaint_open"
    assert store.get("pay_invoices", invoice_id)["status"] == "open"
    complaints = store.dump()["pay_complaints"]
    assert len(complaints) == 1
    assert complaints[0]["summary"] == "the fridge is not working"
    assert complaints[0]["external_customer_id"] == "C-9"
    assert store.dump()["pay_customers"][0]["external_customer_id"] == "C-9"
    asked = run_turn(
        store, {"phone": "9800000001", "text": "complaint", "wa_message_id": "wamid.C2"},
        now=NOW, settings=current, sender=FakeSender(), deliver_session=True, deliver_templates=False,
    )
    assert asked["tool"] == "raise_complaint"
    assert asked["stage"] == "open"
    assert len(store.dump()["pay_complaints"]) == 1


def test_internal_inbound_requires_the_forward_secret():
    store = MemoryStore()
    app = create_app(store)
    app.config["TESTING"] = True
    saved = config.DESK_FORWARD_SECRET
    body = {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "value": {
                    "messages": [{
                        "from": "919800000001",
                        "id": "wamid.IN",
                        "type": "text",
                        "text": {"body": "the fridge is not working"},
                    }],
                },
            }],
        }],
    }
    try:
        config.DESK_FORWARD_SECRET = ""
        client = app.test_client()
        assert client.post("/internal/inbound", json=body).status_code == 401
        config.DESK_FORWARD_SECRET = "forward-secret"
        refused = client.post("/internal/inbound", json=body, headers={"Authorization": "Bearer wrong-secret"})
        assert refused.status_code == 401
        accepted = client.post("/internal/inbound", json=body, headers={
            "Authorization": "Bearer forward-secret",
            "X-Desk-Customer-Id": "C-9",
        })
        assert accepted.status_code == 200
        assert accepted.get_json()["turns"][0]["tool"] == "raise_complaint"
        assert store.dump()["pay_complaints"][0]["external_customer_id"] == "C-9"
    finally:
        config.DESK_FORWARD_SECRET = saved
