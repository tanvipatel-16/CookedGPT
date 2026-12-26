import os
import secrets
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

# ── AUTH: SIGNUP ─────────────────────────────────────────────────────
@app.route("/signup", methods=["POST"])
def signup():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    name = (data.get("name") or (email.split("@")[0] if "@" in email else "User")).strip()

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password required"}), 400
    if "@" not in email or "." not in email.split("@")[-1]:
        return jsonify({"success": False, "message": "Please enter a valid email address"}), 400
    if len(password) < 6:
        return jsonify({"success": False, "message": "Password must be at least 6 characters"}), 400

    existing = User.query.filter_by(email=email).first()
    if existing:
        return jsonify({"success": False, "message": "Account already exists with this email. Please login."}), 409

    try:
        user = User(email=email, password_hash=generate_password_hash(password), name=name)
        db.session.add(user)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.error("Signup DB error: %s", type(e).__name__)
        return jsonify({"success": False, "message": "Failed to create account. Please try again."}), 500

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})

# ── AUTH: LOGIN ──────────────────────────────────────────────────────
@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password required"}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        return jsonify({"success": False, "message": "Invalid email or password"}), 401

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})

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
with app.app_context():
    db.create_all()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
