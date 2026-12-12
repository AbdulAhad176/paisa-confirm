import hmac
import re
from flask import Response, abort, redirect, render_template, request


def install_shop(app, db, apply_event, mode, password, origin, provider):
    demo = mode == "demo"

    @app.before_request
    def protect_counter():
        path = request.path
        if not demo and path in ("/api/simulate", "/confirm"):
            abort(404)
        public = (path in ("/preview", "/shop", "/health", "/webhooks/safepay")
                  or path.startswith(("/receipt/", "/api/receipt/"))
                  or (path == "/api/pilots" and request.method == "POST"))
        if not public and password:
            auth = request.authorization
            if not auth or auth.type != "basic" or auth.username != "shop" or not hmac.compare_digest(
                    (auth.password or "").encode(), password.encode()):
                return Response("Shopkeeper sign-in required", 401,
                                {"WWW-Authenticate": 'Basic realm="Paisa Confirm"'})
        if request.method == "POST" and request.headers.get("Origin") and origin:
            if request.headers["Origin"] != origin:
                abort(403)

    @app.after_request
    def private_cache(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        db().execute("SELECT 1")
        return {"ok": True}

    @app.get("/api/config")
    def config():
        if app.config["JAZZCASH"]:
            return {"demo":False,"label":"JazzCash sandbox"}
        return {"demo": demo, "label": {"demo": "Demo counter", "sandbox": "Safepay sandbox",
                                         "production": "Merchant counter"}[mode]}

    @app.route("/api/profile", methods=["GET","POST"])
    def profile():
        if request.method == "POST":
            data=request.get_json()
            if not isinstance(data,dict) or any(not isinstance(data.get(k),str) or not 1<=len(data[k].strip())<=80 for k in ("owner","shop")):
                abort(400)
            with db():
                db().execute("INSERT INTO owner_profile VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET owner=excluded.owner,shop=excluded.shop",
                             (data["owner"].strip(),data["shop"].strip()))
        row=db().execute("SELECT owner,shop FROM owner_profile WHERE id=1").fetchone()
        return dict(zip(("owner","shop"),row or ("","")))

    @app.post("/api/connection/check")
    def check_connection():
        if app.config["JAZZCASH"]:
            return {"status":"Sandbox credentials configured","detail":"Use a test bill to verify the JazzCash gateway response."}
        if demo:
            return {"status":"Demo only","detail":"No bank account is connected. Use the simulator to test both screens."}
        from safepay_python import SafepayError
        try:
            provider.create_auth_token()
        except SafepayError:
            return {"status":"Connection failed","detail":"Check the merchant secret, provider availability and selected environment."}
        delivery=db().execute("SELECT 1 FROM bills JOIN trackers USING(ref) WHERE bills.payment_id=trackers.tracker LIMIT 1").fetchone()
        return {"status": "Provider reachable", "detail": ("A signed payment has been confirmed in this environment." if delivery else
                "Merchant secret accepted. Complete one checkout to verify signed payment delivery.")}

    @app.get("/preview")
    def preview():
        return render_template("preview.html")

    @app.get("/shop")
    def shop():
        return render_template("shop.html")

    @app.route("/api/pilots", methods=["GET", "POST"])
    def pilots():
        if request.method == "GET":
            return [dict(shop=s, email=e) for s,e in db().execute(
                "SELECT shop,email FROM pilots ORDER BY rowid DESC")]
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        shop, email = data.get("shop"), data.get("email")
        if (not isinstance(shop,str) or not shop.strip() or len(shop)>100 or
                not isinstance(email,str) or len(email)>254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email)):
            abort(400)
        with db():
            db().execute("INSERT OR IGNORE INTO pilots(shop,email) VALUES(?,?)",(shop.strip(),email.strip()))
        return {"received": True}, 201

    def find_bill(ref):
        row = db().execute("SELECT amount,payment_id FROM bills WHERE ref=?", (ref,)).fetchone()
        if row is None:
            abort(404)
        return row

    @app.get("/receipt/<ref>")
    def receipt(ref):
        find_bill(ref)
        return render_template("receipt.html")

    @app.get("/api/receipt/<ref>")
    def receipt_data(ref):
        amount, payment = find_bill(ref)
        return {"ref": ref, "amount": amount, "paid": payment is not None,
                "demo": demo, "sandbox": mode == "sandbox"}

    @app.post("/receipt/<ref>/pay")
    def checkout(ref):
        if demo or app.config["JAZZCASH"]:
            abort(404)
        from safepay_python import SafepayError
        back = origin + "/receipt/" + ref
        try:
            # Expose a checkout only after its tracker is durably linked to this bill.
            with db():
                db().execute("BEGIN IMMEDIATE")
                amount, paid = find_bill(ref)
                if paid:
                    return redirect(back, 303)
                row = db().execute("SELECT tracker FROM trackers WHERE ref=?", (ref,)).fetchone()
                if row:
                    tracker = row[0]
                else:
                    session = provider.create_payment_session(amount=amount, currency="PKR",
                                                              metadata={"order_id": ref})
                    tracker = session["tracker"]["token"]
                    db().execute("INSERT INTO trackers(ref,tracker) VALUES(?,?)",(ref,tracker))
            tbt = provider.create_auth_token()
            url = provider.get_checkout_url(tracker=tracker,tbt=tbt,order_id=ref,
                                            redirect_url=back,cancel_url=back)
            return redirect(url,303)
        except (SafepayError, KeyError):
            return "Payment service unavailable. Return to your bill and retry.", 503

    @app.post("/webhooks/safepay")
    def webhook():
        if demo or app.config["JAZZCASH"]:
            abort(404)
        from safepay_python import SignatureVerificationError
        try:
            event = provider.construct_webhook_event(request.get_data(),request.headers.get("X-SFPY-SIGNATURE",""))
        except (SignatureVerificationError, ValueError, TypeError):
            abort(403)
        if not isinstance(event,dict):
            abort(400)
        if event.get("type") != "payment.succeeded":
            return {"result":"ignored"}
        d = event.get("data")
        if not isinstance(d,dict) or d.get("state")!="TRACKER_ENDED":
            abort(400)
        meta = d.get("metadata")
        ref = meta.get("order_id") if isinstance(meta,dict) else None
        if not isinstance(ref,str) or not isinstance(d.get("tracker"),str):
            abort(400)
        row = db().execute("SELECT tracker FROM trackers WHERE ref=?", (ref,)).fetchone()
        if not row or row[0]!=d["tracker"]:
            abort(409)
        return apply_event({"reference":ref,"transaction":row[0],"status":"success",
                            "amount":d.get("amount"),"currency":d.get("currency")})
