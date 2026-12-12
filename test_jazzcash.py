import os
import tempfile
import unittest
from unittest.mock import patch, Mock
from app import create_app
from jazzcash import signature


class JazzCashTest(unittest.TestCase):
    def test_two_bills(self):
        env=dict(PAISA_MODE="sandbox",PAISA_GATEWAY="jazzcash",SHOP_PASSWORD="long-test-password",
                 PUBLIC_ORIGIN="https://shop.example",JAZZCASH_MERCHANT_ID="test",
                 JAZZCASH_PASSWORD="test",JAZZCASH_INTEGRITY_SALT="test")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,env):
            client=create_app(folder+"/sandbox.db").test_client()
            auth=("shop",env["SHOP_PASSWORD"])
            for _ in range(2):
                self.assertEqual(client.post("/api/bills",json={"rupees":"350"},auth=auth).status_code,201)
            a,b=[row["ref"] for row in client.get("/api/bills",auth=auth).json]
            def answer(url,json,**opts):
                data={k:json[k] for k in ("pp_MerchantID","pp_TxnRefNo","pp_BillReference","pp_Amount","pp_TxnCurrency")}
                self.assertEqual(data["pp_Amount"],"35000")
                data["pp_ResponseCode"]="000"
                data["pp_SecureHash"]=signature(data,"test")
                res=Mock();res.json.return_value=data
                return res
            form={"mobile":"03000000000","suffix":"000000"}
            with patch("jazzcash.requests.post",side_effect=answer) as gateway:
                for _ in range(2):
                    self.assertEqual(client.post("/receipt/"+a+"/jazzcash",data=form).status_code,200)
                gateway.assert_called_once()
            with patch("jazzcash.requests.post") as gateway:
                gateway.return_value.json.return_value={"pp_ResponseCode":"000","pp_SecureHash":"bad"}
                self.assertEqual(client.post("/receipt/"+b+"/jazzcash",data=form).status_code,502)
            self.assertTrue(client.get("/api/receipt/"+a).json["paid"])
            self.assertFalse(client.get("/api/receipt/"+b).json["paid"])
