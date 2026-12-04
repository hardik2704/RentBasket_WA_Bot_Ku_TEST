"""Flat columns. One Firestore document is one MySQL row.

No maps, no arrays. Nested facts go in another table with a foreign key.
Timestamps are UTC strings ``YYYY-MM-DDTHH:MM:SSZ`` (20 chars) so they sort
as text and load into CHAR(20) without a type conversion.
Money is integer paise.
"""

from __future__ import annotations

TABLES: dict[str, tuple[str, ...]] = {
    "pay_customers": (
        "customer_id",
        "phone_e164",
        "display_name",
        "opted_out",
        "external_customer_id",
        "created_at",
        "updated_at",
    ),
    "pay_invoices": (
        "invoice_id",
        "customer_id",
        "external_ref",
        "reference_id",
        "wa_reference_id",
        "order_details_sends",
        "currency",
        "amount_paise",
        "subtotal_paise",
        "tax_paise",
        "description",
        "due_at",
        "status",
        "mode",
        "pg",
        "payment_link",
        "link_prefix",
        "link_suffix",
        "pg_link_id",
        "pg_payment_id",
        "configuration_name",
        "goods_type",
        "created_at",
        "updated_at",
        "paid_at",
    ),
    "pay_invoice_lines": (
        "line_id",
        "invoice_id",
        "line_no",
        "name",
        "retailer_id",
        "qty",
        "unit_amount_paise",
    ),
    "pay_schedules": (
        "schedule_id",
        "invoice_id",
        "template_key",
        "scheduled_for",
        "status",
        "attempt_count",
        "claimed_at",
        "sent_at",
        "wa_message_id",
        "last_error",
        "components_json",
        "notice_amount_paise",
        "created_at",
    ),
    "pay_events": (
        "event_id",
        "invoice_id",
        "source",
        "event_type",
        "amount_paise",
        "dedupe_key",
        "payload_json",
        "created_at",
    ),
    "pay_refunds": (
        "refund_id",
        "invoice_id",
        "amount_paise",
        "status",
        "pg_refund_id",
        "reason",
        "created_at",
        "processed_at",
    ),
    "pay_invoice_refs": (
        "external_ref",
        "invoice_id",
    ),
    "pay_order_refs": (
        "reference_id",
        "invoice_id",
    ),
    "pay_customer_phones": (
        "phone_e164",
        "customer_id",
    ),
    "pay_sessions": (
        "session_id",
        "customer_id",
        "stage",
        "opened_at",
        "updated_at",
    ),
    "pay_complaints": (
        "complaint_id",
        "customer_id",
        "external_customer_id",
        "summary",
        "status",
        "created_at",
    ),
    "pay_messages": (
        "message_id",
        "session_id",
        "customer_id",
        "direction",
        "kind",
        "template_key",
        "body",
        "wa_message_id",
        "delivery",
        "created_at",
    ),
}

PRIMARY_KEY = {
    "pay_customers": "customer_id",
    "pay_invoices": "invoice_id",
    "pay_invoice_lines": "line_id",
    "pay_schedules": "schedule_id",
    "pay_events": "event_id",
    "pay_refunds": "refund_id",
    "pay_invoice_refs": "external_ref",
    "pay_order_refs": "reference_id",
    "pay_customer_phones": "phone_e164",
    "pay_sessions": "session_id",
    "pay_messages": "message_id",
    "pay_complaints": "complaint_id",
}

# These two tables are insert-only. Current state lives on the other tables.
APPEND_ONLY = {"pay_events", "pay_messages"}


class SchemaError(ValueError):
    pass


def clip(table: str, row: dict) -> dict:
    """Keep only known scalar columns. Reject nested values and unknown keys."""
    if table not in TABLES:
        raise SchemaError(f"unknown table {table}")
    allowed = set(TABLES[table])
    unknown = set(row) - allowed
    if unknown:
        raise SchemaError(f"{table} unknown columns: {', '.join(sorted(unknown))}")
    out = {}
    for key in TABLES[table]:
        if key not in row:
            continue
        value = row[key]
        if isinstance(value, bool):
            value = 1 if value else 0
        if isinstance(value, (dict, list)):
            raise SchemaError(f"{table}.{key} must be a scalar, not {type(value).__name__}")
        out[key] = value
    return out
