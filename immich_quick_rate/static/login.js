"use strict";
renderKeyHelp(document.getElementById('howto'));
const keyInput = document.getElementById('key');
setupKeyField(keyInput, document.getElementById('toggleKey'), document.getElementById('demoBox'));
setupQrScan(keyInput, document.getElementById('scanKey'), document.getElementById('msg'));
document.getElementById('form').addEventListener('submit', async ev => {
  ev.preventDefault();
  const msg = document.getElementById('msg');
  msg.textContent = '';
  const key = keyInput.value.trim();
  if (!key) { msg.textContent = t('login_empty'); keyInput.focus(); return; }
  const btn = ev.target.querySelector('button[type=submit]');
  btn.disabled = true;
  try {
    const r = await fetch(BASE + '/api/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Requested-With': 'immich-quick-rate'},
      body: JSON.stringify({key, narrow: document.getElementById('narrow').checked}),
    });
    let j = {};
    try { j = await r.json(); } catch (e) { /* ignore */ }
    if (r.ok) {
      keyInput.value = '';
      if (j.narrowed) { try { sessionStorage.setItem('iqr_note', j.narrowed); } catch (e) { /* no storage: no note */ } }
      location.href = BASE + '/'; return;
    }
    msg.textContent = keyErrorText(r.status, j);
    keyInput.select();
  } catch (e) {
    msg.textContent = t('login_failed', {msg: e.message});
  }
  btn.disabled = false;
});
