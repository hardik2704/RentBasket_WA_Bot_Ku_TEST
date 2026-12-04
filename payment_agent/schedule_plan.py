"""Which templates fire, and when. Unsolicited slots stay inside 09:00–20:00 IST."""

from __future__ import annotations

from datetime import datetime, timedelta

from payment_agent.timeutil import IST, at_ist, jitter_seconds, next_send_time, parse_when, to_utc_iso

# Day offset from the due date's reminder hour.
_LADDERS = {
    "epl": (("upcoming", -3), ("due", 0), ("overdue", 1)),
    "order_details": (("upcoming_notice", -3), ("order_details", 0), ("overdue_notice", 1)),
    "both": (("upcoming", -3), ("order_details", 0), ("overdue", 1)),
}

REMINDER_KEYS = {
    "upcoming",
    "due",
    "overdue",
    "upcoming_notice",
    "overdue_notice",
    "order_details",
}


def pay_template_for(mode: str) -> str:
    if mode in {"order_details", "both"}:
        return "order_details"
    return "due"


def plan_reminders(invoice: dict, *, now: datetime, phone: str, hour: int,
                   quiet_start: int, quiet_end: int, jitter: int) -> list[tuple[str, str]]:
    """Future slots. If every slot is already past, one pay template at the next open window."""
    due_morning = at_ist(parse_when(invoice["due_at"]), hour)
    now_local = now.astimezone(IST)
    slots: list[tuple[str, str]] = []
    for key, offset in _LADDERS[invoice["mode"]]:
        when = due_morning + timedelta(days=offset, seconds=jitter_seconds(phone, jitter))
        when = next_send_time(when, phone, start=quiet_start, end=quiet_end, jitter=jitter)
        if when >= now_local:
            slots.append((key, to_utc_iso(when)))
    if slots:
        return slots
    when = next_send_time(now_local, phone, start=quiet_start, end=quiet_end, jitter=jitter)
    return [(pay_template_for(invoice["mode"]), to_utc_iso(when))]
