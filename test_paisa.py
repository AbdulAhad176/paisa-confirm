import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app
from simulate import signed_event


class CheckoutTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test.sqlite3"
        self.client = create_app(path, b"test-only").test_client()
        self.db = sqlite3.connect(path)
        self.addCleanup(self.db.close)
        for _ in range(2):
            self.assertEqual(self.client.post("/bills", data={"rupees": "350"}).status_code, 303)
        self.first, self.second = [r[0] for r in self.db.execute("SELECT ref FROM bills ORDER BY rowid")]

    def send(self, ref, key=b"test-only", **changes):
        body, headers = signed_event(key, ref, "TX-9001", **changes)
        return self.client.post("/confirm", data=body, headers=headers)

    def states(self):
        return self.db.execute("SELECT amount,payment_id FROM bills ORDER BY rowid").fetchall()

    def test_only_second_bill_paid_after_replay(self):
        self.assertEqual(self.send(self.second).json, {"result": "paid"})
        self.assertEqual(self.send(self.second).json, {"result": "already recorded"})
        self.assertEqual(self.send(self.first).status_code, 409)
        self.assertEqual(self.states(), [(35000, None), (35000, "TX-9001")])
        bills = self.client.get("/api/bills").json
        self.assertEqual({b["ref"]: b["paid"] for b in bills}, {self.first: False, self.second: True})

    def test_cashier_simulator(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.post("/api/bills", json={"rupees":"-1"}).status_code, 400)
        self.assertEqual(self.client.post("/api/bills", json={"rupees":"0.01"}).status_code, 201)
        payload = {"reference":self.second, "transaction":"demo-123"}
        for result in ["paid", "already recorded"]:
            self.assertEqual(self.client.post("/api/simulate", json=payload).json["result"], result)

    def test_invalid_confirmations_leave_both_waiting(self):
        for changes, code in [({"amount": 350}, 409), ({"currency": "USD"}, 409),
                              ({"key": b"wrong"}, 403)]:
            self.assertEqual(self.send(self.second, **changes).status_code, code)
        self.assertEqual(self.send("unknown").status_code, 404)
        self.assertEqual(self.send(self.second, status="pending").json, {"result": "ignored"})
        self.assertEqual(self.states(), [(35000, None), (35000, None)])
        self.assertEqual(self.send(self.second).status_code, 200)
