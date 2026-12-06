# Payments bot features

These are not Ku features and they are not in the repo-root `docs/features.md`.
`bash payment_agent/scripts/verify.sh` is the check. It does not promote a Ku feature.

| Id | Behaviour | Check |
|---|---|---|
| P1 | A bill with a direct Razorpay, PayU, or Cashfree link gets upcoming, due, and overdue Enhanced Payment Link templates inside 09:00–20:00 IST | `pytest payment_agent/tests/test_payments.py -q -k "epl_invoice or quiet or run_due"` |
| P2 | Order-details mode sends notice templates plus a Review and Pay template whose paise total matches the invoice | `pytest payment_agent/tests/test_payments.py -q -k order_details` |
| P3 | A verified Razorpay or Cashfree payment marks the invoice paid only when the paise match, cancels pending reminders, and queues the order-status and receipt templates | `pytest payment_agent/tests/test_payments.py -q -k "razorpay or cashfree or mismatch"` |
| P4 | The agent can only pick a tool. "I already paid" does not mark the invoice paid. "Pay" resends a template, not a raw URL. Stop cancels reminders | `pytest payment_agent/tests/test_payments.py -q -k agent` |
| P5 | Not built. Bills come from the master GET and sends go back by POST. The bot does not keep the bill. Contract: `payment_agent/docs/master-api.md` | `grep` of that file inside `payment_agent/scripts/verify.sh` |
