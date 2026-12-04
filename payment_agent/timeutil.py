"""UTC strings and the 09:00–20:00 IST window for unsolicited sends.

A customer who messages us is inside the service window; those replies are
not clamped. Reminders, receipts, and refund notices are.
"""

from __future__ import annotations

import zlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


class TimeError(ValueError):
    pass


def to_utc_iso(when: datetime) -> str:
    if when.tzinfo is None:
        when = when.replace(tzinfo=IST)
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_when(value: str) -> datetime:
    """ISO datetime, or ``YYYY-MM-DD`` meaning that calendar day in IST."""
    raw = (value or "").strip()
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        year, month, day = (int(part) for part in raw.split("-"))
        return datetime(year, month, day, tzinfo=IST)
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise TimeError("due_at must be YYYY-MM-DD or an ISO datetime") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed


def window_ok(start: int, end: int) -> bool:
    return 0 <= start < end <= 24


def in_window(when: datetime, start: int, end: int) -> bool:
    local = when.astimezone(IST)
    return start <= local.hour < end


def jitter_seconds(phone: str, span: int) -> int:
    if span <= 0:
        return 0
    return zlib.crc32((phone or "").encode("utf-8")) % span


def next_send_time(when: datetime, phone: str, *, start: int, end: int, jitter: int) -> datetime:
    """Push ``when`` into the IST window. Jitter is applied only when we move it."""
    local = when.astimezone(IST)
    if not window_ok(start, end) or in_window(local, start, end):
        return local
    target = local
    if local.hour >= end:
        target = local + timedelta(days=1)
    opens = target.replace(hour=start, minute=0, second=0, microsecond=0)
    return opens + timedelta(seconds=jitter_seconds(phone, jitter))


def at_ist(day_source: datetime, hour: int) -> datetime:
    local = day_source.astimezone(IST)
    return local.replace(hour=hour, minute=0, second=0, microsecond=0)
