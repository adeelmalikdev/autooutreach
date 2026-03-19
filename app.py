"""
AutoOutreach SaaS — Flask Backend
Handles: Auth, Stripe Subscriptions, Gmail SMTP Sending
"""

import os
import json
import time
import smtplib
import threading
import bcrypt
import jwt
import stripe
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from flask import Flask, request, jsonify, render_template, redirect, url_for
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# ── Config (set these as environment variables on Railway/Render) ──
SECRET_KEY      = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")
STRIPE_SECRET   = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK  = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRICE_ID = os.environ.get("STRIPE_PRICE_ID", "")   # your monthly price ID
APP_URL         = os.environ.get("APP_URL", "http://localhost:5000")

stripe.api_key = STRIPE_SECRET

# ── Simple file-based "database" (swap with PostgreSQL for production) ──
DB_FILE = "users.json"

def load_db():
    if not os.path.exists(DB_FILE):
        return {}
    with open(DB_FILE) as f:
        return json.load(f)

def save_db(db):
    with open(DB_FILE, "w") as f:
        json.dump(db, f, indent=2)

# ── Campaign state (in-memory, per user) ──
campaigns = {}  # user_email -> state dict

# ────────────────────────────────────────────
#  AUTH HELPERS
# ────────────────────────────────────────────

def make_token(email):
    payload = {"email": email, "exp": datetime.utcnow() + timedelta(days=7)}
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")

def verify_token(token):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return payload["email"]
    except:
        return None

def get_user_from_request():
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if not token:
        token = request.cookies.get("token", "")
    return verify_token(token)

def is_subscribed(email):
    db = load_db()
    user = db.get(email, {})
    return user.get("subscribed", False)

# ────────────────────────────────────────────
#  SMTP SEND
# ────────────────────────────────────────────

def smtp_send(gmail, app_pass, sender_name, to_email, subject, body):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"{sender_name} <{gmail}>"
    msg["To"]      = to_email
    msg.attach(MIMEText(body, "plain"))
    msg.attach(MIMEText(body.replace("\n", "<br>"), "html"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(gmail, app_pass)
        s.sendmail(gmail, to_email, msg.as_string())

def fill(tpl, lead, your_name, your_email):
    return (tpl
        .replace("{{first_name}}", lead.get("first", "there"))
        .replace("{{last_name}}",  lead.get("last",  ""))
        .replace("{{company}}",    lead.get("company", "your company"))
        .replace("{{your_name}}",  your_name)
        .replace("{{your_email}}", your_email))

def run_campaign(user_email, config):
    st = campaigns[user_email]
    st.update({"running": True, "stopped": False, "sent": 0,
                "failed": 0, "skipped": 0, "log": []})

    def log(msg, level="info"):
        st["log"].append({"msg": msg, "level": level,
                           "time": time.strftime("%H:%M:%S")})

    gmail      = config["gmail"]
    app_pass   = config["app_pass"].replace(" ", "")
    name       = config["sender_name"]
    subj_tpl   = config["subject"]
    body_tpl   = config["body"]
    leads      = config["leads"]
    delay      = int(config.get("delay", 10))
    daily_lim  = int(config.get("daily_limit", 20))
    st["total"] = len(leads)

    log(f"🚀 Campaign started. {len(leads)} leads, {delay}s delay, {daily_lim}/day limit.")

    for lead in leads:
        if st["stopped"] or st["sent"] >= daily_lim:
            break
        email = lead.get("email", "").strip()
        if not email or "@" not in email:
            st["skipped"] += 1
            log(f"Skipped {lead.get('first','?')} — no email", "warn")
            continue
        subj = fill(subj_tpl, lead, name, gmail)
        body = fill(body_tpl, lead, name, gmail)
        try:
            smtp_send(gmail, app_pass, name, email, subj, body)
            st["sent"] += 1
            log(f"✅ Sent → {lead.get('first','')} {lead.get('last','')} ({email})", "ok")
        except Exception as e:
            st["failed"] += 1
            log(f"❌ Failed {email}: {str(e)}", "error")
        time.sleep(delay)

    st["running"] = False
    log(f"🎉 Done! {st['sent']} sent, {st['failed']} failed, {st['skipped']} skipped.")

# ────────────────────────────────────────────
#  ROUTES — Pages
# ────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/app")
def dashboard():
    return render_template("dashboard.html")

@app.route("/login")
def login_page():
    return render_template("login.html")

@app.route("/signup")
def signup_page():
    return render_template("signup.html")

# ────────────────────────────────────────────
#  ROUTES — Auth API
# ────────────────────────────────────────────

@app.route("/api/signup", methods=["POST"])
def signup():
    data  = request.json
    email = data.get("email", "").lower().strip()
    pwd   = data.get("password", "")
    name  = data.get("name", "")
    if not email or not pwd:
        return jsonify({"ok": False, "msg": "Email and password required."}), 400
    db = load_db()
    if email in db:
        return jsonify({"ok": False, "msg": "Email already registered."}), 400
    hashed = bcrypt.hashpw(pwd.encode(), bcrypt.gensalt()).decode()
    db[email] = {"name": name, "password": hashed, "subscribed": False,
                  "stripe_customer_id": None, "created": datetime.utcnow().isoformat()}
    save_db(db)
    token = make_token(email)
    return jsonify({"ok": True, "token": token, "name": name})

@app.route("/api/login", methods=["POST"])
def login():
    data  = request.json
    email = data.get("email", "").lower().strip()
    pwd   = data.get("password", "")
    db    = load_db()
    user  = db.get(email)
    if not user or not bcrypt.checkpw(pwd.encode(), user["password"].encode()):
        return jsonify({"ok": False, "msg": "Invalid email or password."}), 401
    token = make_token(email)
    return jsonify({"ok": True, "token": token, "name": user.get("name", ""),
                    "subscribed": user.get("subscribed", False)})

@app.route("/api/me")
def me():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False}), 401
    db   = load_db()
    user = db.get(email, {})
    return jsonify({"ok": True, "email": email, "name": user.get("name"),
                    "subscribed": user.get("subscribed", False)})

# ────────────────────────────────────────────
#  ROUTES — Stripe
# ────────────────────────────────────────────

@app.route("/api/create-checkout", methods=["POST"])
def create_checkout():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    if not STRIPE_SECRET or not STRIPE_PRICE_ID:
        return jsonify({"ok": False, "msg": "Stripe not configured yet. Add STRIPE_SECRET_KEY and STRIPE_PRICE_ID env vars."}), 400
    db   = load_db()
    user = db.get(email, {})
    # Create or reuse Stripe customer
    customer_id = user.get("stripe_customer_id")
    if not customer_id:
        customer    = stripe.Customer.create(email=email, name=user.get("name",""))
        customer_id = customer.id
        db[email]["stripe_customer_id"] = customer_id
        save_db(db)
    session = stripe.checkout.Session.create(
        customer=customer_id,
        payment_method_types=["card"],
        line_items=[{"price": STRIPE_PRICE_ID, "quantity": 1}],
        mode="subscription",
        success_url=f"{APP_URL}/app?subscribed=1",
        cancel_url=f"{APP_URL}/app?cancelled=1",
    )
    return jsonify({"ok": True, "url": session.url})

@app.route("/api/create-portal", methods=["POST"])
def create_portal():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False}), 401
    db          = load_db()
    customer_id = db.get(email, {}).get("stripe_customer_id")
    if not customer_id:
        return jsonify({"ok": False, "msg": "No subscription found."}), 400
    session = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=f"{APP_URL}/app"
    )
    return jsonify({"ok": True, "url": session.url})

@app.route("/api/webhook", methods=["POST"])
def stripe_webhook():
    payload = request.data
    sig     = request.headers.get("Stripe-Signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK)
    except Exception as e:
        return str(e), 400

    db = load_db()
    if event["type"] in ("customer.subscription.created", "customer.subscription.updated"):
        sub      = event["data"]["object"]
        cust_id  = sub["customer"]
        active   = sub["status"] in ("active", "trialing")
        for email, user in db.items():
            if user.get("stripe_customer_id") == cust_id:
                db[email]["subscribed"] = active
                break
        save_db(db)

    elif event["type"] == "customer.subscription.deleted":
        sub     = event["data"]["object"]
        cust_id = sub["customer"]
        for email, user in db.items():
            if user.get("stripe_customer_id") == cust_id:
                db[email]["subscribed"] = False
                break
        save_db(db)

    return jsonify({"ok": True})

# ────────────────────────────────────────────
#  ROUTES — Campaign API
# ────────────────────────────────────────────

@app.route("/api/test-smtp", methods=["POST"])
def test_smtp():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    if not is_subscribed(email):
        return jsonify({"ok": False, "msg": "Subscription required."}), 403
    data = request.json
    try:
        smtp_send(data["gmail"], data["app_pass"].replace(" ",""),
                  data.get("sender_name","AutoOutreach"),
                  data["test_to"], "AutoOutreach Test ✅",
                  "Your Gmail SMTP is working perfectly! Ready to launch your campaign.")
        return jsonify({"ok": True, "msg": "Test email sent successfully!"})
    except Exception as e:
        return jsonify({"ok": False, "msg": str(e)}), 400

@app.route("/api/start", methods=["POST"])
def start_campaign():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False, "msg": "Not authenticated"}), 401
    if not is_subscribed(email):
        return jsonify({"ok": False, "msg": "Active subscription required."}), 403
    if campaigns.get(email, {}).get("running"):
        return jsonify({"ok": False, "msg": "Campaign already running."}), 400
    campaigns[email] = {}
    config = request.json
    t = threading.Thread(target=run_campaign, args=(email, config), daemon=True)
    t.start()
    return jsonify({"ok": True, "msg": "Campaign started!"})

@app.route("/api/stop", methods=["POST"])
def stop_campaign():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False}), 401
    if email in campaigns:
        campaigns[email]["stopped"] = True
    return jsonify({"ok": True})

@app.route("/api/status")
def campaign_status():
    email = get_user_from_request()
    if not email:
        return jsonify({"ok": False}), 401
    st = campaigns.get(email, {})
    return jsonify({
        "running":  st.get("running", False),
        "sent":     st.get("sent", 0),
        "failed":   st.get("failed", 0),
        "skipped":  st.get("skipped", 0),
        "total":    st.get("total", 0),
        "log":      st.get("log", [])[-50:]
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"🚀 AutoOutreach running at http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
