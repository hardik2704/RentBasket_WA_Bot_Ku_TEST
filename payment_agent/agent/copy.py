"""DRAFT session copy. A person must approve this before session replies are enabled.

Templates are a separate draft in template_definitions.py. This file is only
the in-window reply after the customer has messaged the payments number.
"""

from __future__ import annotations

from payment_agent.money import format_inr
from payment_agent.timeutil import IST, parse_when


def _due(invoice: dict) -> str:
    return parse_when(invoice["due_at"]).astimezone(IST).strftime("%d %b %Y")


def explain(invoice: dict) -> str:
    return (
        f"Payment {invoice['external_ref']} is Rs {format_inr(int(invoice['amount_paise']))}, "
        f"due {_due(invoice)}. Status: {invoice['status']}."
    )


def claim_paid(invoice: dict) -> str:
    return (
        f"Thanks. I have noted that you believe {invoice['external_ref']} is paid. "
        "I will confirm only after the payment gateway tells us."
    )


def snoozed(when_label: str) -> str:
    return f"Understood. I will remind you again on {when_label}, between 9 AM and 8 PM IST."


def dispute(invoice: dict, support: str) -> str:
    return (
        f"I have paused reminders for {invoice['external_ref']} and flagged it for a person. "
        f"You can also reach the team at {support}."
    )


def human(support: str) -> str:
    return f"I am handing this to a person. You can reach the team at {support}."


def opt_out() -> str:
    return "Reminders are stopped on this number. Reply START if you want them again."


def opt_in() -> str:
    return "Reminders are on again for this number."


def no_invoice(support: str) -> str:
    return (
        "I can't find an open RentBasket payment on this number. "
        f"If a bill is missing, contact {support}."
    )


def which(invoices: list[dict]) -> str:
    refs = ", ".join(row["external_ref"] for row in invoices[:5])
    return f"You have more than one open payment ({refs}). Tap the one you mean."


def clarify() -> str:
    return "I can resend the pay message, note that you already paid, remind you tomorrow, or connect you to a person."


def cannot_pay(support: str) -> str:
    return f"I can't send a pay message for this bill from here. Please contact {support}."


def reminders_off() -> str:
    return "Reminders are off on this number. Reply START to allow them again."


def bill_closed() -> str:
    return "That payment is no longer open, so I have not used this button on another bill."


def complaint_ask() -> str:
    return "Tell me what happened to the product, in one message, and I will raise it with the team."


def complaint_noted(support: str) -> str:
    return (
        "I have noted the problem and passed it to the team. "
        f"You can also reach them at {support}."
    )


def action_buttons(invoice_id: str = "") -> list[dict]:
    suffix = f"|{invoice_id}" if invoice_id else ""
    return [
        {"id": "pay_now" + suffix, "title": "Pay now"},
        {"id": "already_paid" + suffix, "title": "I already paid"},
        {"id": "human" + suffix, "title": "A person"},
    ]


BUTTONS = tuple(action_buttons())
