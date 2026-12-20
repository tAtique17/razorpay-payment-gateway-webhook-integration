# Webhook processing

[Developer guide](README.md) / Webhooks · [Listener source](../app.py) · [Troubleshooting](operations.md#missing-webhook)

## Wire format

Razorpay sends an HTTP POST to the public HTTPS URL ending in `/webhook`. Relay handles `payment.captured` and `payment.failed`. “Payment success” means **captured** here. An authorization alone is not a capture.

```http
POST /webhook HTTP/1.1
Content-Type: application/json
X-Razorpay-Event-Id: evt_example
X-Razorpay-Signature: <hex HMAC-SHA256 of the exact body>
```

Minimal illustrative event, not a signed fixture:

```json
{
  "event": "payment.captured",
  "payload": {
    "payment": {
      "entity": {
        "id": "pay_example",
        "order_id": "order_example",
        "amount": 49900,
        "currency": "INR",
        "status": "captured"
      }
    }
  }
}
```

For a failed attempt use `payment.failed`, status `failed`, a distinct payment ID and a new event ID. A retry instead repeats the original event ID and body. Use [the executable replay](README.md#local-quickstart) rather than copying a formatted body.

## Verify before parsing

```python
import hashlib
import hmac

def valid(raw: bytes, signature: str, webhook_secret: str) -> bool:
    expected = hmac.new(webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())
```

1. Read the original request bytes. Do not reserialize JSON, normalize whitespace or convert line endings.
2. Compute the digest with the **webhook secret**, not the Orders API secret. Compare it with the signature header. Missing or invalid signatures return 401 before processing.
3. Require an event ID. For a supported event, validate IDs and check that the payment status agrees with the event name.
4. Load the local order. Compare its price and INR currency. An authentic message can still refer to the wrong order.
5. Write the event and order change in one SQLite transaction. Return success only after commit.

The signature covers the body, not the event ID header. It authenticates the bytes, not their freshness. See [Razorpay validation guidance](https://razorpay.com/docs/webhooks/validate-test/).

## Retry and ordering guarantees

`BEGIN IMMEDIATE` serializes SQLite writers. The `events` table has a primary key on event ID and unique constraints on the raw body digest and `(payment, kind)`. A reused event ID with a different digest is a conflict, not an ordinary retry.

| Initial state | Incoming valid delivery | Final state | New event? |
|---|---|---|---|
| created | failed attempt A | failed | Yes |
| failed | captured attempt B | paid | Yes |
| paid | retry of capture B | paid | No |
| paid | previously unseen failure C | paid | Yes |
| any | signature mismatch | unchanged | No |

**Why return 200 for a duplicate?** Suppose the database commits, but the sender loses the acknowledgement. Retrying should confirm the prior work without repeating it. Neither a duplicate nor a failed attempt should undo payment.

| Response | Example body |
|---|---|
| 200 accepted | `{"result":"accepted","status":"paid"}` |
| 200 duplicate | `{"result":"duplicate","status":"paid"}` |
| 200 unsupported event with valid signature and ID | `{"result":"ignored"}` |
| 400 missing ID / malformed event | `{"error":"Missing event ID"}` |
| 401 invalid signature | `{"error":"Invalid signature"}` |
| 404 order not in this database | `{"error":"Unknown order"}` |
| 409 conflicting event / mismatched payment | `{"error":"Event ID conflict"}` |

## What the database proves

`orders(id, status, amount)` stores the current view. `events(id, oid, kind, payment, digest)` stores accepted event metadata, not raw payment payloads. Reconciliation repairs `orders` only. There is no durable record of every rejected delivery.

This gives idempotent local state changes, not exactly-once external delivery. For shipping or crediting a wallet, record an outbox entry in the same transaction, enforce a unique business key per order and operation, and use an idempotent downstream consumer. Never issue a credit based solely on a browser redirect.
