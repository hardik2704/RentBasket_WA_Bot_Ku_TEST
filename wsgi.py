"""Process entry for Render.

Defaults apply only when the dashboard has not set the variable.
PAY_SEND_ENABLED stays off, so this service can answer a chat and still
cannot send a payment template until that switch is turned on.
"""

import os

os.environ.setdefault("PAY_STORE", "memory")
os.environ.setdefault("PAY_SEND_ENABLED", "false")
os.environ.setdefault("PAY_SESSION_REPLIES_ENABLED", "true")

from payment_agent.server import app  # noqa: E402

__all__ = ["app"]
