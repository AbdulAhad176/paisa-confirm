import hashlib
import hmac
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from safepay_python import SafepayClient
from app import create_app


class MerchantTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"merchant.sqlite3"
        pwd="test-counter-password"
        env=patch.dict(os.environ,PAISA_MODE="sandbox",SHOP_PASSWORD=pwd,PUBLIC_ORIGIN="https://shop.example")
        env.start()
        self.addCleanup(env.stop)
        self.provider=SafepayClient(api_key="test", secret_key="test", webhook_secret="test")
        self.app=create_app(self.path,provider=self.provider)
        self.client=self.app.test_client()
        self.auth=("shop",pwd)

    def bill(self):
        self.assertEqual(self.client.post("/api/bills",json={"rupees":"350"},auth=self.auth).status_code,201)
        return self.client.get("/api/bills",auth=self.auth).json[0]["ref"]

    def test_customer_payment_and_duplicate(self):
        a,b=self.bill(),self.bill()
        with patch.object(self.provider,"create_payment_session",return_value={"tracker":{"token":"track_1"}}) as create, patch.object(self.provider,"create_auth_token",return_value="short-lived"):
            for _ in range(2):
                res=self.client.post("/receipt/"+b+"/pay")
                self.assertEqual(res.status_code,303)
                self.assertIn("tracker=track_1",res.location)
            create.assert_called_once_with(amount=35000,currency="PKR",metadata={"order_id":b})
        def notify(ref=b,amount=35000,currency="PKR",secret=b"test"):
            data={"tracker":"track_1","state":"TRACKER_ENDED","amount":amount,"currency":currency,"metadata":{"order_id":ref}}
            raw=json.dumps({"type":"payment.succeeded","data":data}).encode()
            sig=hmac.new(secret,raw,hashlib.sha512).hexdigest()
            return self.client.post("/webhooks/safepay",data=raw,headers={"X-SFPY-SIGNATURE":sig})
        for response in (notify(ref=a),notify(amount=35),notify(currency="USD"),notify(secret=b"wrong")):
            self.assertIn(response.status_code,(403,409))
        self.assertFalse(self.client.get("/api/receipt/"+b).json["paid"])
        self.assertEqual(notify().json["result"],"paid")
        self.assertEqual(notify().json["result"],"already recorded")
        self.assertFalse(self.client.get("/api/receipt/"+a).json["paid"])
        self.client=create_app(self.path,provider=self.provider).test_client()
        self.assertTrue(self.client.get("/api/receipt/"+b).json["paid"])
        owner=self.client.get("/api/bills",auth=self.auth).json
        self.assertEqual({row["ref"]:row["paid"] for row in owner},{a:False,b:True})
        with patch.object(self.provider,"create_auth_token",return_value="short-lived"):
            self.assertIn("signed payment has been confirmed",self.client.post("/api/connection/check",auth=self.auth).json["detail"])

    def test_owner_connection_and_profile(self):
        data={"owner":"Owner","shop":"Shop"}
        self.assertEqual(self.client.post("/api/profile",json=data).status_code,401)
        self.assertEqual(self.client.post("/api/profile",json=data,auth=self.auth).json,data)
        self.assertEqual(self.client.get("/api/profile",auth=self.auth).json,data)
        with patch.object(self.provider,"create_auth_token",return_value="short-lived"):
            result=self.client.post("/api/connection/check",auth=self.auth).json
            self.assertEqual(result["status"],"Provider reachable")
            self.assertIn("Complete one checkout",result["detail"])

    def test_shop_and_sales_access(self):
        for path in ("/","/api/bills","/api/pilots"):
            self.assertEqual(self.client.get(path).status_code,401)
        for path in ("/api/simulate","/confirm"):
            self.assertEqual(self.client.post(path,auth=self.auth).status_code,404)
        self.assertEqual(self.client.get("/shop").status_code,200)
        data={"shop":"Campus canteen","email":"pilot@example.org"}
        for _ in range(2):
            self.assertEqual(self.client.post("/api/pilots",json=data).status_code,201)
        self.assertEqual(self.client.get("/api/pilots",auth=self.auth).json,[data])
        self.assertEqual(self.client.post("/api/pilots",json={}).status_code,400)
        self.assertEqual(self.client.get("/receipt/missing").status_code,404)
