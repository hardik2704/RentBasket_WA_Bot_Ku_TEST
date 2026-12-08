"""Read Rentbasket's pending-payment and defaulter lists.

The bot does not store these rows. Callers send a template from the row
they just received. This module never logs a phone, a name, or the API key.
"""

from __future__ import annotations

LISTS = (
    ("pending_payments", "/pending-payments"),
    ("defaulters", "/defaulters-list"),
)


def fetch_lists(settings, limit: int = 100, getter=None) -> dict:
    key = getattr(settings, "whatsapp_bot_key", "") or ""
    base = getattr(settings, "acapi_base", "") or "https://acapi.rentbasket.com"
    if not key:
        return {"ok": False, "reason": "bot_key_unset", "lists": {}}
    get = getter or _http_get
    headers = {"Accept": "application/json", "X-WhatsApp-Bot-Key": key}
    lists = {}
    for name, path in LISTS:
        url = f"{base}{path}?limit={int(limit)}"
        status, body = get(url, headers)
        lists[name] = {"status": status, "body": body}
    ok = all(row["status"] == 200 for row in lists.values())
    return {"ok": ok, "reason": "" if ok else "upstream", "lists": lists}


def summarize(payload: dict) -> dict:
    """Counts and field paths only. Values are never copied out."""
    lists = {}
    for name, row in (payload.get("lists") or {}).items():
        body = row.get("body")
        rows = _rows(body)
        sample = rows[0] if rows else body
        lists[name] = {
            "status": row.get("status"),
            "count": len(rows) if isinstance(body, (dict, list)) else 0,
            "top": _top_keys(body),
            "fields": _paths(sample),
            "message": body.get("message") if isinstance(body, dict) and row.get("status") != 200 else "",
        }
    return {"ok": payload.get("ok"), "reason": payload.get("reason") or "", "lists": lists}


def _rows(body) -> list:
    if isinstance(body, list):
        return [row for row in body if isinstance(row, dict)]
    if not isinstance(body, dict):
        return []
    for key in (
        "data", "rows", "result", "records", "items", "list",
        "defaulters", "defaulter_list", "pending_payments", "pending_payment_list", "payments",
    ):
        value = body.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
        if isinstance(value, dict):
            nested = _rows(value)
            if nested:
                return nested
    return []


def _top_keys(body) -> list:
    if isinstance(body, list):
        return ["[]"]
    if isinstance(body, dict):
        return sorted(str(key) for key in body.keys())
    return []


def _paths(value, prefix: str = "") -> list:
    if isinstance(value, dict):
        found = []
        for key in sorted(value):
            child = f"{prefix}.{key}" if prefix else str(key)
            found.extend(_paths(value[key], child))
        return found or ([prefix] if prefix else [])
    if isinstance(value, list):
        child = f"{prefix}[]" if prefix else "[]"
        if not value:
            return [child]
        return _paths(value[0], child)
    kind = "null" if value is None else type(value).__name__
    return [f"{prefix}: {kind}" if prefix else kind]


def _http_get(url: str, headers: dict):
    import requests

    try:
        response = requests.get(url, headers=headers, timeout=20)
    except requests.RequestException:
        return 0, None
    try:
        body = response.json()
    except ValueError:
        body = None
    return response.status_code, body
