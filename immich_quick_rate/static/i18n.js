"use strict";
// Shared helpers: boot data (language, strings, base path) injected by the server, t(), DOM translation.
const BOOT = JSON.parse(document.getElementById('boot').textContent);
const BASE = BOOT.base;
const LANG = BOOT.lang;

function t(key, vars) {
  let s = BOOT.strings[key];
  if (s === undefined) return key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  return s;
}

function applyI18n() {
  document.querySelectorAll('[data-i18n]').forEach(e => { e.textContent = t(e.dataset.i18n); });
  document.querySelectorAll('[data-i18n-title]').forEach(e => { e.title = t(e.dataset.i18nTitle); });
  document.querySelectorAll('[data-i18n-aria]').forEach(e => { e.setAttribute('aria-label', t(e.dataset.i18nAria)); });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(e => { e.placeholder = t(e.dataset.i18nPlaceholder); });
  document.querySelectorAll('.langlink').forEach(a => {
    a.classList.toggle('current', a.dataset.lang === LANG);
    if (a.dataset.lang === LANG) a.setAttribute('aria-current', 'true');
  });
  document.title = t('app_title');
}
applyI18n();

// Error text for an error code from the server (falls back to the server's English message).
function errorText(code, fallback) {
  const k = 'err_' + code;
  return BOOT.strings[k] !== undefined ? t(k, {detail: fallback || ''}) : (fallback || code);
}

// ---- Sign-in help, shared by the login page and the "add account" dialog.
// Steps for creating an Immich API key; the permission list comes from the server (BOOT.permissions, one list for everything).
function renderKeyHelp(el) {
  const mk = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const ol = mk('ol', undefined, 'steps');
  for (const k of ['key_step1', 'key_step2', 'key_step3', 'key_step4']) ol.appendChild(mk('li', t(k)));
  const perms = mk('li', t('key_step5'));
  const ul = mk('ul', undefined, 'perms');
  for (const p of BOOT.permissions) { const li = document.createElement('li'); li.appendChild(mk('code', p)); ul.appendChild(li); }
  perms.appendChild(ul);
  perms.appendChild(mk('span', t('key_perms_all'), 'permnote'));
  ol.appendChild(perms);
  ol.appendChild(mk('li', t('key_step6')));
  const out = [mk('h2', t('key_howto_title'), 'howto'), ol];
  if (BOOT.immich_public_url) {           // address configured by the operator (IMMICH_PUBLIC_URL)
    const a = mk('a', t('key_open_immich') + ' ↗', 'immichlink');
    a.href = BOOT.immich_public_url + '/user-settings?isOpen=api-keys';
    a.target = '_blank'; a.rel = 'noopener noreferrer';
    out.push(a);
  }
  out.push(mk('p', t('key_privacy'), 'privacy'));
  el.replaceChildren(...out);
}

// Text for an answer of /api/login or /api/accounts that was not ok.
function keyErrorText(status, j) {
  j = j || {};
  if (status === 429) return t('login_throttled', {s: j.retry_after || 60});
  if (j.code === 'bad_key') return t('login_bad_key');
  if (j.code === 'missing_permissions') return t('login_missing', {list: (j.missing || []).join(', ')});
  if (j.code === 'offline') return t('login_offline');
  if (j.code === 'duplicate_account') return t('account_dup', {name: j.name || ''});
  return t('login_failed', {msg: errorText(j.code || ('http_' + status), j.error || ('HTTP ' + status))});
}

// Show / hide switch for a key field and (in demo mode) buttons that fill in the demo keys.
function setupKeyField(input, toggle, demoBox) {
  toggle.textContent = t('key_show');
  toggle.addEventListener('click', () => {
    const hide = input.type === 'text';
    input.type = hide ? 'password' : 'text';
    toggle.textContent = t(hide ? 'key_show' : 'key_hide');
    toggle.setAttribute('aria-pressed', String(!hide));
  });
  if (BOOT.demo && demoBox) {
    demoBox.hidden = false;
    demoBox.querySelector('.demotext').textContent = t('key_demo');
    const row = demoBox.querySelector('.demokeys');
    row.replaceChildren();
    for (const k of BOOT.demo_keys) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'btn'; b.textContent = t('key_demo_use', {key: k});
      b.addEventListener('click', () => { input.value = k; input.focus(); });
      row.appendChild(b);
    }
  }
}
