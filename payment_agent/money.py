"""Integer paise. This bot does not compute rent, GST, or deposits.

Those formulas stay in Ku's cart_builder.py. A payment reminder stores the
amount the billing system already decided.
"""

from __future__ import annotations


class MoneyError(ValueError):
    pass


def require_paise(value, field: str, *, allow_zero: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MoneyError(f"{field} must be an integer number of paise")
    if value < 0 or (value == 0 and not allow_zero):
        raise MoneyError(f"{field} must be a positive number of paise")
    # Signed MySQL INT. A wider column would accept more; this cap matches schema.sql.
    if value > 2_147_483_647:
        raise MoneyError(f"{field} is above the cap")
    return value


def _indian_group(rupees: int) -> str:
    text = str(rupees)
    if len(text) <= 3:
        return text
    head, tail = text[:-3], text[-3:]
    parts: list[str] = []
    while len(head) > 2:
        parts.append(head[-2:])
        head = head[:-2]
    if head:
        parts.append(head)
    parts.reverse()
    return ",".join(parts) + "," + tail


def format_inr(paise: int) -> str:
    """``199900`` -> ``1,999.00``. No currency symbol; the template supplies Rs."""
    paise = require_paise(paise, "amount_paise", allow_zero=True)
    rupees, frac = divmod(paise, 100)
    return f"{_indian_group(rupees)}.{frac:02d}"
