import hmac
import os
import re
import secrets
import sqlite3
import uuid
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, url_for


def create_app(database=None, key=None, provider=None):
    from shop import install_shop
    mode = os.environ.get("PAISA_MODE", "demo")
    if mode not in ("demo", "sandbox", "production"):
        raise ValueError("Unknown PAISA_MODE")
    password = os.environ.get("SHOP_PASSWORD")
    origin = os.environ.get("PUBLIC_ORIGIN","").rstrip("/")
    jazz = os.getenv("PAISA_GATEWAY") == "jazzcash"
    if jazz and mode != "sandbox":
        raise ValueError("JazzCash requires PAISA_MODE=sandbox")
    if mode != "demo":
        if not password or len(password)<16 or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", origin):
            raise ValueError("Set SHOP_PASSWORD (16+ characters) and the public HTTPS origin")
        if provider is None and not jazz:
            from safepay_python import SafepayClient
            provider = SafepayClient(secret_key=os.environ["SAFEPAY_SECRET_KEY"],
                api_key=os.environ["SAFEPAY_API_KEY"],webhook_secret=os.environ["SAFEPAY_WEBHOOK_SECRET"],
                environment=mode, timeout=6)
    database = database or os.environ.get("PAISA_DATABASE", f"paisa-{mode}.sqlite3")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 8192
    if key is None and mode == "demo":
        # A new local simulator key is generated on each server start.
        key = secrets.token_bytes(32)
        Path(".demo-key").write_bytes(key)
        os.chmod(".demo-key", 0o600)

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(database,timeout=15)
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        if "db" in g:
            g.db.close()

    with app.app_context():
        db().execute("""CREATE TABLE IF NOT EXISTS bills (
            ref TEXT PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount > 0),
            payment_id TEXT UNIQUE)""")

        db().execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT NOT NULL)")
        saved = db().execute("SELECT mode FROM settings WHERE id=1").fetchone()
        if not saved and mode!="demo" and db().execute("SELECT 1 FROM bills LIMIT 1").fetchone():
            raise ValueError("Use a fresh database for merchant mode")
        db().execute("INSERT OR IGNORE INTO settings VALUES(1,?)",(mode,))
        if db().execute("SELECT mode FROM settings WHERE id=1").fetchone()[0]!=mode:
            raise ValueError("Use a separate database for each payment environment")
        db().execute("CREATE TABLE IF NOT EXISTS owner_profile (id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT NOT NULL, shop TEXT NOT NULL)")
        db().execute("CREATE TABLE IF NOT EXISTS trackers(ref TEXT PRIMARY KEY,tracker TEXT UNIQUE NOT NULL)")
        db().execute("CREATE TABLE IF NOT EXISTS pilots(shop TEXT,email TEXT COLLATE NOCASE,UNIQUE(shop,email))")
        db().commit()

    @app.get("/")
    def index():
        bills = db().execute("SELECT ref, amount, payment_id FROM bills ORDER BY rowid").fetchall()
        return render_template("index.html", bills=bills)

    @app.get("/api/bills")
    def list_bills():
        return [dict(ref=r, amount=a, paid=t is not None) for r,a,t in
                db().execute("SELECT ref,amount,payment_id FROM bills ORDER BY rowid DESC")]

    @app.post("/api/bills")
    @app.post("/bills")
    def create_bill():
        payload = request.get_json() if request.is_json else request.form
        if not hasattr(payload, "get"):
            abort(400)
        raw = payload.get("rupees", "")
        if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,8}(\.[0-9]{1,2})?", raw):
            abort(400)
        whole, _, fraction = raw.partition(".")
        amount = int(whole) * 100 + int(fraction.ljust(2, "0"))
        if amount == 0:
            abort(400)
        with db():
            db().execute("INSERT INTO bills(ref,amount) VALUES (?,?)",
                         ("PC-" + uuid.uuid4().hex, amount))
        if request.is_json:
            return {"result": "created"}, 201
        return redirect(url_for("index"), code=303)

    @app.post("/confirm")
    def confirm():
        signature = hmac.digest(key, request.get_data(), "sha256").hex()
        if not hmac.compare_digest(signature.encode(), request.headers.get("X-Signature", "").encode()):
            abort(403)
        event = request.get_json()
        return apply_event(event)

    @app.post("/api/simulate")
    def simulate():
        event = request.get_json()
        if not isinstance(event, dict) or not isinstance(event.get("reference"), str):
            abort(400)
        row = db().execute("SELECT amount FROM bills WHERE ref=?", (event["reference"],)).fetchone()
        if not row:
            abort(404)
        return apply_event(dict(event, amount=row[0], status="success", currency="PKR"))

    def apply_event(event):
        if not isinstance(event, dict):
            abort(400)
        for field in ("reference", "transaction", "currency", "status"):
            if not isinstance(event.get(field), str) or not event[field]:
                abort(400)
        if type(event.get("amount")) is not int:
            abort(400)
        with db():
            db().execute("BEGIN IMMEDIATE")
            row = db().execute("SELECT amount,payment_id FROM bills WHERE ref=?",
                               (event["reference"],)).fetchone()
            if not row:
                abort(404)
            if row[0] != event["amount"] or event["currency"] != "PKR":
                abort(409)
            if event["status"] != "success":
                return {"result": "ignored"}
            if row[1] == event["transaction"]:
                return {"result": "already recorded"}
            if row[1] is not None:
                abort(409)
            try:
                db().execute("UPDATE bills SET payment_id=? WHERE ref=?",
                             (event["transaction"], event["reference"]))
            except sqlite3.IntegrityError:
                abort(409)
        return {"result": "paid"}

    app.config["JAZZCASH"] = jazz
    if jazz:
        from jazzcash import install_jazzcash
        install_jazzcash(app,db,apply_event)
    install_shop(app, db, apply_event, mode, password, origin, provider)
    return app


if __name__ == "__main__":
    create_app().run()
