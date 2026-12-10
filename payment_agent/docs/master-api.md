# Master database is the store

Not built yet. The next session implements this. Do not add Firestore or memory as the place a bill lives.

The Render service `https://rentbasket-postsales-test.onrender.com` is what Meta calls for Ku's current number. Ku's sales bot does not see those messages until the callback URL is pointed back at the sales service. The desk is not in this path.

Nine Utility templates are already filed from `whatsapp-template-catalog.md`. The brand in them is Rentbasket. `rent_refund_done` is the two-line body with `name`, `amount`, and `invoice_id` only. `technician_booked` and the other FixFirst templates stay on the FixFirst account. `PAY_SEND_ENABLED` stays false until those nine show Active and a person has approved the wording.

## Rule

The master database owns the customer, the bill, the defaulter list, and the complaint. The bot receives a snapshot, sends WhatsApp, and posts the result back. When the HTTP call ends, the bot has nothing it must remember about that customer.

WhatsApp retries are handled by the master, not by a local table. Every event has an `event_id`. A second post of the same id returns `duplicate: true` and the bot sends nothing again.

Amounts in templates are display strings (`11,000`). The master does the sum. The bot does not recompute rent, GST, or a defaulter total.

Unsolicited templates still go out only between 09:00 and 20:00 IST. If a send is requested at night, the bot returns `sent: false` and `reason: quiet_hours`. It does not keep the request for morning. The master calls again in the window.

Sending the nine templates straight from these lists, without the bot, is `payment_agent/docs/direct-template-sends.md`.

## The two lists that exist today

These are the reads. The key is Render env `PRODUCTION_API_KEY`, sent as `X-WhatsApp-Bot-Key`. It is read in `payment_agent/config.py` and called from `payment_agent/acapi_lists.py`. A missing or wrong key returns HTTP 401 `{"status": false, "message": "Unauthorised bot request."}`. The host allows 120 of these calls per window. Nothing from either list is written into memory or Firestore.

| List | URL | Templates it feeds |
|---|---|---|
| Pending payments | `GET https://acapi.rentbasket.com/pending-payments?limit=100` | `rent_due_upcoming`, `rent_due_today`, `rent_due_overdue` |
| Defaulters | `GET https://acapi.rentbasket.com/defaulters-list?limit=100` | `arrears_one_month`, `arrears_several_months`, `arrears_still_open` |

`GET /master/schema` on the bot reports the field names and the row count only. A confirmed call on 8 Dec 2026 returned HTTP 200 for both lists. Each body is `{ "status": true, "data": { ... } }`.

Pending rows are `data.pending_payment_list[]`: `name`, `mobile`, `deal_id`, `amount`, `due_date`, `due_month`, `pay_link`, `pay_suffix`, and `invoice` (`id`, `number`, `amount`, `due_date`, `invoice_date`, `invoice_link`). One `data.header_image` covers the whole list.

Defaulter rows are `data.defaulter_list[]` with those same fields plus `months_open` (a count), `overdue_total`, and `oldest_due_date`. There is no comma-separated month list. `{{months_open}}` has to be built from `due_month`, `oldest_due_date`, and that count.

`amount`, `invoice.amount`, and `overdue_total` are integers. The templates print a formatted string such as `11,000`.

These two URLs do not accept a payment, a complaint, or an opt-out. A customer reply still has to be posted somewhere else. Until that write URL exists, the bot can read who to remind and cannot tell the master that someone said they already paid.

**Bot writes an outcome** after a reply or a failed send, once a write URL exists:

`POST {PAY_MASTER_API_URL}/whatsapp/events`

## Fields the master must be able to return

| Field | Sample | Role |
|---|---|---|
| `customer_id` | `C-1042` | On every event the bot posts back. Not printed. |
| `profile_name` | `Vijay` | `{{name}}` |
| `mobile` | `9198…` | Who receives the message. Not printed. |
| `found` | `true` or `false` | `false` means this phone has no Rentbasket bill. |
| `invoice_id` | `RENT-1042` | One month. |
| `due_month` | `Nov 2026` | One month. |
| `due_date_display` | `01 Nov 2026` | |
| `amount_display` | `11,000` | One month, no `Rs` prefix. |
| `open_months` | `1` or `3` | Chooses the arrears template. Not printed. |
| `months_open` | `Sep 2026, Oct 2026` | Printed when more than one month is open. |
| `overdue_amount` | `22,000` | Sum of still-open previous months. |
| `oldest_due` | `01 Sep 2026` | |
| `status` | `open` | Master stops sending once this is `paid`. |
| `pay_link` | `https://rzp.io/i/abc123XYZ` | Full link in the body. |
| `pay_suffix` | `abc123XYZ` | Button ending after `https://rzp.io/i/`. |
| `header_image_url` | HTTPS JPEG or PNG | Pending Due image, or Still Open image. |
| `opted_out` | `false` | Master leaves opted-out numbers out of `POST /outbound`. |

One open month uses that month's own pay link. Several open months use one pay link for `overdue_amount`.

## What each outbound template needs

`POST /outbound` body is `event_id`, `template`, and the fields below. The bot returns `sent`, `reason`, and `wa_message_id`. It does not insert a bill.

| Template | When the master calls | Fields besides `mobile` and `profile_name` |
|---|---|---|
| `rent_due_upcoming` | 3 days before the due date | `amount_display`, `due_date_display`, `pay_link`, `pay_suffix`, `invoice_id`, `header_image_url` |
| `rent_due_today` | The due date | `amount_display`, `due_date_display`, `pay_link`, `pay_suffix`, `invoice_id` |
| `rent_due_overdue` | The day after the due date, only if that month has not rolled into the defaulter list | `amount_display`, `due_date_display`, `pay_link`, `pay_suffix`, `invoice_id`, `header_image_url` |
| `rent_payment_received` | Master has marked the bill paid from the gateway | `amount_display`, `invoice_id`, `due_date_display` |
| `rent_payment_failed` | Gateway says the attempt failed. Status stays `open`. | `invoice_id`, `amount_display`, `pay_link`, `pay_suffix`, `due_date_display` |
| `rent_refund_done` | Master has recorded a refund | `amount_display`, `invoice_id` |
| `arrears_one_month` | A previous month is still open. Not the day-after reminder. | `due_month`, `amount_display`, `due_date_display`, `pay_link`, `pay_suffix`, `invoice_id`, `header_image_url` |
| `arrears_several_months` | Two or more previous months are open. Do not also send `arrears_one_month`. | `months_open`, `overdue_amount`, `oldest_due`, `pay_link`, `pay_suffix`, `header_image_url` |
| `arrears_still_open` | 7 days after an arrears template, and once more 7 days later. Then a person. | `overdue_amount`, `months_open`, `oldest_due`, `pay_link`, `pay_suffix`, `header_image_url` |

After the second `arrears_still_open`, the master stops calling and sets the account aside for a person. The bot does not count those sends.

## What a customer message writes back

WhatsApp `POST /webhook` arrives. The bot `GET`s the customer by phone. Then it posts one event and sends the session reply. A template is not used for that reply. The customer is inside the 24-hour window.

`GET` shape:

```json
{
  "found": true,
  "customer_id": "C-1042",
  "profile_name": "Vijay",
  "opted_out": false,
  "open_bills": [],
  "defaulter": null
}
```

`open_bills` holds the current-month objects. `defaulter` is null, or the several-month object. `found: false` means there is no bill. The reply is the existing "no open payment" line. The bot still posts `unknown_phone` so the master can see the number.

`POST /whatsapp/events` body always has `event_id` (the WhatsApp message id), `mobile`, `customer_id`, and `type`.

| Customer said or tapped | `type` the bot posts | Master updates | Master must not |
|---|---|---|---|
| A real product problem, more than the one word "complaint" | `complaint_opened` with `summary` | Open a service ticket | Mark a bill paid. FixFirst already has the technician templates. |
| The one word "complaint" | nothing | nothing | The bot asks for the detail and does not store a ticket. |
| "I already paid" | `customer_claims_paid` with `invoice_id` when the GET showed one open bill | Store the claim | Set `status` to `paid`. Only the gateway does that. |
| Pay now | `pay_link_requested` with `invoice_id` | Keep `status` as it is | Invent a new link. The bot resends only the link the GET just returned. |
| "How much" or "status" | nothing | nothing | The reply is spoken from the GET. No write. |
| Wrong amount | `dispute_opened` with `invoice_id` | Pause further `POST /outbound` for that bill | Mark it paid. |
| Stop | `opted_out` | Set `opted_out` and drop the number from later sends | Delete the customer. |
| Start | `opted_in` | Clear `opted_out` | Send a template in that same turn. |

If the master says `duplicate: true`, the bot returns 200 to Meta and does not send a second reply.

## What the gateway writes

Razorpay and Cashfree still hit the bot only to verify the signature. The bot posts the verified event and does not decide the new status.

| Gateway fact | `type` | Master updates |
|---|---|---|
| Payment captured, paise equal the bill | `payment_captured` with `amount_paise`, `pg_payment_id`, `invoice_id` | `status = paid`, then the master calls `POST /outbound` with `rent_payment_received` |
| Amount differs or the bill is already paid | `payment_ignored` with the reason | Nothing on the bill |
| Attempt failed | `payment_failed` | Status stays `open`. Master may call `rent_payment_failed`. |
| Refund | `refund_processed` with `amount_paise` and `pg_refund_id` | Record the refund once per `pg_refund_id`, then call `rent_refund_done` |

## Next session, in this order

1. Add `PAY_MASTER_API_URL` and `PAY_MASTER_API_KEY` in `payment_agent/config.py` only.
2. A test double stands in for the master. No live Rentbasket URL is required to prove the contract.
3. Inbound: GET, choose the tool, POST the event, session reply. No insert into `pay_invoices`.
4. `POST /outbound`: send the one template in the body, or refuse it for quiet hours or a missing field. No insert.
5. Leave `POST /invoices` in place until this path is the one the Render service uses. Do not turn `PAY_SEND_ENABLED` on in that change.

Do not point this work at `graph_nodes.py`. Do not import `desk`. Do not file more templates.
