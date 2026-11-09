import os
import logging
import time
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_session import Session
from werkzeug.security import generate_password_hash, check_password_hash
from groq import Groq
from models import db, User, ChatSession, ChatMessage
from datetime import datetime, timedelta
import json

# ── LOGGING ─────────────────────────────────────────────────────────
# Structured logs: timestamp, level, path, status, latency.
# User message content and secrets are never logged.
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s | %(message)s'
)
logger = logging.getLogger('cookedgpt')

app = Flask(__name__)

# ── CONFIG ──────────────────────────────────────────────────────────
app.secret_key = os.environ.get("SECRET_KEY", "cookedgpt_secret_2024_xK9mP2qL8n")
app.config["SESSION_PERMANENT"] = True
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_TYPE"] = "filesystem"
app.config["SESSION_FILE_DIR"] = "/tmp/flask_sessions"
app.config["SESSION_USE_SIGNER"] = True
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///cookedgpt.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)
Session(app)

client = Groq(api_key=os.environ.get("GROQ_API_KEY"))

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

# ── REQUEST TIMING MIDDLEWARE ────────────────────────────────────────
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
    return response

# ── GROQ API: TIMEOUT + EXPONENTIAL BACKOFF ──────────────────────────
# Up to 3 attempts: waits 1s then 2s between retries.
# Logs attempt number and latency. Never logs message content.
def _call_groq(messages, temperature=1.1, max_tokens=120):
    last_error = None
    for attempt in range(3):
        t0 = time.time()
        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=20,  # 20-second hard timeout per attempt
            )
            elapsed_ms = int((time.time() - t0) * 1000)
            logger.info('GROQ_OK attempt=%d latency_ms=%d', attempt + 1, elapsed_ms)
            return response
        except Exception as e:
            elapsed_ms = int((time.time() - t0) * 1000)
            last_error = e
            logger.warning(
                'GROQ_ERR attempt=%d latency_ms=%d error_type=%s',
                attempt + 1, elapsed_ms, type(e).__name__
            )
            if attempt < 2:
                time.sleep(2 ** attempt)  # 1s after attempt 1, 2s after attempt 2
    raise last_error

# ── HELPERS ─────────────────────────────────────────────────────────
def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return User.query.get(uid)

def login_required_json():
    return jsonify({"error": "login_required"}), 401

# ── HEALTH ───────────────────────────────────────────────────────────
# Lightweight probe: no DB query, no Groq call.
# Used by uptime monitors (e.g. UptimeRobot) to prevent cold starts.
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
    return render_template("privacy.html")

@app.route("/terms")
def terms():
    return render_template("terms.html")

# ── CHAT PAGE ────────────────────────────────────────────────────────
@app.route("/chat")
def chat():
    user = current_user()
    if not user:
        return redirect("/?auth=required")
    mood = request.args.get("mood", "savage")
    intensity = request.args.get("intensity", "7")
    session_id = request.args.get("session_id")
    return render_template("chat.html", user=user, mood=mood, intensity=intensity, active_session_id=session_id)

# ── AUTH: SIGNUP ─────────────────────────────────────────────────────
@app.route("/signup", methods=["POST"])
def signup():
    data = request.get_json()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    name = (data.get("name") or email.split("@")[0]).strip()

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password required"})
    if len(password) < 6:
        return jsonify({"success": False, "message": "Password must be at least 6 characters"})

    existing = User.query.filter_by(email=email).first()
    if existing:
        return jsonify({"success": False, "message": "Account already exists. Please login."})

    user = User(email=email, password_hash=generate_password_hash(password), name=name)
    db.session.add(user)
    db.session.commit()

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})

# ── AUTH: LOGIN ──────────────────────────────────────────────────────
@app.route("/login", methods=["POST"])
def login():
    data = request.get_json()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"success": False, "message": "Email and password required"})

    user = User.query.filter_by(email=email).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        return jsonify({"success": False, "message": "Invalid email or password"})

    session.permanent = True
    session["user_id"] = user.id
    return jsonify({"success": True, "name": user.name, "email": user.email, "avatar": user.avatar})

# ── AUTH: LOGOUT ─────────────────────────────────────────────────────
@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")

# ── AUTH: STATUS ─────────────────────────────────────────────────────
@app.route("/auth/status")
def auth_status():
    user = current_user()
    if user:
        return jsonify({"logged_in": True, "name": user.name, "email": user.email, "avatar": user.avatar})
    return jsonify({"logged_in": False})

# ── CHAT: NEW SESSION ────────────────────────────────────────────────
@app.route("/chat/new", methods=["POST"])
def new_chat_session():
    user = current_user()
    if not user:
        return login_required_json()
    data = request.get_json()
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
        data = request.get_json()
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

        # Auto-title from first message
        if cs.title == "New Cook" or not cs.title:
            cs.title = user_message[:50]
        cs.updated_at = datetime.utcnow()

        persona = PERSONAS.get(mood_key, PERSONAS["savage"])
        system_prompt = persona["system"] + "\n" + INTENSITY_ADDENDUM.get(intensity, "")

        # Groq call with timeout + retry backoff
        response = _call_groq([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message}
        ])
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
