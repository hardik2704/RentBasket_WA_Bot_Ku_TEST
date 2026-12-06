# Templates to file

Draft copy for WhatsApp Manager. A person reviews this file before any template is submitted, and again before `PAY_SEND_ENABLED` is turned on.

File the nine templates in this file. Do not file the FixFirst ones again. `technician_booked` is already created for the voice agent, and the visit, photo, and closure messages stay on that account. This list is only rent: a bill that is coming up, a bill due today, a bill one day late, and a customer who still owes an earlier month.

Create each one as **Utility**, language **English (IND)** (`en`), variable type **Name**. A variable is never the first or last thing in the body. The footer is fixed text. The pay link stays in the body as well as on the button.

Rechecked for Manager. Names, category, language, and footers pass. Bodies 5 and 6 used to end on a date variable, which Manager rejects, and those two endings are now fixed. No body starts or ends on a variable. No two variables sit next to each other. The Pending Due image you already have is the sample for every image header. The Still Open artwork can replace it at send time later. The button sample `abc123XYZ` must be a real Razorpay suffix you can open, or Manager rejects the button.

These templates belong to the WhatsApp Business Account, not to one phone. The number in use today and the customer-care number later share them when both numbers sit in the same account.

## Already filed, skip

| Template | Where it lives |
|---|---|
| `technician_booked` | FixFirst voice agent. Already in Manager. |
| Visit booked, photo request, issue closed | FixFirst voice agent. Do not add `complaint_logged`, `visit_time_fixed`, or `issue_closed` here. |

If a FixFirst template is missing for one of those steps, add it on the FixFirst account, not in this filing list.

## What the master database must return

One call per customer. The call says which list they are on.

`care_number` is not in this call. Product problems stay with FixFirst.

| Field | Sample | Used for |
|---|---|---|
| `customer_id` | `C-1042` | Stored on our side. Not printed. |
| `profile_name` | `Vijay` | `{{name}}` |
| `mobile` | `9198…` | Who receives it. Not printed. |
| `list` | `current` or `defaulter` | Which ladder below. Not printed. |
| `open_months` | `1` or `3` | Picks `arrears_one_month` or `arrears_several_months`. Not printed. |
| `invoice_id` | `RENT-1042` | `{{invoice_id}}` on a single month. |
| `due_month` | `Nov 2026` | `{{due_month}}` |
| `months_open` | `Sep 2026, Oct 2026` | `{{months_open}}` when more than one month is unpaid. |
| `amount_display` | `11,000` | `{{amount}}` for one month. Formatted rupees, no `Rs`, no newline. |
| `overdue_amount` | `22,000` | `{{overdue_amount}}`. Sum of every still-open previous month. Two months at 11,000 is 22,000. |
| `due_date_display` | `01 Nov 2026` | `{{due_date}}` |
| `oldest_due` | `01 Sep 2026` | `{{oldest_due}}` |
| `status` | `open` | Stop sending once this is `paid`. |
| `pay_link` | `https://rzp.io/i/abc123XYZ` | `{{pay_link}}`. Full URL for the amount in that message. |
| `pay_suffix` | `abc123XYZ` | Button `{{1}}` only, the part after `https://rzp.io/i/`. |
| `header_image_url` | HTTPS JPEG or PNG | Pending Due artwork, or Still Open artwork. |

One open month uses that month’s own pay link. Several open months use one pay link for the summed `overdue_amount`. Do not send one reminder per old month on the same day.

The header image is the same artwork for every customer in that step. For filing, upload the Pending Due image on templates 1, 3, 7, 8, and 9. At send time, templates 3, 7, 8, and 9 can pass the Still Open image instead, once that file is on HTTPS.

## How a current bill moves

Sends the customer did not just ask for go out only between 09:00 and 20:00 IST.

1. Billing creates the invoice.
2. Three days before the due date: `rent_due_upcoming`.
3. On the due date: `rent_due_today`.
4. One day after the due date, if it is still open: `rent_due_overdue`.
5. The gateway marks it paid: `rent_payment_received`.
6. The attempt fails: `rent_payment_failed`. The bill stays open.
7. A refund is recorded: `rent_refund_done`.

Do not also send the in-WhatsApp Review and Pay card on the same morning as `rent_due_today`.

## How a previous-month defaulter moves

A customer joins this list when a due month has ended and `status` is still `open`. From then on they are not sent `rent_due_overdue` again.

1. On the first send window of the new month, one previous month open: `arrears_one_month`.
2. Same day, two or more previous months open: `arrears_several_months` instead. Not both.
3. Seven days later, if the overdue amount is still open: `arrears_still_open`.
4. Seven days after that, if it is still open: `arrears_still_open` once more, then stop. A person takes it from there.

`arrears_still_open` is filed once and sent twice. That does not need a tenth template.

## 1. rent_due_upcoming

| Field | Value |
|---|---|
| Template name | `rent_due_upcoming` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Image. Sample: the Pending Due artwork. |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Pay now`. URL `https://rzp.io/i/{{1}}`. Sample suffix `abc123XYZ`. |

Body:

```
Hey {{name}}, a RentBasket payment is coming up.
This is the reminder sent before the due date.
Please pay it to avoid any late fees.

Your due details are
Due amount : Rs {{amount}}
Due date : {{due_date}}

Pay on the verified link to get an instant payment receipt.
Payment link : {{pay_link}}

This message is for invoice {{invoice_id}} on your RentBasket account.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{amount}}` | 11,000 |
| `{{due_date}}` | 01 Nov 2026 |
| `{{pay_link}}` | https://rzp.io/i/abc123XYZ |
| `{{invoice_id}}` | RENT-1042 |

## 2. rent_due_today

Same header, footer, button, and variables as `rent_due_upcoming`. Only the first sentence changes.

Body:

```
Hey {{name}}, your RentBasket payment is due today.
This is the reminder sent on the due date.
Please pay it to avoid any late fees.

Your due details are
Due amount : Rs {{amount}}
Due date : {{due_date}}

Pay on the verified link to get an instant payment receipt.
Payment link : {{pay_link}}

This message is for invoice {{invoice_id}} on your RentBasket account.
```

## 3. rent_due_overdue

Same footer, button, and variables. Header sample is the Pending Due image for filing. This is only the day after the due date, before the bill becomes a previous-month defaulter.

Body:

```
Hey {{name}}, your RentBasket payment is still open.
This is the reminder sent the day after the due date.
Please pay it to avoid any late fees.

Your due details are
Due amount : Rs {{amount}}
Due date : {{due_date}}

Pay on the verified link to get an instant payment receipt.
Payment link : {{pay_link}}

This message is for invoice {{invoice_id}} on your RentBasket account.
```

## 4. rent_payment_received

| Field | Value |
|---|---|
| Template name | `rent_payment_received` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | None |

Body:

```
Hi {{name}}, we have received Rs {{amount}} for invoice {{invoice_id}}.
The due date on that bill was {{due_date}}.
Thank you. The receipt stays with your RentBasket account.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{amount}}` | 11,000 |
| `{{invoice_id}}` | RENT-1042 |
| `{{due_date}}` | 01 Nov 2026 |

## 5. rent_payment_failed

| Field | Value |
|---|---|
| Template name | `rent_payment_failed` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Pay now`. URL `https://rzp.io/i/{{1}}`. Sample suffix `abc123XYZ`. |

Body:

```
Hi {{name}}, the payment for invoice {{invoice_id}} of Rs {{amount}} did not go through.
You can try the verified link again.
Payment link : {{pay_link}}
The due date on that bill is still {{due_date}}.
Please use the button if the link is hard to open.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{invoice_id}}` | RENT-1042 |
| `{{amount}}` | 11,000 |
| `{{pay_link}}` | https://rzp.io/i/abc123XYZ |
| `{{due_date}}` | 01 Nov 2026 |

## 6. rent_refund_done

| Field | Value |
|---|---|
| Template name | `rent_refund_done` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | None |

Body:

```
Hi {{name}}, a refund of Rs {{amount}} for invoice {{invoice_id}} has been processed.
It can take a few working days to show on your account.
The original due date was {{due_date}}.
No further payment is due for that refund.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{amount}}` | 11,000 |
| `{{invoice_id}}` | RENT-1042 |
| `{{due_date}}` | 01 Nov 2026 |

## 7. arrears_one_month

One previous month is still open. Header image is the Still Open artwork.

| Field | Value |
|---|---|
| Template name | `arrears_one_month` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Image. Sample: the Pending Due image, until the Still Open file is hosted. |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Pay now`. URL `https://rzp.io/i/{{1}}`. Sample suffix `abc123XYZ`. |

Body:

```
Hey {{name}}, your RentBasket payment for {{due_month}} is still open.
The amount overdue is Rs {{amount}}.
It was due on {{due_date}}.

Pay on the verified link to clear this month.
Payment link : {{pay_link}}

This message is for invoice {{invoice_id}} on your RentBasket account.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{due_month}}` | Nov 2026 |
| `{{amount}}` | 11,000 |
| `{{due_date}}` | 01 Nov 2026 |
| `{{pay_link}}` | https://rzp.io/i/abc123XYZ |
| `{{invoice_id}}` | RENT-1042 |

## 8. arrears_several_months

Two or more previous months are still open. The amount is the sum. One pay link covers that sum.

| Field | Value |
|---|---|
| Template name | `arrears_several_months` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Image. Sample: the Pending Due image, until the Still Open file is hosted. |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Pay now`. URL `https://rzp.io/i/{{1}}`. Sample suffix `abc123XYZ`. |

Body:

```
Hey {{name}}, RentBasket payments from earlier months are still open.
Months open : {{months_open}}
Total overdue : Rs {{overdue_amount}}
The oldest due date is {{oldest_due}}.

Pay on the verified link to clear the overdue amount.
Payment link : {{pay_link}}

This total is on your RentBasket account.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{months_open}}` | Sep 2026, Oct 2026 |
| `{{overdue_amount}}` | 22,000 |
| `{{oldest_due}}` | 01 Sep 2026 |
| `{{pay_link}}` | https://rzp.io/i/abc123XYZ |

## 9. arrears_still_open

The follow-up, seven days after template 7 or 8, and once more seven days after that.

| Field | Value |
|---|---|
| Template name | `arrears_still_open` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Image. Sample: the Pending Due image, until the Still Open file is hosted. |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Pay now`. URL `https://rzp.io/i/{{1}}`. Sample suffix `abc123XYZ`. |

Body:

```
Hey {{name}}, the overdue RentBasket amount is still open.
Total overdue : Rs {{overdue_amount}}
Months open : {{months_open}}
The oldest due date is {{oldest_due}}.

Please pay on the verified link.
Payment link : {{pay_link}}

Reply on this chat if a payment was already made.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{overdue_amount}}` | 22,000 |
| `{{months_open}}` | Sep 2026, Oct 2026 |
| `{{oldest_due}}` | 01 Sep 2026 |
| `{{pay_link}}` | https://rzp.io/i/abc123XYZ |

For a single overdue month, `{{months_open}}` is that one month, such as `Nov 2026`, and `{{overdue_amount}}` equals that month’s amount.

## Before you press Submit

File these nine names and no others:

1. `rent_due_upcoming`
2. `rent_due_today`
3. `rent_due_overdue`
4. `rent_payment_received`
5. `rent_payment_failed`
6. `rent_refund_done`
7. `arrears_one_month`
8. `arrears_several_months`
9. `arrears_still_open`

The Pay now prefix is `https://rzp.io/i/`. If the real pay page uses another domain, change that prefix on every template that has the button before submitting. One template can have only one prefix. Each variable value is a single line.
