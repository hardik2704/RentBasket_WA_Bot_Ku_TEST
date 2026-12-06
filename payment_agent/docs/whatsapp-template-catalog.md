# WhatsApp template catalog

Draft copy for WhatsApp Manager. A person reviews this file before any template is submitted, and again before `PAY_SEND_ENABLED` is turned on.

Create every row below as **Utility**, language **English (IND)** (`en`), variable type **Name**. Named variables are lowercase words, as in the `technician_booked` screen. A variable is never the first or last thing in the body. The footer is fixed text. A link that must survive when the button is hidden also stays in the body.

These templates belong to the WhatsApp Business Account, not to one phone. The number in use today and the customer-care number later can share them when both numbers sit in the same account. A new account has to have the same templates created again.

The eleven short templates already in `template_definitions.py` stay as they are until this catalog is the one you submit.

## What the master database must return

One call, one open bill. If the customer has two open bills, return two records and send one template per bill. Do not add the amounts together.

`care_number` is not in the customer record. It is always `+91 9958187021`.

| Field | Sample | Used for |
|---|---|---|
| `customer_id` | `C-1042` | Stored on our side. Not printed. |
| `profile_name` | `Vijay` | `{{name}}` |
| `mobile` | `9198…` | Who the message is sent to. Not printed. |
| `invoice_id` | `RENT-1042` | `{{invoice_id}}` |
| `amount_display` | `11,000` | `{{amount}}`. Already formatted rupees, no `Rs` prefix, no newline. |
| `due_date_display` | `01 Nov 2026` | `{{due_date}}` |
| `status` | `open` | Chooses the template. Not printed. |
| `pay_link` | `https://rzp.io/i/abc123XYZ` | `{{pay_link}}` in the body. The full URL. |
| `pay_suffix` | `abc123XYZ` | Button `{{1}}` only. The part after `https://rzp.io/i/`. |
| `product` | `fridge` | `{{product}}` on service templates. |
| `ticket_id` | `FF-1009` | `{{ticket_id}}` |
| `photo_link` | `https://fixfirst-zgo0.onrender.com/u/ahRyryuuSg3GOyBB` | `{{photo_link}}` in the body. |
| `photo_suffix` | `ahRyryuuSg3GOyBB` | Service button `{{1}}`. |
| `header_image_url` | HTTPS JPEG or PNG on your server | Header image at send time. One Pending Due file, one Still Open file. |

The header image is the “image of delay” from the server. It is the same artwork for every customer in that step, not a picture generated per person. Upload that file once as the sample, and pass its URL again each time the template is sent.

## How a bill moves

Sends that the customer did not just ask for go out only between 09:00 and 20:00 IST.

1. Billing creates the invoice in the master database. That is the only moment a bill starts.
2. Three days before the due date, at the reminder hour, send `rent_due_upcoming`.
3. On the due date, send `rent_due_today`.
4. One day after the due date, if `status` is still `open`, send `rent_due_overdue`.
5. The customer pays on the link. The gateway, not the chat, sets `status` to `paid`. Then send `rent_payment_received`.
6. The gateway says the attempt failed. Send `rent_payment_failed`. The bill stays open.
7. A refund is recorded. Send `rent_refund_done`.

Do not also send the Meta **Review and Pay** card (`order_details`) on the same morning as `rent_due_today`. Pick one pay action for that day. The image reminder is the one that matches the RentOk layout. The Review and Pay card stays available for the day you want the payment inside WhatsApp instead of a link.

## How a product problem moves

1. The customer describes the problem in chat. A one-word “complaint” asks for the detail and stores nothing.
2. The master database opens a ticket and returns `ticket_id`, `product`, and `photo_link`. Send `complaint_logged`.
3. A technician is assigned. Send `technician_booked`.
4. The visit time is fixed. Send `visit_time_fixed`.
5. The visit is done. Send `issue_closed`.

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

Same header, footer, button, and variables as `rent_due_upcoming`. Only the first sentence changes, so the due-date message is its own template.

Body:

```
Hey {{name}}, your RentBasket payment is due today.
Please pay it to avoid any late fees.

Your due details are
Due amount : Rs {{amount}}
Due date : {{due_date}}

Pay on the verified link to get an instant payment receipt.
Payment link : {{pay_link}}

This message is for invoice {{invoice_id}} on your RentBasket account.
```

## 3. rent_due_overdue

Same footer, button, and variables. Header image is the Still Open artwork, not the Pending Due file.

Body:

```
Hey {{name}}, your RentBasket payment is still open.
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
```

| Variable | Sample |
|---|---|
| `{{name}}` | Vijay |
| `{{amount}}` | 11,000 |
| `{{invoice_id}}` | RENT-1042 |
| `{{due_date}}` | 01 Nov 2026 |

## 7. complaint_logged

| Field | Value |
|---|---|
| Template name | `complaint_logged` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Upload photo / details`. URL `https://fixfirst-zgo0.onrender.com/u/{{1}}`. Sample suffix `ahRyryuuSg3GOyBB`. |

Body:

```
Hi {{name}}, we have logged a problem for your {{product}}.
Your ticket is {{ticket_id}}.
Our team will call you from {{care_number}}.
A photo of the problem helps the technician come prepared:
{{photo_link}}
We will update you on this chat.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Hardik |
| `{{product}}` | fridge |
| `{{ticket_id}}` | FF-1009 |
| `{{care_number}}` | +91 9958187021 |
| `{{photo_link}}` | https://fixfirst-zgo0.onrender.com/u/ahRyryuuSg3GOyBB |

## 8. technician_booked

| Field | Value |
|---|---|
| Template name | `technician_booked` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Media sample | None |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Upload photo / details`. URL `https://fixfirst-zgo0.onrender.com/u/{{1}}`. Sample suffix `ahRyryuuSg3GOyBB`. |

Body, matching the screen you already passed:

```
Hi {{name}}, Welcome to Rentbasket!
A technician is booked for your {{product}} (ticket {{ticket_id}}).
Our service team will call you to fix a visit time from this number : "{{care_number}}".

A photo of the problem or the display helps the technician come prepared:
{{photo_link}}

We're here to ensure a smooth and worry-free experience. Let us know if you need help!
```

| Variable | Sample |
|---|---|
| `{{name}}` | Hardik |
| `{{product}}` | fridge |
| `{{ticket_id}}` | FF-1009 |
| `{{care_number}}` | +91 9958187021 |
| `{{photo_link}}` | https://fixfirst-zgo0.onrender.com/u/ahRyryuuSg3GOyBB |

The body keeps `{{photo_link}}`. The button opens the same page. Keep both: the body link works where the button does not show.

## 9. visit_time_fixed

| Field | Value |
|---|---|
| Template name | `visit_time_fixed` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | 1. Visit website, dynamic URL. Text `Upload photo / details`. URL `https://fixfirst-zgo0.onrender.com/u/{{1}}`. Sample suffix `ahRyryuuSg3GOyBB`. |

Body:

```
Hi {{name}}, the visit for your {{product}} is fixed.
Ticket {{ticket_id}}. The team will call from {{care_number}} if the time has to move.
A photo can still be added here:
{{photo_link}}
Keep this chat open for the next update.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Hardik |
| `{{product}}` | fridge |
| `{{ticket_id}}` | FF-1009 |
| `{{care_number}}` | +91 9958187021 |
| `{{photo_link}}` | https://fixfirst-zgo0.onrender.com/u/ahRyryuuSg3GOyBB |

## 10. issue_closed

| Field | Value |
|---|---|
| Template name | `issue_closed` |
| Category | Utility |
| Language | English (IND) |
| Variable type | Name |
| Header | Leave empty |
| Footer | `RentBasket Customer Care` |
| Buttons | None |

Body:

```
Hi {{name}}, the visit for your {{product}} is complete.
Ticket {{ticket_id}} is closed.
If it is still not right, reply on this chat and the team will reopen it.
```

| Variable | Sample |
|---|---|
| `{{name}}` | Hardik |
| `{{product}}` | fridge |
| `{{ticket_id}}` | FF-1009 |

## Before you press Submit in Manager

- Amounts are the display string from the master database, such as `11,000`. The template itself writes `Rs`.
- `pay_link` and `photo_link` are one line each. A newline inside a variable is rejected.
- The Pay now button prefix is `https://rzp.io/i/`. If the real pay page uses another domain, change that prefix on all three due templates and on `rent_payment_failed` before submitting. One template can have only one prefix.
- The photo button prefix is `https://fixfirst-zgo0.onrender.com/u/`. The sample suffix is only `ahRyryuuSg3GOyBB`.
