# RentBasket Payments

A second WhatsApp bot. It is not Ku.

| | Ku (repo root) | This bot (`payment_agent/`) |
|---|---|---|
| Job | Quote a rental and send a checkout link | Remind someone to pay a bill |
| Process | `webhook_server.py` | `python -m payment_agent.server` |
| Port | 8080 | 8090 |
| WhatsApp number | sales `PHONE_NUMBER_ID` | payments `PAY_PHONE_NUMBER_ID` |
| Agent | LangGraph sales stages | Tool picker. The model may only choose a tool. The runtime writes every amount and sends every template |
| Data | `users/{phone}/...` | `pay_*` collections, one row per document, ready for `schema.sql` |

Sends stay off until you set `PAY_SEND_ENABLED=true`. Do that only after the draft copy is approved and Meta shows the templates as ACTIVE. The checklist is `docs/manual-steps.md`.

```bash
pip install -r payment_agent/requirements.txt
PYTHONPATH=. python -m pytest payment_agent/tests -q
bash payment_agent/scripts/verify.sh
PAY_STORE=memory PAY_PORT=8090 PYTHONPATH=. python -m payment_agent.server
```

Create a bill (bearer `PAY_API_SECRET`):

```bash
curl -s -X POST localhost:8090/invoices \
  -H "Authorization: Bearer $PAY_API_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"phone":"9800000001","external_ref":"RENT-1","description":"November rent","amount_paise":199900,"due_at":"2026-12-01","payment_link":"https://rzp.io/i/abc123XYZ","pg_link_id":"plink_test","pg":"razorpay"}'
```

Drive the agent without WhatsApp:

```bash
curl -s -X POST localhost:8090/agent/turn \
  -H "Authorization: Bearer $PAY_API_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"phone":"9800000001","text":"I already paid"}'
```

`amount_paise` is an integer. `1999.00` is rejected. A customer saying they paid does not mark the invoice paid; only a verified gateway or WhatsApp payment event does.
