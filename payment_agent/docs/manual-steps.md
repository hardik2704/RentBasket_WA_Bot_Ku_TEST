# What you do by hand

The code is in the repo. Nothing below can be done from this repository, because each step needs your Meta account, your payment gateway, or your Firebase project.

Do not set `PAY_SEND_ENABLED=true` until steps 4 and 5 are finished.

## 1. A separate WhatsApp number

Use a different phone number from Ku. Same WABA is fine. Same number is not: quality rating, the 24-hour window, and webhook traffic would be shared with the sales bot.

In Meta Business Suite / the developer app that pays Meta directly (Cloud API, no BSP):

- Add the payments phone number and copy its Phone Number ID into `PAY_PHONE_NUMBER_ID`.
- Create a system-user token with `whatsapp_business_messaging` and `whatsapp_business_management`. Put it in `PAY_ACCESS_TOKEN`. This is not Ku's `ACCESS_TOKEN`.
- Copy the WhatsApp Business Account ID into `PAY_WABA_ID`.
- Set `PAY_VERIFY_TOKEN` to a new random string.
- Copy the Meta app secret into `PAY_APP_SECRET`. `POST /webhook` rejects every body until that secret matches `X-Hub-Signature-256`.

Deploy this process on its own service (second Render service or a second container). Start command, from the repo root:

```bash
gunicorn payment_agent.server:app --workers 2 --threads 4 --timeout 60
```

Point the Meta webhook at `https://<payments-host>/webhook` and subscribe to `messages`. Ku's webhook URL stays where it is.

## 2. Pick the payment rail

Fastest path, and the one that needs the least from Meta: **Enhanced Payment Links on Razorpay**.

- Razorpay production account (test-mode links do not render the in-app card).
- `PAY_RAZORPAY_KEY_ID`, `PAY_RAZORPAY_KEY_SECRET`.
- Webhook secret in `PAY_RAZORPAY_WEBHOOK_SECRET`.
- Razorpay webhook URL `https://<payments-host>/gateway/razorpay`.
- Events: `payment_link.paid`, `payment_link.expired`, `payment_link.cancelled`, `payment.failed`, `refund.processed`.
- Turn Razorpay's own SMS/email reminders off for these links. This bot sends the WhatsApp templates. `mint_link: true` on `POST /invoices` already asks Razorpay not to notify.

PayU or Cashfree also work for Enhanced Payment Links, but Meta has to allowlist the messaging account. Send your Meta contact:

- Messaging account ID (WABA id)
- One sample production payment link
- The gateway name

Cashfree callbacks go to `POST /gateway/cashfree` (`x-webhook-timestamp`, `x-webhook-signature`). If their payload does not match the fields in `gateways.parse_cashfree`, post a normalized event to `POST /events` instead of waiting on a guess.

Use **order details / deep integration** only when you need refunds or payment status from WhatsApp itself (Razorpay, PayU, Billdesk, Zaakpay):

- The gateway account owner authorizes the link in Meta Business Suite.
- Put their configuration name in each invoice as `configuration_name`.
- Fill `PAY_IMPORTER_*`. Order details are rejected without them.
- WhatsApp payment-status webhooks arrive on the same `/webhook`. This bot reads `statuses[].type = payment`.

`mode` on an invoice:

- `epl` — three Enhanced Payment Link templates (upcoming, due, overdue), plus receipt / failed / refund templates when those events happen.
- `order_details` — notice templates plus the Review and Pay order-details template on the due date.
- `both` — upcoming and overdue are Enhanced Payment Links; the due date is the order-details template. This is the maximum set that does not ask twice on the same morning.

Checkout-button templates are not included. They are marketing messages for buying a product, not a bill reminder.

## 3. Firebase

Same Firebase project as Ku is fine. Collections are `pay_*`, not `users/`.

- Put the service account in `PAY_FIREBASE_CREDENTIALS_JSON` (base64) or `PAY_FIREBASE_CREDENTIALS_PATH`.
- Create the composite index the first due-query asks for: collection `pay_schedules`, fields `status` ascending and `scheduled_for` ascending. Firestore prints the create-index link in the error log.
- Later MySQL: run `payment_agent/schema.sql`, then export with `payment_agent.mysql_export.to_sql`. Amounts are already integer paise. Timestamps are already `YYYY-MM-DDTHH:MM:SSZ`.

`PAY_STORE=memory` is only for a local demo. It forgets bills when the process stops.

## 4. Approve the draft copy

Read `docs/templates.md` and `payment_agent/agent/copy.py`. Change the wording in `template_definitions.py` if you want different text, then submit. Do not turn sends on with copy you have not read.

## 5. Submit the templates and wait until they are ACTIVE

```bash
PYTHONPATH=. python -m payment_agent.submit_templates
```

That prints the JSON and does not call Meta. After you are happy with the wording:

```bash
PYTHONPATH=. python -m payment_agent.submit_templates --submit
```

Enhanced Payment Link templates must have **no header** and **exactly one** dynamic URL button. The button prefix has to equal `PAY_EPL_URL_PREFIX` (`https://rzp.io/i/` for the default Razorpay short links). The bot sends only the suffix.

Order-details button type is `ORDER_DETAILS`, label `Review and Pay`. Order-status button type is `ORDER_STATUS`. If WhatsApp Manager rejects a label, use the label it offers and keep the type. If a template's name changes, set the matching `PAY_TEMPLATE_*` variable. An empty name skips that template.

Utility templates only. No marketing copy in the body, or Meta will re-categorise them and they will cost more and hit marketing limits.

## 6. Secrets and a first bill to yourself

- `PAY_API_SECRET` from `openssl rand -hex 32`.
- `PAY_SEND_ENABLED` still false while you create one invoice for your own mobile and confirm the schedule rows in Firestore (`pay_schedules`).
- Call `POST /schedules/run` with the bearer token. While sends are off it reports `skipped: send_disabled` and does not call Meta.
- When every template you intend to use is ACTIVE, set `PAY_SEND_ENABLED=true` and `PAY_SESSION_REPLIES_ENABLED=true`, restart, and run the scheduler again. Or leave a cron on `POST /schedules/run` every minute. Quiet hours are 09:00–20:00 IST either way.
- Pay the link yourself. Razorpay should hit `/gateway/razorpay`. The invoice becomes `paid` only when the amount in paise matches. A customer typing "I already paid" does not do that.
- When you supply the payment link yourself (instead of `mint_link`), also send `pg_link_id`. Enhanced Payment Link bills are rejected without it, so a callback that only carries the link id can still find the bill.

## 7. What this bot will not do for you

- It will not move money until Razorpay keys are set and the caller passes `"execute": true` on `POST /refunds`. Recording a refund the gateway already processed does not need that flag.
- It will not wrap a RentBasket URL and expect the native payment card. Enhanced Payment Links ignore wrapped and redirected links.
- It will not send on Ku's number, and Ku's code does not import this package.
