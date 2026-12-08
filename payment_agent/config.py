"""Env for the payments bot only.

Does not read Ku's ACCESS_TOKEN, PHONE_NUMBER_ID, or RENTBASKET_JWT.
Every variable is prefixed PAY_ so one shared .env cannot aim both bots
at the same WhatsApp number by accident.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        return int(raw)
    except ValueError:
        return default


PAY_PORT = _int("PAY_PORT", 8090)
PAY_STORE = os.getenv("PAY_STORE", "firestore").strip().lower()
PAY_SEND_ENABLED = _flag("PAY_SEND_ENABLED", "false")
PAY_SESSION_REPLIES_ENABLED = _flag("PAY_SESSION_REPLIES_ENABLED", "false")
PAY_API_SECRET = os.getenv("PAY_API_SECRET", "")
PAY_VERIFY_TOKEN = os.getenv("PAY_VERIFY_TOKEN", "")
# Meta app secret. POST /webhook rejects every body until this is set.
PAY_APP_SECRET = os.getenv("PAY_APP_SECRET", "")
# Same value as the desk and Ku. Empty closes POST /internal/inbound.
DESK_FORWARD_SECRET = os.getenv("DESK_FORWARD_SECRET", "")
# Optional. When set, a product complaint is also POSTed here. The bot still stores its own row.
PAY_COMPLAINT_API_URL = os.getenv("PAY_COMPLAINT_API_URL", "").strip()
PAY_COMPLAINT_API_KEY = os.getenv("PAY_COMPLAINT_API_KEY", "").strip()
PAY_SUPPORT_PHONE = os.getenv("PAY_SUPPORT_PHONE", "+91 9958187021")

PAY_PHONE_NUMBER_ID = os.getenv("PAY_PHONE_NUMBER_ID", "")
PAY_ACCESS_TOKEN = os.getenv("PAY_ACCESS_TOKEN", "")
PAY_GRAPH_VERSION = os.getenv("PAY_GRAPH_VERSION", "v23.0")

PAY_REMINDER_HOUR_IST = _int("PAY_REMINDER_HOUR_IST", 10)
PAY_QUIET_START_IST = _int("PAY_QUIET_START_IST", 9)
PAY_QUIET_END_IST = _int("PAY_QUIET_END_IST", 20)
PAY_JITTER_SECONDS = _int("PAY_JITTER_SECONDS", 900)
PAY_SEND_BATCH = _int("PAY_SEND_BATCH", 20)
PAY_MAX_ATTEMPTS = _int("PAY_MAX_ATTEMPTS", 5)
PAY_RETRY_MINUTES = _int("PAY_RETRY_MINUTES", 15)
PAY_LINK_EXPIRE_DAYS = _int("PAY_LINK_EXPIRE_DAYS", 7)
PAY_STALE_CLAIM_SECONDS = _int("PAY_STALE_CLAIM_SECONDS", 600)

# One EPL template has one URL prefix. Razorpay needs no Meta allowlist.
PAY_EPL_URL_PREFIX = os.getenv("PAY_EPL_URL_PREFIX", "https://rzp.io/i/").strip()
PAY_TEMPLATE_LANG = os.getenv("PAY_TEMPLATE_LANG", "en").strip() or "en"

# Blank a name to skip that template. Defaults match template_definitions.py.
_TEMPLATE_DEFAULTS = {
    "upcoming": "rb_pay_upcoming",
    "due": "rb_pay_due",
    "overdue": "rb_pay_overdue",
    "upcoming_notice": "rb_pay_upcoming_notice",
    "overdue_notice": "rb_pay_overdue_notice",
    "order_details": "rb_pay_order_details",
    "order_status": "rb_pay_order_status",
    "received": "rb_pay_received",
    "failed": "rb_pay_failed",
    "failed_notice": "rb_pay_failed_notice",
    "refund": "rb_pay_refund",
}

PAY_WABA_ID = os.getenv("PAY_WABA_ID", "")

PAY_IMPORTER_NAME = os.getenv("PAY_IMPORTER_NAME", "")
PAY_IMPORTER_ADDRESS = os.getenv("PAY_IMPORTER_ADDRESS", "")
PAY_IMPORTER_CITY = os.getenv("PAY_IMPORTER_CITY", "")
PAY_IMPORTER_ZONE = os.getenv("PAY_IMPORTER_ZONE", "")
PAY_IMPORTER_POSTAL = os.getenv("PAY_IMPORTER_POSTAL", "")
PAY_COUNTRY_OF_ORIGIN = os.getenv("PAY_COUNTRY_OF_ORIGIN", "India")

PAY_RAZORPAY_KEY_ID = os.getenv("PAY_RAZORPAY_KEY_ID", "")
PAY_RAZORPAY_KEY_SECRET = os.getenv("PAY_RAZORPAY_KEY_SECRET", "")
PAY_RAZORPAY_WEBHOOK_SECRET = os.getenv("PAY_RAZORPAY_WEBHOOK_SECRET", "")
PAY_CASHFREE_WEBHOOK_SECRET = os.getenv("PAY_CASHFREE_WEBHOOK_SECRET", "")

PAY_FIREBASE_CREDENTIALS_JSON = os.getenv("PAY_FIREBASE_CREDENTIALS_JSON", "")
PAY_FIREBASE_CREDENTIALS_PATH = os.getenv(
    "PAY_FIREBASE_CREDENTIALS_PATH", "./firebase-credentials.json"
)

PAY_AGENT_USE_LLM = _flag("PAY_AGENT_USE_LLM", "false")
PAY_OPENAI_API_KEY = os.getenv("PAY_OPENAI_API_KEY", "")
PAY_AGENT_MODEL = os.getenv("PAY_AGENT_MODEL", "gpt-4o")
PAY_OPENAI_BASE = os.getenv("PAY_OPENAI_BASE", "https://api.openai.com/v1").rstrip("/")

# Rentbasket master lists. The value is the Render env PRODUCTION_API_KEY.
# Sent only as X-WhatsApp-Bot-Key. Never log it.
PAY_ACAPI_BASE = os.getenv("PAY_ACAPI_BASE", "https://acapi.rentbasket.com").rstrip("/")
PAY_WHATSAPP_BOT_KEY = os.getenv("PRODUCTION_API_KEY", "").strip() or os.getenv("PAY_WHATSAPP_BOT_KEY", "").strip()


def template_names() -> dict[str, str]:
    """Approved Meta template name for each logical key. Empty skips the send."""
    out = {}
    for key, default in _TEMPLATE_DEFAULTS.items():
        env = "PAY_TEMPLATE_" + key.upper()
        out[key] = os.getenv(env, default).strip()
    return out


def load_settings() -> SimpleNamespace:
    return SimpleNamespace(
        send_enabled=PAY_SEND_ENABLED,
        session_enabled=PAY_SESSION_REPLIES_ENABLED,
        api_secret=PAY_API_SECRET,
        verify_token=PAY_VERIFY_TOKEN,
        app_secret=PAY_APP_SECRET,
        forward_secret=DESK_FORWARD_SECRET,
        complaint_api_url=PAY_COMPLAINT_API_URL,
        complaint_api_key=PAY_COMPLAINT_API_KEY,
        support_phone=PAY_SUPPORT_PHONE,
        wa_phone_id=PAY_PHONE_NUMBER_ID,
        wa_token=PAY_ACCESS_TOKEN,
        wa_version=PAY_GRAPH_VERSION,
        reminder_hour=PAY_REMINDER_HOUR_IST,
        quiet_start=PAY_QUIET_START_IST,
        quiet_end=PAY_QUIET_END_IST,
        jitter_seconds=PAY_JITTER_SECONDS,
        send_batch=PAY_SEND_BATCH,
        max_attempts=PAY_MAX_ATTEMPTS,
        retry_minutes=PAY_RETRY_MINUTES,
        link_expire_days=PAY_LINK_EXPIRE_DAYS,
        stale_claim_seconds=PAY_STALE_CLAIM_SECONDS,
        epl_prefix=PAY_EPL_URL_PREFIX,
        template_lang=PAY_TEMPLATE_LANG,
        template_names=template_names(),
        importer_name=PAY_IMPORTER_NAME,
        importer_address=PAY_IMPORTER_ADDRESS,
        importer_city=PAY_IMPORTER_CITY,
        importer_zone=PAY_IMPORTER_ZONE,
        importer_postal=PAY_IMPORTER_POSTAL,
        country_of_origin=PAY_COUNTRY_OF_ORIGIN,
        razorpay_key_id=PAY_RAZORPAY_KEY_ID,
        razorpay_key_secret=PAY_RAZORPAY_KEY_SECRET,
        razorpay_webhook_secret=PAY_RAZORPAY_WEBHOOK_SECRET,
        cashfree_webhook_secret=PAY_CASHFREE_WEBHOOK_SECRET,
        use_llm=PAY_AGENT_USE_LLM,
        openai_key=PAY_OPENAI_API_KEY,
        openai_model=PAY_AGENT_MODEL,
        openai_base=PAY_OPENAI_BASE,
        waba_id=PAY_WABA_ID,
        acapi_base=PAY_ACAPI_BASE,
        whatsapp_bot_key=PAY_WHATSAPP_BOT_KEY,
    )
