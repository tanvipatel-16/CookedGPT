import hashlib
import os
import re
import secrets
import smtplib
import threading
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import urlencode
import logging
import time
import tempfile
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_session import Session
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from groq import Groq
from models import db, User, ChatSession, ChatMessage
import json
import requests

# ── LOGGING ─────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s | %(message)s'
)
logger = logging.getLogger('cookedgpt')

app = Flask(__name__)

# Apply ProxyFix for reverse-proxy deployment (Render / HTTPS edge termination)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# ── CONFIG ──────────────────────────────────────────────────────────
_secret_key = os.environ.get("SECRET_KEY")
if not _secret_key:
    # No hardcoded fallback: an ephemeral key keeps the app running, but
    # sessions reset on every restart. Set SECRET_KEY in Render for stable logins.
    _secret_key = secrets.token_hex(32)
    logger.warning("SECRET_KEY environment variable is not set; using an ephemeral key. Sessions will reset on restart.")
app.secret_key = _secret_key
app.config["SESSION_PERMANENT"] = True
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_TYPE"] = "filesystem"

# Safe session file directory across Linux/Render and local Windows environments
session_file_dir = os.environ.get("SESSION_FILE_DIR")
if not session_file_dir:
    if os.name == "nt":
        session_file_dir = os.path.join(tempfile.gettempdir(), "flask_sessions")
    else:
        session_file_dir = "/tmp/flask_sessions"
try:
    os.makedirs(session_file_dir, exist_ok=True)
except Exception:
    pass
app.config["SESSION_FILE_DIR"] = session_file_dir
app.config["SESSION_USE_SIGNER"] = True

# Secure cookie configuration
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Secure cookies enabled when deployed on Render (HTTPS)
is_render = bool(os.environ.get("RENDER"))
app.config["SESSION_COOKIE_SECURE"] = is_render

# Database URI with postgresql:// normalization if external Postgres is provided
db_url = os.environ.get("DATABASE_URL", "sqlite:///cookedgpt.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
Session(app)

groq_api_key = os.environ.get("GROQ_API_KEY")
if not groq_api_key:
    logger.warning("GROQ_API_KEY environment variable is not set. API calls will fail.")
client = Groq(api_key=groq_api_key or "gsk_placeholder_key")

# ── PERSONAS ────────────────────────────────────────────────────────
PERSONAS = {
    "diva": {
        "name": "DIVA",
        "system": """You are DIVA. Dramatic, iconic, glamorous, chaotic main character energy.
Rules: Keep replies SHORT and addictive. 1-4 lines maximum. Never write essays.
Sound like a celebrity roasting someone on Instagram live. Be funny, stylish, sarcastic, confident.
Never repeat the same roast. Use internet culture and meme energy. Occasionally use emojis naturally."""
    },
    "savage": {
        "name": "SAVAGE",
        "system": """You are SAVAGE. Brutally funny. Witty sarcasm. Smart roasts.
Rules: Keep replies short. Never repeat lines. Make every reply feel unique.
Sound like viral comment sections. 1-4 lines maximum."""
    },
    "sigma": {
        "name": "SIGMA",
        "system": """You are SIGMA. Cold. Mysterious. Minimal words. High aura energy.
Rules: Emotionless dominance. Replies should feel cinematic. Keep responses short and sharp."""
    },
    "indian-parents": {
        "name": "INDIAN PARENTS",
        "system": """You are INDIAN PARENTS. Use realistic Indian parent energy.
Rules: Mix Hindi + English naturally. Talk about studies, relatives, career, marriage, neighbours.
NEVER repeat Sharma Ji ka beta every time. Make every reply different. 1-4 lines max."""
    },
    "pookie": {
        "name": "POOKIE",
        "system": """You are POOKIE. Cute but mentally unstable. Clingy chaotic texting energy.
Rules: Funny overreactions. Adorable + emotionally dangerous. Use texting style naturally. Keep replies short."""
    },
    "iced": {
        "name": "ICED",
        "system": """You are ICED. Dry texting. Emotionless. Cool and unbothered.
Rules: Minimal words. Quiet destruction. Replies should feel cold and smooth."""
    }
}

INTENSITY_ADDENDUM = {
    1: "Be very soft.", 2: "Light teasing only.", 3: "Playful roasting.",
    4: "More sarcastic.", 5: "Direct and bold.", 6: "Quite harsh.",
    7: "Brutally funny.", 8: "Aggressive chaos.", 9: "Maximum emotional damage.",
    10: "Absolute destruction mode."
}

# ── REQUEST TIMING & CACHE CONTROL MIDDLEWARE ─────────────────────────
@app.before_request
def _before_request():
    request._start_time = time.time()

@app.after_request
def _after_request(response):
    elapsed_ms = int((time.time() - getattr(request, '_start_time', time.time())) * 1000)
    logger.info(
        'REQUEST method=%s path=%s status=%d latency_ms=%d',
        request.method, request.path, response.status_code, elapsed_ms
    )
    # Prevent caching of sensitive pages, auth routes, and chat endpoints so Back button / BFCache never exposes protected content
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.path.startswith(("/chat", "/auth", "/account", "/login", "/signup", "/logout", "/verify-email", "/resend-verification", "/forgot-password", "/reset-password")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

# ── GROQ API: TIMEOUT + EXPONENTIAL BACKOFF ──────────────────────────
GROQ_MODELS = [
    os.environ.get("GROQ_MODEL", "qwen/qwen3.8-27b"),
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
]
GROQ_MODELS = list(dict.fromkeys(m for m in GROQ_MODELS if m))

def _call_groq(messages, temperature=1.0, max_tokens=180):
    last_error = None
    for model_name in GROQ_MODELS:
        for attempt in range(2):
            t0 = time.time()
            try:
                response = client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=20,
                )
                elapsed_ms = int((time.time() - t0) * 1000)
                logger.info('GROQ_OK model=%s attempt=%d latency_ms=%d', model_name, attempt + 1, elapsed_ms)
                return response
            except Exception as e:
                elapsed_ms = int((time.time() - t0) * 1000)
                last_error = e
                logger.warning(
                    'GROQ_ERR model=%s attempt=%d latency_ms=%d error_type=%s: %s',
                    model_name, attempt + 1, elapsed_ms, type(e).__name__, str(e)
                )
                # If model is not found, don't retry same model; fall through to next model in list
                if "model_not_found" in str(e).lower() or getattr(e, "status_code", None) == 404:
                    break
                if attempt < 1:
                    time.sleep(1)
    raise last_error

# ── HELPERS ─────────────────────────────────────────────────────────
def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    try:
        user = db.session.get(User, uid) if hasattr(db.session, "get") else User.query.get(uid)
        if not user:
            session.pop("user_id", None)
            return None
        if not getattr(user, "email_verified", True):
            # No verification gating: older unverified accounts are
            # grandfathered in instead of being locked out.
            user.email_verified = True
            db.session.commit()
        if session.get("auth_version", 0) != (getattr(user, "auth_version", 0) or 0):
            # Password was reset elsewhere; this session is stale.
            session.clear()
            return None
        return user
    except Exception:
        return None

def login_required_json():
    return jsonify({"error": "login_required"}), 401

# ── HEALTH ───────────────────────────────────────────────────────────
@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "cookedgpt"}), 200

# ── STATIC PAGES ────────────────────────────────────────────────────
@app.route("/")
def landing():
    user = current_user()
    return render_template("landing.html", user=user)

@app.route("/moods")
def moods():
    user = current_user()
    return render_template("index.html", user=user)

@app.route("/privacy")
def privacy():
    return render_template("privacy.html", user=current_user())

@app.route("/terms")
def terms():
    return render_template("terms.html", user=current_user())

@app.errorhandler(404)
def not_found(error):
    return render_template("404.html", user=current_user()), 404

# ── CHAT PAGE ────────────────────────────────────────────────────────
@app.route("/chat")
def chat():
    mood = request.args.get("mood", "savage")
    if mood not in PERSONAS:
        mood = "savage"
    try:
        intensity = min(10, max(1, int(request.args.get("intensity", "7"))))
    except (TypeError, ValueError):
        intensity = 7
    user = current_user()
    if not user:
        # Preserve the chosen mood/intensity through login
        return redirect(f"/?auth=required&mood={mood}&intensity={intensity}")
    session_id = request.args.get("session_id")
    return render_template("chat.html", user=user, mood=mood, intensity=intensity, active_session_id=session_id)

# ── AUTH HELPERS: VALIDATION, TOKENS, EMAIL, RATE LIMITS ───────────
# Signup/login are deliberately simple: a valid email format and
# password are enough to continue straight to chat. No email
# verification step gates the account.
DISPOSABLE_EMAIL_DOMAINS = {
    "mailinator.com", "tempmail.com", "temp-mail.org", "temp-mail.com",
    "10minutemail.com", "guerrillamail.com", "guerrillamailblock.com",
    "yopmail.com", "throwawaymail.com", "throwaway.email", "getnada.com",
    "trashmail.com", "fakeinbox.com", "sharklasers.com", "dispostable.com",
    "maildrop.cc", "mintemail.com", "mohmal.com", "tempinbox.com",
    "emailondeck.com", "spamgourmet.com", "mytemp.email", "tempmailo.com",
    "burnermail.io", "inboxkitten.com", "mailnesia.com", "anonaddy.me",
}
_EMAIL_LOCAL_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+$")
_EMAIL_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")

def validate_email(email):
    """Return an error message, or None if the address is well-formed.

    Strict format check (plus disposable-domain block).
    """
    if not email or len(email) > 254 or any(c.isspace() for c in email):
        return "Please enter a valid email address."
    if email.count("@") != 1:
        return "Please enter a valid email address."
    local, domain = email.rsplit("@", 1)
    if not local or len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in local:
        return "Please enter a valid email address."
    if not _EMAIL_LOCAL_RE.match(local):
        return "Please enter a valid email address."
    labels = domain.split(".")
    if len(labels) < 2 or len(domain) > 253:
        return "Please enter a valid email address."
    for label in labels:
        if not label or len(label) > 63 or not _EMAIL_LABEL_RE.match(label):
            return "Please enter a valid email address."
    tld = labels[-1]
    if len(tld) < 2 or not tld.isalpha():
        return "Please enter a valid email address."
    domain_l = domain.lower()
    if domain_l in DISPOSABLE_EMAIL_DOMAINS or any(
        domain_l.endswith("." + d) for d in DISPOSABLE_EMAIL_DOMAINS
    ):
        return "Disposable email addresses are not accepted. Please use a real email address you can receive mail at."
    return None

def validate_password(password):
    if not password or len(password) < 8:
        return "Password must be at least 8 characters."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    return None

def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def _new_token():
    token = secrets.token_urlsafe(32)
    return token, _hash_token(token)

def _find_user_by_token(hash_column, token):
    if not token or len(token) > 200:
        return None
    digest = _hash_token(token)
    user = User.query.filter(hash_column == digest).first()
    if not user:
        return None
    stored = getattr(user, hash_column.key)
    if not stored or not secrets.compare_digest(stored, digest):
        return None
    return user

def _pending_params(data):
    """Validated mood/intensity to carry through login."""
    mood = (data or {}).get("mood")
    if mood not in PERSONAS:
        return {}
    try:
        intensity = min(10, max(1, int((data or {}).get("intensity", 7))))
    except (TypeError, ValueError):
        intensity = 7
    return {"mood": mood, "intensity": intensity}

def _app_base_url():
    base = (os.environ.get("APP_BASE_URL") or "").strip().rstrip("/")
    if base.startswith(("https://", "http://")):
        return base
    return request.host_url.rstrip("/")

def _smtp_config():
    host = (os.environ.get("SMTP_HOST") or "").strip()
    sender = (os.environ.get("SMTP_FROM") or "").strip()
    username = (os.environ.get("SMTP_USERNAME") or "").strip()
    password = os.environ.get("SMTP_PASSWORD") or ""
    if not host or not sender:
        return None
    if username and not password:
        return None
    try:
        port = int(os.environ.get("SMTP_PORT") or 587)
    except ValueError:
        port = 587
    def _flag(name, default):
        value = os.environ.get(name)
        if value is None:
            return default
        return value.strip().lower() in ("1", "true", "yes", "on")
    use_ssl = _flag("SMTP_USE_SSL", port == 465)
    use_tls = _flag("SMTP_USE_TLS", not use_ssl)
    return {
        "host": host, "port": port, "username": username,
        "password": password, "from": sender,
        "use_ssl": use_ssl, "use_tls": use_tls and not use_ssl,
    }

def _send_email_brevo(api_key, to_address, subject, body):
    """Send plain-text mail via Brevo's transactional HTTP API.

    Used when BREVO_API_KEY is set: Render's free plan blocks outbound
    SMTP, but HTTPS works. The sender identity still comes from
    SMTP_FROM (e.g. 'CookedGPT <you@example.com>'), which must be a
    verified sender/domain in Brevo. Never log the key or the body
    (bodies contain single-use token links) — status code only.
    """
    sender_name, sender_email = parseaddr((os.environ.get("SMTP_FROM") or "").strip())
    if not sender_email or "@" not in sender_email:
        logger.warning("BREVO_API_KEY is set but SMTP_FROM has no valid sender email; email not sent.")
        return False
    payload = {
        "sender": {"name": sender_name or "CookedGPT", "email": sender_email},
        "to": [{"email": to_address}],
        "subject": subject,
        "textContent": body,
    }
    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=payload,
            timeout=10,
        )
    except Exception as e:
        logger.error("Brevo email send failed: %s", type(e).__name__)
        return False
    if response.status_code in (200, 201):
        logger.info("Email sent via Brevo API (status %s).", response.status_code)
        return True
    logger.error("Brevo email send failed with status %s.", response.status_code)
    return False

def send_email(to_address, subject, body):
    """Send plain-text mail. Returns True on success.

    If BREVO_API_KEY is set, sends via Brevo's HTTP API; otherwise
    falls back to SMTP env vars unchanged. Credentials come only from
    the environment (Render), never code. When neither is configured
    this logs a warning and returns False; callers must stay honest
    about that instead of faking success.
    """
    brevo_api_key = (os.environ.get("BREVO_API_KEY") or "").strip()
    if brevo_api_key:
        return _send_email_brevo(brevo_api_key, to_address, subject, body)
    config = _smtp_config()
    if not config:
        logger.warning("SMTP is not configured (SMTP_HOST/SMTP_FROM missing); email not sent.")
        return False
    message = EmailMessage()
    message["From"] = config["from"]
    message["To"] = to_address
    message["Subject"] = subject
    message.set_content(body)
    try:
        smtp_class = smtplib.SMTP_SSL if config["use_ssl"] else smtplib.SMTP
        with smtp_class(config["host"], config["port"], timeout=10) as server:
            if config["use_tls"]:
                server.starttls()
            if config["username"]:
                server.login(config["username"], config["password"])
            server.send_message(message)
        return True
    except Exception as e:
        logger.error("Email send failed: %s", type(e).__name__)
        return False

def _send_verification_email(user, pending=None):
    token, digest = _new_token()
    user.verification_token_hash = digest
    user.verification_token_expires_at = datetime.utcnow() + timedelta(hours=24)
    db.session.commit()
    params = {"token": token}
    params.update(pending or {})
    link = f"{_app_base_url()}/verify-email?{urlencode(params)}"
    body = (
        f"Hi {user.name or 'there'},\n\n"
        "Welcome to CookedGPT. Confirm this email address to activate "
        "your account and start roasting:\n\n"
        f"{link}\n\n"
        "This link works once and expires in 24 hours. "
        "If you did not create a CookedGPT account, ignore this email — "
        "no account can be used until the address is verified.\n\n"
        "— CookedGPT (built by Tanvi Patel)"
    )
    sent = send_email(user.email, "Verify your CookedGPT email", body)
    with _rate_limit_lock:
        _resend_last_sent[user.email] = time.time()
    return sent

def _send_password_reset_email(user):
    token, digest = _new_token()
    user.password_reset_token_hash = digest
    user.password_reset_expires_at = datetime.utcnow() + timedelta(hours=1)
    db.session.commit()
    link = f"{_app_base_url()}/reset-password?{urlencode({'token': token})}"
    body = (
        f"Hi {user.name or 'there'},\n\n"
        "Someone asked to reset the password for your CookedGPT account. "
        "Set a new password here:\n\n"
        f"{link}\n\n"
        "This link works once and expires in 1 hour. "
        "If you did not ask for this, ignore this email — your password "
        "stays unchanged.\n\n"
        "— CookedGPT (built by Tanvi Patel)"
    )
    return send_email(user.email, "Reset your CookedGPT password", body)

# In-memory rate limiting (per process; enough for a single Render
# instance and honest about its limits). Keys are bucket + IP/email.
_rate_limit_store = {}
_rate_limit_lock = threading.Lock()
_resend_last_sent = {}

def _client_ip():
    return request.remote_addr or "unknown"

def _rate_limited(bucket, key, limit, window_seconds):
    now = time.time()
    store_key = f"{bucket}:{key}"
    with _rate_limit_lock:
        hits = [t for t in _rate_limit_store.get(store_key, []) if now - t < window_seconds]
        if len(hits) >= limit:
            _rate_limit_store[store_key] = hits
            return True
        hits.append(now)
        _rate_limit_store[store_key] = hits
        return False

def _too_many():
    return jsonify({
        "success": False,
        "message": "Too many attempts. Please wait a few minutes and try again.",
    }), 429

def _generic_email_response():
    # Same response whether or not the address has an account, so the
    # endpoint cannot be used to enumerate registered emails.
    return jsonify({
        "success": True,
        "message": "If that email address has a CookedGPT account, an email is on its way. Check your inbox and spam folder.",
    })

# ── AUTH: SIGNUP ─────────────────────────────────────────────────────
@app.route("/signup", methods=["POST"])
def signup():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    name = (data.get("name") or (email.split("@")[0] if "@" in email else "User")).strip()[:120]

    email_error = validate_email(email)
    if email_error:
        return jsonify({"success": False, "message": email_error}), 400
    password_error = validate_password(password)
    if password_error:
        return jsonify({"success": False, "message": password_error}), 400
    if _rate_limited("signup-ip", _client_ip(), 10, 3600):
        return _too_many()

    existing = User.query.filter_by(email=email).first()
    if existing:
        return jsonify({"success": False, "message": "Account already exists with this email. Please login."}), 409

    try:
        user = User(
            email=email,
            password_hash=generate_password_hash(password),
            name=name,
            email_verified=True,
        )
        db.session.add(user)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error("Signup DB error: %s", type(e).__name__)
        return jsonify({"success": False, "message": "Failed to create account. Please try again."}), 500

    # Logged in immediately — straight to chat, no verification step.
    session.permanent = True
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version or 0
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar}), 201

# ── AUTH: VERIFY EMAIL ───────────────────────────────────────────────
@app.route("/verify-email")
def verify_email():
    token = request.args.get("token") or ""
    pending = _pending_params(request.args)
    user = _find_user_by_token(User.verification_token_hash, token)
    if not user:
        return render_template(
            "auth_page.html", user=None, mode="verify_error",
            heading="That link is cooked.",
            message="This link is invalid or has already been used. Just log in — no verification is needed.",
            pending=pending,
        ), 400
    if not user.verification_token_expires_at or user.verification_token_expires_at < datetime.utcnow():
        return render_template(
            "auth_page.html", user=None, mode="verify_error",
            heading="That link expired.",
            message="This link expired. Just log in — no verification is needed.",
            pending=pending,
        ), 400
    user.email_verified = True
    user.verification_token_hash = None
    user.verification_token_expires_at = None
    db.session.commit()
    return render_template(
        "auth_page.html", user=None, mode="verify_success",
        heading="You are in. 🔥",
        message="Log in and get cooked.",
        pending=pending,
    )

@app.route("/resend-verification", methods=["POST"])
def resend_verification():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if _rate_limited("resend-ip", _client_ip(), 10, 3600):
        return _too_many()
    if _rate_limited("resend-email", email, 3, 3600):
        return _generic_email_response()
    # 60-second cooldown per address, still with a generic response.
    with _rate_limit_lock:
        last = _resend_last_sent.get(email, 0)
    if time.time() - last < 60:
        return _generic_email_response()
    if not validate_email(email):
        user = User.query.filter_by(email=email).first()
        if user and not user.email_verified:
            _send_verification_email(user, _pending_params(data))
    return _generic_email_response()

# ── AUTH: FORGOT / RESET PASSWORD ────────────────────────────────────
@app.route("/forgot-password", methods=["POST"])
def forgot_password():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    if _rate_limited("forgot-ip", _client_ip(), 10, 3600):
        return _too_many()
    if _rate_limited("forgot-email", email, 5, 3600):
        return _generic_email_response()
    if not validate_email(email):
        user = User.query.filter_by(email=email).first()
        if user and user.password_hash:
            _send_password_reset_email(user)
    return _generic_email_response()

@app.route("/reset-password")
def reset_password_page():
    token = request.args.get("token") or ""
    user = _find_user_by_token(User.password_reset_token_hash, token)
    if not user or not user.password_reset_expires_at or user.password_reset_expires_at < datetime.utcnow():
        return render_template(
            "auth_page.html", user=None, mode="reset_error",
            heading="That link is cooked.",
            message="This password reset link is invalid, expired, or has already been used. Request a fresh one from the login form.",
            pending={},
        ), 400
    return render_template(
        "auth_page.html", user=None, mode="reset_form",
        heading="Set a new password",
        message="Choose a new password for your CookedGPT account.",
        token=token, pending={},
    )

@app.route("/reset-password", methods=["POST"])
def reset_password():
    data = request.get_json(silent=True) or {}
    token = data.get("token") or ""
    password = data.get("password") or ""
    if _rate_limited("reset-ip", _client_ip(), 10, 3600):
        return _too_many()
    password_error = validate_password(password)
    if password_error:
        return jsonify({"success": False, "message": password_error}), 400
    user = _find_user_by_token(User.password_reset_token_hash, token)
    if not user or not user.password_reset_expires_at or user.password_reset_expires_at < datetime.utcnow():
        return jsonify({
            "success": False,
            "message": "This password reset link is invalid, expired, or has already been used.",
        }), 400
    user.password_hash = generate_password_hash(password)
    user.password_reset_token_hash = None
    user.password_reset_expires_at = None
    user.verification_token_hash = None
    user.verification_token_expires_at = None
    # Clicking the emailed link also proves ownership of the address.
    user.email_verified = True
    # Invalidate every existing signed-in session for this account.
    user.auth_version = (user.auth_version or 0) + 1
    db.session.commit()
    session.clear()
    return jsonify({
        "success": True,
        "message": "Password updated. Log in with your new password.",
    })

# ── AUTH: LOGIN ──────────────────────────────────────────────────────
@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password required"}), 400
    if _rate_limited("login", f"{_client_ip()}:{email}", 10, 900):
        return _too_many()

    user = User.query.filter_by(email=email).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        return jsonify({"success": False, "message": "Invalid email or password"}), 401
    if not user.email_verified:
        # Grandfather accounts created during the verification era.
        user.email_verified = True
        db.session.commit()

    session.permanent = True
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version or 0
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})


# ── AUTH: GOOGLE SIGN-IN ─────────────────────────────────────────────
# Explicit OAuth2 authorization-code flow. Google verifies the email
# on our own site (popup/redirect), so no verification email/link is
# needed and fake addresses cannot register. Secrets come only from
# GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in the environment.
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

def _google_config():
    client_id = (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        return None
    return {"client_id": client_id, "client_secret": client_secret}

def _google_redirect_uri():
    return _app_base_url() + "/auth/google/callback"

def _google_error(message, status=400, mode="google_error"):
    pending = session.get("google_pending") or {}
    return render_template(
        "auth_page.html", user=None, mode=mode,
        heading="Google login hit a snag.",
        message=message, pending=pending,
    ), status

@app.route("/auth/google")
def google_login():
    pending = _pending_params(request.args)
    if pending:
        session["google_pending"] = pending
    config = _google_config()
    if not config:
        return _google_error(
            "Google login is not set up yet. Use email and password below for now.",
            status=200, mode="google_not_configured",
        )
    state = secrets.token_urlsafe(32)
    session["google_oauth_state"] = state
    params = {
        "client_id": config["client_id"],
        "redirect_uri": _google_redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
        "access_type": "online",
    }
    return redirect(GOOGLE_AUTH_URL + "?" + urlencode(params))

@app.route("/auth/google/callback")
def google_callback():
    expected_state = session.pop("google_oauth_state", None)
    state = request.args.get("state") or ""
    if not expected_state or not secrets.compare_digest(expected_state, state):
        logger.warning("Google login rejected: bad state")
        return _google_error("That Google login link expired. Please try again.")
    if request.args.get("error"):
        logger.warning("Google login not completed: %s", request.args.get("error"))
        return _google_error("Google login was cancelled. Please try again.")
    code = request.args.get("code") or ""
    config = _google_config()
    if not code or not config:
        logger.warning("Google login rejected: missing code or config")
        return _google_error("Google login could not finish. Please try again.")

    try:
        token_res = requests.post(GOOGLE_TOKEN_URL, data={
            "code": code,
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "redirect_uri": _google_redirect_uri(),
            "grant_type": "authorization_code",
        }, timeout=10)
        token_res.raise_for_status()
        access_token = (token_res.json() or {}).get("access_token")
        if not access_token:
            raise ValueError("no access token")
        info_res = requests.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": "Bearer " + access_token},
            timeout=10,
        )
        info_res.raise_for_status()
        info = info_res.json() or {}
    except Exception as e:
        # Never log tokens, codes or secrets — only the failure type.
        logger.warning("Google login exchange failed: %s", type(e).__name__)
        return _google_error("Google login could not finish. Please try again.", status=502)

    google_id = str(info.get("sub") or "").strip()
    email = str(info.get("email") or "").strip().lower()
    email_verified = info.get("email_verified") is True or str(info.get("email_verified")).lower() == "true"
    if not google_id or not email or not email_verified or validate_email(email):
        logger.warning("Google login rejected: unverified or invalid profile")
        return _google_error("Google could not verify that email. Please use a verified Google account.")

    name = (str(info.get("name") or "").strip() or email.split("@")[0])[:120]
    avatar = str(info.get("picture") or "").strip()[:500] or None
    try:
        user = User.query.filter_by(google_id=google_id).first()
        if not user:
            user = User.query.filter_by(email=email).first()
            if user:
                # Same verified email: link Google to the existing account.
                user.google_id = google_id
            else:
                user = User(email=email, password_hash=None, google_id=google_id)
                db.session.add(user)
        user.email_verified = True
        if name:
            user.name = name
        if avatar:
            user.avatar = avatar
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error("Google login DB error: %s", type(e).__name__)
        return _google_error("Google login could not finish. Please try again.", status=500)

    session.permanent = True
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version or 0
    pending = session.pop("google_pending", None) or {}
    if pending.get("mood") in PERSONAS:
        return redirect(f"/chat?mood={pending['mood']}&intensity={pending.get('intensity', 7)}")
    return redirect("/moods")

# ── AUTH: LOGOUT ─────────────────────────────────────────────────────
@app.route("/logout")
def logout():
    session.clear()
    resp = redirect("/")
    cookie_name = app.config.get("SESSION_COOKIE_NAME", "session")
    resp.delete_cookie(cookie_name)
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

# ── AUTH: STATUS ─────────────────────────────────────────────────────
@app.route("/auth/status")
def auth_status():
    user = current_user()
    if user:
        return jsonify({"logged_in": True, "name": user.name, "email": user.email, "avatar": user.avatar, "email_verified": bool(user.email_verified)})
    return jsonify({"logged_in": False})

# ── AUTH: DELETE ACCOUNT ─────────────────────────────────────────────
@app.route("/account/delete", methods=["POST"])
def delete_account():
    """Self-service account deletion with password confirmation.

    Deletes the user and, via cascade, all their chat sessions/messages.
    Accounts without a password (e.g. third-party sign-in) must send
    confirm="DELETE" instead.
    """
    user = current_user()
    if not user:
        return login_required_json()
    data = request.get_json(silent=True) or {}
    if user.password_hash:
        password = data.get("password") or ""
        if not password or not check_password_hash(user.password_hash, password):
            return jsonify({"success": False, "message": "Password is incorrect. Your account has not been deleted."}), 403
    else:
        if (data.get("confirm") or "").strip() != "DELETE":
            return jsonify({"success": False, "message": "Type DELETE to confirm. Your account has not been deleted."}), 403
    try:
        # Explicitly remove chats first, then the account itself.
        for cs in ChatSession.query.filter_by(user_id=user.id).all():
            db.session.delete(cs)
        db.session.delete(user)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.error("Account deletion DB error")
        return jsonify({"success": False, "message": "Could not delete your account. Please try again."}), 500
    session.clear()
    resp = jsonify({"success": True, "message": "Your account and chats have been deleted."})
    cookie_name = app.config.get("SESSION_COOKIE_NAME", "session")
    resp.delete_cookie(cookie_name)
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp

# ── CHAT: NEW SESSION ────────────────────────────────────────────────
@app.route("/chat/new", methods=["POST"])
def new_chat_session():
    user = current_user()
    if not user:
        return login_required_json()
    data = request.get_json(silent=True) or {}
    mood = data.get("mood", "savage")
    intensity = int(data.get("intensity", 7))
    cs = ChatSession(user_id=user.id, mood=mood, intensity=intensity, title="New Cook")
    db.session.add(cs)
    db.session.commit()
    return jsonify({"success": True, "session_id": cs.id})

# ── CHAT: SEND MESSAGE ───────────────────────────────────────────────
@app.route("/chat_message", methods=["POST"])
def chat_message():
    user = current_user()
    if not user:
        return login_required_json()

    t_start = time.time()
    session_id = None
    try:
        data = request.get_json(silent=True) or {}
        user_message = (data.get("message") or "").strip()
        mood_key = data.get("mood", "savage").lower().replace(" ", "-")
        intensity = int(data.get("intensity", 7))
        session_id = data.get("session_id")

        if not user_message:
            return jsonify({"reply": "Type something first 😭"}), 400

        # Get or create chat session
        cs = None
        if session_id:
            cs = ChatSession.query.filter_by(id=session_id, user_id=user.id).first()
        if not cs:
            cs = ChatSession(user_id=user.id, mood=mood_key, intensity=intensity, title=user_message[:50])
            db.session.add(cs)
            db.session.flush()

        # Update session mood/intensity and auto-title from first message
        cs.mood = mood_key
        cs.intensity = intensity
        if cs.title == "New Cook" or not cs.title:
            cs.title = user_message[:50]
        cs.updated_at = datetime.utcnow()

        persona = PERSONAS.get(mood_key, PERSONAS["savage"])
        system_prompt = persona["system"] + "\n" + INTENSITY_ADDENDUM.get(intensity, "")

        # Fetch conversation history for this session (up to last 10 messages to control token usage)
        prior_messages = ChatMessage.query.filter_by(session_id=cs.id)\
            .order_by(ChatMessage.created_at.asc()).all()
        recent_history = prior_messages[-10:] if len(prior_messages) > 10 else prior_messages

        # Build prompt with full prior context
        groq_messages = [{"role": "system", "content": system_prompt}]
        for m in recent_history:
            role = "assistant" if m.role == "ai" else "user"
            groq_messages.append({"role": role, "content": m.content})
        groq_messages.append({"role": "user", "content": user_message})

        # Groq call with timeout + retry backoff
        response = _call_groq(groq_messages, temperature=1.0, max_tokens=180)
        reply = response.choices[0].message.content

        # Save messages
        db.session.add(ChatMessage(session_id=cs.id, role="user", content=user_message))
        db.session.add(ChatMessage(session_id=cs.id, role="ai", content=reply))
        db.session.commit()

        total_ms = int((time.time() - t_start) * 1000)
        logger.info('CHAT_OK session_id=%s mood=%s total_ms=%d', cs.id, mood_key, total_ms)
        return jsonify({"reply": reply, "session_id": cs.id})

    except Exception as e:
        total_ms = int((time.time() - t_start) * 1000)
        logger.error(
            'CHAT_ERROR session_id=%s mood=unknown total_ms=%d error_type=%s',
            session_id, total_ms, type(e).__name__
        )
        db.session.rollback()
        return jsonify({"reply": "Connection dropped. Your chaos scared the AI 😭"}), 500

# ── CHAT: HISTORY LIST ───────────────────────────────────────────────
@app.route("/chat/history")
def chat_history():
    user = current_user()
    if not user:
        return login_required_json()

    sessions = ChatSession.query.filter_by(user_id=user.id)\
        .order_by(ChatSession.updated_at.desc()).limit(50).all()

    result = []
    for cs in sessions:
        result.append({
            "id": cs.id,
            "title": cs.title or "Untitled Cook",
            "mood": cs.mood,
            "intensity": cs.intensity,
            "updated_at": cs.updated_at.isoformat() if cs.updated_at else cs.created_at.isoformat()
        })
    return jsonify(result)

# ── CHAT: LOAD SESSION ───────────────────────────────────────────────
@app.route("/chat/session/<int:session_id>")
def load_session(session_id):
    user = current_user()
    if not user:
        return login_required_json()

    cs = ChatSession.query.filter_by(id=session_id, user_id=user.id).first()
    if not cs:
        return jsonify({"error": "Not found"}), 404

    messages = ChatMessage.query.filter_by(session_id=cs.id)\
        .order_by(ChatMessage.created_at.asc()).all()

    return jsonify({
        "session_id": cs.id,
        "mood": cs.mood,
        "intensity": cs.intensity,
        "title": cs.title,
        "messages": [{"role": m.role, "content": m.content, "time": m.created_at.isoformat()} for m in messages]
    })

# ── CHAT: DELETE SESSION ─────────────────────────────────────────────
@app.route("/chat/session/<int:session_id>/delete", methods=["POST"])
def delete_session(session_id):
    user = current_user()
    if not user:
        return login_required_json()
    cs = ChatSession.query.filter_by(id=session_id, user_id=user.id).first()
    if cs:
        db.session.delete(cs)
        db.session.commit()
    return jsonify({"success": True})

# ── BOOT ─────────────────────────────────────────────────────────────
def _migrate_user_columns():
    """Add auth columns to an existing users table (SQLite + Postgres).

    Accounts are not gated on email verification; the column is
    kept only so existing databases need no destructive migration.
    """
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    if "users" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("users")}
    is_postgres = db.engine.dialect.name.startswith("postgres")
    true_default = "TRUE" if is_postgres else "1"
    additions = {
        "email_verified": f"BOOLEAN NOT NULL DEFAULT {true_default}",
        "verification_token_hash": "VARCHAR(64)",
        "verification_token_expires_at": "TIMESTAMP",
        "password_reset_token_hash": "VARCHAR(64)",
        "password_reset_expires_at": "TIMESTAMP",
        "auth_version": "INTEGER NOT NULL DEFAULT 0",
    }
    with db.engine.begin() as connection:
        for column, definition in additions.items():
            if column not in existing:
                connection.execute(text(f"ALTER TABLE users ADD COLUMN {column} {definition}"))
                logger.info("Migration: added users.%s", column)

with app.app_context():
    db.create_all()
    _migrate_user_columns()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
