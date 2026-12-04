# RentBasket post-sales test bot

This repository is the payment-reminder and product-complaint bot, deployed on its own so Meta can call it over HTTPS. It does not contain Ku. Ku's live webhook stays on the existing sales service.

Meta talks to this service directly:

`https://<your-render-host>/webhook`

That replaces a laptop tunnel. The desk that can later share Ku's number stays in the sales repository. This test number is post-sales only.

Chat replies are on. Unsolicited payment templates are off until you set `PAY_SEND_ENABLED=true` after the template copy is approved and Meta shows each template as ACTIVE.

Bills live in memory on the free service. A restart or a sleep clears them. Switch to Firestore when a reminder has to survive that. See the last section.

## 1. Leave the live Ku webhook alone

The sales bot on Render (`rentbasket-wa-bot-ku`) keeps its current Meta callback. Create this service against your own test WhatsApp number and that number's Meta app. The phone number id and access token below are from that test app. Using Ku's production token would send these replies as Ku.

## 2. Create the Render service

Repository: `hardik2704/RentBasket_WA_Bot_Ku_TEST`, branch `main`.

Either path works.

**Blueprint.** Render dashboard → New → Blueprint → select this repository. Render reads `render.yaml`. When it asks, fill the five secrets in the next section. If it rejects the free plan, pick the smallest plan the dashboard offers. A plan that sleeps will fail Meta's verify button until you wake it (step 4).

**Web service by hand.** New → Web service → this repository.

| Setting | Value |
|---|---|
| Root directory | empty (repository root) |
| Runtime | Python |
| Build command | `pip install -r requirements.txt` |
| Start command | taken from the Procfile |
| Health check path | `/healthz` |

Add the environment variables in the next section, then deploy.

## 3. Environment variables

Set these on the service. Render restarts when you save them.

| Name | Value |
|---|---|
| `PAY_STORE` | `memory` |
| `PAY_SEND_ENABLED` | `false` |
| `PAY_SESSION_REPLIES_ENABLED` | `true` |
| `PAY_VERIFY_TOKEN` | a string you invent, for example `postsales-test-verify` |
| `PAY_APP_SECRET` | App secret of the **test** Meta app (App settings → Basic) |
| `PAY_PHONE_NUMBER_ID` | Phone number ID of the **test** WhatsApp number |
| `PAY_ACCESS_TOKEN` | Cloud API token for that same test app |
| `PAY_API_SECRET` | output of `openssl rand -hex 32` |
| `PAY_SUPPORT_PHONE` | `+91 9958187021` |

`wsgi.py` already defaults the first three if the dashboard leaves them empty. The four secrets have no default. Without `PAY_VERIFY_TOKEN`, Meta's verify button gets `forbidden`. Without `PAY_APP_SECRET`, Meta can verify and then every message is rejected. Without the phone number id and access token, the bot decides a reply and WhatsApp never receives it.

## 4. Wake it, then connect Meta

Copy the service URL from the Render dashboard. Open this in a browser and wait until it returns JSON. The first load after a sleep can take about a minute.

`https://<your-render-host>/healthz`

You want `"ok": true`, `"bot": "payments"`, `"store"` something other than `"missing"`, `"send_enabled": false`, `"session_enabled": true`.

In the **test** Meta app, WhatsApp → Configuration:

| Field | Value |
|---|---|
| Callback URL | `https://<your-render-host>/webhook` |
| Verify token | the same `PAY_VERIFY_TOKEN` |

Click **Verify and save** only after `/healthz` has already answered. Subscribe to **messages**.

The callback has one `https://` and ends in `/webhook`. There is no port and no `127.0.0.1`.

## 5. Send one message from your phone

Text the test number:

`the fridge is not working`

The reply is draft copy from `payment_agent/agent/copy.py`. A single word `complaint` asks what happened and stores nothing. A real sentence is stored as an open complaint and does not change any bill.

If nothing comes back, open Render → Logs. A line `agent tool=raise_complaint` means the bot understood you. `payments WA send failed` means the phone number id or access token does not belong to this Meta app.

## 6. Try a bill without sending a template

Templates stay off, so this creates a bill the bot can explain and does not message you on its own. Use your own mobile number in `phone`.

```bash
curl -s -X POST "https://<your-render-host>/invoices" \
  -H "Authorization: Bearer <PAY_API_SECRET>" \
  -H "Content-Type: application/json" \
  -d '{"phone":"98XXXXXXXX","external_ref":"RENT-TEST-1","description":"Test rent","amount_paise":199900,"due_at":"2026-12-20","payment_link":"https://rzp.io/i/abc123XYZ","pg_link_id":"plink_test","pg":"razorpay"}'
```

Then text the test number `how much`. It should describe that bill. `I already paid` records a claim and does not mark the bill paid.

Reminders start moving only after all of these are true: template wording is approved, Meta shows the templates ACTIVE, `PAY_SEND_ENABLED=true`, and something calls `POST /schedules/run` every minute with the same bearer token. Until then the service only answers people who text it.

## 7. When memory is not enough

Free Render sleeps, and memory is wiped on sleep and on every deploy. For a bill that must still be there the next day:

1. Create a Firebase service account.
2. Paste the JSON into `PAY_FIREBASE_CREDENTIALS_JSON` (raw JSON or base64).
3. Set `PAY_STORE=firestore`.
4. Save. The next deploy uses Firestore. Collections are `pay_*`, separate from Ku's `users/` tree.

Keep `--workers 1` while `PAY_STORE=memory`. More than one worker would give each worker its own empty memory.

## What is in this repo

`payment_agent/` is the post-sales bot: invoices, reminder schedules, complaint notes, and the WhatsApp webhook. `wsgi.py` is the only test-repo wrapper. `schema.sql` is the MySQL shape of the same rows, for later. Customer-facing template text in `payment_agent/template_definitions.py` is still draft.
