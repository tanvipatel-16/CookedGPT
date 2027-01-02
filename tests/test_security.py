"""Security regression tests. Groq is mocked; no network, no real DB.

Run: python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

# Point the app at throwaway state BEFORE importing it.
_tmp = tempfile.mkdtemp(prefix="cookedgpt-test-")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ.setdefault("SECRET_KEY", "test-only-secret")
os.environ.setdefault("SESSION_FILE_DIR", f"{_tmp}/sessions")
for _var in ("RENDER", "APP_BASE_URL", "FLASK_ENV"):
    os.environ.pop(_var, None)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app as app_module  # noqa: E402
from models import db, User  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

flask_app = app_module.app
flask_app.config["TESTING"] = True


def fake_groq_reply(text="roasted"):
    choice = mock.Mock()
    choice.message.content = text
    response = mock.Mock()
    response.choices = [choice]
    return response


class SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with flask_app.app_context():
            db.create_all()
            user = User(email="tester@example.com", name='Test "><script>alert(1)</script>',
                        password_hash=generate_password_hash("correct-horse"))
            db.session.add(user)
            db.session.commit()
            cls.user_id = user.id
        # A route that blows up, to prove 500s stay generic.
        flask_app.add_url_rule("/__boom", "boom",
                               lambda: (_ for _ in ()).throw(RuntimeError("secret internals")))

    def setUp(self):
        app_module._rate_limit_store.clear()
        self.client = flask_app.test_client()

    def login_session(self, client=None):
        client = client or self.client
        with client.session_transaction() as sess:
            sess["user_id"] = self.user_id
            sess["auth_version"] = 0
        return client

    # ── pages still work ──────────────────────────────────────────
    def test_public_pages_200(self):
        for path in ("/", "/moods", "/contact", "/privacy", "/terms", "/health", "/og-image.jpg", "/robots.txt", "/sitemap.xml"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_404(self):
        self.assertEqual(self.client.get("/nope-nope").status_code, 404)

    # ── headers ───────────────────────────────────────────────────
    def test_security_headers(self):
        h = self.client.get("/").headers
        csp = h.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn("https://www.googletagmanager.com", csp)
        self.assertIn("https://fonts.googleapis.com", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertEqual(h.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(h.get("X-Frame-Options"), "DENY")
        self.assertEqual(h.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertIn("microphone=(self)", h.get("Permissions-Policy", ""))
        self.assertIn("camera=()", h.get("Permissions-Policy", ""))

    def test_cookie_flags_config(self):
        self.assertTrue(flask_app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(flask_app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        # Secure is on in production (Render/https), off for local http.
        self.assertEqual(flask_app.config["SESSION_COOKIE_SECURE"],
                         app_module.IS_PRODUCTION)

    # ── input caps ────────────────────────────────────────────────
    def test_message_length_cap(self):
        self.login_session()
        with mock.patch.object(app_module, "_call_groq",
                               return_value=fake_groq_reply()) as groq:
            ok = self.client.post("/chat_message", json={"message": "x" * 1000})
            self.assertEqual(ok.status_code, 200)
            too_long = self.client.post("/chat_message", json={"message": "x" * 1001})
            self.assertEqual(too_long.status_code, 400)
            self.assertEqual(groq.call_count, 1)  # capped msg never reaches Groq

    def test_body_size_cap(self):
        self.login_session()
        resp = self.client.post("/chat_message",
                                data="x" * (17 * 1024),
                                content_type="application/json")
        self.assertEqual(resp.status_code, 413)

    def test_non_string_fields_rejected_not_500(self):
        self.login_session()
        resp = self.client.post("/chat_message", json={"message": ["a"], "mood": 5,
                                                        "intensity": "hot", "session_id": "x"})
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/login", json={"email": ["a"], "password": {"b": 1}})
        self.assertEqual(resp.status_code, 400)

    # ── rate limits ───────────────────────────────────────────────
    def test_chat_burst_rate_limit(self):
        self.login_session()
        with mock.patch.object(app_module, "_call_groq",
                               return_value=fake_groq_reply()):
            codes = [self.client.post("/chat_message",
                                      json={"message": f"roast {i}"}).status_code
                     for i in range(12)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(codes[10:], [429, 429])

    def test_chat_hourly_user_limit(self):
        self.login_session()
        # Pre-fill the hourly bucket to the cap; burst/IP stay empty.
        import time
        app_module._rate_limit_store[f"chat_user:{self.user_id}"] = [time.time()] * 30
        with mock.patch.object(app_module, "_call_groq",
                               return_value=fake_groq_reply()) as groq:
            resp = self.client.post("/chat_message", json={"message": "one more"})
        self.assertEqual(resp.status_code, 429)
        self.assertIn("Retry-After", resp.headers)
        self.assertIn("cooked enough", resp.get_json()["reply"])
        groq.assert_not_called()

    def test_login_rate_limit(self):
        codes = []
        for _ in range(11):
            codes.append(self.client.post(
                "/login", json={"email": "tester@example.com",
                                "password": "wrong"}).status_code)
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_login_still_works(self):
        resp = self.client.post("/login", json={"email": "tester@example.com",
                                                 "password": "correct-horse"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["success"])

    # ── CSRF / XSS / errors ───────────────────────────────────────
    def test_cross_site_post_blocked(self):
        self.login_session()
        resp = self.client.post("/chat_message", json={"message": "hi"},
                                headers={"Origin": "https://evil.example"})
        self.assertEqual(resp.status_code, 403)
        resp = self.client.post("/chat_message", json={"message": "hi"},
                                headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(resp.status_code, 403)

    def test_chat_page_session_id_not_reflected_as_js(self):
        self.login_session()
        resp = self.client.get("/chat?session_id=1;alert(31337)//")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b"alert(31337)", resp.data)
        self.assertIn(b'data-session-id=""', resp.data)

    def test_user_name_escaped_in_chat_page(self):
        self.login_session()
        resp = self.client.get("/chat")
        self.assertNotIn(b"<script>alert(1)</script>", resp.data)

    def test_generic_500(self):
        resp = self.client.get("/__boom")
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn(b"secret internals", resp.data)
        self.assertNotIn(b"Traceback", resp.data)

    def test_safety_rules_in_system_prompt(self):
        self.login_session()
        captured = {}

        def capture(messages, **kwargs):
            captured["system"] = messages[0]["content"]
            return fake_groq_reply()

        with mock.patch.object(app_module, "_call_groq", side_effect=capture):
            self.client.post("/chat_message", json={"message": "roast me"})
        for needle in ("SAFETY RULES", "self-harm", "system",
                       "protected traits", "illegal"):
            self.assertIn(needle, captured["system"])


if __name__ == "__main__":
    unittest.main()
