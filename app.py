"""Local teaching server. Only expose the webhook-only port to a tunnel."""
import base64
import hashlib
import hmac
import json
import os
import re
import time
import sqlite3
import threading
import uuid
from contextlib import closing
from urllib.request import Request, urlopen
from urllib.error import URLError

from flask import Flask, abort, request, send_file, g
from werkzeug.exceptions import HTTPException
from waitress import create_server

app = Flask(__name__, static_folder=None)
listener = Flask("listener", static_folder=None)
KEY = os.getenv("RZP_KEY_ID", "")
SECRET = os.getenv("RZP_KEY_SECRET", "")
HOOK = os.getenv("RZP_WEBHOOK_SECRET", "")
if KEY or SECRET or HOOK:
    if not (KEY.startswith("rzp_test_") and SECRET and HOOK and SECRET != HOOK):
        raise SystemExit("Set all three Test Mode variables, using a separate webhook secret.")
else:
    HOOK = uuid.uuid4().hex
DB = os.path.join(os.getenv("RELAY_DATA_DIR", "."), "test-mode.db" if KEY else "local.db")


def begin_request():
    g.rid = uuid.uuid4().hex
    g.started = time.monotonic()


def finish_request(response):
    response.headers.update({"X-Request-ID": g.rid, "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"})
    if request.method != "GET" or response.status_code >= 400:
        result = response.get_json(silent=True) if response.is_json else None
        print(json.dumps(dict(time=int(time.time()), request_id=g.rid,
                              route=request.url_rule.rule if request.url_rule else "unmatched",
                              status=response.status_code, result=(result or {}).get("result"),
                              order_id=g.get("order_id"), event_id=g.get("event_id"),
                              elapsed_ms=round((time.monotonic()-g.started)*1000))), flush=True)
    return response


def ready():
    with closing(sqlite3.connect(DB, timeout=1)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("SELECT orders.id, events.digest, requests.receipt FROM orders, events, requests LIMIT 0")
    return {"status": "ready"}


def unavailable(error):
    return {"error": "Database unavailable", "request_id": g.rid}, 503, {"Retry-After": "3"}


def http_error(error):
    response = error.get_response()
    response.data = json.dumps({"error": error.name, "request_id": g.rid})
    response.content_type = "application/json"
    return response


for server in (app, listener):
    server.config["MAX_CONTENT_LENGTH"] = 256_000
    server.before_request(begin_request)
    server.after_request(finish_request)
    server.register_error_handler(sqlite3.Error, unavailable)
    server.register_error_handler(HTTPException, http_error)
    server.add_url_rule("/healthz", "health", lambda: {"status": "alive"})
    server.add_url_rule("/readyz", "ready", ready)


def init():
    with closing(sqlite3.connect(DB)) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, status TEXT, amount INTEGER);
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, oid TEXT, kind TEXT,
            payment TEXT, digest TEXT UNIQUE, UNIQUE(payment, kind));
        CREATE INDEX IF NOT EXISTS events_by_order ON events(oid);
        CREATE TABLE IF NOT EXISTS requests(
            token TEXT PRIMARY KEY, receipt TEXT UNIQUE NOT NULL,
            fingerprint TEXT NOT NULL, oid TEXT, created_at INTEGER NOT NULL);
        """)


def gateway(path, data=None):
    token = base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
    req = Request("https://api.razorpay.com/v1/" + path,
                  json.dumps(data).encode() if data else None,
                  {"Authorization": "Basic " + token, "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    except (URLError, TimeoutError, ValueError):
        abort(502, "Check Razorpay Test Mode credentials and connectivity.")


@app.before_request
def local_only():
    if request.host.split(":")[0] not in ("localhost", "127.0.0.1"):
        abort(403)
    if request.method == "POST" and request.path not in ("/webhook", "/return") and not request.is_json:
        abort(415)


@app.get("/")
def home():
    return send_file("index.html")


@app.post("/return")
def checkout_return():
    # Never trust a browser callback to mark an order paid.
    from flask import redirect
    return redirect("/", code=303)


@app.post("/orders")
def create():
    token = request.headers.get("Idempotency-Key", "")
    if "Idempotency-Key" in request.headers and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", token):
        abort(400)
    if request.get_json() != {}:
        return {"error": "Expected an empty JSON object"}, 400
    receipt = uuid.uuid4().hex
    fingerprint = hashlib.sha256((KEY + ":INR:49900").encode()).hexdigest()
    # Commit the reservation before network I/O. An ambiguous timeout must not
    # trigger a second purchase attempt, even after a process restart.
    if token:
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT receipt, fingerprint, oid FROM requests WHERE token=?",
                               (token,)).fetchone()
            if prior:
                receipt, original, oid = prior
                if original != fingerprint:
                    return {"error": "Idempotency key conflict"}, 409
                if not oid:
                    return {"error": "Order pending; check gateway receipt", "receipt": receipt}, 409
                g.order_id = oid
                return dict(id=oid, status="created", key=KEY, amount=49900,
                            currency="INR", receipt=receipt), 201, {"Idempotency-Replayed": "true"}
            db.execute("INSERT INTO requests VALUES (?,?,?,NULL,?)",
                       (token, receipt, fingerprint, int(time.time())))
    data = dict(amount=49900, currency="INR", receipt=receipt)
    if KEY:
        remote = gateway("orders", data)
        if (not isinstance(remote, dict) or not isinstance(remote.get("id"), str)
                or not re.fullmatch(r"order_[A-Za-z0-9]+", remote["id"])
                or any(remote.get(k) != v for k,v in data.items())):
            abort(502)
        oid = remote["id"]
    else:
        oid = "order_" + receipt[:12]
    g.order_id = oid
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("INSERT INTO orders VALUES (?, 'created', ?)", (oid, data["amount"]))
        if token:
            db.execute("UPDATE requests SET oid=? WHERE token=?", (oid, token))
    return dict(id=oid, status="created", key=KEY, **data), 201


@app.get("/orders/<oid>")
def status(oid):
    with closing(sqlite3.connect(DB)) as db:
        order = db.execute("SELECT status,amount FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            abort(404)
        rows = db.execute("SELECT id,kind,payment FROM events WHERE oid=? ORDER BY rowid", (oid,))
        return dict(id=oid, status=order[0], amount=order[1], currency="INR",
                    events=[dict(id=i, event=k, payment=p) for i,k,p in rows])


@app.post("/orders/<oid>/reconcile")
def reconcile(oid):
    local = status(oid)
    g.order_id = oid
    if not KEY:
        abort(400, "Reconciliation requires Test Mode.")
    remote = gateway("orders/" + oid)
    if remote["amount"] != local["amount"] or remote["currency"] != "INR" or remote["id"] != oid:
        abort(409)
    if remote["status"] == "paid" and remote["amount_paid"] == local["amount"]:
        with closing(sqlite3.connect(DB)) as db, db:
            db.execute("UPDATE orders SET status='paid' WHERE id=?", (oid,))
    elif remote["status"] == "attempted":
        attempts = gateway("orders/" + oid + "/payments")["items"]
        if attempts and all(p["order_id"] == oid and p["status"] == "failed"
                            and p["amount"] == local["amount"] and p["currency"] == "INR"
                            for p in attempts):
            with closing(sqlite3.connect(DB)) as db, db:
                db.execute("UPDATE orders SET status='failed' WHERE id=? AND status='created'", (oid,))
    return dict(before=local["status"], gateway=remote["status"], after=status(oid)["status"])


def sign(raw):
    return hmac.new(HOOK.encode(), raw, hashlib.sha256).hexdigest()


@app.post("/webhook")
@listener.post("/webhook")
def webhook():
    raw = request.get_data()
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not hmac.compare_digest(sign(raw).encode(), signature.encode()):
        return {"error": "Invalid signature"}, 401
    eid = request.headers.get("X-Razorpay-Event-Id")
    if not eid or len(eid) > 128:
        return {"error": "Missing event ID"}, 400
    try:
        body = json.loads(raw)
        kind = body["event"]
        if kind not in ("payment.captured", "payment.failed"):
            return {"result": "ignored"}
        payment = body["payload"]["payment"]["entity"]
        oid, pid = payment["order_id"], payment["id"]
        if not all(isinstance(x, str) and 0 < len(x) <= 128 for x in (oid, pid)):
            raise ValueError
        if payment["status"] != kind.split(".")[1]:
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        return {"error": "Malformed event"}, 400

    g.order_id, g.event_id = oid, eid
    # Serialize competing deliveries. Record and update together, or roll back both.
    with closing(sqlite3.connect(DB, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status,amount FROM orders WHERE id=?", (oid,)).fetchone()
        if not row:
            return {"error": "Unknown order"}, 404
        if payment.get("amount") != row[1] or payment.get("currency") != "INR":
            return {"error": "Order mismatch"}, 409
        digest = hashlib.sha256(raw).hexdigest()
        previous = db.execute("SELECT digest FROM events WHERE id=?", (eid,)).fetchone()
        if previous and previous[0] != digest:
            return {"error": "Event ID conflict"}, 409
        owner = db.execute("SELECT oid FROM events WHERE payment=? LIMIT 1", (pid,)).fetchone()
        if owner and owner[0] != oid:
            return {"error": "Payment belongs to another order"}, 409
        inserted = db.execute("INSERT OR IGNORE INTO events VALUES (?,?,?,?,?)",
                              (eid, oid, kind, pid, digest))
        if not inserted.rowcount:
            return dict(result="duplicate", status=row[0])
        state = "paid" if kind == "payment.captured" or row[0] == "paid" else "failed"
        db.execute("UPDATE orders SET status=? WHERE id=?", (state, oid))
    return dict(result="accepted", status=state)


@app.post("/simulate/<oid>/<action>")
def simulate(oid, action):
    if KEY or action not in ("failed", "captured", "tampered"):
        abort(404)
    order = status(oid)
    outcome = "failed" if action == "failed" else "captured"
    # Stable IDs make repeating an action an exact gateway retry.
    suffix = oid[6:] + "_" + outcome
    entity = dict(id="pay_" + suffix, order_id=oid, status=outcome,
                  amount=order["amount"], currency="INR")
    body = {"event": "payment." + outcome, "payload": {"payment": {"entity": entity}}}
    raw = json.dumps(body).encode()
    headers = {"X-Razorpay-Event-Id": "evt_" + suffix, "X-Razorpay-Signature": sign(raw)}
    if action == "tampered":
        raw += b" "
    with listener.test_client() as client:
        response = client.post("/webhook", data=raw, headers=headers, content_type="application/json")
    return dict(**response.json, payload=body, headers=headers, raw=raw.decode()), response.status_code


def serve(merchant_port, webhook_port=None, host="127.0.0.1"):
    init()
    limits = dict(threads=6, max_request_body_size=256_001, max_request_header_size=16384,
                  channel_timeout=30, connection_limit=100, expose_tracebacks=False)
    if webhook_port:
        hooks = create_server(listener, host=host, port=webhook_port, **limits)
        if not merchant_port:
            return hooks.run()
        threading.Thread(target=hooks.run, daemon=True).start()
    if merchant_port:
        create_server(app, host=host, port=merchant_port, **limits).run()


if __name__ == "__main__":
    serve(5050, 5051)

