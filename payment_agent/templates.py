"""WhatsApp template payloads for payment reminders.

Creation JSON lives in template_definitions.py. This module builds the send
payload only. Enhanced Payment Link templates have no header and exactly one
dynamic URL button. The button parameter is the suffix after the approved prefix.
"""

from __future__ import annotations

from payment_agent.money import format_inr
from payment_agent.timeutil import IST, parse_when

# Longest match wins. The template's PAY_EPL_URL_PREFIX must equal the match.
KNOWN_PREFIXES: dict[str, tuple[str, ...]] = {
    "razorpay": (
        "https://rzp.io/rzp/",
        "https://rzp.io/i/",
    ),
    "payu": (
        "https://pmny.in/PAYUMN/",
        "https://u.payu.in/PAYUMN/",
        "https://api.payu.in/",
    ),
    "cashfree": (
        "https://payments.cashfree.com/links/",
        "https://payments.cashfree.com/links",
        "https://payments.cashfree.com/link/",
        "https://cfre.in/CSHFRE/",
    ),
}

PG_DEEP = {"razorpay", "payu", "billdesk", "zaakpay"}
EPL_KEYS = {"upcoming", "due", "overdue", "failed"}
NOTICE_KEYS = {"upcoming_notice", "overdue_notice", "received", "failed_notice", "refund"}
ORDER_KEYS = {"order_details", "order_status"}


class TemplateError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def detect_pg(url: str) -> str:
    matched = match_prefix(url)
    if not matched:
        raise TemplateError("link_prefix", "payment link is not a direct Razorpay, PayU, or Cashfree URL")
    return matched[0]


def match_prefix(url: str) -> tuple[str, str, str] | None:
    """Return ``(pg, prefix, suffix)`` for a direct gateway link."""
    raw = (url or "").strip()
    best: tuple[str, str, str] | None = None
    for pg, prefixes in KNOWN_PREFIXES.items():
        for prefix in prefixes:
            if raw.startswith(prefix) and len(raw) > len(prefix):
                if best is None or len(prefix) > len(best[1]):
                    best = (pg, prefix, raw[len(prefix):])
    return best


def _clean(value: str, limit: int) -> str:
    text = " ".join(str(value or "").replace("\n", " ").replace("\t", " ").split())
    return text[:limit]


def _amount(invoice: dict) -> str:
    return format_inr(int(invoice["amount_paise"]))


def _due(invoice: dict) -> str:
    return parse_when(invoice["due_at"]).astimezone(IST).strftime("%d %b %Y")


def _name(customer: dict) -> str:
    raw = _clean(customer.get("display_name") or "", 40)
    return raw or "there"


def _ref(invoice: dict) -> str:
    return _clean(invoice.get("external_ref") or invoice.get("reference_id") or "", 40)


def body_params(template_key: str, invoice: dict, customer: dict,
                notice_amount_paise: int | None = None) -> list[str]:
    name = _name(customer)
    ref = _ref(invoice)
    amount = _amount(invoice)
    if (
        template_key == "refund"
        and isinstance(notice_amount_paise, int)
        and not isinstance(notice_amount_paise, bool)
        and notice_amount_paise > 0
    ):
        amount = format_inr(notice_amount_paise)
    due = _due(invoice)
    if template_key in {"upcoming", "overdue", "upcoming_notice", "overdue_notice"}:
        return [name, ref, amount, due]
    if template_key in {"due", "failed", "failed_notice"}:
        return [name, ref, amount]
    if template_key == "order_details":
        return [name, ref, amount]
    if template_key == "order_status":
        return [ref]
    if template_key == "received":
        return [name, amount, ref]
    if template_key == "refund":
        return [name, amount, ref]
    raise TemplateError("unknown_template", f"unknown template {template_key}")


def _text_parameters(values: list[str]) -> list[dict]:
    return [{"type": "text", "text": value} for value in values]


def _importer_address(settings) -> dict:
    missing = [
        label
        for label, value in (
            ("PAY_IMPORTER_NAME", settings.importer_name),
            ("PAY_IMPORTER_ADDRESS", settings.importer_address),
            ("PAY_IMPORTER_CITY", settings.importer_city),
            ("PAY_IMPORTER_POSTAL", settings.importer_postal),
        )
        if not str(value or "").strip()
    ]
    if missing:
        raise TemplateError("importer_unset", "order details needs " + ", ".join(missing))
    address = {
        "address_line1": _clean(settings.importer_address, 100),
        "city": _clean(settings.importer_city, 120),
        "country_code": "IN",
        "postal_code": _clean(settings.importer_postal, 6),
    }
    zone = _clean(settings.importer_zone, 8)
    if zone:
        address["zone_code"] = zone
    return address


def order_reference(invoice: dict) -> str:
    """Reference stamped on the latest order-details bubble, else the invoice one."""
    current = _clean(invoice.get("wa_reference_id") or "", 35)
    if current:
        return current
    return _clean(invoice["reference_id"], 35)


def next_order_reference(invoice: dict) -> str:
    base = _clean(invoice["reference_id"], 35)
    sent = int(invoice.get("order_details_sends") or 0)
    if sent < 1:
        return base
    suffix = f"-{sent + 1}"
    return base[: 35 - len(suffix)] + suffix


def _line_items(invoice: dict, lines: list[dict], settings) -> list[dict]:
    origin = _clean(settings.country_of_origin or "India", 100) or "India"
    importer = _importer_address(settings)
    items = []
    for line in lines:
        items.append({
            "amount": {"offset": 100, "value": int(line["unit_amount_paise"])},
            "name": _clean(line["name"], 60),
            "quantity": int(line["qty"]),
            "retailer_id": _clean(line.get("retailer_id") or line["line_id"], 40),
            "country_of_origin": origin,
            "importer_name": _clean(settings.importer_name, 200),
            "importer_address": importer,
        })
    if not items:
        raise TemplateError("no_lines", "order details needs at least one line")
    return items


def _payment_settings(invoice: dict) -> list[dict]:
    config_name = (invoice.get("configuration_name") or "").strip()
    pg = (invoice.get("pg") or "").strip().lower()
    if config_name and pg in PG_DEEP:
        return [{
            "type": "payment_gateway",
            "payment_gateway": {
                "type": pg,
                "configuration_name": config_name,
            },
        }]
    link = (invoice.get("payment_link") or "").strip()
    if link.startswith("https://"):
        return [{"type": "payment_link", "payment_link": {"uri": link}}]
    raise TemplateError("no_payment_rail", "order details needs a payment configuration or an https link")


def order_details_action(invoice: dict, lines: list[dict], settings, reference: str) -> dict:
    subtotal = int(invoice["subtotal_paise"])
    tax = int(invoice["tax_paise"])
    total = int(invoice["amount_paise"])
    if subtotal + tax != total:
        raise TemplateError("amount_mismatch", "subtotal_paise + tax_paise must equal amount_paise")
    order = {
        "items": _line_items(invoice, lines, settings),
        "subtotal": {"offset": 100, "value": subtotal},
        "shipping": {"offset": 100, "value": 0},
        "tax": {"offset": 100, "value": tax, "description": "GST"},
        "status": "pending",
    }
    action = {
        "reference_id": reference,
        "currency": "INR",
        "type": invoice.get("goods_type") or "digital-goods",
        "payment_settings": _payment_settings(invoice),
        "order": order,
        "total_amount": {"offset": 100, "value": total},
    }
    config_name = (invoice.get("configuration_name") or "").strip()
    if config_name:
        action["payment_configuration"] = config_name
    return action


def build_components(template_key: str, invoice: dict, customer: dict, lines: list[dict], settings,
                     notice_amount_paise: int | None = None, reference: str | None = None) -> list[dict]:
    params = body_params(template_key, invoice, customer, notice_amount_paise)
    components: list[dict] = [{"type": "body", "parameters": _text_parameters(params)}]
    if template_key in EPL_KEYS:
        suffix = invoice.get("link_suffix") or ""
        prefix = invoice.get("link_prefix") or ""
        if not suffix or prefix != settings.epl_prefix:
            raise TemplateError(
                "link_prefix",
                "EPL suffix is missing or the link prefix does not match PAY_EPL_URL_PREFIX",
            )
        components.append({
            "type": "button",
            "sub_type": "url",
            "index": "0",
            "parameters": [{"type": "text", "text": suffix}],
        })
    elif template_key == "order_details":
        reference = reference or next_order_reference(invoice)
        components.append({
            "type": "button",
            "sub_type": "order_details",
            "index": 0,
            "parameters": [{
                "type": "action",
                "action": {"order_details": order_details_action(invoice, lines, settings, reference)},
            }],
        })
    elif template_key == "order_status":
        status = "completed" if invoice.get("status") in {"paid", "refunded", "partially_refunded"} else "pending"
        if invoice.get("status") == "refunded":
            description = "Refund processed"
            status = "canceled"
        elif invoice.get("status") == "paid":
            description = "Payment received"
        else:
            description = "Payment update"
        components.append({
            "type": "button",
            "sub_type": "order_status",
            "index": "0",
            "parameters": [{
                "type": "action",
                "action": {
                    "order_status": {
                        "reference_id": order_reference(invoice),
                        "order": {"status": status, "description": description[:60]},
                    }
                },
            }],
        })
    elif template_key not in NOTICE_KEYS:
        raise TemplateError("unknown_template", f"unknown template {template_key}")
    if any(component.get("type") == "header" for component in components):
        raise TemplateError("header_forbidden", "payment reminder templates do not send a header")
    return components


def template_message(template_key: str, invoice: dict, customer: dict, lines: list[dict], settings,
                     notice_amount_paise: int | None = None, reference: str | None = None) -> dict:
    name = (settings.template_names or {}).get(template_key, "")
    if not name:
        raise TemplateError("template_unnamed", f"{template_key} has no approved template name")
    return {
        "name": name,
        "lang": settings.template_lang or "en",
        "components": build_components(
            template_key, invoice, customer, lines, settings,
            notice_amount_paise=notice_amount_paise, reference=reference,
        ),
    }
