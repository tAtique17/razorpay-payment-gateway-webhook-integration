# Deploy and operate Relay in Test Mode

[Developer guide](README.md) · [API](api.md) · [Webhook diagnosis](operations.md)

This is a single-host sandbox deployment, not a live-money service. Waitress serves separate merchant and webhook interfaces. Only expose **POST /webhook** over public HTTPS. Both interfaces share SQLite on a local volume. Never run multiple hosts against a network-mounted SQLite file.

## Start a stable sandbox

1. On a host with Docker Engine and Docker Compose v2, set RELAY_SECRETS_DIR to a protected absolute directory outside the repository (default: .secrets). Have your secret manager write three files named RZP_KEY_ID (rzp_test_ prefix), RZP_KEY_SECRET and RZP_WEBHOOK_SECRET. Each contains only the value, not a NAME=value pair. Use separate API and webhook secrets. Ensure container UID 10001 can read the files, e.g. on native Linux use owner 10001 and mode 0400. Compose bind-mounts the files read-only under /run/secrets. Environment-backed Compose secrets are incompatible with this read-only service. Never commit credentials.
2. Stop any other processes using 5080 and 5061. Run the commands below. The named volume starts empty; existing Windows orders are not automatically imported.

```sh
docker compose up --build -d --wait
docker compose ps
curl -fsS http://127.0.0.1:5080/readyz
curl -fsS http://127.0.0.1:5061/readyz
docker compose logs --tail 50 relay
```

3. Keep the merchant interface loopback-only. For remote access use a private SSH local forward to port 5080. There is no merchant login or tenant isolation. Never expose this port publicly.
4. Configure DNS for a domain you control and use a host reverse proxy with a valid TLS certificate. Example Caddy configuration (replace the domain):

```caddy
hooks.example.com {
    @delivery {
        method POST
        path /webhook
    }
    handle @delivery {
        reverse_proxy 127.0.0.1:5061
    }
    handle {
        respond 404
    }
}
```

5. Register the HTTPS path in Razorpay Test Mode. Follow the [two-payment acceptance test](operations.md#connect-razorpay-test-mode). A working local readiness probe does not prove external reachability. A free tunnel is only a temporary alternative.

## Health and diagnostics

| Signal | Meaning | Action |
|---|---|---|
| GET /healthz → 200 | WSGI service responds | Check readiness separately |
| GET /readyz → 200 | Schema readable and SQLite write reservation acquired | Check public route independently |
| 503 + Retry-After | Storage unavailable, missing schema or busy | Check locks, permissions, disk space and logs. Do not acknowledge lost writes |
| Unsigned POST to public webhook → 401 | Reached signature verification | Follow with a real test event |
| 5xx from public URL, healthy local listener | Proxy, DNS or tunnel fault | Restore routing before changing secrets |

The application emits JSON lines on writes and failed reads. Match the X-Request-ID response header to request_id. For verified requests use order_id and event_id across retries; each HTTP attempt has a new request ID. Monitor latency, 5xx, rejected signatures and duplicate rates separately. The logs exclude bodies, API credentials and signatures. Protect and rotate logs; do not publish merchant metadata.

## Order retries

The browser keeps one pending UUID in session storage until creation succeeds. An API client must persist its own Idempotency-Key. The server commits a reservation before contacting Razorpay, then commits the local order and completed reservation together. Concurrent requests may receive 409 while the first is running. Retry with the **same key** to read the completed response. A new key is a new purchase intent.

If a timeout or crash leaves a pending receipt, Relay deliberately does not resubmit. Check the receipt against Razorpay Test Mode and the local orders table. Escalate an unmatched gateway order for manual reconciliation. Do not clear a reservation or create another order until the original outcome is known. The current lab has no automatic repair of incomplete reservations or expiry policy. Keep the same account and pricing while retrying.

## Backup and rollback

Before upgrading, use SQLite's online backup API below from the repository root on a native installation. On Compose, use the same API inside the container with /data/test-mode.db and copy the backup to protected storage outside the volume. Do not copy a running WAL database file alone.

```python
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

name = datetime.now(timezone.utc).strftime("relay-%Y%m%dT%H%M%SZ.db")
with closing(sqlite3.connect("file:test-mode.db?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(name)) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA integrity_check").fetchone() == ("ok",)
```

Stop writers before restoring. Preserve the old database and its WAL files together, restore into a clean directory, restart the previous compatible release, check readiness and reconcile orders since the backup. Do not delete the named volume during a normal upgrade.

## Release checks

Run python -m unittest -b -v. CI also builds the container and checks both readiness endpoints using dummy credentials, not a real gateway. Before live use, add authenticated merchant access, scoped idempotency, rate limiting, monitored backups, key rotation, resilient storage and independent security review. No live key support is included.
