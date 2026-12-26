// CookedGPT analytics consent.
// Google Analytics is loaded ONLY after the visitor accepts.
// Choice is stored in localStorage; declining (or not choosing) loads nothing.
(function () {
  'use strict';
  var GA_ID = 'G-X5FWYF7L55';
  var STORAGE_KEY = 'cooked_ga_consent';
  var loaded = false;

  function getChoice() {
    try {
      var value = window.localStorage.getItem(STORAGE_KEY);
      return value === 'accepted' || value === 'declined' ? value : null;
    } catch (e) {
      return null;
    }
  }

  function storeChoice(choice) {
    try {
      if (choice === null) window.localStorage.removeItem(STORAGE_KEY);
      else window.localStorage.setItem(STORAGE_KEY, choice);
    } catch (e) { /* private mode etc. — choice simply is not stored */ }
  }

  function analyticsPage() {
    return !!(document.body && document.body.dataset &&
      document.body.dataset.analytics === 'true');
  }

  function loadAnalytics() {
    if (loaded || getChoice() !== 'accepted') return false;
    loaded = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = window.gtag || function () { window.dataLayer.push(arguments); };
    var script = document.createElement('script');
    script.async = true;
    script.src = 'https://www.googletagmanager.com/gtag/js?id=' + GA_ID;
    document.head.appendChild(script);
    window.gtag('js', new Date());
    window.gtag('config', GA_ID);
    return true;
  }

  function hideBanner() {
    var banner = document.getElementById('cookie-consent');
    if (banner) banner.remove();
  }

  function choose(choice) {
    storeChoice(choice);
    hideBanner();
    if (choice === 'accepted' && analyticsPage()) loadAnalytics();
  }

  function showBanner() {
    if (document.getElementById('cookie-consent')) return;
    var banner = document.createElement('div');
    banner.id = 'cookie-consent';
    banner.className = 'cookie-consent';
    banner.setAttribute('role', 'region');
    banner.setAttribute('aria-label', 'Analytics cookie choice');
    banner.innerHTML =
      '<p>🍪 We would like to use Google Analytics to see which pages people ' +
      'use. It stays <strong>off</strong> unless you accept. ' +
      '<a href="/privacy">Privacy Policy</a></p>' +
      '<div class="cookie-consent-actions">' +
      '<button type="button" class="cookie-decline">Decline</button>' +
      '<button type="button" class="cookie-accept">Accept analytics</button>' +
      '</div>';
    document.body.appendChild(banner);
    banner.querySelector('.cookie-accept').addEventListener('click', function () { choose('accepted'); });
    banner.querySelector('.cookie-decline').addEventListener('click', function () { choose('declined'); });
  }

  function init() {
    var choice = getChoice();
    if (choice === 'accepted' && analyticsPage()) loadAnalytics();
    else if (!choice && analyticsPage()) showBanner();

    // "Cookie choices" links/buttons reopen the choice anywhere.
    document.querySelectorAll('[data-cookie-choices]').forEach(function (el) {
      el.addEventListener('click', function (event) {
        event.preventDefault();
        storeChoice(null);
        showBanner();
      });
    });
  }

  window.CookedConsent = {
    getChoice: getChoice,
    choose: choose,
    loadAnalytics: loadAnalytics,
    showBanner: showBanner,
    STORAGE_KEY: STORAGE_KEY
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
