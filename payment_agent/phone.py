"""Indian phone numbers for the payments bot. Logs only ever see the mask."""

from __future__ import annotations


class PhoneError(ValueError):
    pass


def to_e164(raw: str) -> str:
    """Digits only, with 91 added to a 10-digit Indian mobile."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    if len(digits) == 11 and digits.startswith("0"):
        digits = "91" + digits[1:]
    if not digits.isdigit() or not 12 <= len(digits) <= 15:
        raise PhoneError("phone must be a 10-digit Indian mobile or 12–15 digits with country code")
    return digits


def mask(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 4:
        return "xxxx"
    return ("x" * (len(digits) - 4)) + digits[-4:]
