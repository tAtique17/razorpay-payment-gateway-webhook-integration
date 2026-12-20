import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import app


class Lab(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = patch.multiple(app, DB=temp.name + "/demo.db", KEY="", HOOK="test")
        config.start()
        self.addCleanup(config.stop)
        app.init()
        self.client = app.app.test_client()
        self.oid = self.client.post("/orders", json={}).json["id"]

    def send(self, action):
        return self.client.post(f"/simulate/{self.oid}/{action}", json={})

    def test_refund_and_metrics(self):
        url = f"/orders/{self.oid}/refund"
        self.assertEqual(self.client.post(url,json={}).status_code,409)
        self.send("captured")
        self.send("captured")
        first = self.client.post(url,json={})
        self.assertEqual(first.json["status"], "processed")
        self.assertEqual(self.client.post(url,json={}).json, first.json)
        data = self.client.get("/metrics").json
        self.assertEqual(data["deliveries"], {"accepted":1,"duplicate":1})
        self.assertEqual(data["refunds"], {"processed":1})
        self.assertEqual(data["recent"][0]["status"], "paid")
        for path in ("/metrics","/monitor"):
            self.assertEqual(app.listener.test_client().get(path).status_code,404)
        self.assertEqual(app.listener.test_client().post(url,json={}).status_code,404)

    def test_refund_timeout_reuses_key_and_polls_pending(self):
        from werkzeug.exceptions import BadGateway
        payment = self.send("captured").json["payload"]["payload"]["payment"]["entity"]
        result = dict(id="rfnd_demo",payment_id=payment["id"],amount=49900,currency="INR")
        url = f"/orders/{self.oid}/refund"
        with patch.object(app,"KEY","rzp_test_demo"), patch.object(app,"gateway") as api:
            api.side_effect = [BadGateway(),dict(result,status="pending"),dict(result,status="processed")]
            self.assertEqual(self.client.post(url,json={}).status_code,502)
            self.assertEqual(self.client.post(url,json={}).json["status"],"pending")
            self.assertEqual(api.call_args_list[0],api.call_args_list[1])
            self.assertEqual(self.client.post(url,json={}).json["status"],"processed")
            api.assert_called_with("refunds/rfnd_demo")
            self.client.post(url,json={})
            self.assertEqual(api.call_count,3)

    def test_reject_mismatched_refund(self):
        self.send("captured")
        with patch.object(app,"KEY","rzp_test_demo"), patch.object(app,"gateway") as api:
            api.return_value = dict(id="rfnd_demo",payment_id="pay_wrong",amount=49900,
                                    currency="INR",status="processed")
            self.assertEqual(self.client.post(f"/orders/{self.oid}/refund",json={}).status_code,502)
            self.assertEqual(app.status(self.oid)["refund"],"submitting")

    def test_order_replay_survives_restart(self):
        headers = {"Idempotency-Key": "purchase-1"}
        first = self.client.post("/orders", json={}, headers=headers)
        app.init()
        retry = self.client.post("/orders", json={}, headers=headers)
        self.assertEqual(first.json, retry.json)
        self.assertEqual(retry.headers["Idempotency-Replayed"], "true")
        self.assertNotEqual(first.headers["X-Request-ID"], retry.headers["X-Request-ID"])
        self.assertEqual(self.client.post("/orders", json={"amount": 1}, headers=headers).status_code, 400)

    def test_ambiguous_timeout_does_not_resubmit(self):
        with patch.object(app, "KEY", "rzp_test_example"), patch.object(app, "gateway") as api:
            api.side_effect = lambda *args: app.abort(502)
            headers = {"Idempotency-Key": "timeout"}
            self.assertEqual(self.client.post("/orders", json={}, headers=headers).status_code, 502)
            retry = self.client.post("/orders", json={}, headers=headers)
            self.assertEqual(retry.status_code, 409)
            self.assertIn("receipt", retry.json)
            api.assert_called_once()

    def test_concurrent_orders(self):
        def issue(_):
            return app.app.test_client().post("/orders", json={}, headers={"Idempotency-Key":"same"})
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(issue, range(12)))
        self.assertTrue(all(r.status_code in (201, 409) for r in results))
        self.assertEqual(len({r.json["id"] for r in results if r.status_code == 201}), 1)
        self.assertEqual(len({r.json["receipt"] for r in results}), 1)

    def test_concurrent_delivery(self):
        event = self.send("tampered").json
        def deliver(_):
            return app.listener.test_client().post("/webhook", data=event["raw"][:-1],
                                                   headers=event["headers"]).json["result"]
        with ThreadPoolExecutor(6) as pool:
            outcomes = list(pool.map(deliver, range(12)))
        self.assertEqual(outcomes.count("accepted"), 1)
        self.assertEqual(outcomes.count("duplicate"), 11)
        self.assertEqual(len(app.status(self.oid)["events"]), 1)

    def test_health_and_isolation(self):
        client = app.listener.test_client()
        self.assertEqual(client.get("/readyz").status_code, 200)
        self.assertEqual(client.get("/orders/" + self.oid).status_code, 404)
        with patch.object(app, "DB", app.DB + ".empty"):
            self.assertEqual(client.get("/healthz").status_code, 200)
            self.assertEqual(client.get("/readyz").status_code, 503)

    def test_payment_cannot_move_between_orders(self):
        event = self.send("captured").json
        event["payload"]["payload"]["payment"]["entity"]["order_id"] = self.client.post("/orders", json={}).json["id"]
        raw = json.dumps(event["payload"]).encode()
        result = self.client.post("/webhook", data=raw, headers={
            "X-Razorpay-Signature": app.sign(raw), "X-Razorpay-Event-Id": "another"})
        self.assertEqual(result.status_code, 409)

    def test_lifecycle(self):
        self.assertEqual(self.send("tampered").status_code, 401)
        self.assertEqual(self.send("failed").json["status"], "failed")
        self.assertEqual(self.send("captured").json["status"], "paid")
        app.init()
        self.assertEqual(self.send("captured").json["result"], "duplicate")
        self.assertEqual(len(app.status(self.oid)["events"]), 2)

    def test_late_failure(self):
        self.send("captured")
        self.assertEqual(self.send("failed").json["status"], "paid")

    def test_mismatch(self):
        data = self.send("tampered").json
        data["payload"]["payload"]["payment"]["entity"]["amount"] = 1
        raw = json.dumps(data["payload"]).encode()
        headers = data["headers"]
        headers["X-Razorpay-Signature"] = app.sign(raw)
        self.assertEqual(self.client.post("/webhook", data=raw, headers=headers).status_code, 409)
        self.assertEqual(app.status(self.oid)["events"], [])

    def test_failed_reconciliation(self):
        with patch.object(app, "KEY", "rzp_test_example"), patch.object(app, "gateway") as api:
            order = dict(id=self.oid, amount=49900, currency="INR", status="attempted")
            attempts = dict(items=[dict(order_id=self.oid, amount=49900, currency="INR", status="failed")])
            api.side_effect = [order, attempts]
            result = self.client.post("/orders/"+self.oid+"/reconcile", json={})
            self.assertEqual(result.json["after"], "failed")
            self.assertEqual(app.status(self.oid)["events"], [])

    def test_test_mode(self):
        with patch.object(app, "KEY", "rzp_test_example"), patch.object(app, "gateway") as api:
            api.return_value = dict(id=self.oid, amount=49900, amount_paid=49900,
                                    currency="INR", status="paid")
            self.assertEqual(self.send("captured").status_code, 404)
            result = self.client.post("/orders/"+self.oid+"/reconcile", json={})
            self.assertEqual(result.json["after"], "paid")

