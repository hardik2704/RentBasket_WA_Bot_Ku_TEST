"""Master list client: header, limit, and a value-free summary."""

from payment_agent.acapi_lists import fetch_lists, summarize


class Settings:
    acapi_base = "https://acapi.rentbasket.com"
    whatsapp_bot_key = "test-key"


def test_fetch_sends_the_bot_key_and_does_not_keep_a_missing_key():
    seen = []

    def getter(url, headers):
        seen.append((url, headers["X-WhatsApp-Bot-Key"]))
        return 200, {"data": [{"customer_name": "Hidden", "mobile": "919800000000", "amount": 11000}]}

    result = fetch_lists(Settings(), limit=100, getter=getter)
    assert result["ok"] is True
    assert seen[0][0].endswith("/pending-payments?limit=100")
    assert seen[1][0].endswith("/defaulters-list?limit=100")
    assert seen[0][1] == "test-key"

    class NoKey:
        acapi_base = "https://acapi.rentbasket.com"
        whatsapp_bot_key = ""

    assert fetch_lists(NoKey(), getter=getter)["reason"] == "bot_key_unset"
    summary = summarize(result)
    pending = summary["lists"]["pending_payments"]
    assert pending["count"] == 1
    assert "customer_name: str" in pending["fields"]
    assert "919800000000" not in str(summary)


def test_unauthorised_body_is_summarised_without_becoming_rows():
    payload = {
        "ok": False,
        "reason": "upstream",
        "lists": {
            "pending_payments": {"status": 401, "body": {"status": False, "message": "Unauthorised bot request."}},
            "defaulters": {"status": 401, "body": {"status": False, "message": "Unauthorised bot request."}},
        },
    }
    summary = summarize(payload)
    assert summary["lists"]["pending_payments"]["count"] == 0
    assert summary["lists"]["pending_payments"]["message"] == "Unauthorised bot request."


def test_real_list_names_are_counted():
    payload = {
        "ok": True,
        "reason": "",
        "lists": {
            "pending_payments": {
                "status": 200,
                "body": {
                    "status": True,
                    "data": {
                        "header_image": "https://example.com/pending.jpg",
                        "pending_payment_list": [
                            {"name": "A", "mobile": "919800000000", "amount": 11000, "pay_suffix": "abc"},
                            {"name": "B", "mobile": "919800000001", "amount": 22000, "pay_suffix": "def"},
                        ],
                    },
                },
            },
            "defaulters": {
                "status": 200,
                "body": {
                    "status": True,
                    "data": {
                        "header_image": "https://example.com/open.jpg",
                        "defaulter_list": [
                            {"name": "C", "months_open": 2, "overdue_total": 33000},
                        ],
                    },
                },
            },
        },
    }
    summary = summarize(payload)
    assert summary["lists"]["pending_payments"]["count"] == 2
    assert summary["lists"]["defaulters"]["count"] == 1
    assert "919800000000" not in str(summary)
