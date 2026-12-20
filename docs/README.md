# Relay developer guide

[Deployment, monitoring and recovery](deployment.md)

**Razorpay Test Mode · Python / Flask · SQLite · INR**

Relay answers two different questions: **Was the order paid?** and **Did the webhook arrive?** The order status answers the first. A verified event linked to the order answers the second. Reconciliation can mark an order paid without receiving a webhook.

| I want to… | Start here |
|---|---|
| Run a payment without credentials | [Local quickstart](#local-quickstart) |
| Connect a Razorpay test account | [Test Mode setup](operations.md#connect-razorpay-test-mode) |
| Integrate another client | [HTTP API](api.md) · [OpenAPI 3.0](openapi.json) · [Postman collection](../Relay.postman_collection.json) |
| Understand signatures, retries and state | [Webhook processing](webhooks.md) · [Draw.io source](../architecture.drawio) |
| Diagnose a missing event | [Operations runbook](operations.md#missing-webhook) |
| Review a working example | [Two-minute local walkthrough](../walkthrough.mp4) |

## Local quickstart

Use Python 3.10+ and PowerShell from the repository root. Start with a clean shell without `RZP_*` variables. No external payment, tunnel or account is needed.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe app.py
```

Open [the simulator](http://127.0.0.1:5050). Alternatively, run this in a second PowerShell window:

```powershell
$base = 'http://127.0.0.1:5050'
$post = @{ Method = 'Post'; ContentType = 'application/json'; Body = '{}' }
$order = Invoke-RestMethod @post -Uri "$base/orders"
$id = $order.id
Invoke-RestMethod @post -Uri "$base/simulate/$id/failed" | Select-Object result,status
$capture = Invoke-RestMethod @post -Uri "$base/simulate/$id/captured"
$capture | Select-Object result,status
$retry = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:5051/webhook' -ContentType 'application/json' -Headers @{
  'X-Razorpay-Event-Id' = $capture.headers.'X-Razorpay-Event-Id'
  'X-Razorpay-Signature' = $capture.headers.'X-Razorpay-Signature'
} -Body $capture.raw
$retry | Select-Object result,status
$final = Invoke-RestMethod -Uri "$base/orders/$id"
if ($final.status -ne 'paid' -or $final.events.Count -ne 2 -or $retry.result -ne 'duplicate') {
  throw 'Unexpected payment lifecycle'
}
$final.events | Format-Table
```

Expect **accepted / failed**, **accepted / paid**, then **duplicate / paid**. The retry uses the original bytes and signature over HTTP. It must not create a third event. Try **Tamper with body** in the browser on a new order to see the 401 path. Stop the server with Ctrl+C.

## Architecture

```mermaid
sequenceDiagram
    participant C as Browser
    participant A as Relay API
    participant R as Razorpay Test
    participant W as Listener
    participant D as SQLite
    C->>A: POST /orders
    A->>R: Create INR order (server credentials)
    R-->>A: Order ID
    A->>D: Insert created order
    A-->>C: 201 + order ID and public key
    C->>R: Open Checkout and choose mock outcome
    par Browser return
        R-->>C: Redirect through POST /return
        C->>A: GET /orders/{id}
    and Independent delivery
        R->>W: POST /webhook (signed raw body)
        W->>W: Verify HMAC and validate payment
        W->>D: Commit event and status together
        W-->>R: 200 accepted or duplicate
    end
    opt Delivery delayed
        C->>A: POST /orders/{id}/reconcile
        A->>R: Fetch order and, if attempted, payments
        A->>D: Repair status without inserting events
    end
```

The callback and webhook can arrive in either order. The [browser](../index.html) polls every 2.5 seconds. [Flask](../app.py) owns pricing, validation and database writes. The [Test Mode launcher](../razorpay_test.py) separates API credentials from checkout. The [tests](../test_app.py) use temporary databases and mock gateway calls.

**Boundary:** this is an integration lab, not a merchant service. It supports [full sandbox refunds and monitoring](api.md#refunds-and-monitoring), not user authentication, inventory, settlement or production fulfilment. Expose only the signed webhook route. See [stable HTTPS deployment](cloud.md).
