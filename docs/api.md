# HTTP API

[Developer guide](README.md) / API · [OpenAPI document](openapi.json) · [Processing rules](webhooks.md)

| Interface | Simulator | Razorpay Test Mode |
|---|---|---|
| Checkout and orders | http://127.0.0.1:5050 | http://127.0.0.1:5080 |
| Dedicated webhook listener | http://127.0.0.1:5051 | http://127.0.0.1:5061 |
| SQLite file, relative to working directory | `local.db` | `test-mode.db` |

Use the launch commands in the [guide](README.md) and [runbook](operations.md) for these ports. All examples use fictional identifiers. Merchant endpoints are unauthenticated and intended for loopback only. Use `Content-Type: application/json` and `{}` for order, simulation and reconciliation POSTs. Order creation accepts only an empty JSON object. Reconciliation and simulation ignore input fields. The request body limit is 256,000 bytes.

## Create an order

```http
POST /orders HTTP/1.1
Host: 127.0.0.1:5050
Content-Type: application/json

{}
```

**201 Created**

```json
{"id":"order_example","amount":49900,"currency":"INR","receipt":"d241bdc7ceef4d189d6334e7184c2cd7","status":"created","key":""}
```

The server fixes the price at **49,900 paise = ₹499**. `key` is empty locally or a public Test Mode key ID. The API secret is never returned. Send an **Idempotency-Key** header (1?128 ASCII letters, digits, dots, underscores, colons or hyphens). Use a new UUID per checkout and reuse it on retries. Without the header each POST creates a new receipt. A completed replay returns the original 201 and Idempotency-Replayed: true; read the order for current status. A pending or conflicting reservation returns 409. See [recovery](deployment.md#order-retries).

## Read an order

`GET /orders/{id}` → **200**. Use the exact ID from creation. Events are in database insertion order, not necessarily the order in which the gateway produced them.

```json
{
  "id": "order_example",
  "amount": 49900,
  "currency": "INR",
  "status": "paid",
  "events": [
    {"id":"evt_1","event":"payment.failed","payment":"pay_a"},
    {"id":"evt_2","event":"payment.captured","payment":"pay_b"}
  ]
}
```

A single order can have several payment attempts. `events` includes only accepted, distinct deliveries. Rejected requests, duplicates and reconciliation calls are not an audit log.

## Simulate delivery

`POST /simulate/{id}/{action}` · **local only**. Dispatches through Flask's in-process listener, not Razorpay. Use the dedicated HTTP listener to replay a captured request as in the [quickstart](README.md#local-quickstart).

| Action | First result on a fresh order | Repeated action |
|---|---|---|
| `failed` | 200 accepted, failed | 200 duplicate |
| `captured` | 200 accepted, paid | 200 duplicate |
| `tampered` | 401 Invalid signature | 401, no write |

The response includes `payload`, `headers` and `raw` alongside `result` and `status` or `error`. The simulator appends one space after signing for `tampered`. Restarting it rotates its in-memory signing secret.

## Reconcile an order

`POST /orders/{id}/reconcile` · **Test Mode only**. The server authenticates to Razorpay and compares order ID, currency and amount before updating anything.

```json
{"before":"created","gateway":"attempted","after":"failed"}
```

A fully paid gateway order with matching `amount_paid` promotes the local order to paid. For `attempted`, Relay reads the payment list. Only a nonempty list of matching failed attempts can change created to failed. Other cases preserve the local state. No event is fabricated. The lab checks the returned payment page only; paginate before using this strategy with many attempts.

## Receive a webhook

`POST /webhook` on the **listener**. See [headers, sample body and responses](webhooks.md#wire-format). Do not point Razorpay at the checkout port.

## Refunds and monitoring

POST /orders/{id}/refund with an empty JSON object requests a full sandbox refund only when the order is paid and there is exactly one verified capture. The simulator processes it locally. Test Mode calls the [Razorpay refund API](https://razorpay.com/docs/api/refunds/create-idempotent/) with a stable X-Refund-Idempotency key reserved in SQLite before the request.

    {"id":"rfnd_example","payment_id":"pay_example","amount":49900,"currency":"INR","status":"processed"}

Repeat this POST to check a pending refund, not to create another. A processed or failed refund returns its stored result. A timeout leaves the operation submitting; check the gateway before retrying with the same database. Never delete a reservation to force another refund. HTTP 200 means a refund record was returned, not necessarily processed. A 409 indicates no eligible verified capture. No partial refunds are supported.

GET /orders/{id} includes a nullable refund status. Payment stays paid even after a refund. GET /monitor shows database totals and the latest 25 orders using GET /metrics every five seconds. Accepted counts are stored events. Duplicate counts start when this release is installed. Rejected signatures remain in request logs, not in these totals. Neither metrics nor refunds are on the public listener.

## Browser routes

`GET /` serves checkout. `POST /return` issues a **303** to `/`. It does not establish payment status, verify a checkout signature or trigger fulfilment. The browser restores the selected order from session storage and fetches current state.

## Errors

| HTTP | Meaning | Next action |
|---|---|---|
| 400 | Local reconciliation, missing event ID or malformed supported event | Check mode, headers and payload |
| 401 | Invalid or missing webhook signature | Verify secret and exact bytes |
| 403 | Unexpected merchant API host | Use localhost or 127.0.0.1 |
| 404 | Unknown order, wrong route or disabled simulation | Check mode, path and database |
| 409 | Amount/currency mismatch or event ID conflict | Investigate before retrying |
| 413 / 415 | Body too large / unsupported media type | Check request size and content type |
| 502 | Gateway request failed | Check credentials, network and dashboard before retrying |

Explicit webhook errors use JSON, e.g. `{"error":"Invalid signature"}`. Flask HTTP errors include a request ID. A proxy or WSGI server may return plain text or HTML. Inspect the response content type before decoding.
