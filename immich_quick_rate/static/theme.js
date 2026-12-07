"use strict";
// Theme: follows the system (prefers-color-scheme) unless the user picked light or dark; the choice is kept in this browser.
// Loaded in <head> so the right colours are set before the first paint (no flash). window.setTheme(pref) changes it.
(function () {
  var KEY = 'immich_quick_rate_theme', root = document.documentElement;
  var query = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;
  function stored() {
    try { var v = localStorage.getItem(KEY); return v === 'light' || v === 'dark' ? v : 'auto'; } catch (e) { return 'auto'; }
  }
  function apply() {
    var pref = stored(), theme = pref === 'auto' ? (query && query.matches ? 'light' : 'dark') : pref;
    root.setAttribute('data-theme', theme);
    root.setAttribute('data-pref', pref);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'light' ? '#ffffff' : '#0a0a0a');
  }
  window.setTheme = function (pref) {
    try { if (pref === 'light' || pref === 'dark') localStorage.setItem(KEY, pref); else localStorage.removeItem(KEY); } catch (e) { /* private mode: only for this page view */ }
    apply();
  };
  if (query && query.addEventListener) query.addEventListener('change', apply);
  apply();
})();
