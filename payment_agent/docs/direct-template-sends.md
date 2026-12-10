# Rentbasket payment reminders: direct template sends

For the developer who sends reminders from Rentbasket's own lists. There is no bot logic here. You read two lists, pick one of nine approved templates for each row, and call the WhatsApp Cloud API with the Phone Number ID and Access Token.

These calls send real WhatsApp messages. The bot's `PAY_SEND_ENABLED` switch does not apply to them. Send your first one to your own number (section 9, `--test-to`).

Customer replies, delivery receipts, and read receipts still go to the webhook on this WhatsApp number, today `https://rentbasket-postsales-test.onrender.com/webhook`. You do not receive them from the send call.

## 1. What you need

| Name | What it is | Where it comes from |
|---|---|---|
| `WA_PHONE_NUMBER_ID` | The number messages are sent from | Meta → WhatsApp → API Setup → Phone number ID |
| `WA_ACCESS_TOKEN` | Token that may send as that number | A System User token with `whatsapp_business_messaging`. The temporary token on API Setup expires after 24 hours. |
| `WABA_ID` | The WhatsApp Business Account that owns the templates | Meta → WhatsApp → API Setup → WhatsApp Business Account ID |
| `PRODUCTION_API_KEY` | Key for the two Rentbasket lists | The team. Same value as the Render env variable. Sent only as `X-WhatsApp-Bot-Key`. |

Never print or commit the token or the key. Log a phone as its last four digits only.

Graph API version used below: `v23.0`.

## 2. Check the nine templates once

```bash
curl -s "https://graph.facebook.com/v23.0/$WABA_ID/message_templates?fields=name,status,language,parameter_format,components&limit=50" \
  -H "Authorization: Bearer $WA_ACCESS_TOKEN"
```

For each of the nine names in section 6, confirm:

- `status` is `APPROVED`
- `language` is `en_IN`. That is the code for English (IND). Sending `en` or `en_US` fails with 132001.
- `parameter_format` is `NAMED`
- The `HEADER` component is `IMAGE` on the six templates marked with an image below. If a template shows no `HEADER`, drop the header block from its send body.
- The URL button reads `https://rzp.io/i/{{1}}`. If it shows a name instead of `{{1}}`, add `"parameter_name"` with that name to the button parameter.

## 3. Read the two lists

```bash
curl -s "https://acapi.rentbasket.com/pending-payments?limit=100" \
  -H "Accept: application/json" \
  -H "X-WhatsApp-Bot-Key: $PRODUCTION_API_KEY"

curl -s "https://acapi.rentbasket.com/defaulters-list?limit=100" \
  -H "Accept: application/json" \
  -H "X-WhatsApp-Bot-Key: $PRODUCTION_API_KEY"
```

A missing or wrong key returns HTTP 401 `{"status": false, "message": "Unauthorised bot request."}`. The host allows 120 calls per rate window. Python's built-in `urllib` with its default client name is blocked by Cloudflare (HTTP 403, error 1010). `curl` and the `requests` library get through.

Both answer `{ "status": true, "data": { ... } }`.

**Pending payments** (`data.header_image`, `data.pending_payment_list[]`)

| Field | Type |
|---|---|
| `name` | string |
| `mobile` | string |
| `deal_id` | integer |
| `amount` | integer |
| `due_date` | string |
| `due_month` | string |
| `pay_link` | string |
| `pay_suffix` | string |
| `invoice.id`, `invoice.number`, `invoice.amount` | integer |
| `invoice.due_date`, `invoice.invoice_date`, `invoice.invoice_link` | string |

**Defaulters** (`data.header_image`, `data.defaulter_list[]`): every field above, plus:

| Field | Type |
|---|---|
| `months_open` | integer, a count |
| `overdue_total` | integer |
| `oldest_due_date` | string |

These lists do not carry an opt-out. If a customer asks to stop, take them off in the master database so they stop appearing here.

## 4. Turn one row into template values

Every value is one line of text. An empty value is rejected by Meta.

| Template value | From the row | Rule |
|---|---|---|
| `name` | `name` | Trimmed. If empty, `there`, so the line reads "Hey there,". |
| `amount` | `amount` | Indian grouping, no `Rs`: `11000` → `11,000`, `150000` → `1,50,000`. Before the first send, open one `invoice.invoice_link` and confirm `amount` is rupees, not paise. |
| `due_date` | `due_date`, else `invoice.due_date` | `2026-11-01` → `01 Nov 2026`. A value already like `01 Nov 2026` is kept. |
| `invoice_id` | `invoice.number`, else `invoice.id` | As text. |
| `pay_link` | `pay_link` | As given. |
| button suffix | `pay_suffix` | Send only if `pay_link` equals `https://rzp.io/i/` + `pay_suffix`. Otherwise the button would open a different page from the link in the text. If every row fails this, the real links use another prefix and the button prefix on the templates has to be filed again. |
| header image | `data.header_image` | One per list. HTTPS JPEG or PNG. Pending list image for `rent_due_*`, defaulter list image for `arrears_*`. |
| `due_month` | `due_month` | `2026-11` → `Nov 2026`. |
| `overdue_amount` | `overdue_total` | Indian grouping. |
| `oldest_due` | `oldest_due_date` | Same date rule as `due_date`. |
| `months_open` | `months_open`, `oldest_due_date`, `due_month` | Count 1: that month, `Nov 2026`. Count 2 or more: `2 months, since Oct 2026`. The list gives a count, not month names, so this is built from the count and the oldest due date. |

`mobile`: digits only. Ten digits get `91` in front. A leading `0` is dropped. Anything that is not then 12 digits starting with `91` is skipped.

## 5. Which template each row gets

Times are IST. Template messages the customer did not ask for go out only between 09:00 and 20:00 IST.

**Pending list**, by days from today to `due_date`:

| Days | Template |
|---|---|
| 3 days ahead | `rent_due_upcoming` |
| today | `rent_due_today` |
| 1 day after | `rent_due_overdue` |
| anything else | nothing today |

**Defaulter list**:

| Row | Template |
|---|---|
| `months_open` is 1 | `arrears_one_month` |
| `months_open` is 2 or more | `arrears_several_months` |
| follow-up run, any count | `arrears_still_open` |

`arrears_one_month` is skipped when `amount` and `overdue_total` are different. That one-month message prints one amount, and the two numbers have to agree before it is sent.

A suggested calendar for defaulters, so no one is sent two reminders on a due-date morning: the first message on the 5th, `arrears_still_open` on the 12th and on the 19th. After the 19th a person takes over. Change the days if your due dates are not near the start of the month. Keep seven days between the three.

At most one reminder per mobile per run. If a mobile is on the defaulter list, it does not also get a pending-list reminder that day.

`rent_payment_received`, `rent_payment_failed`, and `rent_refund_done` are not in these lists. Send them from your payment records when the payment, the failed attempt, or the refund happens. Their values use the same rules as section 4.

## 6. The nine templates

All nine: category Utility, language `en_IN`, named variables, footer `Rentbasket Customer Care`. "Button" is the URL button `Pay now` → `https://rzp.io/i/{{1}}`, at index `0`.

| Template | Image header | Body values, in any order | Button |
|---|---|---|---|
| `rent_due_upcoming` | yes | `name`, `amount`, `due_date`, `pay_link`, `invoice_id` | yes |
| `rent_due_today` | yes | `name`, `amount`, `due_date`, `pay_link`, `invoice_id` | yes |
| `rent_due_overdue` | yes | `name`, `amount`, `due_date`, `pay_link`, `invoice_id` | yes |
| `rent_payment_received` | no | `name`, `amount`, `invoice_id`, `due_date` | no |
| `rent_payment_failed` | no | `name`, `invoice_id`, `amount`, `pay_link`, `due_date` | yes |
| `rent_refund_done` | no | `name`, `amount`, `invoice_id` | no |
| `arrears_one_month` | yes | `name`, `due_month`, `amount`, `due_date`, `pay_link`, `invoice_id` | yes |
| `arrears_several_months` | yes | `name`, `months_open`, `overdue_amount`, `oldest_due`, `pay_link` | yes |
| `arrears_still_open` | yes | `name`, `overdue_amount`, `months_open`, `oldest_due`, `pay_link` | yes |

Every body value has to be sent. A missing one fails with 132000.

## 7. The send call

```bash
curl -s -X POST "https://graph.facebook.com/v23.0/$WA_PHONE_NUMBER_ID/messages" \
  -H "Authorization: Bearer $WA_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d @body.json
```

`body.json` is one of the bodies below. Replace each sample value with the row's value from section 4.

**rent_due_upcoming** (`rent_due_today` and `rent_due_overdue` are the same body with that name)

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "rent_due_upcoming",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "header", "parameters": [ { "type": "image", "image": { "link": "https://<header_image from the pending list>" } } ] },
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "amount", "text": "11,000" },
        { "type": "text", "parameter_name": "due_date", "text": "13 Dec 2026" },
        { "type": "text", "parameter_name": "pay_link", "text": "https://rzp.io/i/abc123XYZ" },
        { "type": "text", "parameter_name": "invoice_id", "text": "1042" }
      ] },
      { "type": "button", "sub_type": "url", "index": "0", "parameters": [ { "type": "text", "text": "abc123XYZ" } ] }
    ]
  }
}
```

**rent_payment_received**

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "rent_payment_received",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "amount", "text": "11,000" },
        { "type": "text", "parameter_name": "invoice_id", "text": "1042" },
        { "type": "text", "parameter_name": "due_date", "text": "01 Dec 2026" }
      ] }
    ]
  }
}
```

**rent_payment_failed**

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "rent_payment_failed",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "invoice_id", "text": "1042" },
        { "type": "text", "parameter_name": "amount", "text": "11,000" },
        { "type": "text", "parameter_name": "pay_link", "text": "https://rzp.io/i/abc123XYZ" },
        { "type": "text", "parameter_name": "due_date", "text": "01 Dec 2026" }
      ] },
      { "type": "button", "sub_type": "url", "index": "0", "parameters": [ { "type": "text", "text": "abc123XYZ" } ] }
    ]
  }
}
```

**rent_refund_done**

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "rent_refund_done",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "amount", "text": "11,000" },
        { "type": "text", "parameter_name": "invoice_id", "text": "1042" }
      ] }
    ]
  }
}
```

**arrears_one_month**

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "arrears_one_month",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "header", "parameters": [ { "type": "image", "image": { "link": "https://<header_image from the defaulter list>" } } ] },
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "due_month", "text": "Nov 2026" },
        { "type": "text", "parameter_name": "amount", "text": "11,000" },
        { "type": "text", "parameter_name": "due_date", "text": "01 Nov 2026" },
        { "type": "text", "parameter_name": "pay_link", "text": "https://rzp.io/i/abc123XYZ" },
        { "type": "text", "parameter_name": "invoice_id", "text": "1042" }
      ] },
      { "type": "button", "sub_type": "url", "index": "0", "parameters": [ { "type": "text", "text": "abc123XYZ" } ] }
    ]
  }
}
```

**arrears_several_months** (`arrears_still_open` is the same body with that name)

```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "919800000001",
  "type": "template",
  "template": {
    "name": "arrears_several_months",
    "language": { "code": "en_IN" },
    "components": [
      { "type": "header", "parameters": [ { "type": "image", "image": { "link": "https://<header_image from the defaulter list>" } } ] },
      { "type": "body", "parameters": [
        { "type": "text", "parameter_name": "name", "text": "Vijay" },
        { "type": "text", "parameter_name": "months_open", "text": "2 months, since Oct 2026" },
        { "type": "text", "parameter_name": "overdue_amount", "text": "22,000" },
        { "type": "text", "parameter_name": "oldest_due", "text": "01 Oct 2026" },
        { "type": "text", "parameter_name": "pay_link", "text": "https://rzp.io/i/abc123XYZ" }
      ] },
      { "type": "button", "sub_type": "url", "index": "0", "parameters": [ { "type": "text", "text": "abc123XYZ" } ] }
    ]
  }
}
```

## 8. Reading the answer

A send Meta accepted:

```json
{ "messaging_product": "whatsapp", "contacts": [ { "input": "919800000001", "wa_id": "919800000001" } ], "messages": [ { "id": "wamid.HBgM..." } ] }
```

Keep the `wamid` with the mobile, the template name, and the date in your own records. That is how you answer "was this person reminded". Accepted does not mean delivered. Delivered and read arrive later at the webhook.

| Error code | Meaning | Fix |
|---|---|---|
| 190 | Token expired or wrong | Use the System User token |
| 132000 | Wrong number of values | Send every body value in section 6, and the button when the template has one |
| 132001 | Template not found in that language, or not approved | `language.code` must be `en_IN`. Check section 2. |
| 132012 | A value has the wrong shape | Header must be an image link. Body values are text. |
| 131026 | Could not be delivered to that number | Not on WhatsApp, or an old WhatsApp version. Do not retry the same day. |
| 131056 | Too many messages to the same number too fast | Wait and send that one again later |
| 131030 | Number not on the test allow list | Only when sending from a Meta test number |

The number can only start conversations with a limited count of new people each 24 hours. The current limit is in WhatsApp Manager → the phone number → Messaging limit.

## 9. Reference script

Python 3.10+, with `requests` installed. Dry run by default. It reads both lists, picks the template from section 5, builds the bodies from section 7, and prints one line per row with the phone masked. Nothing is sent without `--send`. It will not send outside 09:00–20:00 IST.

```bash
export PRODUCTION_API_KEY=...        # never commit
export WA_PHONE_NUMBER_ID=...
export WA_ACCESS_TOKEN=...

python3 send_reminders.py --list both                      # see what would go out today
python3 send_reminders.py --list both --send --test-to 919XXXXXXXXX --limit 1   # one real message, to your phone
python3 send_reminders.py --list pending --send            # the 3-day, due-day, day-after reminders
python3 send_reminders.py --list defaulters --send         # the 5th: first defaulter message
python3 send_reminders.py --list defaulters --followup --send   # the 12th and the 19th
```

Every printed line is JSON: `source`, `deal_id`, `to` (last four digits), `template`, then `skip` with the reason, `ready` on a dry run, or `ok` with the `wamid`. A skipped row was not sent.

`send_reminders.py`:

```python
"""Send Rentbasket payment reminders straight from the two master lists.

Dry run by default. Nothing is sent without --send.

    python3 send_reminders.py --list pending
    python3 send_reminders.py --list defaulters
    python3 send_reminders.py --list defaulters --followup
    python3 send_reminders.py --list both --send --test-to 919XXXXXXXXX --limit 1
    python3 send_reminders.py --list both --send

Environment: WA_PHONE_NUMBER_ID, WA_ACCESS_TOKEN, PRODUCTION_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests

GRAPH = "https://graph.facebook.com/v23.0"
ACAPI = "https://acapi.rentbasket.com"
LANG = "en_IN"
BUTTON_PREFIX = "https://rzp.io/i/"
IST = timezone(timedelta(hours=5, minutes=30))
SEND_START_HOUR = 9
SEND_END_HOUR = 20

WITH_IMAGE = {
    "rent_due_upcoming", "rent_due_today", "rent_due_overdue",
    "arrears_one_month", "arrears_several_months", "arrears_still_open",
}
WITH_BUTTON = WITH_IMAGE | {"rent_payment_failed"}

BODY_VARS = {
    "rent_due_upcoming": ("name", "amount", "due_date", "pay_link", "invoice_id"),
    "rent_due_today": ("name", "amount", "due_date", "pay_link", "invoice_id"),
    "rent_due_overdue": ("name", "amount", "due_date", "pay_link", "invoice_id"),
    "rent_payment_received": ("name", "amount", "invoice_id", "due_date"),
    "rent_payment_failed": ("name", "invoice_id", "amount", "pay_link", "due_date"),
    "rent_refund_done": ("name", "amount", "invoice_id"),
    "arrears_one_month": ("name", "due_month", "amount", "due_date", "pay_link", "invoice_id"),
    "arrears_several_months": ("name", "months_open", "overdue_amount", "oldest_due", "pay_link"),
    "arrears_still_open": ("name", "overdue_amount", "months_open", "oldest_due", "pay_link"),
}


class Skip(Exception):
    pass


def inr(value) -> str:
    """11000 -> 11,000 and 150000 -> 1,50,000."""
    if isinstance(value, bool) or value is None:
        raise Skip("amount_missing")
    number = int(value)
    sign, digits = ("-", str(-number)) if number < 0 else ("", str(number))
    if len(digits) <= 3:
        return sign + digits
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join(groups + [tail])


def read_date(value) -> date | None:
    text = str(value or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    for pattern in ("%d %b %Y", "%d %B %Y", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def show_date(value) -> str:
    parsed = read_date(value)
    if parsed:
        return parsed.strftime("%d %b %Y")
    text = " ".join(str(value or "").split())
    if not text:
        raise Skip("date_missing")
    return text


def show_month(value) -> str:
    text = " ".join(str(value or "").split())
    if re.match(r"^\d{4}-\d{2}$", text):
        return datetime.strptime(text, "%Y-%m").strftime("%b %Y")
    parsed = read_date(text)
    if parsed:
        return parsed.strftime("%b %Y")
    if not text:
        raise Skip("month_missing")
    return text


def to_mobile(value) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if not (len(digits) == 12 and digits.startswith("91")):
        raise Skip("mobile_unreadable")
    return digits


def mask(mobile: str) -> str:
    return "…" + mobile[-4:] if mobile else "…"


def one_line(value) -> str:
    return " ".join(str(value or "").split())


def invoice_label(row: dict) -> str:
    invoice = row.get("invoice") or {}
    label = invoice.get("number") or invoice.get("id")
    if label in (None, ""):
        raise Skip("invoice_missing")
    return str(label)


def link_parts(row: dict) -> tuple[str, str]:
    link = one_line(row.get("pay_link"))
    suffix = one_line(row.get("pay_suffix"))
    if not link or not suffix:
        raise Skip("pay_link_missing")
    if link != BUTTON_PREFIX + suffix:
        raise Skip("pay_link_not_rzp_i")
    return link, suffix


def months_text(row: dict) -> str:
    count = int(row.get("months_open") or 0)
    if count <= 1:
        return show_month(row.get("due_month") or row.get("oldest_due_date"))
    return f"{count} months, since {show_month(row.get('oldest_due_date'))}"


def pending_template(row: dict, today: date) -> str:
    due = read_date(row.get("due_date") or (row.get("invoice") or {}).get("due_date"))
    if due is None:
        raise Skip("due_date_unreadable")
    days = (due - today).days
    if days == 3:
        return "rent_due_upcoming"
    if days == 0:
        return "rent_due_today"
    if days == -1:
        return "rent_due_overdue"
    raise Skip(f"not_today_due_in_{days}_days")


def defaulter_template(row: dict, followup: bool) -> str:
    if followup:
        return "arrears_still_open"
    return "arrears_several_months" if int(row.get("months_open") or 0) >= 2 else "arrears_one_month"


def values_for(template: str, row: dict) -> dict:
    name = one_line(row.get("name")) or "there"
    values = {"name": name}
    if template.startswith("rent_due_"):
        values["amount"] = inr(row.get("amount"))
        values["due_date"] = show_date(row.get("due_date") or (row.get("invoice") or {}).get("due_date"))
        values["invoice_id"] = invoice_label(row)
        values["pay_link"], values["_suffix"] = link_parts(row)
    elif template == "arrears_one_month":
        amount, total = row.get("amount"), row.get("overdue_total")
        if total not in (None, "") and amount not in (None, "") and int(total) != int(amount):
            raise Skip("one_month_amount_differs_from_overdue_total")
        values["due_month"] = show_month(row.get("due_month"))
        values["amount"] = inr(amount if amount not in (None, "") else total)
        values["due_date"] = show_date(row.get("due_date") or (row.get("invoice") or {}).get("due_date"))
        values["invoice_id"] = invoice_label(row)
        values["pay_link"], values["_suffix"] = link_parts(row)
    elif template in {"arrears_several_months", "arrears_still_open"}:
        values["months_open"] = months_text(row)
        values["overdue_amount"] = inr(row.get("overdue_total"))
        values["oldest_due"] = show_date(row.get("oldest_due_date"))
        values["pay_link"], values["_suffix"] = link_parts(row)
    else:
        raise Skip("template_not_from_lists")
    return values


def payload(template: str, mobile: str, values: dict, header_image: str) -> dict:
    components = []
    if template in WITH_IMAGE:
        if not header_image.startswith("https://"):
            raise Skip("header_image_missing")
        components.append({"type": "header", "parameters": [{"type": "image", "image": {"link": header_image}}]})
    components.append({
        "type": "body",
        "parameters": [
            {"type": "text", "parameter_name": key, "text": values[key]}
            for key in BODY_VARS[template]
        ],
    })
    if template in WITH_BUTTON:
        components.append({
            "type": "button", "sub_type": "url", "index": "0",
            "parameters": [{"type": "text", "text": values["_suffix"]}],
        })
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": mobile,
        "type": "template",
        "template": {"name": template, "language": {"code": LANG}, "components": components},
    }


def fetch(path: str, key: str, limit: int) -> dict:
    response = requests.get(
        f"{ACAPI}{path}?limit={limit}",
        headers={"Accept": "application/json", "X-WhatsApp-Bot-Key": key},
        timeout=30,
    )
    if response.status_code != 200:
        raise SystemExit(f"{path} returned HTTP {response.status_code}: {response.text[:120]}")
    return response.json().get("data") or {}


def plan(defaulters: dict, pending: dict, today: date, followup: bool) -> list[dict]:
    jobs, taken = [], set()
    sources = (
        ("defaulters", defaulters.get("defaulter_list") or [], defaulters.get("header_image") or ""),
        ("pending", pending.get("pending_payment_list") or [], pending.get("header_image") or ""),
    )
    for source, rows, header_image in sources:
        for row in rows:
            job = {"source": source, "deal_id": row.get("deal_id"), "mobile": "", "template": "", "skip": ""}
            try:
                job["mobile"] = to_mobile(row.get("mobile"))
                if job["mobile"] in taken:
                    raise Skip("already_has_a_reminder_today")
                if source == "defaulters":
                    job["template"] = defaulter_template(row, followup)
                else:
                    job["template"] = pending_template(row, today)
                values = values_for(job["template"], row)
                job["payload"] = payload(job["template"], job["mobile"], values, header_image)
                taken.add(job["mobile"])
            except Skip as reason:
                job["skip"] = str(reason)
            jobs.append(job)
    return jobs


def send(job: dict, phone_number_id: str, token: str, test_to: str) -> dict:
    body = json.loads(json.dumps(job["payload"]))
    if test_to:
        body["to"] = test_to
    response = requests.post(
        f"{GRAPH}/{phone_number_id}/messages",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=body,
        timeout=30,
    )
    data = response.json() if response.content else {}
    if response.status_code == 200:
        return {"ok": True, "wamid": ((data.get("messages") or [{}])[0]).get("id", "")}
    error = data.get("error") or {}
    return {"ok": False, "code": error.get("code"), "error": error.get("message", "")[:160]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", choices=("pending", "defaulters", "both"), default="both")
    parser.add_argument("--followup", action="store_true", help="defaulters get arrears_still_open")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--test-to", default="", help="send every message to this number instead")
    parser.add_argument("--limit", type=int, default=0, help="stop after this many sends")
    parser.add_argument("--date", default="", help="pretend today is YYYY-MM-DD (IST)")
    args = parser.parse_args()

    now = datetime.now(IST)
    today = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else now.date()
    key = os.environ.get("PRODUCTION_API_KEY", "")
    if not key:
        raise SystemExit("PRODUCTION_API_KEY is not set")
    defaulters = fetch("/defaulters-list", key, 100) if args.list in {"defaulters", "both"} else {}
    pending = fetch("/pending-payments", key, 100) if args.list in {"pending", "both"} else {}
    jobs = plan(defaulters, pending, today, args.followup)

    if args.send:
        if not (SEND_START_HOUR <= now.hour < SEND_END_HOUR):
            raise SystemExit("Outside 09:00-20:00 IST. Nothing sent.")
        phone_number_id = os.environ.get("WA_PHONE_NUMBER_ID", "")
        token = os.environ.get("WA_ACCESS_TOKEN", "")
        if not phone_number_id or not token:
            raise SystemExit("WA_PHONE_NUMBER_ID and WA_ACCESS_TOKEN must be set")
    test_to = to_mobile(args.test_to) if args.test_to else ""

    sent = 0
    for job in jobs:
        line = {"source": job["source"], "deal_id": job["deal_id"], "to": mask(job["mobile"]), "template": job["template"]}
        if job["skip"]:
            line["skip"] = job["skip"]
        elif args.send and (not args.limit or sent < args.limit):
            line.update(send(job, phone_number_id, token, test_to))
            sent += 1
            time.sleep(0.2)
        else:
            line["ready"] = True
        print(json.dumps(line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```
