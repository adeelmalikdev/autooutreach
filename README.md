# AutoOutreach — SaaS Deployment Guide

A fully-featured cold email SaaS with Gmail SMTP, user auth, and Stripe subscriptions.

---

## 🚀 Deploy to Railway (Recommended — Free Tier)

### Step 1 — Push to GitHub
1. Create a new repo on github.com
2. Upload all these files to it
3. (Or use GitHub Desktop to drag and drop the folder)

### Step 2 — Deploy on Railway
1. Go to **railway.app** and sign up (free)
2. Click **New Project** → **Deploy from GitHub repo**
3. Select your repo
4. Railway auto-detects Python and deploys ✅

### Step 3 — Set Environment Variables
In Railway → your project → **Variables**, add:

```
SECRET_KEY          = any-random-long-string-here
STRIPE_SECRET_KEY   = sk_live_... (from Stripe dashboard)
STRIPE_WEBHOOK_SECRET = whsec_... (from Stripe webhooks)
STRIPE_PRICE_ID     = price_... (your monthly price ID)
APP_URL             = https://your-app.railway.app
```

### Step 4 — Get your live URL
Railway gives you a URL like `https://autooutreach-production.up.railway.app`
Set this as `APP_URL` in the variables above.

---

## 💳 Set Up Stripe

1. Go to **dashboard.stripe.com** → sign up
2. Create a **Product** → "AutoOutreach Subscription"
3. Add two prices:
   - $9/month (Starter)
   - $29/month (Pro)
4. Copy the **Price ID** (starts with `price_`) → paste into Railway env var
5. Go to **Developers → Webhooks** → Add endpoint:
   - URL: `https://your-app.url/api/webhook`
   - Events: `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`
6. Copy the **Webhook Secret** → paste into Railway env var

---

## 🔄 Deploy to Render (Alternative)

1. Go to **render.com** → New Web Service
2. Connect your GitHub repo
3. Set:
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --bind 0.0.0.0:$PORT`
4. Add the same environment variables as above

---

## 🏠 Run Locally

```bash
pip install -r requirements.txt
python app.py
# Open http://localhost:5000
```

---

## 📁 File Structure

```
autooutreach/
├── app.py              # Flask backend (auth + SMTP + Stripe)
├── requirements.txt    # Python dependencies
├── Procfile            # For Railway/Render deployment
├── users.json          # Auto-created user database (swap with PostgreSQL for scale)
└── templates/
    ├── index.html      # Landing page
    ├── login.html      # Login page
    ├── signup.html     # Signup page
    └── dashboard.html  # Main app dashboard
```

---

## 💰 How You Make Money

1. User visits your site → signs up free
2. App prompts subscription (Stripe Checkout)
3. After payment → Stripe webhook marks user as subscribed
4. User can now send campaigns
5. Stripe handles billing, cancellations, renewals automatically

**Revenue math:**
- 50 users × $9/mo  = $450/mo
- 50 users × $29/mo = $1,450/mo
- 100 users mixed   = $900–$2,900/mo

---

## ⚠️ Production Upgrades (when you have paying users)

1. **Database**: Replace `users.json` with PostgreSQL (Railway has a free PostgreSQL addon)
2. **Multi-threading**: The current setup handles ~10 concurrent campaigns. Add Redis + Celery for more.
3. **Custom domain**: Railway lets you add a custom domain for free

---

## 🛡️ Security Notes

- `SECRET_KEY`: Must be a long random string in production
- Passwords are hashed with bcrypt — never stored in plaintext
- App Passwords are never stored — only used per-session in memory
- All API routes require JWT authentication
