"""JazzCash sandbox mobile-wallet adapter. All gateway calls originate on the server."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from flask import abort, request

ENDPOINT = "https://sandbox.jazzcash.com.pk/ApplicationAPI/API/2.0/Purchase/DoMWalletTransaction"


def signature(fields, salt):
    values = [str(fields[k]) for k in sorted(fields)
              if k.startswith("pp") and k != "pp_SecureHash" and fields[k] not in ("", None)]
    return hmac.new(salt.encode(), "&".join([salt, *values]).encode(), hashlib.sha256).hexdigest().upper()


def install_jazzcash(app, db, apply_event):
    merchant, password, salt = [os.environ[k] for k in (
        "JAZZCASH_MERCHANT_ID", "JAZZCASH_PASSWORD", "JAZZCASH_INTEGRITY_SALT")]
    if not all((merchant, password, salt)):
        raise ValueError("Complete all JazzCash sandbox credentials")

    @app.post("/receipt/<ref>/jazzcash")
    def wallet(ref):
        phone, suffix = request.form.get("mobile", ""), request.form.get("suffix", "")
        if not re.fullmatch(r"03[0-9]{9}", phone) or not re.fullmatch(r"[0-9]{6}", suffix):
            abort(400)
        now = datetime.now(ZoneInfo("Asia/Karachi"))
        txn = "T" + now.strftime("%y%m%d%H%M%S") + secrets.token_hex(3)
        with db():
            db().execute("BEGIN IMMEDIATE")
            bill = db().execute("SELECT amount,payment_id FROM bills WHERE ref=?", (ref,)).fetchone()
            if not bill:
                abort(404)
            if bill[1]:
                return {"message":"Payment already confirmed."}
            inserted = db().execute("INSERT OR IGNORE INTO trackers(ref,tracker) VALUES(?,?)",(ref,txn))
            if not inserted.rowcount:
                return {"message":"An attempt exists. Check the merchant portal before another payment."},409
        fields = dict(pp_Version="1.1",pp_TxnType="MPAY",pp_Language="EN",pp_MerchantID=merchant,
                      pp_Password=password,pp_TxnRefNo=txn,pp_MobileNumber=phone,pp_CNIC=suffix,
                      pp_Amount=str(bill[0]),pp_TxnCurrency="PKR",pp_TxnDateTime=now.strftime("%Y%m%d%H%M%S"),
                      pp_TxnExpiryDateTime=(now+timedelta(hours=1)).strftime("%Y%m%d%H%M%S"),
                      pp_BillReference=txn,pp_Description="Shop payment")
        fields["pp_SecureHash"] = signature(fields,salt)
        pending = {"message":"Payment unconfirmed. Check the JazzCash sandbox portal before retrying."}
        try:
            response = requests.post(ENDPOINT,json=fields,timeout=20,allow_redirects=False)
            response.raise_for_status()
            reply = response.json()
        except (requests.RequestException, ValueError):
            return pending,502
        if not isinstance(reply,dict) or not isinstance(reply.get("pp_SecureHash"),str):
            return pending,502
        if not hmac.compare_digest(signature(reply,salt).encode(),reply["pp_SecureHash"].upper().encode()):
            return pending,502
        for field in ("pp_MerchantID","pp_TxnRefNo","pp_BillReference","pp_Amount","pp_TxnCurrency"):
            if fields[field] != str(reply.get(field,"")):
                return pending,409
        if reply.get("pp_ResponseCode") != "000":
            return pending,202
        apply_event(dict(reference=ref,transaction=txn,amount=bill[0],currency="PKR",status="success"))
        return {"message":"JazzCash sandbox payment confirmed."}
