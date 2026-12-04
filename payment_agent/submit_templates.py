"""Print the Utility template definitions, or POST them when --submit is passed.

Exit 2 when credentials are missing so a dry run cannot be mistaken for a submit.
"""

from __future__ import annotations

import json
import sys

from payment_agent.config import load_settings
from payment_agent.template_definitions import all_definitions


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    settings = load_settings()
    payloads = all_definitions(settings.template_names, settings.epl_prefix)
    if "--submit" not in args:
        sys.stdout.write(json.dumps(payloads, indent=2) + "\n")
        return 2
    if not settings.waba_id or not settings.wa_token:
        sys.stderr.write("PAY_WABA_ID and PAY_ACCESS_TOKEN are required to submit\n")
        return 2
    import requests

    url = f"https://graph.facebook.com/{settings.wa_version}/{settings.waba_id}/message_templates"
    failed = 0
    for payload in payloads:
        response = requests.post(
            url,
            headers={"Authorization": "Bearer " + settings.wa_token},
            json=payload,
            timeout=30,
        )
        if response.status_code >= 400:
            failed += 1
            sys.stderr.write(f"{payload['name']} status={response.status_code}\n")
        else:
            sys.stdout.write(f"{payload['name']} submitted\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
