from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = 'users'
    id            = db.Column(db.Integer, primary_key=True)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=True)   # None for Google users
    name          = db.Column(db.String(120), nullable=True)
    avatar        = db.Column(db.String(500), nullable=True)
    google_id     = db.Column(db.String(120), unique=True, nullable=True)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)
    # Legacy columns from the removed email verification / password
    # reset feature. Kept (unused) so existing databases need no
    # destructive migration; the app sends no email.
    email_verified                = db.Column(db.Boolean, nullable=False, default=False)
    verification_token_hash       = db.Column(db.String(64), nullable=True, index=True)
    verification_token_expires_at = db.Column(db.DateTime, nullable=True)
    password_reset_token_hash     = db.Column(db.String(64), nullable=True, index=True)
    password_reset_expires_at     = db.Column(db.DateTime, nullable=True)
    # Session generation; bumping it invalidates signed-in sessions.
    auth_version                  = db.Column(db.Integer, nullable=False, default=0)

    sessions = db.relationship('ChatSession', backref='user', lazy=True, cascade='all, delete-orphan')


class ChatSession(db.Model):
    __tablename__ = 'chat_sessions'
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    mood       = db.Column(db.String(50), nullable=False, default='savage')
    intensity  = db.Column(db.Integer, nullable=False, default=7)
    title      = db.Column(db.String(200), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    messages = db.relationship('ChatMessage', backref='session', lazy=True, cascade='all, delete-orphan')


class ChatMessage(db.Model):
    __tablename__ = 'chat_messages'
    id           = db.Column(db.Integer, primary_key=True)
    session_id   = db.Column(db.Integer, db.ForeignKey('chat_sessions.id'), nullable=False)
    role         = db.Column(db.String(10), nullable=False)   # 'user' or 'ai'
    content      = db.Column(db.Text, nullable=False)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)
