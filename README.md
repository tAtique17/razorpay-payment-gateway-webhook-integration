# Relay — Razorpay webhook lab

[![Relay checks](https://github.com/tAtique17/razorpay-payment-gateway-webhook-integration/actions/workflows/test.yml/badge.svg)](https://github.com/tAtique17/razorpay-payment-gateway-webhook-integration/actions/workflows/test.yml)

[Deployment, monitoring and recovery](docs/deployment.md) · [Stable HTTPS deployment](docs/cloud.md) · [Refunds and monitoring](docs/api.md#refunds-and-monitoring)

Trace a ₹499 order from checkout to a durable payment decision. Python, Flask and SQLite. Educational sandbox, not a production payment server.

**[Developer documentation](docs/README.md)** · [API reference](docs/api.md) · [OpenAPI 3.0](docs/openapi.json) · [Webhook processing](docs/webhooks.md) · [Operations runbook](docs/operations.md)

## See the lab in action

The local simulator below shows a failed attempt, a verified capture and a duplicate delivery. Three HTTP deliveries produce only two stored events.

![Relay checkout showing a duplicate capture and two stored events](docs/checkout.png)

The monitor separates the original payment from the refund. It refreshes every five seconds and reports verified events and retries separately. Both screenshots use synthetic data.

![Order monitor with processed refund, paid and failed orders](docs/monitor.png)

## 1 · Try it without an account

From the project directory in PowerShell (Python 3.10+):

```powershell
python -m pip install --target .deps -r requirements.txt
$env:PYTHONPATH = '.deps'
python -m unittest -v
python app.py
```

Dependencies are already installed on the original machine. Open http://127.0.0.1:5050 with no Razorpay environment variables set.

| Click | Expected result | What to notice |
|---|---|---|
| Create order | 201, created | 49,900 paise, no payment yet |
| Fail payment | 200, failed | A valid webhook can report failure. HTTP 200 acknowledges receipt. |
| Capture payment | 200, paid | Same order, new payment ID. Razorpay uses payment.captured for this success case. |
| Replay last webhook | 200, duplicate | Still two events. Imagine the gateway lost our first acknowledgement. |
| Tamper with body | 401 | One extra space invalidates the signature. No database update. |

Try capture **before** failure on another order. A late failure cannot undo a successful capture. The local failed state describes the attempt, not a terminal Razorpay order state.

Import [the collection](Relay.postman_collection.json) into Postman Desktop or use the web app with Desktop Agent. Run all nine requests in order against the local simulator. The capture saves the exact body and headers; the retry posts them over HTTP to port 5051. Do not reformat JSON. The simulator otherwise dispatches in-process through the same Flask listener. Restarting rotates the local signing key, so start the collection again.

## 2 · Connect Razorpay Test Mode

With a downloaded Razorpay key file and the separate listener running, use
`python razorpay_test.py --external-listener --keys "$HOME\Downloads\razorpay-keys.env"`.
Keep this file outside the repository. Open http://127.0.0.1:5080 and choose Netbanking → PNB → Success or Failure on the demo bank page. Checkout redirects back to the lab. The return page does not confirm payment. Reconcile can also mark an attempted order failed when all returned payment attempts failed. Neither reconciliation path inserts a webhook event.

**Already configured on this Windows machine?** If the separate listener and Cloudflare tunnel are running, skip steps 2–4 and run `python razorpay_test.py --external-listener`. Enter the Test Key ID and its API secret privately, then follow step 5. Only the listener needs the webhook secret. [listener.ps1](listener.ps1) reads it from a Git-ignored, Windows user-encrypted file. The checkout and listener share the same local test database.

To restart that setup, run `.\listener.ps1` in one terminal and [tunnel.ps1](tunnel.ps1) in another. Keep both running. The verified setup uses localhost.run, not the previous Cloudflare Quick Tunnel. Free URLs expire or rotate. Edit the existing Test Mode webhook to use the current HTTPS URL plus `/webhook`, retaining its secret and both event subscriptions. Disable it when the lab ends. The local encrypted key is not part of a fresh clone.

**How to prove delivery:** POST an unsigned JSON body to the public webhook URL. Expect 401 with Invalid signature, not a tunnel error. Then create two new orders and choose Success on one and Failure on the other. Do not click Reconcile. Look for Verified, a provider event ID and a payment ID on each order. A status alone is not proof of delivery. Both paths passed this check in Razorpay Test Mode on 20 December 2026.

1. Open the [Dashboard](https://dashboard.razorpay.com/), complete required account steps privately, switch to **Test Mode** and generate a test API key pair. Never paste secrets into chat, screenshots, Postman exports or source control.
2. Run **python razorpay_test.py** in a terminal. Enter the test key ID, its secret and a separate random webhook secret you choose and retain privately. The two secrets are hidden. This launcher uses a separate database, disables simulation and rejects live keys.
3. Forward **only** http://127.0.0.1:5061 using an approved public HTTPS tunnel. For example, with zrok installed and enabled: **zrok share public http://127.0.0.1:5061**. Never expose the checkout port. [Razorpay's webhook guide](https://razorpay.com/docs/webhooks/validate-test/) lists blocked domains including webhook.site and ngrok.io.
4. In Test Mode add a webhook at the public HTTPS URL followed by **/webhook**. Use the same webhook secret as step 2. Subscribe to **payment.captured** and **payment.failed**. Enable automatic capture for this exercise.
5. Open http://127.0.0.1:5080, create an order and open Razorpay Checkout. Use [Razorpay test payment instructions](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/), never real payment details. Try the mock bank failure and success options. The UI polls the local order. Checkout returning is not proof of payment.
6. If delivery is delayed, click **Reconcile with Razorpay**. The server fetches the order with API credentials and checks ID, currency, total and amount paid before promoting it to paid. This does not fabricate a webhook. Disable the test webhook when finished and stop the tunnel.

## 3 · Explain it in an interview

Read [the listener](app.py) starting at webhook. HMAC-SHA256 authenticates the exact bytes using the webhook secret. Compare before parsing, then validate the order and amount. The event ID is a header, not part of the signed body. SQLite also checks the body digest and payment/event pair. A single transaction records the event and updates the order before acknowledgement. For external fulfilment, add an outbox and a unique fulfilment key per order; this demo only changes local state.

[Editable Draw.io diagram](architecture.drawio) · [Two-minute API walkthrough](walkthrough.mp4) · [Tests](test_app.py)

