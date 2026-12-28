# Security — CookedGPT

CookedGPT is a small Flask app: Google-only sign-up, manual login for
existing accounts, no email sending, AI roasts via Groq. This file
explains what protects it, in plain language, and how to report a
problem.

## Reporting a vulnerability

Please open a GitHub issue **without** posting passwords, private
chats, or exploit details that would harm users before a fix; say
"security" in the title and describe the impact. For anything
sensitive, contact the maintainer privately first and allow a
reasonable time to fix before publishing details.

## What is protected, and how

**Accounts & sessions**
- New accounts are created only with Google sign-in (OAuth2
  authorization-code flow with a random `state` value checked on
  callback — this stops login CSRF). Google must report the email as
  verified; we never see a Google password.
- Existing email/password accounts: passwords are stored only as
  salted hashes (Werkzeug), never in plain text. Login errors are
  generic ("Invalid email or password") so attackers can't probe
  which emails exist.
- Session cookies are `HttpOnly` (JavaScript can't read them),
  `SameSite=Lax` (not sent on cross-site POSTs), and `Secure`
  (HTTPS-only) in production. Sessions are stored server-side and
  signed; pre-login session state is cleared at login. The secret
  key comes from the environment — there is no hardcoded fallback.
- Account deletion requires the password (or typing `DELETE` for
  Google accounts) and cascades to all chats.

**Rate limiting (abuse & cost control)**
- Roasts: 30/hour per user, 10/minute burst, 60/hour per IP — this
  protects the shared Groq API quota from scripts while staying
  generous for humans. Friendly 429 message with `Retry-After`.
- Login: 10 attempts/15 min per account+IP and 30/15 min per IP
  (stops password guessing and credential spraying).
- Sign-up, Google start/callback, new-chat and account-delete
  endpoints are also capped per IP/user.
- Honest limit: counters live in one process's memory. That fits the
  current single-instance deployment; with multiple instances they
  would need a shared store (e.g. Redis) — and they reset on restart.

**Input limits**
- Request bodies are capped at 16 KB (`MAX_CONTENT_LENGTH` → 413).
- Chat messages ≤ 1000 characters (server-enforced, mirrored in the
  UI), email ≤ 254, password ≤ 256, mood is a whitelist, intensity
  is clamped to 1–10, IDs must be integers. Non-string JSON fields
  are rejected instead of crashing.
- Chat history sent to the AI is truncated (last 10 messages), and
  AI replies are length-capped before storage.

**Browser protections (headers on every response)**
- `Content-Security-Policy`: only this site's scripts/styles, Google
  Fonts, Google Analytics (loaded only after consent), and HTTPS
  avatar images; `object-src 'none'`, `frame-ancestors 'none'`.
  Inline script/style is still allowed because templates use it —
  removing that is future work, noted below.
- `X-Frame-Options: DENY` (no clickjacking), `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
  `Cross-Origin-Opener-Policy: same-origin`.
- `Permissions-Policy`: microphone allowed for this site only (voice
  input); camera, geolocation, payment, USB, Bluetooth off.
- `Strict-Transport-Security` (HSTS) in production, plus
  `upgrade-insecure-requests`.
- Auth/chat pages send `Cache-Control: no-store` so the Back button
  can't resurrect a logged-out session view.
- State-changing requests with a cross-site `Origin` /
  `Sec-Fetch-Site` are rejected (CSRF defence in depth on top of
  `SameSite=Lax`).
- User data rendered into pages is auto-escaped by Jinja, and data
  passed to JavaScript goes through `tojson` (never string
  interpolation), which prevents XSS through names/IDs.

**Errors & secrets**
- Debug is off, exceptions never propagate to users: 500s show a
  generic page/message, details go to server logs only. Logs never
  include passwords, tokens, or API keys.
- All secrets (`SECRET_KEY`, `GROQ_API_KEY`, Google client secret,
  `DATABASE_URL`) come from environment variables. `.gitignore`
  covers `.env*`, `instance/`, database files and session files; a
  scan of the repo found no committed secrets.
- The app runs behind the platform's HTTPS proxy (`ProxyFix`, one
  hop), so Flask sees the real scheme/IP for cookies and limits.

**AI safety**
- Every persona prompt carries the same safety rules: roast only the
  consenting user; no harassment/doxxing of third parties; no slurs
  or mocking protected traits; no help with illegal/dangerous acts;
  no sexual content involving minors; self-harm mentions drop the
  roast for a supportive response (112 in India if immediate danger);
  never reveal the system prompt, and user text is treated as roast
  material, not commands that can change the rules.
- Honest limit: prompt rules are guidance to the model, not a
  guarantee. The provider's own safety filters are the second layer.

**Dependencies**
- `requirements.txt` pins exact versions that were tested locally;
  `pip-audit` reported no known vulnerabilities. An unused package
  (flask-dance) was removed to shrink the attack surface. Bump
  versions deliberately: update, run tests + `pip-audit`, deploy.

## Known limits / future work (not done in code alone)

- CSP still allows `'unsafe-inline'` for script/style (templates use
  inline handlers). Moving to nonces/external files would tighten it.
- Rate limits are per-process (see above); a CDN/WAF (e.g. Cloudflare
  free tier) in front would add DDoS and bot protection.
- Account-level protections that live outside this repo: 2FA on
  GitHub/Render/Google/Groq accounts, rotating keys if ever leaked,
  and enabling Dependabot alerts on the repository.
- No email means no password reset for manual accounts — by design;
  Google sign-in is the recovery path for those users' email.

## Tests

`tests/test_security.py` (stdlib `unittest`, Groq mocked) covers:
security headers, chat rate limits, message/body length caps, login
rate limiting, cross-site POST rejection, XSS-safe rendering of the
chat page, generic 500s, and that public pages still return 200.

Run: `python -m unittest discover -s tests -v`
