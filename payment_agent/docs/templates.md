# Draft template copy

The nine templates to file, including previous-month defaulters, are `payment_agent/docs/whatsapp-template-catalog.md`. FixFirst templates such as `technician_booked` are already created and are not in that list. A person reviews that file before those templates are submitted.

A person reviews this file before `submit_templates --submit` and before `PAY_SEND_ENABLED=true`.

All eleven are Utility. Bodies are in `payment_agent/template_definitions.py`. Parameters never contain a newline.

| Key | Default name | When it is sent | Button |
|---|---|---|---|
| upcoming | rb_pay_upcoming | 3 days before the due date | Pay now, dynamic URL |
| due | rb_pay_due | due date, EPL mode | Pay now, dynamic URL |
| overdue | rb_pay_overdue | 1 day after the due date | Pay now, dynamic URL |
| upcoming_notice | rb_pay_upcoming_notice | 3 days before, order-details mode | none |
| overdue_notice | rb_pay_overdue_notice | 1 day after, order-details mode | none |
| order_details | rb_pay_order_details | due date, order-details or both | Review and Pay (`ORDER_DETAILS`) |
| order_status | rb_pay_order_status | after a matched payment, and after a full refund | View status (`ORDER_STATUS`) |
| received | rb_pay_received | after a matched payment | none |
| failed | rb_pay_failed | gateway says the attempt failed, and a direct link exists | Pay now, dynamic URL |
| failed_notice | rb_pay_failed_notice | gateway says the attempt failed, and there is no EPL suffix | none |
| refund | rb_pay_refund | a refund is recorded | none |

`mode=both` sends `upcoming`, `order_details`, and `overdue`. It does not also send `due` on the same morning.

Session replies, after the customer has written to this number, are a separate draft in `payment_agent/agent/copy.py`. The tool picker is not allowed to invent that text.

Checkout-button templates are not in this list.
