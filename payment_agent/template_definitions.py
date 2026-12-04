"""Utility template definitions to submit to the WhatsApp Business Account.

DRAFT copy. A person must read docs/templates.md and approve the wording
before these are submitted, and again before PAY_SEND_ENABLED is turned on.
Checkout-button templates are intentionally absent: they are marketing
messages for a product purchase, not a bill reminder.
"""

from __future__ import annotations

from payment_agent.templates import EPL_KEYS, NOTICE_KEYS


_BODIES = {
    "upcoming": "Hi {{1}}, your RentBasket payment {{2}} of Rs {{3}} is due on {{4}}.",
    "due": "Hi {{1}}, your RentBasket payment {{2}} of Rs {{3}} is due today.",
    "overdue": "Hi {{1}}, your RentBasket payment {{2}} of Rs {{3}} was due on {{4}} and is still open.",
    "upcoming_notice": "Hi {{1}}, your RentBasket payment {{2}} of Rs {{3}} is due on {{4}}. A pay message will follow on the due date.",
    "overdue_notice": "Hi {{1}}, your RentBasket payment {{2}} of Rs {{3}} was due on {{4}} and is still open. Reply here if you need help.",
    "order_details": "Hi {{1}}, please review RentBasket payment {{2}} for Rs {{3}}.",
    "order_status": "There is an update on RentBasket payment {{1}}.",
    "received": "Hi {{1}}, we received Rs {{2}} for RentBasket payment {{3}}. Thank you.",
    "failed": "Hi {{1}}, the payment for {{2}} of Rs {{3}} did not go through. You can try again.",
    "failed_notice": "Hi {{1}}, the payment for {{2}} of Rs {{3}} did not go through. Reply here and we will help.",
    "refund": "Hi {{1}}, a refund of Rs {{2}} for RentBasket payment {{3}} has been processed.",
}

_SAMPLES = {
    "upcoming": ["Asha", "RENT-1", "1,999.00", "01 Dec 2026"],
    "due": ["Asha", "RENT-1", "1,999.00"],
    "overdue": ["Asha", "RENT-1", "1,999.00", "01 Dec 2026"],
    "upcoming_notice": ["Asha", "RENT-1", "1,999.00", "01 Dec 2026"],
    "overdue_notice": ["Asha", "RENT-1", "1,999.00", "01 Dec 2026"],
    "order_details": ["Asha", "RENT-1", "1,999.00"],
    "order_status": ["RENT-1"],
    "received": ["Asha", "1,999.00", "RENT-1"],
    "failed": ["Asha", "RENT-1", "1,999.00"],
    "failed_notice": ["Asha", "RENT-1", "1,999.00"],
    "refund": ["Asha", "1,999.00", "RENT-1"],
}


def _body(key: str) -> dict:
    return {
        "type": "BODY",
        "text": _BODIES[key],
        "example": {"body_text": [_SAMPLES[key]]},
    }


def definition(key: str, name: str, prefix: str) -> dict:
    components = [_body(key)]
    if key in EPL_KEYS:
        url = prefix if prefix.endswith("/") or prefix.endswith("=") else prefix
        if not url.endswith("{{1}}"):
            # Dynamic URL button: the approved prefix plus one variable.
            joiner = "" if url.endswith("/") else ""
            url = f"{url}{joiner}{{{{1}}}}"
        components.append({
            "type": "BUTTONS",
            "buttons": [{
                "type": "URL",
                "text": "Pay now",
                "url": url,
                "example": ["abc123XYZ"],
            }],
        })
    elif key == "order_details":
        components.append({
            "type": "BUTTONS",
            "buttons": [{"type": "ORDER_DETAILS", "text": "Review and Pay"}],
        })
    elif key == "order_status":
        components.append({
            "type": "BUTTONS",
            "buttons": [{"type": "ORDER_STATUS", "text": "View status"}],
        })
    elif key not in NOTICE_KEYS:
        raise KeyError(key)
    return {
        "name": name,
        "language": "en",
        "category": "UTILITY",
        "components": components,
    }


def all_definitions(names: dict[str, str], prefix: str) -> list[dict]:
    payloads = []
    for key, name in names.items():
        if name and key in _BODIES:
            payloads.append(definition(key, name, prefix))
    return payloads
