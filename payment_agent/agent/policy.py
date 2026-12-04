"""Choose a tool. Buttons win. The model is only asked when the rules are unsure.

The policy never returns customer-facing text and never sees a payment URL.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

TOOLS = (
    "explain_invoice",
    "resend_payment_template",
    "snooze_reminder",
    "note_customer_claims_paid",
    "open_dispute",
    "hand_to_human",
    "opt_out",
    "opt_in",
    "clarify",
    "no_open_invoice",
    "raise_complaint",
)

_BUTTONS = {
    "pay_now": "resend_payment_template",
    "already_paid": "note_customer_claims_paid",
    "human": "hand_to_human",
    "snooze_1d": "snooze_reminder",
}

_OPT_OUT = re.compile(r"\b(stop|unsubscribe|opt\s*out|do not message|don't message)\b", re.I)
_START = re.compile(r"\b(start|subscribe|opt\s*in)\b", re.I)
_NOT_PAID = re.compile(r"\b(not paid|haven't paid|havent paid|didn't pay|didnt pay)\b", re.I)
_PAID = re.compile(r"\b(already paid|i paid|i have paid|payment done|have paid|paid|ho gaya|hogaya|kar diya)\b", re.I)
_HUMAN = re.compile(r"\b(human|person|agent|someone|call me|talk to)\b", re.I)
_DISPUTE = re.compile(r"\b(wrong amount|incorrect|dispute|galat|too much|not correct)\b", re.I)
_SNOOZE = re.compile(r"\b(tomorrow|later|remind me|kal|snooze|not now)\b", re.I)
_PAY = re.compile(r"\b(pay|link|resend|send again|payment link|pay now)\b", re.I)
_EXPLAIN = re.compile(r"\b(how much|amount|kitna|due|what is this|why|status|details)\b", re.I)
_COMPLAINT = re.compile(
    r"\b(complaint|broken|not working|isn't working|isnt working|damaged|damage|repair|kharab|nahi chal)\b",
    re.I,
)


@dataclass
class ToolCall:
    name: str
    invoice_id: str = ""
    snooze_days: int = 1
    note: str = ""


@dataclass
class Observation:
    text: str
    button_id: str
    invoices: list[dict]
    opted_out: bool


def _only(obs: Observation) -> str:
    if len(obs.invoices) == 1:
        return obs.invoices[0]["invoice_id"]
    return ""


def _match(text: str, invoices: list[dict]) -> str:
    lowered = text.lower()
    for invoice in invoices:
        if invoice["external_ref"].lower() in lowered:
            return invoice["invoice_id"]
        reference = (invoice.get("reference_id") or "").lower()
        if reference and reference in lowered:
            return invoice["invoice_id"]
    return ""


class DeterministicPolicy:
    def decide(self, obs: Observation) -> ToolCall:
        button = obs.button_id or ""
        name, pinned = button.split("|", 1) if "|" in button else (button, "")
        if name in _BUTTONS:
            known = {row["invoice_id"] for row in obs.invoices}
            if pinned and pinned not in known:
                return ToolCall("stale_invoice")
            invoice_id = pinned or _only(obs) or _match(obs.text, obs.invoices)
            return ToolCall(_BUTTONS[name], invoice_id=invoice_id, snooze_days=1)
        text = obs.text or ""
        if _OPT_OUT.search(text):
            return ToolCall("opt_out")
        if _START.search(text):
            return ToolCall("opt_in")
        if obs.opted_out:
            return ToolCall("clarify")
        if _COMPLAINT.search(text):
            return ToolCall("raise_complaint", note=(text or "")[:500])
        if not obs.invoices:
            return ToolCall("no_open_invoice")
        invoice_id = _match(text, obs.invoices) or _only(obs)
        if _NOT_PAID.search(text):
            return ToolCall("explain_invoice", invoice_id)
        if _SNOOZE.search(text):
            return ToolCall("snooze_reminder", invoice_id)
        if _PAID.search(text):
            return ToolCall("note_customer_claims_paid", invoice_id)
        if _DISPUTE.search(text):
            return ToolCall("open_dispute", invoice_id)
        if _HUMAN.search(text):
            return ToolCall("hand_to_human", invoice_id)
        if _PAY.search(text):
            return ToolCall("resend_payment_template", invoice_id)
        if _EXPLAIN.search(text):
            return ToolCall("explain_invoice", invoice_id)
        return ToolCall("clarify", invoice_id)


_SYSTEM = (
    "You are the tool picker for RentBasket Payments. You do not speak to the customer "
    "and you do not invent amounts or links. Reply with one JSON object only, no markdown: "
    '{"tool":"<name>","invoice_id":"<id or empty>","snooze_days":1}. '
    "Tools: " + ", ".join(TOOLS) + ". "
    "Use snooze_reminder when they want more time, note_customer_claims_paid when they say "
    "they paid, resend_payment_template when they want to pay, open_dispute for a wrong amount, "
    "hand_to_human for a person, opt_out for stop, opt_in for start, explain_invoice for a "
    "question about the bill, raise_complaint when the product is broken or not working, "
    "clarify when you are unsure."
)


class LlmPolicy:
    """Used only as a fallback. ``complete(prompt) -> str`` is injected so tests need no network."""

    def __init__(self, complete):
        self.complete = complete

    def decide(self, obs: Observation) -> ToolCall | None:
        brief = {
            "text": (obs.text or "")[:500],
            "invoices": [
                {
                    "invoice_id": row["invoice_id"],
                    "external_ref": row["external_ref"],
                    "amount_paise": row["amount_paise"],
                    "due_at": row["due_at"],
                    "status": row["status"],
                }
                for row in obs.invoices
            ],
        }
        try:
            raw = self.complete(_SYSTEM + "\n" + json.dumps(brief))
        except Exception:
            return None
        return parse_tool_json(raw, obs)


def parse_tool_json(raw: str, obs: Observation) -> ToolCall | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    name = payload.get("tool")
    if name not in TOOLS:
        return None
    invoice_id = str(payload.get("invoice_id") or "")
    known = {row["invoice_id"] for row in obs.invoices}
    if invoice_id and invoice_id not in known:
        invoice_id = ""
    days = payload.get("snooze_days", 1)
    if isinstance(days, bool) or not isinstance(days, int):
        days = 1
    days = min(14, max(1, days))
    note = (obs.text or "")[:500] if name == "raise_complaint" else ""
    return ToolCall(name, invoice_id=invoice_id, snooze_days=days, note=note)
