import os
import re
import secrets
import threading
from urllib.parse import urlencode
import logging
import time
import tempfile
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_session import Session
from werkzeug.security import check_password_hash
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
    if request.path.startswith(("/chat", "/auth", "/account", "/login", "/signup", "/logout")):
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
        if session.get("auth_version", 0) != (getattr(user, "auth_version", 0) or 0):
            # Session was invalidated elsewhere; it is stale.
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

# ── AUTH HELPERS: VALIDATION + RATE LIMITS ─────────────────────────
# New accounts sign up with Google only; existing email/password
# accounts can still log in. The app sends no email at all.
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
        return "Disposable email addresses are not accepted. Please use a real email address."
    return None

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

# In-memory rate limiting (per process; enough for a single Render
# instance and honest about its limits). Keys are bucket + IP/email.
_rate_limit_store = {}
_rate_limit_lock = threading.Lock()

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

# ── AUTH: SIGNUP (Google only) ───────────────────────────────────────
@app.route("/signup", methods=["POST"])
def signup():
    # New accounts are created only via Continue with Google. Existing
    # email/password accounts can still log in via /login.
    return jsonify({
        "success": False,
        "message": "Sign up with Google — manual signup is closed.",
    }), 403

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
    session.permanent = True
    session["user_id"] = user.id
    session["auth_version"] = user.auth_version or 0
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})


# ── AUTH: GOOGLE SIGN-IN ─────────────────────────────────────────────
# Explicit OAuth2 authorization-code flow. Google verifies the email
# on our own site (popup/redirect), so fake addresses cannot register
# and the app never sends email. Secrets come only from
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
        return jsonify({"logged_in": True, "name": user.name, "email": user.email, "avatar": user.avatar})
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
