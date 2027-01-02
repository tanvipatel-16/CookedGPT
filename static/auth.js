// ── PENDING ROAST (mood/intensity chosen before login) ─────────────
const COOKED_MOODS = ['diva', 'savage', 'sigma', 'indian-parents', 'pookie', 'iced'];

function pendingRoast() {
  const params = new URLSearchParams(window.location.search);
  let mood = params.get('mood') || sessionStorage.getItem('cooked_pending_mood');
  let intensity = parseInt(params.get('intensity') || sessionStorage.getItem('cooked_pending_intensity'), 10);
  if (!COOKED_MOODS.includes(mood)) mood = null;
  if (isNaN(intensity)) intensity = 7;
  intensity = Math.min(10, Math.max(1, intensity));
  return mood ? { mood, intensity } : null;
}

function afterAuthRedirect() {
  const pending = pendingRoast();
  sessionStorage.removeItem('cooked_pending_mood');
  sessionStorage.removeItem('cooked_pending_intensity');
  if (pending) {
    window.location.href = `/chat?mood=${pending.mood}&intensity=${pending.intensity}`;
  } else {
    window.location.href = '/moods';
  }
}

// ── AUTH MODAL ──────────────────────────────────────────────────────
var _authReturnFocus = null;
function openAuth(tab) {
  _authReturnFocus = document.activeElement;
  const googleBtn = document.getElementById('googleLoginBtn');
  const pending = pendingRoast();
  if (googleBtn) googleBtn.href = pending ? `/auth/google?mood=${pending.mood}&intensity=${pending.intensity}` : '/auth/google';
  var ov=document.getElementById('authOverlay'); ov.classList.add('active'); ov.removeAttribute('aria-hidden'); ov.removeAttribute('inert');
  switchTab(tab || 'login');
  setTimeout(() => {
    const input = document.getElementById('loginEmail');
    if (input) input.focus();
  }, 200);
}

function closeAuth() {
  var ov=document.getElementById('authOverlay');
  ov.classList.remove('active'); ov.setAttribute('aria-hidden','true'); ov.setAttribute('inert','');
  if (_authReturnFocus && _authReturnFocus.focus) _authReturnFocus.focus();
  clearErrors();
}

function switchTab(tab) {
  document.getElementById('formLogin').classList.toggle('hidden', tab !== 'login');
  document.getElementById('formSignup').classList.toggle('hidden', tab !== 'signup');
  document.getElementById('tabLogin').classList.toggle('active', tab === 'login');
  document.getElementById('tabLogin').setAttribute('aria-selected', tab === 'login' ? 'true' : 'false');
  document.getElementById('tabSignup').classList.toggle('active', tab === 'signup');
  document.getElementById('tabSignup').setAttribute('aria-selected', tab === 'signup' ? 'true' : 'false');
  const divider = document.getElementById('authDivider');
  if (divider) divider.style.display = tab === 'signup' ? 'none' : '';
  clearErrors();
}

function clearErrors() {
  ['loginError'].forEach(id => {
    const el = document.getElementById(id);
    if (el) { el.textContent = ''; el.style.display = 'none'; }
  });
}

function showError(id, msg) {
  const el = document.getElementById(id);
  if (el) { el.textContent = msg; el.style.display = 'block'; }
}

function setLoading(btnId, textId, loading, defaultText) {
  const btn = document.getElementById(btnId);
  const txt = document.getElementById(textId);
  if (btn) btn.disabled = loading;
  if (txt) txt.textContent = loading ? 'Please wait...' : defaultText;
}

async function doLogin() {
  const email = document.getElementById('loginEmail').value.trim();
  const password = document.getElementById('loginPassword').value;
  if (!email || !password) { showError('loginError', 'Please enter your email and password.'); return; }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { showError('loginError', 'That email address does not look valid.'); return; }
  setLoading('loginSubmit', 'loginBtnText', true, 'Login');
  try {
    const res = await fetch('/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password })
    });
    const data = await res.json();
    if (data.success) {
      showToast('Welcome back! 🔥');
      setTimeout(afterAuthRedirect, 800);
    } else {
      showError('loginError', data.message || 'Login failed');
      setLoading('loginSubmit', 'loginBtnText', false, 'Login');
    }
  } catch(e) {
    showError('loginError', 'Server error. Try again.');
    setLoading('loginSubmit', 'loginBtnText', false, 'Login');
  }
}

// Close on overlay click
document.getElementById('authOverlay').addEventListener('click', function(e) {
  if (e.target === this) closeAuth();
});
document.getElementById('authClose').addEventListener('click', closeAuth);

// Enter key support
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') closeAuth();
  if (e.key === 'Enter') {
    const overlay = document.getElementById('authOverlay');
    if (!overlay.classList.contains('active')) return;
    if (!document.getElementById('formLogin').classList.contains('hidden')) doLogin();
  }
});

// Open modal if redirected with ?auth=required, ?auth=login or ?auth=signup
(function () {
  const auth = new URLSearchParams(window.location.search).get('auth');
  if (auth === 'required') {
    openAuth('login');
    showToast('Please login to continue 🔥');
  } else if (auth === 'login' || auth === 'signup') {
    openAuth(auth);
  }
})();

function showToast(msg) {
  const t = document.getElementById('toast');
  if (!t) return;
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 3000);
}
// ── Wiring (no inline handlers: CSP has no 'unsafe-inline') ─────────
window.openAuth = openAuth;
window.closeAuth = closeAuth;
window.switchTab = switchTab;
window.doLogin = doLogin;
window.showToast = showToast;
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('[data-open-auth]').forEach(function (el) {
    el.addEventListener('click', function () { openAuth(el.dataset.openAuth); });
  });
  document.querySelectorAll('[data-auth-tab]').forEach(function (el) {
    el.addEventListener('click', function () { switchTab(el.dataset.authTab); });
  });
  var submit = document.getElementById('loginSubmit');
  if (submit) submit.addEventListener('click', doLogin);
});

