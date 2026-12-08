#!/usr/bin/env bash
# Harness for the payments bot. Separate from Ku's scripts/verify.sh.
# A green run here does not move a Ku feature to passing.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT"
PYTHON="${PYTHON:-python3}"

fail() {
  echo ""
  echo "ERROR: $1"
  echo "WHY:   $2"
  echo "FIX:   $3"
  exit 1
}

echo "→ payments bot: syntax"
find payment_agent -name "*.py" -print0 | while IFS= read -r -d '' file; do
  "$PYTHON" -m py_compile "$file" || fail \
    "Syntax error in $file" \
    "Python cannot parse the payments bot." \
    "Run: $PYTHON -m py_compile $file"
done

if "$PYTHON" -m flake8 --version >/dev/null 2>&1; then
  "$PYTHON" -m flake8 payment_agent \
    --max-line-length=120 \
    --ignore=E501,W503,E203 \
    || fail \
      "flake8 failed in payment_agent" \
      "The payments bot has an unused import, undefined name, or similar defect." \
      "Run: $PYTHON -m flake8 payment_agent --max-line-length=120 --ignore=E501,W503,E203"
else
  echo "  flake8 not installed — style check skipped"
fi

echo "→ payments bot: does not import Ku or the desk"
if grep -RInE "^(import|from) desk( |\\.)" payment_agent --include="*.py"; then
  fail \
    "payments bot imported the desk" \
    "The desk only forwards HTTP. Importing it would tie post-sales to the shared-number switch." \
    "Keep the desk under desk/. Accept forwards on POST /internal/inbound."
fi
echo "→ payments bot: does not import Ku"
if grep -RInE "^(import|from) (graph_nodes|graph_state|webhook_server|cart_builder|firestore_store|followup_scheduler|whatsapp_client)( |\\.)" \
    payment_agent --include="*.py"; then
  fail \
    "payments bot imported the sales bot" \
    "Ku and RentBasket Payments are separate processes. Sharing graph_nodes or whatsapp_client would send a bill on the sales number." \
    "Keep payment_agent imports inside payment_agent. Call Meta with payment_agent.whatsapp.CloudClient."
fi

echo "→ payments bot: config is the only env reader"
if grep -RInE "os\\.(getenv|environ)" payment_agent --include="*.py" | grep -v "payment_agent/config.py"; then
  fail \
    "os.getenv used outside payment_agent/config.py" \
    "PAY_* settings have one source of truth so a test can see every switch." \
    "Read the value in config.py and pass settings into the function."
fi

echo "→ payments bot: reminders are templates"
if grep -nE "send_text|send_buttons" payment_agent/service.py; then
  fail \
    "service.py sends a session message" \
    "Unsolicited payment reminders must be approved templates. Session text is only for a reply the customer just sent, and that lives in agent/runtime.py." \
    "Build the template in payment_agent/templates.py and send it with sender.send_template."
fi

echo "→ payments bot: no binary float for money"
if grep -nE "float\\(" payment_agent/money.py payment_agent/service.py payment_agent/templates.py payment_agent/schedule_plan.py; then
  fail \
    "float() used on a money path" \
    "Paise must stay integers so a later MySQL INT column cannot drift." \
    "Reject non-integers in money.require_paise. Convert gateway rupees with Decimal in gateways.py."
fi

echo "→ payments bot: master-database plan is the next contract"
for need in "POST /outbound" "pending-payments" "defaulters-list" "whatsapp/events" "customer_claims_paid" "quiet_hours" "rent_refund_done"; do
  if ! grep -q "$need" payment_agent/docs/master-api.md; then
    fail \
      "master-api.md is missing $need" \
      "The Render bot must take bills from the master database and post results back. A local memory or Firestore row is not the bill." \
      "Keep the contract in payment_agent/docs/master-api.md. Do not start a second plan in the code."
  fi
done

echo "→ payments bot: rows are not deleted"
if grep -RInE "\\.delete\\(" payment_agent --include="*.py" | grep -v "payment_agent/tests/"; then
  fail \
    "a payments document is deleted" \
    "Invoices, events, and messages are kept so the MySQL migration and the audit log stay complete." \
    "Set status to cancelled, skipped, or failed instead of deleting the row."
fi

echo "→ payments bot: unit tests"
"$PYTHON" -m pytest payment_agent/tests -q || fail \
  "payments tests failed" \
  "A reminder, template payload, gateway event, or agent tool did not do what the test states." \
  "Re-run: PYTHONPATH=. $PYTHON -m pytest payment_agent/tests -q"

echo "payments bot harness: ok"
