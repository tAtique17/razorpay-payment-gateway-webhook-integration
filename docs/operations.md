# Test Mode and operations

[Developer guide](README.md) / Operations · [API](api.md) · [Webhook contract](webhooks.md)

## Connect Razorpay Test Mode

Start from the repository root after the [local setup](README.md#local-quickstart). Keep the simulator and Test Mode databases separate. All terminals must use the same working directory.

### Choose one launcher

**Fresh checkout:** use a Razorpay Test Mode key ID, its API secret and a separate high-entropy signing secret. Retain the signing secret in a password manager for the dashboard and future restarts.

```powershell
.\.venv\Scripts\python.exe razorpay_test.py
```

This starts both the merchant API on 5080 and listener on 5061. Enter the three values at the prompts. Do not also run the standalone listener.

**Existing Windows setup:** the configured listener uses a Windows user-encrypted signing secret in the ignored `.env.hook` file. It is not portable. Use separate terminals for these two commands, skipping processes already running:

```powershell
# Terminal A: listener only, using the existing .deps installation
.\listener.ps1
```

```powershell
# Terminal B: checkout, using the key file exported by Razorpay
python razorpay_test.py --external-listener --keys "$HOME\Downloads\razorpay-keys.env"
```

The key file supplies `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`. Omit `--keys` to enter them interactively. The launcher rejects non-test key IDs. Never commit, screenshot or publish a key file. The public key ID goes to Checkout; the API secret stays on the server. In external-listener mode, only the independent listener accepts webhooks.

### Expose the listener and register events

1. In a separate PowerShell terminal with OpenSSH installed, run `.\tunnel.ps1`. It forwards **only 127.0.0.1:5061** through localhost.run. Keep the session open. Use synthetic test data; the tunnel provider handles the public HTTPS connection.
2. Copy the current HTTPS origin, append `/webhook` once and run the [unsigned probe](#missing-webhook). Do not publish the checkout API, credentials, or database.
3. In the [Razorpay dashboard](https://dashboard.razorpay.com/), verify **Test Mode** → **Account & Settings** → **Webhooks**. Edit the existing lab endpoint rather than adding a duplicate. Set the URL, retain the matching signing secret, enable `payment.captured` and `payment.failed`, then save. For a new endpoint use the secret entered at launch. Use automatic capture for this exercise.
4. Open [Test Mode checkout](http://127.0.0.1:5080), create an order, open Checkout and choose Netbanking → PNB or another available test bank. Select **Success** on the demo bank page. Repeat on a new order with **Failure**. Use only [test payment details](https://razorpay.com/docs/payments/payments/test-card-details/).
5. Before using Reconcile, check each order for a verified event, event ID and payment ID. Expect captured → paid and failed → failed. Store the order IDs for investigation.
6. When finished, disable the temporary dashboard webhook **before** closing the tunnel. Stop local processes with Ctrl+C. On restart, verify the new URL before re-enabling the endpoint.

## Missing webhook

First determine whether the payment is missing or only its notification. Copy the order ID from the UI. In PowerShell:

```powershell
$id = Read-Host 'Order ID'
$base = 'http://127.0.0.1:5080'
Invoke-RestMethod "$base/orders/$id" | ConvertTo-Json -Depth 6
curl.exe -i --max-time 10 -X POST http://127.0.0.1:5061/webhook -d '{}'
$origin = (Read-Host 'Current tunnel HTTPS origin').TrimEnd('/')
curl.exe -i --max-time 10 -X POST "$origin/webhook" -d '{}'
```

Both probes should return **401 Invalid signature**. That is a healthy rejection, not proof of gateway delivery. Never disable verification to debug.

| Observation | Interpretation | Recovery |
|---|---|---|
| Local connection refused | Listener absent or wrong port | Start exactly one listener on 5061 |
| Local 401, public 530, DNS error or timeout | Tunnel offline or stale | Restart tunnel, update dashboard URL and probe again |
| Public HTML or 404 instead of expected 401 | Wrong host, path or intermediary | Verify the exact HTTPS URL and listener port |
| Public probe works, no gateway POST | Registration or routing issue | Check Test Mode, enabled events, account, current URL and capture status. Try a fresh order after correcting the route |
| Genuine delivery gives 401 | Wrong secret or altered body | Match dashboard signing secret and preserve original bytes |
| Signed event returns 404 | Unknown local order | Check both processes use the same working directory and test database |
| 409 | Conflicting identifiers, price or currency | Compare gateway and local records; do not force paid |
| Paid with zero events | Status may have been reconciled | Check delivery separately; retain the event history |

### Recover order status

```powershell
Invoke-RestMethod -Method Post -Uri "$base/orders/$id/reconcile" -ContentType 'application/json' -Body '{}'
```

Compare `before`, `gateway` and `after`. If the gateway is attempted and all returned attempts failed, Relay can show failed. If paid in full it shows paid. A later webhook can still be recorded. Do not create a replacement order just to restore a missing notification.

### Incident example: expired tunnel

During the 20 December 2026 test, the old Cloudflare endpoint returned 530 while the local listener remained available. The team switched the existing webhook to a new localhost.run URL. Two fresh ₹499 orders produced verified capture and failure events without reconciliation. This establishes that the replacement worked, not the cause of every earlier missed event.

## Before production

Replace the temporary tunnel and Flask development server with a stable HTTPS endpoint and a production server. Add merchant authentication and authorization, rate limits, durable delivery diagnostics, monitored retries, secret rotation, paginated reconciliation and an outbox for fulfilment. Track time from payment to verified event and alert on sustained signature failures or a growing backlog of unreconciled orders. Log identifiers and response codes, not secrets, signatures or customer payment details.
