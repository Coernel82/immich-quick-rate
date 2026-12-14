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
  const rights = mk('li', t('key_rights_title'));
  const easy = mk('div', undefined, 'opt');
  easy.append(mk('strong', t('key_opt_easy_title')), mk('p', t('key_opt_easy')));
  const manual = mk('div', undefined, 'opt');
  manual.append(mk('strong', t('key_opt_manual_title')), mk('p', t('key_opt_manual')));
  const ul = mk('ul', undefined, 'perms');
  for (const p of BOOT.permissions) { const li = document.createElement('li'); li.appendChild(mk('code', p)); ul.appendChild(li); }
  manual.appendChild(ul);
  if ((BOOT.optional_permissions || []).length) manual.appendChild(mk('p', t('key_optional', {list: BOOT.optional_permissions.join(', ')}), 'optperm'));
  rights.append(easy, manual);
  ol.appendChild(rights);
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

// ---- Scan the API key from a QR code (camera, or an image file). Uses the browser's BarcodeDetector (Chrome / Edge / Safari 17+);
// nothing is sent anywhere: the code is read in the browser and only the text is put into the key field.
// A key is printable text without blanks (the same rule as the server's: 8-512 characters).
const KEY_SHAPE = /^[\x21-\x7e]{8,512}$/;
function setupQrScan(input, button, msg) {
  const supported = 'BarcodeDetector' in window;
  let detector = null, stream = null, timer = 0, box = null;
  const say = (text, ok) => { if (msg) { msg.textContent = text || ''; msg.classList.toggle('ok', !!ok); } };
  const close = () => {
    clearInterval(timer); timer = 0;
    if (stream) { stream.getTracks().forEach(k => k.stop()); stream = null; }
    if (box) { box.remove(); box = null; }
    document.removeEventListener('keydown', onKey, true);
  };
  const onKey = e => { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(); } };
  const take = raw => {               // a decoded text: accept it only if it looks like a key
    const text = String(raw || '').trim();
    if (!KEY_SHAPE.test(text)) { say(t('key_scan_invalid')); return false; }
    input.value = text; close(); say(t('key_scan_done'), true); input.focus();
    return true;
  };
  const read = async source => {
    detector = detector || new BarcodeDetector({formats: ['qr_code']});
    const found = await detector.detect(source);
    return found.length ? found[0].rawValue : null;
  };
  button.addEventListener('click', async () => {
    say('');
    if (!supported) { say(t('key_scan_unsupported')); return; }
    if (!window.isSecureContext || !navigator.mediaDevices) { say(t('key_scan_insecure')); return; }
    box = document.createElement('div'); box.className = 'qrbox'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', t('key_scan_title'));
    const card = document.createElement('div'); card.className = 'qrcard';
    const h = document.createElement('h2'); h.textContent = t('key_scan_title');
    const video = document.createElement('video'); video.setAttribute('playsinline', ''); video.muted = true;
    const hint = document.createElement('p'); hint.textContent = t('key_scan_hint');
    const row = document.createElement('div'); row.className = 'qrrow';
    const file = document.createElement('input'); file.type = 'file'; file.accept = 'image/*'; file.hidden = true;
    const pick = document.createElement('button'); pick.type = 'button'; pick.className = 'btn'; pick.textContent = t('key_scan_file');
    const cancel = document.createElement('button'); cancel.type = 'button'; cancel.className = 'btn'; cancel.textContent = t('key_scan_close');
    row.append(pick, cancel); card.append(h, video, hint, row, file); box.append(card); document.body.append(box);
    document.addEventListener('keydown', onKey, true);
    cancel.addEventListener('click', close);
    pick.addEventListener('click', () => file.click());
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0]; file.value = '';
      if (!f) return;
      try {
        const bmp = await createImageBitmap(f);
        const raw = await read(bmp);
        if (bmp.close) bmp.close();
        if (raw === null) hint.textContent = t('key_scan_nocode'); else if (!take(raw)) hint.textContent = t('key_scan_invalid');
      } catch (e) { hint.textContent = t('key_scan_nocode'); }
    });
    try {
      stream = await navigator.mediaDevices.getUserMedia({video: {facingMode: {ideal: 'environment'}}, audio: false});
      if (!box) { stream.getTracks().forEach(k => k.stop()); stream = null; return; }      // cancelled while the permission prompt was open
      video.srcObject = stream; await video.play();
      let busy = false;
      timer = setInterval(async () => {
        if (busy || !video.videoWidth) return;
        busy = true;
        try { const raw = await read(video); if (raw !== null && !take(raw)) hint.textContent = t('key_scan_invalid'); }
        catch (e) { /* a frame that cannot be read: try the next one */ }
        busy = false;
      }, 250);
    } catch (e) { if (box) hint.textContent = t('key_scan_denied'); }
  });
}
