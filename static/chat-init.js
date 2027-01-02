// Chat bootstrap: server data arrives via data-* attributes on <body>
// (no inline script, so CSP needs no 'unsafe-inline').
(function () {
  var d = document.body.dataset;
  window.COOKED_USER = { name: d.userName || '', email: d.userEmail || '', avatar: d.userAvatar || '' };
  window.COOKED_MOOD = d.mood || 'savage';
  window.COOKED_INTENSITY = parseInt(d.intensity, 10) || 7;
  window.COOKED_SESSION_ID = d.sessionId ? parseInt(d.sessionId, 10) : null;
  // Re-check authentication when page is shown (Back / BFCache after logout)
  window.addEventListener('pageshow', function (event) {
    if (event.persisted) {
      fetch('/auth/status')
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data || !data.logged_in) window.location.replace('/?auth=required');
        })
        .catch(function () { window.location.replace('/?auth=required'); });
    }
  });
})();
