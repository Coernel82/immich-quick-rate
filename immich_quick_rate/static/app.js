"use strict";
const $ = id => document.getElementById(id);
const CMP_KEY = 'immich_quick_rate_compare';
const MAGNET_KEY = 'immich_quick_rate_magnet';
const FAV_FIVE_KEY = 'immich_quick_rate_fav_five';       // the heart also gives 5 stars (default: on)
const KID_KEY = 'immich_quick_rate_childlock';          // the child lock is on (survives a reload)
const KID_FAIL_KEY = 'immich_quick_rate_childlock_fail'; // {n: wrong answers, until: ms timestamp of the end of the pause}
const MIN_STAR_KEY = 'immich_quick_rate_min_star';     // rating buttons are shown from this number of stars on (1-3)
const S = {
  folder: null,        // {path, display, images:[{id,uid,name,date,rating}]}
  i: 0,
  undo: [],            // {id,uid,path,old,new}
  queue: [],           // pending saves, strictly in order: {id,uid,path,rating,old} (a rating), {op:'trash'|'restore'|'fav',id,uid,path[,favorite,old]}
  error: null,         // {text, code}
  locked: false,       // folder switch running: ignore keys
  progress: {today: null, rated: null, total: null},
  list: null,          // folder list
  ahead: null,         // {for, answer} pre-fetched next folder
  aheadRunning: null,
  users: [],           // [{id, name, selected}] Immich users = owners of the photos
  lay: null,           // desktop stage layout {midW, cols, rows, cap}
  arFix: {},           // asset id -> shape measured from the loaded picture / video, where Immich's size was wrong (or missing)
  applied: '',         // selection (ids, comma separated) the folders/images are currently loaded for
  gen: 0,              // bumped on every selection change so stale look-ahead searches are dropped
  filters: null,       // applied filter criteria (server side, see filters.py)
  defaults: null,      // criteria without any filter
  caps: {search: false, people: false, albums: false, tags: false, trash: []},   // trash: ids of the accounts whose key may use the trash
  favFive: remember(FAV_FIVE_KEY) !== false,   // marking with the heart also gives 5 stars (menu); on unless it was switched off
  minStar: 1,          // lower ratings are hidden (their photos go to the trash instead); see setMinStar
  draft: null,         // criteria being edited in the filter panel
  cmp: {               // compare mode: the current photo together with the photos that look like it (see "compare mode" below)
    on: remember(CMP_KEY) === true,
    magnet: remember(MAGNET_KEY) === true,   // carousel: after sliding, the active tile glides back to the middle
    view: false,       // the group is on the stage right now (mode on and the current item is a photo)
    ref: null,         // id of the photo the shown group belongs to (= cur())
    items: [],         // the group: records {id, uid, name, date, rating, ar, path, display, ref?}, in time order
    active: 0,         // index of the tile the rating keys act on
    done: new Set(),   // ids rated in this view (the next tile is the next one that is not done)
    source: null, window: 0, gap: 0, fallback: null, loading: false, failed: false,
    cache: new Map(),  // ref id -> answer of /api/similar (at most CMP_CACHE), items shared with the view
    gen: 0, sig: '', prefetching: null
  }
};

// ---------------------------------------------------------------- helpers
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = n => n == null ? '–' : Number(n).toLocaleString(LANG);
function remember(k, v) {
  try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)); }
  catch (e) { return null; }
}
const QUEUE_KEY = 'immich_quick_rate_queue';

async function api(path, options) {
  let r;
  try { r = await fetch(BASE + path, options); }
  catch (e) { const f = new Error(t('err_network', {detail: e.message})); f.code = 'network'; throw f; }
  let j = null;
  try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (r.status === 401 && j && j.code === 'unauthorized') { location.href = BASE + '/login'; }
  if (!r.ok) {
    const code = (j && j.code) || ('http_' + r.status);
    const f = new Error(errorText(code, (j && j.error) || ('HTTP ' + r.status)));
    f.code = code;
    throw f;
  }
  return j;
}
const post = (path, data) => api(path, {
  method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'immich-quick-rate'}, body: JSON.stringify(data)
});
const sleep = ms => new Promise(r => setTimeout(r, ms));

let toastTimer = null;
function toast(text, red, ms, html) {
  const el = $('toast');
  if (html) el.innerHTML = text; else el.textContent = text;
  el.className = 'show' + (red ? ' red' : '') + (html ? ' rate' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.className = ''; }, ms || 2200);
}
function pathHtml(display) {
  const parts = display.split('/').filter(Boolean);
  if (!parts.length) return '';
  const last = parts.pop();
  return parts.map(p => '<span class="part">' + esc(p) + '</span><span class="sep">&rsaquo;</span>').join('') + '<span class="last">' + esc(last) + '</span>';
}
const lastPart = display => (display || '').split('/').filter(Boolean).pop() || '';
const starsLabel = n => n === 1 ? t('star_1') : t('stars_n', {n});
function dateText(s) {
  const m = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/.exec(s || '');
  if (!m) return s || '';
  // localDateTime is the local time of capture labelled as UTC -> format with UTC fields, do not convert
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]));
  return d.toLocaleString(LANG, {timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit'});
}
function starsHtml(r) {
  if (r == null) return '';
  if (r < 0) return '&#10005;';
  return '&#9733;'.repeat(r) + '<span class="off">' + '&#9733;'.repeat(5 - r) + '</span>';
}
const imageUrl = (id, size, uid) => BASE + '/api/image/' + encodeURIComponent(id) + '?size=' + size + (uid ? '&u=' + encodeURIComponent(uid) : '');
function fmtSize(b) {
  if (b == null) return '';
  if (b >= 1024 ** 3) return (b / 1024 ** 3).toLocaleString(LANG, {maximumFractionDigits: 1}) + ' GB';
  if (b >= 1024 ** 2) return (b / 1024 ** 2).toLocaleString(LANG, {maximumFractionDigits: 1}) + ' MB';
  return Math.max(1, Math.round(b / 1024)).toLocaleString(LANG) + ' KB';
}
// Quality of a photo for the compare tiles: resolution (megapixels) and file size. The larger value of the group is highlighted, compared
// as shown (rounded), so two equal-looking numbers are never one bold and one not.
const mpUnits = px => px >= 1e7 ? Math.round(px / 1e6) : Math.round(px / 1e5) / 10;
const fmtMp = px => mpUnits(px).toLocaleString(LANG, {maximumFractionDigits: 1}) + ' MP';
const sizeUnits = b => Math.round(b / 104857.6);                    // steps of 0.1 MB
function qualityHtml(x, items) {
  const best = (key, units) => {
    const v = items.filter(y => y[key] > 0).map(y => units(y[key]));
    return v.length > 1 && new Set(v).size > 1 && units(x[key]) === Math.max(...v);
  };
  const part = (key, units, text, tip) => x[key] > 0 ? '<span class="' + (best(key, units) ? 'best' : '') + '" title="' + esc(tip) + '">' + esc(text) + '</span>' : '';
  const mp = part('px', mpUnits, fmtMp(x.px), t('cmp_q_mp')), size = part('size', sizeUnits, fmtSize(x.size), t('cmp_q_size'));
  return mp || size ? '<span class="q">' + mp + (mp && size ? ' · ' : '') + size + '</span>' : '';
}
function fmtDur(s) {
  if (s == null) return '';
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), q = String(s % 60).padStart(2, '0');
  return h ? h + ':' + String(m).padStart(2, '0') + ':' + q : m + ':' + q;
}
// A photo to work on: it matches the filters (m) and its rating fits the rating choice
// status: 'unrated' | 'all' | revision = any combination of 1-5 / rejected, e.g. '4,5' or '1,rejected'
const RATED = ['1', '2', '3', '4', '5', 'rejected'];
const ratedSet = status => (status === 'unrated' || status === 'all') ? [] : String(status).split(',');
function statusOk(status, r) {
  if (status === 'unrated') return r == null;
  if (status === 'all') return true;
  if (r == null) return false;
  return ratedSet(status).includes(r < 0 ? 'rejected' : String(r));
}
const inTrash = () => !!(S.filters && S.filters.trash);          // the trash view (special filter): every photo listed is a target
const isTarget = x => !!x && x.m !== false && (inTrash() || statusOk(S.filters ? S.filters.status : 'unrated', x.rating));
const filterActive = () => !!S.filters && JSON.stringify(S.filters) !== JSON.stringify(S.defaults);
const ratingText = r => r == null ? t('unrated') : t('stars_n', {n: r});

// ---------------------------------------------------------------- display
const cur = () => S.folder && S.folder.images[S.i] || null;
const PHONE = matchMedia('(max-width:760px)');
PHONE.addEventListener('change', () => { if (!PHONE.matches) applyLayout(curAr()); if (S.folder) render(); });

function render() {
  const f = S.folder;
  if (!f) return;
  const imgs = f.images, c = imgs[S.i];
  $('path').innerHTML = pathHtml(f.display); $('path').title = f.display;
  const todo = imgs.filter(isTarget).length;
  document.body.classList.toggle('intrash', inTrash());
  let pos;
  if (!imgs.length) pos = esc(t(inTrash() ? 'nomatch_trash' : 'folder_empty'));
  else if (inTrash()) pos = t('pos_trash', {i: '<b>' + (S.i + 1) + '</b>', n: '<b>' + imgs.length + '</b>'});
  else if (!filterActive()) pos = t('pos', {i: '<b>' + (S.i + 1) + '</b>', n: '<b>' + imgs.length + '</b>', state: esc(todo ? t('open_n', {n: todo}) : t('all_rated'))});
  else pos = t('pos_f', {i: '<b>' + (S.i + 1) + '</b>', n: '<b>' + imgs.length + '</b>', k: '<b>' + imgs.filter(x => x.m).length + '</b>',
                         state: esc(todo ? t('state_hits', {n: todo}) : t('state_none'))}) + (c && !c.m ? ' · <b>' + esc(t('not_a_match')) + '</b>' : '');
  $('pos').innerHTML = pos;
  nomatchNotice(todo);
  renderProgress();
  const img = $('image');
  if (c) {
    if (img.dataset.id !== c.id) {
      img.dataset.id = c.id;
      $('frame').style.backgroundImage = 'url("' + imageUrl(c.id, 'thumbnail', c.uid) + '")';   // placeholder until the preview is there
      img.style.visibility = 'hidden';
      img.onload = () => {
        if (img.dataset.id !== c.id) return;                  // a late event of a photo that is no longer shown
        img.style.visibility = 'visible'; $('frame').style.backgroundImage = '';      // the placeholder has done its job
        checkAr(c, img.naturalWidth, img.naturalHeight);
        preloadPump();                                        // now the next photos may load
      };
      img.onerror = () => { if (img.dataset.id !== c.id) return; img.style.visibility = 'hidden'; toast(t('preview_failed', {name: c.name}), true); preloadPump(); };
      img.src = imageUrl(c.id, 'preview', c.uid);
      stopVideo();
    }
    $('dname').textContent = c.name; $('dname').title = c.name; $('dname').classList.toggle('fav', !!c.fav);
    $('ddate').textContent = c.trash ? t('trashed_at', {when: dateText(c.date)}) : dateText(c.date) + (c.size ? ' · ' + fmtSize(c.size) : '');
    $('vbadge').textContent = c.video ? '▶ ' + t('video_badge') + (c.dur != null ? ' ' + fmtDur(c.dur) : '') : '';
    $('frame').classList.toggle('dim', c.m === false);
    const b = $('badge');
    b.className = c.rating == null ? 'unrated' : ''; b.innerHTML = c.rating == null ? esc(t('unrated')) : starsHtml(c.rating);
  } else {
    stopVideo(); img.removeAttribute('src'); img.dataset.id = ''; $('frame').style.backgroundImage = '';
    $('dname').textContent = ''; $('ddate').textContent = ''; $('badge').textContent = ''; $('badge').className = 'unrated';
    $('vbadge').textContent = ''; $('frame').classList.remove('dim');
  }
  document.querySelectorAll('.star').forEach(k => k.classList.toggle('active', !!c && c.rating === +k.dataset.r));
  $('here').hidden = !c;            // phone: the marker in the strip stands for the photo on the screen, so none without one
  trashButton(); favButton();
  if (!PHONE.matches) applyLayout(arOf(c));
  if (!cmpSync(c)) { sides(); preload(); }          // the group replaces the neighbours and their preloading
  else PRE.todo = [];
  lookAhead();
}
// ---------------------------------------------------------------- video (streamed through the server with the owner's key; starts only on a click / K, never by itself)
const player = $('player'), playBtn = $('playBtn');
function stopVideo() {
  if (player.getAttribute('src')) {
    player.pause(); player.removeAttribute('src'); player.removeAttribute('poster'); player.load();   // closes the connection
  }
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});      // a double click on the video enters full screen
  player.hidden = true;
  const c = cur(); playBtn.hidden = !(c && c.video);
}
function startVideo() {
  const c = cur();
  if (!c || !c.video || S.locked) return;
  player.poster = imageUrl(c.id, 'preview', c.uid);
  player.src = BASE + '/api/video/' + encodeURIComponent(c.id) + (c.uid ? '?u=' + encodeURIComponent(c.uid) : '');
  player.hidden = false; playBtn.hidden = true;
  const p = player.play();
  if (p && p.catch) p.catch(() => { if (player.getAttribute('src') && player.error) videoFailed(c); });
}
function videoFailed(c) { stopVideo(); toast(t('video_failed', {name: c.name}), true, 4000); }
function toggleVideo() {
  const c = cur();
  if (!c || !c.video) return;
  if (!player.getAttribute('src')) startVideo();
  else if (player.paused) { const p = player.play(); if (p && p.catch) p.catch(() => {}); }
  else player.pause();
}
function seekVideo(sec) { if (player.getAttribute('src') && !player.hidden) player.currentTime = Math.max(0, player.currentTime + sec); }
playBtn.onclick = startVideo;
player.addEventListener('loadedmetadata', () => checkAr(cur(), player.videoWidth, player.videoHeight));
player.addEventListener('error', () => { const c = cur(); if (player.getAttribute('src') && c) videoFailed(c); });
// Space (skip) and the arrow keys (browse) keep their meaning even while the player has the focus
player.addEventListener('keyup', e => { if (e.key === ' ') e.preventDefault(); });

// Desktop: the photo stays in the middle, in a column as wide as the current photo needs (portrait: narrow, landscape: wide); the rest of
// the window width goes to neighbour thumbnails in a grid on each side (as many as fit, in reading order: the left grid ends with -1,
// the right grid starts with +1, both next to the photo). Phone: 3 on each side in the strip below the picture.
// Beyond the ends of the folder the neighbours come from the folders before/after (S.folder.ctx, fetched separately, ctxN of them per side).
const NB = {thumb: 160, sideMin: 104, midMin: 320, arMin: 0.6, arMax: 2.2, arFirst: 4 / 3, stretch: 1.12, max: 40, phone: 3};   // max = upper limit of /api/context
const AR_PROBE = [NB.arMin, 0.75, 1, 4 / 3, 1.5, NB.arMax];     // shapes tried to find out how many neighbours this window can show at most
let layoutTimer = 0;
const ZOOMS = [0.5, 0.67, 0.8, 1, 1.25, 1.6, 2];
const zoomF = () => ZOOMS[S.zoomIdx != null ? S.zoomIdx : 3];
const phoneN = () => Math.min(6, Math.max(1, Math.round(NB.phone / zoomF())));
const arOf = c => c && (S.arFix[c.id] || c.ar) || null;       // shape of a photo: the measured one wins over what Immich said
const curAr = () => arOf(cur());
// Safety net: the loaded picture (or video) shows the real shape. If Immich's size was missing or off by more than 5% (e.g. not turned
// by the orientation), lay out again once with the measured shape and remember it for this asset, so going back to it does not flip.
function checkAr(c, w, h) {
  if (!c || !w || !h) return;
  const real = +(w / h).toFixed(4), used = arOf(c);
  if (used && Math.abs(real / used - 1) <= 0.05) return;
  S.arFix[c.id] = real;
  if (!PHONE.matches && cur() && cur().id === c.id && applyLayout(real)) { if (!S.cmp.view) sides(); }
}
// Size of a thumbnail cell: from the stage height and a target width, never from the photo (switching portrait / landscape keeps the thumbs
// the same size and only changes the number of columns). The photo column is as wide as the photo is at the frame height; what is left
// over goes to the thumbnail columns, a rest smaller than a column to the photo column (= between photo and grid).
function stageLayout(ar) {
  const st = $('stage'), cs = getComputedStyle(st), px = v => parseFloat(v) || 0;
  const W = st.clientWidth - px(cs.paddingLeft) - px(cs.paddingRight), H = st.clientHeight - px(cs.paddingTop) - px(cs.paddingBottom);
  const gap = px(cs.columnGap), tg = px(getComputedStyle($('left')).columnGap);
  const frameH = $('frame').clientHeight || H * 0.8;
  const maxMid = Math.max(NB.midMin, W - 2 * gap - 2 * NB.sideMin);
  const rows0 = Math.max(1, Math.round((H + tg) / (NB.thumb * zoomF() * 0.75 + tg)));
  const cw0 = (H - (rows0 - 1) * tg) / rows0 * 4 / 3;               // 4:3 cells that fill the height exactly
  const fit = a => {
    a = Math.max(NB.arMin, Math.min(NB.arMax, a));
    const sideW = (W - 2 * gap - Math.min(maxMid, Math.max(NB.midMin, frameH * a))) / 2;
    let cols = Math.floor((sideW + tg) / (cw0 + tg)), rows = rows0, cw;
    if (cols < 1) { cols = 1; cw = sideW; rows = Math.max(1, Math.floor((H + tg) / (cw * 0.75 + tg))); }   // narrow window: one column, as wide as it gets
    else cw = Math.min((sideW - (cols - 1) * tg) / cols, cw0 * NB.stretch);
    while (cols * rows > NB.max && rows > 1) rows--;
    const side = cols * cw + (cols - 1) * tg;
    return {cols, rows, cap: Math.min(NB.max, cols * rows), sideW: Math.round(side), midW: Math.round(W - 2 * gap - 2 * side)};
  };
  const L = fit(ar);
  L.ar = ar;
  L.maxCap = Math.max(...AR_PROBE.map(a => fit(a).cap));       // what the context request asks for: switching shapes never needs a new one
  return L;
}
// ar: shape of the photo (unknown = keep the previous one; 4/3 for the very first photo)
function applyLayout(ar) {
  const L = stageLayout(ar || (S.lay && S.lay.ar) || NB.arFirst), st = $('stage');
  st.style.setProperty('--side-w', L.sideW + 'px'); st.style.setProperty('--mid-w', L.midW + 'px');
  st.style.setProperty('--cols', L.cols); st.style.setProperty('--rows', L.rows);
  const changed = !S.lay || S.lay.cols !== L.cols || S.lay.rows !== L.rows;
  S.lay = L;
  return changed;
}
const capacity = () => PHONE.matches ? phoneN() : (S.lay || (applyLayout(curAr()), S.lay)).cap;          // thumbnails per side shown now
const contextWanted = () => PHONE.matches ? phoneN() : (S.lay || (applyLayout(curAr()), S.lay)).maxCap;    // neighbours per side to ask the server for
new ResizeObserver(() => {
  clearTimeout(layoutTimer);
  layoutTimer = setTimeout(() => { if (!PHONE.matches && applyLayout(curAr()) && S.folder && !S.cmp.view) sides(); }, 100);
}).observe($('stage'));
function sides() {
  const f = S.folder;
  if (!f) return;
  const n = capacity();
  const range = k => Array.from({length: k}, (_, j) => j);
  side('left', range(n).map(j => j - n));          // row by row, the last cell (bottom right) is -1
  side('right', range(n).map(j => j + 1));         // the first cell (top left) is +1
  wantContext(false, contextWanted());
}
function neighbour(d) {
  const f = S.folder, k = S.i + d, n = f.images.length;
  if (k >= 0 && k < n) return f.images[k];
  const c = f.ctx;
  if (!c) return null;
  return (k < 0 ? c.before[c.before.length + k] : c.after[k - n]) || null;
}
function side(id, offsets) {
  $(id).innerHTML = offsets.map(d => {
    const x = neighbour(d);
    if (!x) return '<span class="th empty"></span>';
    const other = !!x.path;       // a photo of the previous / next folder
    return '<button type="button" class="th' + (x.rating != null ? ' rated' : '') + (x.m === false ? ' dim' : '') + (other ? ' other' : '') + '" data-d="' + d + '" title="' +
      esc(other ? x.name + ' – ' + t('other_folder', {name: x.display}) : x.name) + '">' +
      '<img src="' + imageUrl(x.id, 'thumbnail', x.uid) + '" alt="" draggable="false">' + (x.video ? '<span class="vid">▶' + (x.dur != null ? ' ' + fmtDur(x.dur) : '') + '</span>' : '') +
      (other ? '<span class="from">' + esc(lastPart(x.display)) + '</span>' : '') +
      (x.rating != null ? '<span class="st">' + starsHtml(x.rating) + '</span>' : '') + '</button>';
  }).join('');
}
// Ask the server for the neighbours beyond the folder ends - only when the grid needs more than was already asked for (ctxWant), or when forced (reload)
function wantContext(force, n) {
  const f = S.folder;
  if (!f) return;
  if (!force && n <= (f.ctxWant || 0)) return;
  f.ctxWant = Math.max(n, f.ctxWant || 0, force ? f.ctxN || 0 : 0);       // remembered also while the request runs or after it failed: no retry loop
  fetchContext(f.path, f.ctxWant);
}
async function fetchContext(path, n) {
  try {
    const c = await api('/api/context?path=' + encodeURIComponent(path) + '&n=' + n);
    const f = S.folder;
    if (f && f.path === path && n >= (f.ctxN || 0)) { f.ctx = c; f.ctxN = n; sides(); }      // a late answer with fewer photos must not replace a bigger one
  } catch (e) { /* the neighbours simply stay inside the folder */ }
}
function renderProgress() {
  const p = S.progress;
  const known = p.today != null;
  $('progressBox').hidden = !known;
  if (!known) return;
  $('progToday').innerHTML = t('today_n', {n: '<b>' + num(p.today) + '</b>'});
  let sentence, pct = null;
  if (p.mode === 'trash') {
    $('progNums').innerHTML = t('prog_trash', {n: '<b>' + num(p.matching) + '</b>'});
    sentence = t('progress_trash', {today: num(p.today), n: num(p.matching)});
  } else if (p.mode === 'filtered' && p.total == null) {
    $('progNums').innerHTML = t('prog_hits', {n: '<b>' + num(p.matching) + '</b>'});
    sentence = t('progress_fn', {today: num(p.today), n: num(p.matching)});
  } else {
    const rated = (p.approx ? t('approx') + ' ' : '') + num(p.rated);
    $('progNums').innerHTML = '<b>' + esc(rated) + '</b> / ' + num(p.total);
    sentence = t(p.mode === 'filtered' ? 'progress_f' : 'progress', {today: num(p.today), rated, total: num(p.total)});
    if (p.total) pct = Math.max(0, Math.min(100, 100 * p.rated / p.total));
  }
  const bar = $('progBar');
  bar.hidden = pct == null;
  if (pct != null) { $('progFill').style.width = pct.toFixed(1) + '%'; bar.setAttribute('aria-valuenow', Math.round(pct)); }
  bar.setAttribute('aria-label', sentence);
  $('progressBox').title = sentence + (p.approx ? ' (' + t('approx_title') + ')' : '');
}
function setProgress(f) {
  S.progress = {today: f.today, rated: f.rated, total: f.total, approx: !!f.approx, mode: f.mode || '', matching: f.matching};
}
// Preloading: the next photos to rate wait in the browser cache (and decoded), so that fast rating never waits for a preview.
// A window of PRE_AHEAD targets is fetched, PRE_PARALLEL at a time, with low priority and only after the photo on the screen has
// arrived: the preloads never delay it or the saves. Near the end of the folder the first photos of the next folder follow.
const PRE_AHEAD = 8, PRE_PARALLEL = 3, PRE_KEEP = 16, PRE_NEXT_FOLDER = 3;
const PRE = {todo: [], loading: new Map(), done: new Map(), failed: new Set()};       // url -> Image: the references keep the decoded pictures at hand
function preload() {
  const f = S.folder;
  if (!f) return;
  const urls = [];
  for (let k = S.i + 1; k < f.images.length && urls.length < PRE_AHEAD; k++) {
    if (isTarget(f.images[k])) urls.push(imageUrl(f.images[k].id, 'preview', f.images[k].uid));
  }
  if (urls.length < PRE_AHEAD && S.ahead && S.ahead.for === f.path && S.ahead.urls) urls.push(...S.ahead.urls.slice(0, PRE_AHEAD - urls.length));
  PRE.todo = urls.filter(u => !PRE.done.has(u) && !PRE.loading.has(u) && !PRE.failed.has(u));
  preloadPump();
}
function preloadPump() {
  const cur = $('image');
  if (cur.dataset.id && !cur.complete) return;           // the photo on the screen comes first; its onload / onerror pumps again
  while (PRE.loading.size < PRE_PARALLEL && PRE.todo.length) {
    const url = PRE.todo.shift(), im = new Image();
    const end = ok => {
      im.onload = im.onerror = null; PRE.loading.delete(url);
      if (ok) { PRE.done.set(url, im); while (PRE.done.size > PRE_KEEP) PRE.done.delete(PRE.done.keys().next().value); }
      else PRE.failed.add(url);                          // no retry on every rating
      preloadPump();
    };
    im.onload = () => (im.decode ? im.decode() : Promise.resolve()).catch(() => {}).then(() => end(true));
    im.onerror = () => end(false);
    im.fetchPriority = 'low';
    PRE.loading.set(url, im);
    im.src = url;
  }
}
// Folder end is near: search the next folder already so the switch is quick, and warm up its first photos
function lookAhead() {
  const f = S.folder;
  if (!f || S.aheadRunning || (S.ahead && S.ahead.for === f.path)) return;
  if (f.images.slice(S.i + 1).filter(isTarget).length > 2) return;
  S.aheadRunning = f.path;
  const gen = S.gen;
  findNext(f.path, false).then(async a => {
    if (gen !== S.gen) return;
    const ahead = S.ahead = {for: f.path, answer: a, urls: []};
    if (a.done || a.path === f.path) return;
    try {
      const j = await api('/api/images?path=' + encodeURIComponent(a.path) + '&fresh=0');
      if (gen !== S.gen || S.ahead !== ahead) return;
      overlayQueue(j);
      ahead.urls = j.images.filter(isTarget).slice(0, PRE_NEXT_FOLDER).map(x => imageUrl(x.id, 'preview', x.uid));
      if (S.folder && S.folder.path === f.path) preload();
    } catch (e) { /* the switch simply starts cold */ }
  }).catch(() => {}).finally(() => { S.aheadRunning = null; });
}

// ---------------------------------------------------------------- loading
// What Immich does not know yet (the queue) beats what it answers: ratings, hearts, and photos on their way to the trash
const leaving = q => q.op === 'trash' || q.op === 'restore';      // photos on their way into / out of the trash: not in the list they are shown from
const queuedLeaving = id => S.queue.some(q => leaving(q) && q.id === id);
function overlayItem(x, q) {
  if (q.op === 'fav') { if (q.favorite) x.fav = true; else delete x.fav; }
  else if (!q.op) x.rating = q.rating;
}
function overlayQueue(f) {
  for (const q of S.queue) if (q.path === f.path) { const x = f.images.find(b => b.id === q.id); if (x) overlayItem(x, q); }
  if (S.queue.some(leaving)) {
    f.images = f.images.filter(b => !queuedLeaving(b.id));
    if (f.first_open != null) { const k = f.images.findIndex(isTarget); f.first_open = k >= 0 ? k : null; }
  }
}
async function loadFolder(path, target, fresh) {
  const j = await api('/api/images?path=' + encodeURIComponent(path) + (fresh === false ? '&fresh=0' : ''));
  overlayQueue(j);
  const same = S.folder && S.folder.path === j.path;
  j.ctx = same ? S.folder.ctx : null; j.ctxN = same ? S.folder.ctxN : 0; j.ctxWant = same ? S.folder.ctxWant : 0;      // keep the neighbours while the same folder reloads
  S.folder = j;
  wantContext(true, contextWanted());
  let i = 0;
  if (typeof target === 'string') { const k = j.images.findIndex(b => b.id === target); i = k >= 0 ? k : (j.first_open ?? 0); }
  else if (target === 'open') i = j.first_open != null ? j.first_open : Math.max(0, j.images.findIndex(b => b.m));
  else if (typeof target === 'number') i = target;
  S.i = Math.max(0, Math.min(i < 0 ? 0 : i, j.images.length - 1));
  render(); saveState();
}
async function findNext(from, inclusive) {
  let max = 0, a;
  for (;;) {
    a = await api('/api/next?from=' + encodeURIComponent(from) + '&incl=' + (inclusive ? 1 : 0) + (max ? '&max=' + max : ''));
    if (a.continue) { from = a.continue; inclusive = false; max = a.left; continue; }
    return a;
  }
}
async function nextFolder(from, inclusive, notify) {
  S.locked = true;
  try {
    let a, early = false;
    if (!inclusive && S.ahead && S.ahead.for === from) { a = S.ahead.answer; S.ahead = null; early = true; }
    else a = await findNext(from, inclusive);
    // The look-ahead was asked before the last ratings: it may name a folder that has nothing left now (e.g. this very folder). Ask again.
    if (early && !a.done && a.path === from) a = await findNext(from, inclusive);
    if (a.done) { S.noneLeft = true; await reloadCurrent(); toast(inTrash() ? t('trash_empty') : filterActive() ? t('f_nothing_left') : t('all_done'), false, 6000); return; }
    S.noneLeft = false;
    if (notify) toast(t('folder_done', {name: a.display}), false, 2600);
    await loadFolder(a.path, 'open');
    if (early && !S.folder.images.some(isTarget)) {          // still stale (rated elsewhere meanwhile): ask once more, fresh
      a = await findNext(S.folder.path, true);
      if (a.done) { S.noneLeft = true; render(); toast(inTrash() ? t('trash_empty') : filterActive() ? t('f_nothing_left') : t('all_done'), false, 6000); return; }
      if (a.path !== S.folder.path) await loadFolder(a.path, 'open');
    }
  } catch (e) { fatal(t('folder_load_failed', {msg: e.message}), () => nextFolder(from, inclusive, notify)); }
  finally { S.locked = false; }
}
async function reloadCurrent() { if (S.folder) { try { await loadFolder(S.folder.path, S.i, true); } catch (e) { /* keep the old view */ } } }

// With a filter, a folder can be on the screen that holds nothing to do (nothing left anywhere, or reached by browsing / a folder
// search): its photos are only dimmed context. Say so plainly, with the way out, instead of leaving a grey photo without comment.
function nomatchNotice(todo) {
  const show = filterActive() && !todo;
  $('nomatch').hidden = !show;
  if (!show) return;
  if (inTrash()) { $('nomatchText').textContent = t('nomatch_trash'); $('btnNomatch').textContent = t('nomatch_trash_leave'); return; }
  $('nomatchText').textContent = S.noneLeft ? t('nomatch_none') : t('nomatch_here');
  $('btnNomatch').textContent = S.noneLeft ? t('nomatch_filter') : t('nomatch_next');
}
function fatal(text, again) {
  $('fatalText').textContent = text; $('fatal').className = 'show';
  $('btnFatal').onclick = () => { $('fatal').className = ''; again(); };
}

// ---------------------------------------------------------------- state (last folder / image; stored on the server)
let stateTimer = null;
function saveState() {
  clearTimeout(stateTimer);
  stateTimer = setTimeout(() => {
    const c = cur();
    if (S.folder) post('/api/state', {path: S.folder.path, id: c ? c.id : ''}).catch(() => {});
  }, 700);
}

// ---------------------------------------------------------------- navigation
function go(i) {
  if (!S.folder) return false;
  if (i < 0 || i >= S.folder.images.length) return false;
  S.i = i; render(); saveState(); return true;
}
// Arrow keys / swipe: only over photos that match the filters (the neighbours stay visible as context)
function step(dir) {
  if (!S.folder) return false;
  if (S.cmp.view) return cmpMove(dir);
  const b = S.folder.images;
  for (let k = S.i + dir; k >= 0 && k < b.length; k += dir) if (b[k].m !== false) return go(k);
  return false;
}
function nextOpen(from) {
  const b = S.folder.images;
  for (let k = from; k < b.length; k++) if (isTarget(b[k])) return k;
  return -1;
}
async function toNextOpen(notify) {
  if (S.cmp.view) { await cmpLeave(notify); return; }
  const k = nextOpen(S.i + 1);
  if (k >= 0) go(k); else await nextFolder(S.folder.path, false, notify);
}

// ---------------------------------------------------------------- rating
function rate(n) {            // n = 1..5 or null
  const c = cur();
  if (!c || S.locked) return;
  if (inTrash()) { toast(t('trash_view_only'), true, 3500); return; }
  if (n != null && n < S.minStar) { toast(t('star_hidden', {n}), true, 2500); return; }
  if (S.cmp.view) { cmpRate(n); return; }
  const old = c.rating;
  stopVideo();
  if (old === n) { if (n != null) toNextOpen(true); return; }
  apply(c, n, old);
  S.undo.push({id: c.id, uid: c.uid, path: S.folder.path, old, new: n});
  if (S.undo.length > 200) S.undo.shift();
  enqueue({id: c.id, uid: c.uid, path: S.folder.path, rating: n, old});
  feedback(n);
  if (n == null) { render(); return; }                  // removing: stay on the image
  toNextOpen(true);
}
// Clear feedback for a rating: the star button pulses, the stars flash over the photo and a short toast confirms
function feedback(n) {
  if (n == null) { toast(t('rating_removed'), false, 1200); return; }
  const k = document.querySelector('.star[data-r="' + n + '"]');
  if (k) { k.classList.remove('pulse'); void k.offsetWidth; k.classList.add('pulse'); }
  const pop = $('pop');
  pop.textContent = '★'.repeat(n);
  pop.classList.remove('go'); void pop.offsetWidth; pop.classList.add('go');
  toast('<span class="stars">' + '★'.repeat(n) + '</span>' + esc(t('rated_toast', {what: starsLabel(n)})), false, 1300, true);
}
// Photos this page has counted in "today" (the server's number, corrected after every save): removing such a rating takes it off at once
let todayIds = {day: new Date().toDateString(), ids: new Set()};
function apply(c, n, old) {
  c.rating = n;
  const p = S.progress;
  const d = (n != null ? 1 : 0) - (old != null ? 1 : 0);
  if (p.rated != null) p.rated += d;
  if (p.mode === 'filtered' && p.matching != null && c.m !== false && S.filters)
    p.matching += (statusOk(S.filters.status, n) ? 1 : 0) - (statusOk(S.filters.status, old) ? 1 : 0);
  if (p.today == null) return;
  const day = new Date().toDateString();
  if (todayIds.day !== day) todayIds = {day, ids: new Set()};
  const counted = todayIds.ids.has(c.id);
  if (n != null && old == null && !counted) { p.today++; todayIds.ids.add(c.id); }
  else if (n == null && counted) { p.today--; todayIds.ids.delete(c.id); }
}
async function undo() {
  if (S.locked) return;
  if (inTrash()) { toast(t('trash_view_only'), true, 3500); return; }
  const u = S.undo.pop();
  if (!u) { toast(t('nothing_to_undo')); return; }
  const user = u.uid && S.users.find(x => x.id === u.uid);
  if (user && !user.selected) { S.undo.push(u); toast(t('undo_other_user', {name: user.name}), true, 3500); return; }
  if (u.trash) { await untrash(u); return; }
  if (u.fav) {                                                                          // fav = the state now (a failure restores it)
    if (u.stars) { cmpSetRating(u.id, u.stars.old, 5); enqueue({id: u.id, uid: u.uid, path: u.path, rating: u.stars.old, old: 5}); }   // the 5 stars the heart gave go as well
    setFav(Object.assign({}, u, {fav: !u.old}), u.old, true);
    return;
  }
  if (S.cmp.view && S.cmp.items.some(x => x.id === u.id)) { cmpUndo(u); return; }        // a tile of the shown group: revert it in place
  S.locked = true;
  try {
    if (!S.folder || S.folder.path !== u.path) await loadFolder(u.path, null, false);
    const k = S.folder.images.findIndex(b => b.id === u.id);
    if (k >= 0) { apply(S.folder.images[k], u.old, S.folder.images[k].rating); S.i = k; render(); saveState(); }
    else toast(t('undo_missing'), true);
    enqueue({id: u.id, uid: u.uid, path: u.path, rating: u.old, old: u.new});
    toast(t('undone', {what: ratingText(u.old)}));
  } catch (e) { S.undo.push(u); toast(t('undo_failed', {msg: e.message}), true); }
  finally { S.locked = false; }
}

// ---------------------------------------------------------------- trash (optional right asset.delete) and "stars from"
// The trash button moves the current photo (in the compare mode: the active tile) to Immich's trash. It is not deleted for good: undo (U)
// takes it out of the trash again, and Immich itself only empties the trash after its own delay. The photo leaves every list at once.
const canTrash = x => !!x && (S.caps.trash || []).includes(x.uid);
const trashAnywhere = () => (S.caps.trash || []).length > 0;
// Why the trash is not available: no key of the session has the right at all (needs a new key / sign-in), or not this photo's owner's key
const trashOffText = () => t(trashAnywhere() ? 'trash_no_right' : 'trash_need_right');
// The button is always there. Without the right it is greyed out (aria-disabled, not disabled: a tap must still show the hint) and says why.
function trashButton() {
  const b = $('btnTrash'), x = S.cmp.view ? cmpActive() : cur();
  const off = !trashAnywhere() || (!!x && !canTrash(x));
  b.hidden = false;
  b.disabled = !x;
  b.classList.toggle('off', off);
  b.setAttribute('aria-disabled', String(off));
  const tip = off ? trashOffText() : t('trash_tip');
  b.title = tip; b.setAttribute('aria-label', tip);
  const r = $('btnRestore');                          // in the trash view the same right (asset.delete) is needed to take a photo out again
  r.hidden = !inTrash(); r.disabled = !cur();
  r.classList.toggle('off', inTrash() && !!x && !canTrash(x));
}
function forget(id) {                    // a photo went to the trash: take it out of the folder, its neighbours and the compare groups
  const f = S.folder, m = S.cmp;
  if (f) {
    const k = f.images.findIndex(b => b.id === id);
    if (k >= 0) { f.images.splice(k, 1); if (k < S.i) S.i--; }
    if (S.i >= f.images.length) S.i = Math.max(0, f.images.length - 1);
    if (f.ctx) { f.ctx.before = f.ctx.before.filter(b => b.id !== id); f.ctx.after = f.ctx.after.filter(b => b.id !== id); }
  }
  for (const r of m.cache.values()) r.images = r.images.filter(b => b.id !== id);
  const k = m.items.findIndex(b => b.id === id);
  if (k >= 0) m.items.splice(k, 1);
  m.done.delete(id);
  S.ahead = null;
  return k;
}
async function trash() {
  if (S.locked || !S.folder) return;
  if (inTrash()) { toast(t('trash_view_only'), true, 3500); return; }
  const inCmp = S.cmp.view, x = inCmp ? cmpActive() : cur();
  if (!x) return;
  if (!canTrash(x)) { toast(trashOffText(), true, 5000); return; }
  const path = inCmp ? x.path : S.folder.path;
  stopVideo();
  // The photo leaves the screen at once; Immich is told in the background (queue, in order, with the status icon in the header)
  S.undo.push({trash: true, id: x.id, uid: x.uid, path, old: x.rating == null ? null : x.rating, name: x.name});
  if (S.undo.length > 200) S.undo.shift();
  enqueue({op: 'trash', id: x.id, uid: x.uid, path});
  const wasRef = inCmp && x.id === S.cmp.ref;
  const tile = forget(x.id);
  toast(t('trashed_toast', {name: x.name}), false, 1800);
  if (inCmp) { cmpAfterTrash(tile, wasRef); return; }
  const k = nextOpen(S.i);
  if (k >= 0) go(k); else await nextFolder(S.folder.path, false, true);
}
// Compare mode: stay in the group while it has tiles left to do (the next one becomes active), else go on like after the last rating
function cmpAfterTrash(from, wasRef) {
  const m = S.cmp, st = S.filters ? S.filters.status : 'unrated', n = m.items.length;
  let next = -1;
  for (let d = 0; d < n; d++) {
    const k = (Math.max(0, from) + d) % n, y = m.items[k];
    if (!m.done.has(y.id) && statusOk(st, y.rating)) { next = k; break; }
  }
  if (next < 0) { cmpLeave(true); return; }
  m.active = next;
  if (wasRef) {                          // the group's photo of this folder is gone: another member of the group stands for it
    const k = S.folder.images.findIndex(b => m.items.some(y => y.id === b.id));
    if (k < 0) { cmpLeave(true); return; }
    S.i = k; m.ref = S.folder.images[k].id; m.sig = '';
    render(); saveState(); return;
  }
  m.sig = ''; cmpDraw();
}
async function untrash(u) {
  S.locked = true;
  try {
    let q = S.queue.find(z => z.op === 'trash' && z.id === u.id);
    if (q && q === inflight) { for (let n = 0; inflight === q && n < 300; n++) await sleep(100); q = S.queue.find(z => z.op === 'trash' && z.id === u.id); }
    if (q && q === inflight) throw new Error(t('sync_busy'));
    if (q) {                                           // Immich has not been told yet: just take the order back
      S.queue.splice(S.queue.indexOf(q), 1); remember(QUEUE_KEY, S.queue);
      S.error = null; showBanner(); pump();
    } else {
      const r = await post('/api/restore', {id: u.id, uid: u.uid, path: u.path});
      setProgress(r); renderProgress();
    }
    S.cmp.cache.clear(); S.cmp.ref = null; S.ahead = null; S.list = null;
    await loadFolder(u.path, u.id, true);
    toast(t('trash_undone', {name: u.name || ''}));
  } catch (e) { S.undo.push(u); toast(t('undo_failed', {msg: e.message}), true); }
  finally { S.locked = false; }
}
// Trash view (special filter): take the photo out of the trash again. Like the trash button it leaves the screen at once and Immich
// is told in the background (queue). Undo is not offered here: to throw it away again, leave the view and press Del.
async function restoreCurrent() {
  if (!inTrash() || S.locked || !S.folder) return;
  const x = cur();
  if (!x) return;
  if (!canTrash(x)) { toast(trashOffText(), true, 5000); return; }          // restoring needs the same right as the trash (asset.delete)
  enqueue({op: 'restore', id: x.id, uid: x.uid, path: S.folder.path, name: x.name});
  forget(x.id);
  toast(t('restore_toast', {name: x.name}), false, 1800);
  const k = nextOpen(S.i);
  if (k >= 0) { go(k); return; }                                     // (every photo of the view is a target: only an empty folder gets here)
  S.locked = true;                                                   // the folder is empty: the next folder is asked only after Immich has the order
  try { await drain(15000); } finally { S.locked = false; }
  await nextFolder(S.folder.path, false, true);
}
// Favorite (Immich's heart): H or the heart button, on the current photo or the active tile; undo (U) sets it back
function favButton() {
  const x = S.cmp.view ? cmpActive() : cur(), b = $('btnFav');
  b.classList.toggle('on', !!x && !!x.fav); b.setAttribute('aria-pressed', String(!!x && !!x.fav)); b.disabled = !x;
}
function favEverywhere(id, on) {
  for (const y of cmpEveryCopy()) if (y.id === id) y.fav = on;
}
function setFav(x, on, undoing) {
  const before = !!x.fav;
  const five = on && !undoing && S.favFive && x.rating !== 5;       // the heart also gives 5 stars (not when they are there already); undo takes both back
  const stars = five ? {old: x.rating == null ? null : x.rating} : null;
  favEverywhere(x.id, on);
  if (five) cmpSetRating(x.id, 5, stars.old);
  if (S.cmp.view) cmpDraw(); else render();
  if (!undoing) { S.undo.push({fav: true, id: x.id, uid: x.uid, path: x.path, old: before, stars}); if (S.undo.length > 200) S.undo.shift(); }
  enqueue({op: 'fav', id: x.id, uid: x.uid, path: x.path, favorite: on, old: before});
  if (five) enqueue({id: x.id, uid: x.uid, path: x.path, rating: 5, old: stars.old});
  if (on && !undoing && S.favFive) {                                // heart = 5 stars: on to the next photo, like after a rating
    if (S.cmp.view) { const t5 = cmpActive(); if (t5) cmpAdvance(t5); } else { stopVideo(); toNextOpen(true); }
  }
  if (five) toast('♥ <span class="stars">★★★★★</span>' + esc(t('fav_on')), false, 1300, true);
  else toast((on ? '♥ ' : '') + t(undoing ? 'undone' : (on ? 'fav_on' : 'fav_off'), {what: t(on ? 'fav_on' : 'fav_off')}), false, 1300);
}
function toggleFav() {
  if (S.locked || !S.folder) return;
  if (inTrash()) { toast(t('trash_view_only'), true, 3500); return; }
  const x = S.cmp.view ? cmpActive() : cur();
  if (!x) return;
  setFav({id: x.id, uid: x.uid, path: S.cmp.view ? x.path : S.folder.path, fav: x.fav, rating: x.rating}, !x.fav, false);
}
function setMinStar(n, save) {
  S.minStar = [1, 2, 3].includes(n) ? n : 1;
  if (save) remember(MIN_STAR_KEY, S.minStar);
  document.querySelectorAll('.star').forEach(k => { k.hidden = +k.dataset.r < S.minStar; });
  document.querySelectorAll('[data-min-star]').forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.minStar === S.minStar)));
}
setMinStar(remember(MIN_STAR_KEY), false);
function setFavFive(on, save) {
  S.favFive = !!on;
  if (save) remember(FAV_FIVE_KEY, S.favFive);
  document.querySelectorAll('[data-fav-five]').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.favFive === '1') === S.favFive)));
}

// ---------------------------------------------------------------- compare mode
// With the mode on, the stage shows the current photo (the "reference") together with the photos that look like it (server: /api/similar =
// Immich smart search within a time window, or a burst of the same folder) as a grid. The rating keys act on the active tile; when every
// tile is rated the app goes to the next photo to work on that is not in the group. The reference stays cur(), so everything else
// (position, progress, saving the state, undo) keeps working on the folder. S.cmp.view tells whether the group is on the stage.
const CMP_CACHE = 50, CMP_CAP = 46;      // groups kept in the browser; height of a tile's caption (see .tcap in app.css)
const cmpActive = () => S.cmp.view ? S.cmp.items[S.cmp.active] || null : null;
function* cmpEveryCopy() {              // every record of a photo that may be shown somewhere: the group, cached groups, the folder, its context
  const m = S.cmp, f = S.folder;
  yield* m.items;
  for (const r of m.cache.values()) yield* r.images;
  if (f) { yield* f.images; if (f.ctx) { yield* f.ctx.before; yield* f.ctx.after; } }
}
// Set the rating of a photo everywhere it is shown. Progress is counted once: apply() runs on the folder's copy when there is one (it knows
// whether the photo matches the filters), otherwise on the group's.
function cmpSetRating(id, n, old) {
  const f = S.folder && S.folder.images.find(b => b.id === id);
  const x = f || S.cmp.items.find(b => b.id === id);
  if (x) apply(x, n, old);
  for (const y of cmpEveryCopy()) if (y.id === id) y.rating = n;
}
function cmpRate(n) {
  const m = S.cmp, x = cmpActive();
  if (!x || S.locked) return;
  const old = x.rating;
  if (old === n) { if (n != null) cmpLeave(true); return; }       // the same rating again: on to the next photo, like in the normal view
  cmpSetRating(x.id, n, old);
  S.undo.push({id: x.id, uid: x.uid, path: x.path, old, new: n});
  if (S.undo.length > 200) S.undo.shift();
  enqueue({id: x.id, uid: x.uid, path: x.path, rating: n, old});
  feedback(n);
  if (n == null) { cmpDraw(); return; }                           // removing: stay on the tile
  cmpAdvance(x);
}
function cmpAdvance(x) {               // tile x is done: the next tile that is still to do (wrapping around), else the next photo
  const m = S.cmp;
  m.done.add(x.id);
  const st = S.filters ? S.filters.status : 'unrated';
  for (let d = 1; d <= m.items.length; d++) {
    const k = (m.active + d) % m.items.length, y = m.items[k];
    if (!m.done.has(y.id) && statusOk(st, y.rating)) { m.active = k; cmpDraw(); return; }
  }
  cmpLeave(true);                                                  // nothing left to do in the group: its next one comes up by itself
}
function cmpUndo(u) {
  const m = S.cmp, k = m.items.findIndex(x => x.id === u.id), now = m.items[k].rating;
  cmpSetRating(u.id, u.old, now);
  enqueue({id: u.id, uid: u.uid, path: u.path, rating: u.old, old: u.new});
  m.done.delete(u.id); m.active = k; cmpDraw();
  toast(t('undone', {what: ratingText(u.old)}));
}
// The photo to work on after this group: the next one in the folder that is not part of it (else the next folder)
function cmpNextTarget() {
  const ids = new Set(S.cmp.items.map(x => x.id)), imgs = S.folder.images;
  for (let k = S.i + 1; k < imgs.length; k++) if (isTarget(imgs[k]) && !ids.has(imgs[k].id)) return k;
  return -1;
}
// After a finished group the photos (and folders) without similar ones are skipped: m.skip is {seen: paths of the folders already left}
async function cmpLeave(notify) {
  if (!S.folder) return;
  if (!S.cmp.skip) S.cmp.skip = {seen: new Set()};
  const k = cmpNextTarget();
  if (k >= 0) go(k); else await nextFolder(S.folder.path, false, notify);
}
function cmpMove(dir) {                  // arrow keys / swipe: the active tile (no wrap-around)
  const m = S.cmp, k = Math.max(0, Math.min(m.items.length - 1, m.active + dir));
  if (k !== m.active) { m.active = k; cmpDraw(); }
  return true;
}
function cmpToggle(force) {
  const m = S.cmp, on = force === undefined ? !m.on : !!force;
  if (on === m.on || S.locked) return;
  if (inTrash() && on) { toast(t('trash_view_only'), true, 3500); return; }
  const x = cmpActive();
  m.on = on; remember(CMP_KEY, on);
  m.ref = null; m.skip = null;            // a new start: the group is built (or taken from the cache) again
  const k = !on && x && S.folder ? S.folder.images.findIndex(b => b.id === x.id) : -1;
  if (k >= 0) go(k); else if (S.folder) render(); else cmpSync(null);      // leaving: the photo that was active is the current one
}
// Called by render(): show the group for photo c (true), or the normal view (false: mode off, or c is a video)
function cmpSync(c) {
  const m = S.cmp, on = m.on && !!c && !c.video && !inTrash();
  if (m.gen !== S.gen) { m.gen = S.gen; m.cache.clear(); m.ref = null; }      // accounts / selection / filters changed: groups may differ now
  $('btnCompare').classList.toggle('on', m.on); $('btnCompare').setAttribute('aria-pressed', String(m.on));
  $('stage').classList.toggle('cmp', on); $('cmp').hidden = !on;
  m.view = on;
  if (!on) { m.ref = null; m.skip = null; return false; }
  if (m.ref !== c.id) cmpOpen(c); else cmpDraw();
  return true;
}
async function fetchSimilar(c, path) {   // the answer is cached whatever happens to the view (a late answer must never be shown for another photo, see cmpOpen)
  const gen = S.gen;
  const r = await api('/api/similar?id=' + encodeURIComponent(c.id) + '&path=' + encodeURIComponent(path) + (c.uid ? '&u=' + encodeURIComponent(c.uid) : ''));
  if (S.queue.some(leaving)) r.images = r.images.filter(x => !queuedLeaving(x.id));
  if (gen === S.gen) {
    const cache = S.cmp.cache;
    cache.delete(r.ref); cache.set(r.ref, r);
    while (cache.size > CMP_CACHE) cache.delete(cache.keys().next().value);
  }
  return r;
}
function cmpOpen(c) {
  const m = S.cmp, ref = c.id, f = S.folder;
  m.ref = ref; m.done = new Set(); m.active = 0; m.failed = false;
  if (m.skip && m.skip.seen.has(f.path)) { m.skip = null; toast(t('cmp_skip_end'), false, 5000); }       // came round to a folder already passed: nothing similar anywhere
  const hit = m.cache.get(ref);
  if (hit) { cmpShow(hit); return; }
  m.loading = true; m.source = null; m.fallback = null;
  m.items = [Object.assign({}, c, {path: f.path, display: f.display, ref: true})];       // the reference alone while the group loads
  cmpDraw();
  fetchSimilar(c, f.path).then(r => {
    if (S.cmp.ref !== ref || !S.cmp.view) return;                                        // a late answer for a photo that is no longer shown
    cmpShow(r);
  }).catch(e => {
    if (S.cmp.ref !== ref) return;
    m.loading = false; m.failed = true; toast(t('cmp_failed', {msg: e.message}), true, 4000); cmpDraw();
  });
}
function cmpShow(r) {
  const m = S.cmp;
  if (m.skip && r.images.length < 2) {      // nothing similar to this photo: on to the next one (or folder) without stopping
    m.loading = false; m.items = r.images;
    const k = cmpNextTarget();
    if (k >= 0) go(k); else { m.skip.seen.add(S.folder.path); nextFolder(S.folder.path, false, false); }
    return;
  }
  m.skip = null;
  m.loading = false; m.items = r.images;
  for (const q of S.queue) for (const x of m.items) if (x.id === q.id) overlayItem(x, q);       // changes not saved yet beat what the server knew
  m.source = r.source; m.window = r.window; m.gap = r.gap; m.fallback = r.fallback;
  m.active = Math.max(0, m.items.findIndex(x => x.id === m.ref));
  cmpDraw();
  cmpPrefetch();
}
// The group of the photo that comes next is fetched in the background, so the tiles are there when the current group is finished
function cmpPrefetch() {
  const m = S.cmp;
  if (!S.folder || m.prefetching) return;
  const k = cmpNextTarget();
  if (k < 0) return;
  const b = S.folder.images[k];
  const warm = r => { if (r) r.images.forEach(x => { new Image().src = imageUrl(x.id, 'preview', x.uid); }); };
  if (m.cache.has(b.id)) return;
  m.prefetching = b.id;
  fetchSimilar(b, S.folder.path).then(warm).catch(() => {}).finally(() => { m.prefetching = null; });
}
function cmpHeadHtml() {
  const m = S.cmp, n = m.items.length;
  if (m.loading) return esc(t('cmp_loading'));
  let text = n < 2 ? t('cmp_none') : m.source === 'series' ? t('cmp_series', {n, s: m.gap}) : t('cmp_clip', {n, min: m.window});
  return '<span>' + esc(text) + '</span>' + (m.fallback === 'clip_unavailable' && !m.loading ? '<span class="hint">' + esc(t('cmp_fallback')) + '</span>' : '');
}
function cmpCaption(x) {
  const m = S.cmp, other = x.path !== S.folder.path;
  return '<span class="l1"><span class="tm">' + esc((x.date || '').slice(11, 19)) + '</span><span class="nm">' + esc(x.name) + '</span></span>' +
    '<span class="l2">' + (x.rating == null ? '<span class="unr">' + esc(t('unrated')) + '</span>' : '<span class="st">' + starsHtml(x.rating) + '</span>') +
    (x.fav ? '<span class="hf">♥</span>' : '') +
    (other ? '<span class="from">' + esc(lastPart(x.display)) + '</span>' : '') + qualityHtml(x, m.items) + '</span>';
}
function cmpDraw() {
  const m = S.cmp, grid = $('cmpGrid'), f = S.folder;
  if (!m.view || !f) return;
  for (const x of m.items) { const b = f.images.find(y => y.id === x.id); if (b) x.rating = b.rating; }      // the folder's copy is the freshest one
  $('cmpHead').innerHTML = cmpHeadHtml();
  const sig = m.items.map(x => x.id).join(',');
  if (sig !== m.sig || !grid.children.length) {          // another group: build the tiles (otherwise they are only updated, so no picture flickers)
    m.sig = sig;
    grid.innerHTML = m.items.map((x, k) => '<button type="button" class="tile" data-k="' + k + '"><span class="timg"><img alt="" draggable="false"></span>' +
      '<span class="tcap"></span></button>').join('');
    m.items.forEach((x, k) => {
      const tile = grid.children[k], box = tile.firstChild, img = box.firstChild;
      box.style.backgroundImage = 'url("' + imageUrl(x.id, 'thumbnail', x.uid) + '")';      // placeholder until the preview is there
      tile.style.setProperty('--ar', arOf(x) || 4 / 3);
      img.onload = () => {
        img.classList.add('ok'); box.style.backgroundImage = '';
        const before = S.arFix[x.id];
        checkAr(x, img.naturalWidth, img.naturalHeight);
        if (S.arFix[x.id] !== before) { tile.style.setProperty('--ar', arOf(x)); cmpLayout(); }
      };
      img.src = imageUrl(x.id, 'preview', x.uid);
      if (x.ref) {
        const mark = document.createElement('span');
        mark.className = 'rmark'; mark.title = t('cmp_ref'); mark.textContent = t('cmp_ref_label'); box.appendChild(mark);
      }
    });
  }
  m.items.forEach((x, k) => {
    const tile = grid.children[k];
    tile.classList.toggle('active', k === m.active);
    tile.setAttribute('aria-pressed', String(k === m.active));
    tile.title = x.name + (x.path !== f.path ? ' – ' + t('other_folder', {name: x.display}) : '');
    tile.lastChild.innerHTML = cmpCaption(x);
  });
  const a = m.items[m.active];
  document.querySelectorAll('.star').forEach(k => k.classList.toggle('active', !!a && a.rating === +k.dataset.r));
  trashButton(); favButton();
  cmpLayout();                                           // (also after switching between phone and desktop)
  if (grid.children[m.active]) grid.children[m.active].scrollIntoView({block: 'nearest', inline: magnetOn() ? 'center' : 'nearest'});
}
// Desktop: as many columns as give the biggest pictures. A picture is limited by the width of its cell and by the height of its cell minus the
// caption (times the average shape of the group); the best number of columns is tried out (phone and desktop alike).
function cmpLayout() {
  const m = S.cmp, g = $('cmpGrid'), n = m.items.length;
  if (!m.view || !n) return;
  const z = zoomF();
  const cs = getComputedStyle(g), gx = parseFloat(cs.columnGap) || 0, gy = parseFloat(cs.rowGap) || 0, W = g.clientWidth, H = g.clientHeight;
  const ar = m.items.reduce((a, x) => a + (arOf(x) || 4 / 3), 0) / n;
  let best = {size: -Infinity, cols: 1, rows: n};
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols);
    const size = Math.min((W - (cols - 1) * gx) / cols, ((H - (rows - 1) * gy) / rows - CMP_CAP) * ar);
    if (size > best.size + 0.5) best = {size, cols, rows};
  }
  // zoom: the best fit is the middle stage; zoomed in, fewer columns / rows are on the screen and the rest is reached by sliding sideways
  const cols = Math.min(n, Math.max(1, Math.round(best.cols / z))), rows = Math.max(1, Math.min(Math.ceil(n / cols), Math.round(best.rows / z)));
  g.style.setProperty('--cmp-cols', cols); g.style.setProperty('--cmp-rows', rows); g.classList.toggle('slide', cols * rows < n);
  magnetButton();
}
// Magnet (button above the grid): with the carousel, sliding shows the neighbours; on letting go the active tile glides back to the middle.
// "Letting go" = the finger / mouse button is up and the scrolling (momentum, wheel, trackpad) has come to rest.
const magnetOn = () => S.cmp.magnet && $('cmpGrid').classList.contains('slide');
function magnetButton() {
  const b = $('btnMagnet'), g = $('cmpGrid');
  b.classList.toggle('on', S.cmp.magnet); b.setAttribute('aria-pressed', String(S.cmp.magnet));
  b.disabled = !g.classList.contains('slide');                  // nothing to slide: everything fits on the screen
  g.classList.toggle('magnet', S.cmp.magnet);
}
let magnetHold = false, magnetTimer = null;
function magnetPull() {
  const g = $('cmpGrid'), tile = g.children[S.cmp.active];
  if (magnetHold || !S.cmp.view || !magnetOn() || !tile) return;
  const gr = g.getBoundingClientRect(), tr = tile.getBoundingClientRect();
  const dx = (tr.left + tr.width / 2) - (gr.left + gr.width / 2);
  if (Math.abs(dx) > 2) g.scrollTo({left: g.scrollLeft + dx, behavior: 'smooth'});
}
function magnetLater() { clearTimeout(magnetTimer); magnetTimer = setTimeout(magnetPull, 180); }
(() => {
  const g = $('cmpGrid'), hold = () => { magnetHold = true; clearTimeout(magnetTimer); }, release = () => { if (magnetHold) { magnetHold = false; magnetLater(); } };
  g.addEventListener('touchstart', hold, {passive: true});
  g.addEventListener('touchend', release, {passive: true}); g.addEventListener('touchcancel', release, {passive: true});
  g.addEventListener('mousedown', hold); addEventListener('mouseup', release);
  g.addEventListener('scroll', () => { if (!magnetHold) magnetLater(); }, {passive: true});
})();
$('btnMagnet').onclick = () => {
  const m = S.cmp; m.magnet = !m.magnet; remember(MAGNET_KEY, m.magnet);
  magnetButton(); if (m.magnet) magnetPull();
};
new ResizeObserver(() => { if (S.cmp.view) cmpLayout(); }).observe($('cmpGrid'));
$('cmpGrid').addEventListener('click', e => {
  const tile = e.target.closest('.tile');
  if (!tile || S.locked) return;
  S.cmp.active = +tile.dataset.k; cmpDraw();
});
// Zoom of the thumbnail grid: bigger = larger cells and fewer of them (desktop), fewer per side (phone). Live, no reload.
function setZoom(i, save = true) {
  S.zoomIdx = Math.min(ZOOMS.length - 1, Math.max(0, i));
  if (save) { try { localStorage.setItem('iqr_zoom', S.zoomIdx); } catch (e) { /* no storage */ } }
  $('btnZoomOut').disabled = S.zoomIdx <= 0; $('btnZoomIn').disabled = S.zoomIdx >= ZOOMS.length - 1;
  $('stage').style.setProperty('--pn', phoneN());
  applyLayout(curAr());
  if (S.cmp.view) cmpLayout(); else if (S.folder) sides();
}
$('btnZoomIn').onclick = () => setZoom(S.zoomIdx + 1);
$('btnZoomOut').onclick = () => setZoom(S.zoomIdx - 1);
let z0 = 3; try { z0 = parseInt(localStorage.getItem('iqr_zoom'), 10); } catch (e) { /* no storage */ }
setZoom(Number.isInteger(z0) ? z0 : 3, false);
$('btnCompare').onclick = () => cmpToggle();
$('btnCompare').classList.toggle('on', S.cmp.on); $('btnCompare').setAttribute('aria-pressed', String(S.cmp.on));

// ---------------------------------------------------------------- saving in the background (one queue, strictly in order)
let running = false, retryTimer = null, inflight = null;
function enqueue(q) { S.queue.push(q); remember(QUEUE_KEY, S.queue); syncUpdate(); pump(); }
function send(q) {
  if (q.op === 'restore') return post('/api/restore', {id: q.id, uid: q.uid, path: q.path, from_trash: true});
  if (q.op === 'trash') return post('/api/trash', {id: q.id, uid: q.uid, path: q.path});
  if (q.op === 'fav') return post('/api/favorite', {id: q.id, uid: q.uid, path: q.path, favorite: q.favorite});
  return post('/api/rate', {id: q.id, uid: q.uid, path: q.path, rating: q.rating, old: q.old});
}
async function pump() {
  if (running) return;
  running = true; clearTimeout(retryTimer);
  try {
    while (S.queue.length) {
      const q = S.queue[0];
      inflight = q;
      try {
        const r = await send(q);
        S.queue.shift(); remember(QUEUE_KEY, S.queue);
        if (q.op === 'restore') setProgress(r);
        else if (q.op === 'trash') {
          setProgress(r);
          const u = S.undo.find(z => z.trash && z.id === q.id && !z.uid); if (u && r.uid) u.uid = r.uid;
        } else if (!q.op && r.today != null) { if (r.total != null || r.matching != null) setProgress(r); else S.progress.today = r.today; }
        S.error = null; showBanner(); renderProgress();
      } catch (e) {
        if (e.code === 'trash_gone') {                   // Immich does not know the photo any more: nothing to repeat, it is off the list
          S.queue.shift(); remember(QUEUE_KEY, S.queue);
          S.error = null; showBanner(); toast(e.message, true, 6000);
          continue;
        }
        S.error = {text: e.message, code: e.code};
        showBanner();
        if (['offline', 'network', 'immich_502', 'immich_503', 'immich_500'].includes(e.code)) retryTimer = setTimeout(pump, 15000);
        break;
      }
    }
  } finally { running = false; inflight = null; }
}
// Wait until everything is saved (or saving failed / the time is up)
async function drain(ms) {
  const end = Date.now() + ms;
  while (S.queue.length && !S.error && Date.now() < end) await sleep(80);
}
// Status icon in the header while something is not saved yet (shown after half a second, so a quick connection shows nothing)
let syncTimer = null;
function syncUpdate() {
  const el = $('sync'), n = S.queue.length;
  if (!n) { clearTimeout(syncTimer); syncTimer = null; el.hidden = true; return; }
  $('syncN').textContent = n > 1 ? n : '';
  const tip = t(S.error ? 'sync_failed' : 'sync_tip', {n});
  el.title = tip; el.setAttribute('aria-label', tip);
  el.classList.toggle('err', !!S.error);
  if (S.error) { clearTimeout(syncTimer); syncTimer = null; el.hidden = false; return; }
  if (!el.hidden || syncTimer) return;
  syncTimer = setTimeout(() => { syncTimer = null; if (S.queue.length) el.hidden = false; }, 500);
}
function showBanner() {
  const b = $('banner');
  syncUpdate();
  if (!S.error) { b.hidden = true; return; }
  b.hidden = false;
  $('bannerText').textContent = t('save_failed', {n: S.queue.length, msg: S.error.text});
}
$('btnRetry').onclick = () => pump();
$('btnDiscard').onclick = () => {
  const q = S.queue.shift(); remember(QUEUE_KEY, S.queue);
  if (q && q.op === 'trash') {                    // Immich never got it: the photo is still there, show it again
    S.undo = S.undo.filter(z => !(z.trash && z.id === q.id));
    S.cmp.cache.clear(); S.cmp.ref = null; S.ahead = null;
    loadFolder(q.path, q.id, true).catch(() => {});
  } else if (q && q.op === 'restore') {            // Immich never got it: the photo is still in the trash, show it again
    loadFolder(q.path, q.id, true).catch(() => {});
  } else if (q && q.op === 'fav') { favEverywhere(q.id, !!q.old); if (S.cmp.view) cmpDraw(); else render(); }
  else if (q && S.folder && S.folder.path === q.path) { const x = S.folder.images.find(b => b.id === q.id); if (x) apply(x, q.old, x.rating); render(); }
  S.error = null; showBanner(); pump();
};
addEventListener('beforeunload', e => { if (S.queue.length) { e.preventDefault(); e.returnValue = ''; } });

// ---------------------------------------------------------------- folder list / search
async function loadList() { if (!S.list) S.list = (await api('/api/folders')).folders; return S.list; }
let selIdx = 0, matches = [];
async function openFinder() {
  $('finder').className = 'show'; $('search').value = ''; $('results').innerHTML = '<li class="hint">' + esc(t('loading_folders')) + '</li>';
  $('search').focus();
  try { await loadList(); } catch (e) { $('results').innerHTML = '<li class="hint">' + esc(t('error_msg', {msg: e.message})) + '</li>'; return; }
  filter();
}
function closeFinder() { $('finder').className = ''; $('search').blur(); }
function filter() {
  if (!S.list) return;
  const words = $('search').value.toLowerCase().split(/\s+/).filter(Boolean);
  matches = S.list.filter(o => { const a = o.display.toLowerCase(); return words.every(x => a.includes(x)); });
  selIdx = 0; drawList();
}
function drawList() {
  const shown = matches.slice(0, 300);
  $('results').innerHTML = shown.map((o, k) => '<li data-k="' + k + '" class="' + (k === selIdx ? 'sel' : '') + '">' +
    (o.n != null ? '<span class="cnt">' + num(o.n) + '</span>' : '') + pathHtml(o.display) + '</li>').join('') +
    (matches.length > 300 ? '<li class="hint">' + esc(t('more_folders', {n: matches.length - 300})) + '</li>' : '') +
    (!matches.length ? '<li class="hint">' + esc(t('no_folder')) + '</li>' : '');
  const s = $('results').querySelector('.sel'); if (s) s.scrollIntoView({block: 'nearest'});
}
async function jump(o) {
  closeFinder(); S.locked = true;
  try { await loadFolder(o.path, 'open'); if (S.folder.first_open == null) toast(filterActive() ? t('f_nothing_left') : t('folder_all_rated')); }
  catch (e) { fatal(t('folder_load_failed', {msg: e.message}), () => jump(o)); }
  finally { S.locked = false; }
}
$('search').addEventListener('input', filter);
$('search').addEventListener('keydown', e => {
  if (e.key === 'ArrowDown') { selIdx = Math.min(selIdx + 1, Math.min(matches.length, 300) - 1); drawList(); e.preventDefault(); }
  else if (e.key === 'ArrowUp') { selIdx = Math.max(selIdx - 1, 0); drawList(); e.preventDefault(); }
  else if (e.key === 'Enter') { if (matches[selIdx]) jump(matches[selIdx]); e.preventDefault(); }
});
$('results').addEventListener('click', e => { const li = e.target.closest('li[data-k]'); if (li) jump(matches[+li.dataset.k]); });
$('finder').addEventListener('mousedown', e => { if (e.target === $('finder')) closeFinder(); });
$('btnFolders').onclick = openFinder;

// ---------------------------------------------------------------- users (Immich users = owners of the photos)
const menuOpen = () => !$('usersMenu').hidden;
function usersLabel() {
  const names = S.users.filter(p => p.selected).map(p => p.name);
  return names.length > 3 ? t('users_n', {n: names.length}) : t('users_label', {names: names.join(', ')});
}
function renderUsers() {
  $('btnUsers').hidden = S.users.length < 2;       // a single user needs no selection
  $('usersLbl').textContent = S.users.length ? usersLabel() : t('users_btn');
  $('btnUsers').title = t('users_title') + ': ' + S.users.filter(p => p.selected).map(p => p.name).join(', ');
  if (S.filters) renderFilterState();
  $('usersMenu').innerHTML = S.users.map(p =>
    '<div class="urow"><label><input type="checkbox" data-id="' + esc(p.id) + '"' + (p.selected ? ' checked' : '') + '><span>' + esc(p.name) + '</span></label>' +
    (S.users.length > 1 ? '<button type="button" class="rm" data-rm="' + esc(p.id) + '" title="' + esc(t('account_remove', {name: p.name})) +
      '" aria-label="' + esc(t('account_remove', {name: p.name})) + '"><svg class="ico"><use href="#i-clear"/></svg></button>' : '') + '</div>').join('') +
    '<div class="hint">' + esc(t('users_hint')) + '</div>';
}
function openUsers() {
  if (!S.users.length) return;
  closeMenu();
  $('usersMenu').hidden = false; $('btnUsers').setAttribute('aria-expanded', 'true');
  const k = $('usersMenu').querySelector('input'); if (k) k.focus();
}
let selectionTimer = null;
function closeUsers() {
  if (!menuOpen()) return;
  $('usersMenu').hidden = true; $('btnUsers').setAttribute('aria-expanded', 'false');
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  if (selectionTimer) { clearTimeout(selectionTimer); selectionTimer = null; applySelection(); }
}
$('btnUsers').onclick = () => { if (menuOpen()) closeUsers(); else openUsers(); };
$('usersMenu').addEventListener('change', e => {
  const boxes = [...$('usersMenu').querySelectorAll('input[type=checkbox]')];
  if (!boxes.some(b => b.checked)) { e.target.checked = true; toast(t('users_min')); return; }
  for (const p of S.users) p.selected = boxes.find(b => b.dataset.id === p.id).checked;
  $('usersLbl').textContent = usersLabel();
  $('btnUsers').title = t('users_title') + ': ' + S.users.filter(p => p.selected).map(p => p.name).join(', ');
  clearTimeout(selectionTimer); selectionTimer = setTimeout(() => { selectionTimer = null; applySelection(); }, 700);   // let several boxes be ticked
});
$('usersMenu').addEventListener('click', async e => {
  const b = e.target.closest('button[data-rm]');
  if (!b) return;
  const u = S.users.find(x => x.id === b.dataset.rm);
  try {
    const r = await post('/api/accounts/remove', {id: b.dataset.rm});
    closeUsers();
    toast(t('account_removed', {name: u ? u.name : ''}));
    await accountsChanged(r);
  } catch (err) { toast(err.message, true, 4000); }
});
// A click outside only closes the dropdown and triggers nothing else (e.g. no rating)
document.addEventListener('click', e => {
  if (menuOpen() && !e.target.closest('.users')) { e.stopPropagation(); e.preventDefault(); closeUsers(); }
}, true);
async function loadUsers() {
  const r = await api('/api/users');
  S.users = r.users; S.applied = r.users.filter(p => p.selected).map(p => p.id).join(',');
  renderUsers();
}
// After an account was added or removed: reload everything that depends on the accounts and go to the first open photo.
async function accountsChanged(r) {
  for (let n = 0; S.locked && n < 600; n++) await sleep(100);
  S.locked = true; S.gen++;
  try {
    S.users = r.users; S.applied = r.users.filter(p => p.selected).map(p => p.id).join(',');
    S.list = null; S.ahead = null;
    for (const k of Object.keys(optionCache)) delete optionCache[k];
    renderUsers();
    await loadFilters();
    refreshProgress();
  } catch (e) { toast(e.message, true, 4000); }
  S.locked = false;
  await nextFolder('', true, false);
}
async function applySelection() {
  const ids = S.users.filter(p => p.selected).map(p => p.id);
  if (ids.join(',') === S.applied) return;
  for (let n = 0; S.locked && n < 600; n++) await sleep(100);   // wait for a running folder switch
  S.locked = true; S.gen++;
  try {
    const r = await post('/api/users', {ids});
    S.users = r.users; S.applied = r.users.filter(p => p.selected).map(p => p.id).join(',');
    S.list = null; S.ahead = null;
    renderUsers();
    refreshProgress();
  } catch (e) {
    S.locked = false;
    toast(t('users_save_failed', {msg: e.message}), true, 4000);
    try { await loadUsers(); } catch (e2) { /* ignore */ }
    return;
  }
  S.locked = false;
  await nextFolder('', true, false);       // to the first unrated image of the new selection
}

// ---------------------------------------------------------------- filters
const filterOpen = () => $('filter').classList.contains('show');
const clone = o => JSON.parse(JSON.stringify(o));
const optionCache = {};
const PICK = {people: [], albums: [], tags: []};     // choices per list: [{id, name, u, n}]
const PICK_UNAVAILABLE = {};
let chipList = [];

async function loadFilters() {
  const r = await api('/api/filters');
  S.filters = r.filters; S.defaults = r.defaults; S.caps = r.caps;
  trashButton();
  $('btnFilter').hidden = false;          // the folder exclusions work without Immich's search too
  renderFilterState();
}
function chips(f) {
  const d = S.defaults, out = [];
  const add = (label, reset) => out.push({label, reset});
  if (f.trash) {                                     // the trash view: the other criteria rest, so they show no chips
    add(t('chip_trash'), c => { c.trash = false; });
    if (S.users.length > 1 && S.users.some(u => !u.selected))
      out.push({owner: true, label: t('chip_owner', {names: S.users.filter(u => u.selected).map(u => u.name).join(', ')}), reset: () => {}});
    return out;
  }
  if (f.media === 'video') add(t('chip_video'), c => { c.media = d.media; });
  if (f.media === 'both') add(t('chip_both'), c => { c.media = d.media; });
  if (f.status === 'all') add(t('chip_all'), c => { c.status = d.status; });
  else if (f.status !== 'unrated') add(statusLabel(f.status), c => { c.status = d.status; });
  if (f.size_min != null && f.size_max != null) add(t('chip_size_range', {a: num(f.size_min), b: num(f.size_max)}), c => { c.size_min = c.size_max = null; });
  else if (f.size_min != null) add(t('chip_size_min', {v: num(f.size_min)}), c => { c.size_min = null; });
  else if (f.size_max != null) add(t('chip_size_max', {v: num(f.size_max)}), c => { c.size_max = null; });
  if (f.date_from && f.date_to) add(t('chip_date_range', {a: f.date_from, b: f.date_to}), c => { c.date_from = c.date_to = ''; });
  else if (f.date_from) add(t('chip_date_from', {a: f.date_from}), c => { c.date_from = ''; });
  else if (f.date_to) add(t('chip_date_to', {b: f.date_to}), c => { c.date_to = ''; });
  if (f.make || f.model) add([f.make, f.model].filter(Boolean).join(' '), c => { c.make = c.model = ''; });
  if (f.country || f.city) add([f.country, f.city].filter(Boolean).join(', '), c => { c.country = c.city = ''; });
  for (const k of ['people', 'albums', 'tags'])
    for (const it of f[k]) add(it.name || '?', c => { c[k] = c[k].filter(x => x.id !== it.id); });
  if (f.favorite) add(t('chip_fav'), c => { c.favorite = false; });
  if (S.users.length > 1 && S.users.some(u => !u.selected))        // the owners are the selected accounts (the same choice as the users menu)
    out.push({owner: true, label: t('chip_owner', {names: S.users.filter(u => u.selected).map(u => u.name).join(', ')}), reset: () => {}});
  if (f.name) add(t('chip_name', {s: f.name}), c => { c.name = ''; });
  for (const p of f.exclude || []) out.push({exclude: true, label: t('chip_exclude', {s: p}), reset: c => { c.exclude = c.exclude.filter(x => x !== p); }});
  return out;
}
function renderFilterState() {
  chipList = S.filters ? chips(S.filters) : [];
  $('filterCount').hidden = !chipList.length; $('filterCount').textContent = chipList.length;
  $('btnFilter').classList.toggle('on', chipList.length > 0);
  $('btnFilter').title = t('filter_title') + (chipList.length ? ' (' + chipList.length + ')' : '');
  $('chips').hidden = !chipList.length;
  $('chips').innerHTML = chipList.map((c, k) => '<span class="chip"><span>' + esc(c.label) + '</span><button type="button" class="x" data-k="' + k +
    '" title="' + esc(t('f_remove')) + '" aria-label="' + esc(t('f_remove')) + '">&times;</button></span>').join('') +
    (chipList.filter(c => !c.exclude).length && chipList.length > 1 ? '<button type="button" class="chips-reset" id="chipsReset">' + esc(t('f_reset')) + '</button>' : '');
}
$('chips').addEventListener('click', e => {
  if (S.locked) return;
  const x = e.target.closest('.x[data-k]'), all = e.target.closest('#chipsReset');
  if (!x && !all) return;
  const owner = all ? S.users.some(u => !u.selected) : chipList[+x.dataset.k].owner;
  if (owner) for (const u of S.users) u.selected = true;
  (async () => {
    if (owner) await applySelection();
    if (all) applyFilters(keepExcludes(S.filters), owner);
    else if (owner) { renderFilterState(); }
    else { const c = clone(S.filters); chipList[+x.dataset.k].reset(c); applyFilters(c); }
  })();
});
// "reset" clears the filters but keeps the folder exclusions: they are standing rules, removed one by one with their x
function keepExcludes(f) { const d = clone(S.defaults); d.exclude = (f && f.exclude) ? f.exclude.slice() : []; return d; }
function drawExcludes() {
  $('fExcludeList').innerHTML = (S.draft.exclude || []).map((p, k) => '<span class="chip"><span>' + esc(p) + '</span><button type="button" class="x" data-k="' + k +
    '" title="' + esc(t('f_remove')) + '" aria-label="' + esc(t('f_remove')) + '">&times;</button></span>').join('');
}
function addExclude() {
  const v = $('fExclude').value.trim();
  if (!v) return;
  const list = S.draft.exclude || (S.draft.exclude = []);
  if (!list.some(x => x.toLowerCase() === v.toLowerCase())) list.push(v);
  $('fExclude').value = ''; drawExcludes(); scheduleCount();
}
function busy(on) { $('busyText').textContent = on ? t('f_loading') : ''; $('busy').classList.toggle('show', on); }
async function applyFilters(f, refresh) {
  for (let n = 0; S.locked && n < 600; n++) await sleep(100);
  S.locked = true; busy(true);
  if (!!f.trash !== inTrash()) await drain(15000);       // switching the trash view: what is still on its way (trash, restore) must be in the protocol first
  let r;
  try { r = await post('/api/filters', {filters: f, refresh: !!refresh}); }
  catch (e) { busy(false); S.locked = false; toast(t('f_failed', {msg: e.message}), true, 5000); return false; }
  S.filters = r.filters; S.caps = r.caps;
  trashButton();
  S.list = null; S.ahead = null; S.gen++;
  busy(false); closeFilter(); renderFilterState(); S.locked = false;
  refreshProgress();
  if (r.truncated) toast(t('f_truncated'), true, 4000);
  await nextFolder(inTrash() ? '' : S.folder ? S.folder.path : '', true, false);       // the trash view opens at the photo that went there last
  return true;
}

async function options(kind, extra) {
  const key = [kind, extra || '', S.applied].join('|');
  if (!optionCache[key]) {
    const q = kind === 'models' ? '&make=' + encodeURIComponent(extra || '') : kind === 'cities' ? '&country=' + encodeURIComponent(extra || '') : '';
    optionCache[key] = api('/api/options?kind=' + kind + q).catch(e => { delete optionCache[key]; throw e; });
  }
  return optionCache[key];
}
function fillList(id, kind, extra) {
  return options(kind, extra).then(r => { $(id).innerHTML = (r.items || []).map(x => '<option value="' + esc(x) + '">').join(''); }).catch(() => {});
}
function fillPanel() {
  const D = S.draft;
  document.querySelectorAll('input[name=fmedia]').forEach(r => { r.checked = r.value === D.media; });
  drawStatus();
  $('fSizeMin').value = D.size_min == null ? '' : D.size_min; $('fSizeMax').value = D.size_max == null ? '' : D.size_max;
  $('fDateFrom').value = D.date_from; $('fDateTo').value = D.date_to;
  $('fMake').value = D.make; $('fModel').value = D.model; $('fCountry').value = D.country; $('fCity').value = D.city;
  $('fName').value = D.name; $('fFavorite').checked = D.favorite;
  $('fTrash').checked = !!D.trash; $('filterBody').classList.toggle('trash-on', !!D.trash);
  $('fExclude').value = ''; drawExcludes();
  for (const k of ['people', 'albums', 'tags']) drawPicker(k);
  $('fsOwners').hidden = S.users.length < 2;
  $('fOwners').innerHTML = S.users.map(u => '<label class="check"><input type="checkbox" data-id="' + esc(u.id) + '"' + (u.selected ? ' checked' : '') +
    '><span>' + esc(u.name) + '</span></label>').join('');
}
function userName(id) { const u = S.users.find(x => x.id === id); return u ? u.name : ''; }
function drawPicker(kind) {
  const box = document.querySelector('.pick[data-kind="' + kind + '"]'), chosen = S.draft[kind], ids = new Set(chosen.map(x => x.id));
  box.querySelector('.chosen').innerHTML = chosen.map(x => '<span class="chip"><span>' + esc(x.name || '?') + '</span><button type="button" class="x" data-id="' +
    esc(x.id) + '" title="' + esc(t('f_remove')) + '">&times;</button></span>').join('');
  const q = box.querySelector('.psearch').value.trim().toLowerCase();
  const several = S.users.filter(u => u.selected).length > 1;
  const list = PICK[kind].filter(x => !q || x.name.toLowerCase().includes(q));
  box.querySelector('.plist').innerHTML = PICK_UNAVAILABLE[kind] ? '<li class="hint">' + esc(t('f_list_unavailable')) + '</li>'
    : list.slice(0, 200).map(x => '<li data-id="' + esc(x.id) + '"' + (ids.has(x.id) ? ' class="on"' : '') + '><span>' + (ids.has(x.id) ? '\u2713 ' : '') + esc(x.name) +
      (several && x.u.length === 1 ? ' <span class="sub">(' + esc(userName(x.u[0])) + ')</span>' : '') + '</span>' +
      (x.n != null ? '<span class="sub">' + num(x.n) + '</span>' : '') + '</li>').join('') +
      (!list.length ? '<li class="hint">' + esc(t('f_pick_none')) + '</li>' : '');
}
async function openFilter() {
  if (filterOpen()) return;
  S.draft = clone(S.filters);
  $('fUnavailable').hidden = S.caps.search;                  // without Immich's search only the folder exclusions are offered
  document.querySelectorAll('#filterBody .sec').forEach(s => { s.hidden = !S.caps.search && s.id !== 'secExclude'; });
  fillPanel();
  const D = S.draft, d0 = S.defaults, changed = keys => keys.some(k => JSON.stringify(D[k]) !== JSON.stringify(d0[k]));
  if (changed(['make', 'model', 'country', 'city'])) $('secCamera').open = true;          // show sections that hold an active criterion
  if (changed(['people', 'albums', 'tags'])) $('secContent').open = true;
  if (changed(['name', 'favorite'])) $('secMore').open = true;
  $('filter').classList.add('show'); document.body.classList.add('filter-open');
  $('fClose').focus({preventScroll: true});
  $('fCount').textContent = t('f_counting'); runCount();
  const jobs = [fillList('dlMakes', 'makes'), fillList('dlCountries', 'countries'), fillList('dlModels', 'models', S.draft.make), fillList('dlCities', 'cities', S.draft.country)];
  for (const k of ['people', 'albums', 'tags']) {
    jobs.push(options(k).then(r => { PICK[k] = r.items || []; PICK_UNAVAILABLE[k] = !!r.unavailable; drawPicker(k); }).catch(() => {}));
  }
  await Promise.all(jobs);
}
function closeFilter() {
  $('filter').classList.remove('show'); document.body.classList.remove('filter-open'); countSeq++; clearTimeout(countTimer);
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
}
// Live number of hits for the criteria in the panel (not applied yet)
let countTimer = null, countSeq = 0;
function scheduleCount() {
  if (!filterOpen() || !S.draft) return;
  clearTimeout(countTimer); countSeq++;
  $('fCount').textContent = t('f_counting');
  countTimer = setTimeout(runCount, 350);
}
async function runCount() {
  if (!S.draft) return;
  const seq = ++countSeq;
  try {
    const r = await post('/api/count', {filters: S.draft});
    if (seq !== countSeq || !filterOpen()) return;
    $('fCount').innerHTML = r.hits === 1 ? esc(t('f_count_one', {n: 1})) : t('f_count', {n: '<b>' + num(r.hits) + '</b>'});
  } catch (e) { if (seq === countSeq) $('fCount').textContent = t('f_count_failed'); }
}
// Rating choice: a dropdown with "only unrated" (default), "all" and the revision - any combination of 1-5 stars / rejected
function statusLabel(status) {
  if (status === 'unrated') return t('f_st_unrated');
  if (status === 'all') return t('f_st_all');
  const set = ratedSet(status), stars = set.filter(x => x !== 'rejected');
  const parts = [];
  if (stars.length) parts.push(stars.length === 1 ? t(stars[0] === '1' ? 'chip_star' : 'chip_stars', {n: stars[0]}) : t('chip_stars', {n: stars.join(', ')}));
  if (set.includes('rejected')) parts.push(t('chip_rejected'));
  return t('f_st_revision', {what: parts.join(' + ')});
}
function drawStatus() {
  const st = S.draft ? S.draft.status : 'unrated', set = ratedSet(st);
  $('fStatusText').textContent = statusLabel(st);
  $('fStatusMenu').querySelectorAll('input').forEach(i => {
    i.checked = i.value === 'unrated' || i.value === 'all' ? i.value === st : set.includes(i.value);
  });
}
function closeStatusMenu() { const dd = $('fStatusDd'); if (dd.open) { dd.open = false; return true; } return false; }
(() => {
  const D = () => S.draft;
  const row = (v, label) => '<label class="ddrow"><input type="checkbox" value="' + v + '"><span>' + label + '</span></label>';
  const star = '<svg class="ico st" aria-hidden="true"><use href="#i-star"/></svg>';
  $('fStatusMenu').innerHTML = row('unrated', esc(t('f_st_unrated'))) + row('all', esc(t('f_st_all'))) +
    '<div class="ddhead">' + esc(t('f_st_revision_head')) + '</div>' +
    ['1', '2', '3', '4', '5'].map(v => row(v, '<span class="stars">' + star.repeat(+v) + '</span>' + esc(t(v === '1' ? 'f_st_one' : 'f_st_n', {n: v})))).join('') +
    row('rejected', esc(t('f_st_rejected')));
  $('fStatusMenu').addEventListener('change', e => {
    const v = e.target.value;
    if (v === 'unrated' || v === 'all') D().status = v;                                    // the two classic choices stand alone
    else {
      const set = new Set(ratedSet(D().status));
      if (e.target.checked) set.add(v); else set.delete(v);
      D().status = set.size ? RATED.filter(x => set.has(x)).join(',') : 'unrated';         // nothing ticked: back to the default
    }
    drawStatus();                                                                          // the panel's change listener counts anew
  });
  document.addEventListener('click', e => { if (!e.target.closest('#fStatusDd')) closeStatusMenu(); });
  const numOrNull = v => (v === '' || isNaN(+v)) ? null : +v;
  document.querySelectorAll('input[name=fmedia]').forEach(r => r.addEventListener('change', () => { if (r.checked) D().media = r.value; }));
  $('fSizeMin').addEventListener('input', () => { D().size_min = numOrNull($('fSizeMin').value); });
  $('fSizeMax').addEventListener('input', () => { D().size_max = numOrNull($('fSizeMax').value); });
  document.querySelectorAll('.quick [data-q]').forEach(b => b.addEventListener('click', () => {
    const q = b.dataset.q;
    D().size_min = q === 'gt10' ? 10 : q === 'gt100' ? 100 : null;
    D().size_max = q === 'lt1' ? 1 : null;
    $('fSizeMin').value = D().size_min == null ? '' : D().size_min; $('fSizeMax').value = D().size_max == null ? '' : D().size_max;
  }));
  $('fDateFrom').addEventListener('input', () => { D().date_from = $('fDateFrom').value; });
  $('fDateTo').addEventListener('input', () => { D().date_to = $('fDateTo').value; });
  $('fMake').addEventListener('input', () => { D().make = $('fMake').value; D().model = ''; $('fModel').value = ''; fillList('dlModels', 'models', D().make); });
  $('fModel').addEventListener('input', () => { D().model = $('fModel').value; });
  $('fCountry').addEventListener('input', () => { D().country = $('fCountry').value; D().city = ''; $('fCity').value = ''; fillList('dlCities', 'cities', D().country); });
  $('fCity').addEventListener('input', () => { D().city = $('fCity').value; });
  $('fName').addEventListener('input', () => { D().name = $('fName').value.trim(); });
  $('fFavorite').addEventListener('change', () => { D().favorite = $('fFavorite').checked; });
  $('fTrash').addEventListener('change', () => { D().trash = $('fTrash').checked; $('filterBody').classList.toggle('trash-on', D().trash); });
  $('fExcludeAdd').addEventListener('click', addExclude);
  $('fExclude').addEventListener('keydown', e => { if (e.key === 'Enter') { addExclude(); e.preventDefault(); } });
  $('fExcludeList').addEventListener('click', e => {
    const x = e.target.closest('.x[data-k]');
    if (x) { D().exclude.splice(+x.dataset.k, 1); drawExcludes(); scheduleCount(); }
  });
  document.querySelectorAll('.pick').forEach(box => {
    const kind = box.dataset.kind;
    box.querySelector('.psearch').addEventListener('input', () => drawPicker(kind));
    box.querySelector('.plist').addEventListener('mousedown', e => e.preventDefault());       // keep the search field focused (the list stays open)
    box.querySelector('.psearch').addEventListener('keydown', e => {
      if (e.key === 'Enter') { const li = box.querySelector('.plist li[data-id]'); if (li) li.click(); e.preventDefault(); }
    });
    box.addEventListener('click', e => {
      const x = e.target.closest('.chosen .x'), li = e.target.closest('.plist li[data-id]');
      if (x) D()[kind] = D()[kind].filter(i => i.id !== x.dataset.id);
      else if (li) {
        const id = li.dataset.id, have = D()[kind].some(i => i.id === id);
        if (have) D()[kind] = D()[kind].filter(i => i.id !== id);
        else { const it = PICK[kind].find(i => i.id === id); if (it) D()[kind].push({id: it.id, name: it.name, u: it.u}); }
      } else return;
      drawPicker(kind);
    });
  });
  $('fApply').onclick = async () => {
    addExclude();                                                // a typed rule counts even without a click on "Add"
    const boxes = [...$('fOwners').querySelectorAll('input')];
    let owners = false;
    if (boxes.length) {                                          // the owners (= selected accounts) are applied first, the other criteria then
      if (!boxes.some(b => b.checked)) { toast(t('users_min')); return; }
      for (const u of S.users) u.selected = boxes.find(b => b.dataset.id === u.id).checked;
      const before = S.applied;
      await applySelection();
      owners = S.applied !== before;
    }
    applyFilters(S.draft, owners || JSON.stringify(S.draft) === JSON.stringify(S.filters));
  };
  $('fReset').onclick = () => { S.draft = keepExcludes(S.draft); fillPanel(); fillList('dlModels', 'models', ''); fillList('dlCities', 'cities', ''); scheduleCount(); };
  $('fClose').onclick = closeFilter;
  $('btnFilter').onclick = openFilter;
  $('scrim').addEventListener('mousedown', closeFilter);
  for (const ev of ['input', 'change']) $('filter').addEventListener(ev, e => { if (e.target.closest('#filterBody')) scheduleCount(); });
  $('filter').addEventListener('click', e => { if (e.target.closest('.pill, .plist li, .chosen .x')) scheduleCount(); });
})();

// ---------------------------------------------------------------- menu, shortcut help, theme
const mainMenuOpen = () => !$('mainMenu').hidden;
const helpOpen = () => $('help').classList.contains('show');
// "Add another account": the same instructions as on the login page; the key goes to the server, never into the page
const addOpen = () => $('addAcct').classList.contains('show');
function openAdd() {
  closeMenu(); closeUsers();
  $('addMsg').textContent = ''; $('addKey').value = '';
  $('addAcct').classList.add('show'); $('addKey').focus();
}
function closeAdd() { $('addAcct').classList.remove('show'); $('addKey').value = ''; if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }
renderKeyHelp($('addHowto'));
setupKeyField($('addKey'), $('addToggle'), $('addDemo'));
setupQrScan($('addKey'), $('addScan'), $('addMsg'));
$('btnAddAccount').onclick = openAdd;
$('addClose').onclick = closeAdd;
$('addAcct').addEventListener('mousedown', e => { if (e.target === $('addAcct')) closeAdd(); });
$('addForm').addEventListener('submit', async ev => {
  ev.preventDefault();
  const key = $('addKey').value.trim();
  if (!key) { $('addMsg').textContent = t('login_empty'); return; }
  const btn = ev.target.querySelector('button[type=submit]');
  btn.disabled = true; $('addMsg').textContent = '';
  try {
    const r = await fetch(BASE + '/api/accounts', {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-With': 'immich-quick-rate'}, body: JSON.stringify({key, narrow: $('addNarrow').checked}),
    });
    let j = {};
    try { j = await r.json(); } catch (e) { /* ignore */ }
    if (r.status === 401 && j.code === 'unauthorized') { location.href = BASE + '/login'; return; }
    if (!r.ok) { $('addMsg').textContent = keyErrorText(r.status, j); $('addKey').select(); btn.disabled = false; return; }
    closeAdd();
    const added = j.users.find(u => u.id === j.added);
    toast(t('account_added', {name: added ? added.name : ''}) + (j.narrowed === 'ok' ? ' · ' + t('key_narrowed') : ''), j.narrowed === 'failed', j.narrowed ? 4500 : 0);
    if (j.narrowed === 'failed') toast(t('key_narrow_failed'), true, 7000);
    await accountsChanged(j);
  } catch (e) { $('addMsg').textContent = t('login_failed', {msg: e.message}); }
  btn.disabled = false;
});
function syncTheme() {
  const pref = document.documentElement.getAttribute('data-pref') || 'auto';
  document.querySelectorAll('[data-set-theme]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.setTheme === pref)));
}
function openMenu() {
  closeUsers(); syncTheme();
  $('mainMenu').hidden = false; $('btnMenu').setAttribute('aria-expanded', 'true');
}
function closeMenu() {
  if (!mainMenuOpen()) return;
  $('mainMenu').hidden = true; $('btnMenu').setAttribute('aria-expanded', 'false');
}
function openHelp() { closeMenu(); closeUsers(); $('help').classList.add('show'); $('helpClose').focus(); }
function closeHelp() { $('help').classList.remove('show'); if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }
$('btnMenu').onclick = () => { if (mainMenuOpen()) closeMenu(); else openMenu(); };
$('btnHelp').onclick = openHelp;
$('helpClose').onclick = closeHelp;
$('help').addEventListener('mousedown', e => { if (e.target === $('help')) closeHelp(); });
document.querySelectorAll('[data-set-theme]').forEach(b => b.addEventListener('click', () => { window.setTheme(b.dataset.setTheme); syncTheme(); }));
document.querySelectorAll('[data-min-star]').forEach(b => b.addEventListener('click', () => setMinStar(+b.dataset.minStar, true)));
document.querySelectorAll('[data-fav-five]').forEach(b => b.addEventListener('click', () => setFavFive(b.dataset.favFive === '1', true)));
setFavFive(S.favFive, false);
// A click outside an open menu only closes it and triggers nothing else (e.g. no rating)
document.addEventListener('click', e => {
  if (mainMenuOpen() && !e.target.closest('.menuwrap')) { e.stopPropagation(); e.preventDefault(); closeMenu(); }
}, true);

// ---------------------------------------------------------------- child lock
// Rating and trashing is what a small child can ruin. The lock puts a transparent layer over the page, makes the rest inert (no
// clicks, no focus, no keys) and ignores the keyboard shortcuts. Unlocking needs a fresh maths problem each time (two digits times
// one digit): a child under 6 can neither solve it nor copy it by watching, because it is different every time. Every 3 wrong
// answers start a pause that doubles each round (1, 2, 4, 8 minutes, at most 10), so guessing gets nowhere. The state lives in
// localStorage; deleting the site data of the browser is the emergency exit. A web page cannot stop a child from closing the tab:
// for that use the device (iOS Guided Access, Android screen pinning).
const kid = {on: false, answer: 0, timer: null};
const KID_PAUSE_MS = 60000, KID_PAUSE_MAX_MS = 600000;
const kidFail = () => { const f = remember(KID_FAIL_KEY); return f && typeof f.n === 'number' ? f : {n: 0, until: 0}; };
function kidAsk() {                                    // a new problem: 12..19 x 6..9, answers 72..171
  const r = new Uint32Array(2); crypto.getRandomValues(r);
  const a = 12 + r[0] % 8, b = 6 + r[1] % 4;
  kid.answer = a * b;
  $('kidQ').textContent = a + ' × ' + b + ' =';
  $('kidAns').value = '';
}
function kidTick() {                                   // pause after wrong answers: block the input and count down
  const left = kidFail().until - Date.now();
  const paused = left > 0;
  $('kidAns').disabled = paused; $('kidOk').disabled = paused;
  if (paused) {
    const sec = Math.ceil(left / 1000);
    $('kidMsg').textContent = t('kid_wait', {time: Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0')});
    if (!kid.timer) kid.timer = setInterval(kidTick, 500);
  } else {
    if (kid.timer) { clearInterval(kid.timer); kid.timer = null; $('kidMsg').textContent = ''; }
    if ($('kidGate').classList.contains('show')) $('kidAns').focus();
  }
  return paused;
}
function kidGate(open) {
  $('kidGate').classList.toggle('show', open);
  $('kidMsg').textContent = '';
  if (open) { kidAsk(); if (!kidTick()) $('kidAns').focus(); }  // shown the moment the lock is on
  else { if (kid.timer) { clearInterval(kid.timer); kid.timer = null; } if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }
}
function setChildLock(on, save) {
  kid.on = on;
  if (on) {
    closeMenu(); closeUsers(); closeFinder(); closeHelp(); closeAdd(); if (filterOpen()) closeFilter();
    try { player.pause(); } catch (e) { /* no video */ }
  }
  for (const el of document.body.children) if (el !== $('kidLock') && el.tagName !== 'SCRIPT') el.inert = on;
  $('kidLock').classList.toggle('show', on);
  kidGate(on);
  if (save) { if (on) remember(KID_KEY, true); else { try { localStorage.removeItem(KID_KEY); localStorage.removeItem(KID_FAIL_KEY); } catch (e) { /* no storage */ } } }
  if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
}
$('btnChildLock').onclick = () => setChildLock(true, true);
$('kidLock').addEventListener('contextmenu', e => e.preventDefault());
$('kidForm').addEventListener('submit', e => {
  e.preventDefault();
  if (kidTick()) return;
  const v = $('kidAns').value.trim();
  if (!/^\d+$/.test(v)) { $('kidAns').value = ''; return; }              // nothing typed: no attempt used up
  if (+v === kid.answer) { setChildLock(false, true); return; }
  const f = kidFail(); f.n += 1;
  if (f.n % 3 === 0) f.until = Date.now() + Math.min(KID_PAUSE_MAX_MS, KID_PAUSE_MS * 2 ** (f.n / 3 - 1));
  remember(KID_FAIL_KEY, f);
  kidAsk();
  if (!kidTick()) { $('kidMsg').textContent = t('kid_wrong'); $('kidAns').focus(); }
});
if (remember(KID_KEY) === true) setChildLock(true, false);

// ---------------------------------------------------------------- controls
document.querySelectorAll('.star').forEach(k => k.addEventListener('click', () => rate(+k.dataset.r)));
$('btnSkip').onclick = () => { if (!S.locked && S.folder) toNextOpen(false); };
$('btnUndo').onclick = undo;
$('btnClear').onclick = () => rate(null);
$('btnTrash').onclick = trash;
$('btnRestore').onclick = restoreCurrent;
$('btnNomatch').onclick = () => { if (inTrash()) { if (!S.locked) applyFilters(Object.assign(clone(S.filters), {trash: false})); } else if (S.noneLeft) openFilter(); else if (!S.locked && S.folder) nextFolder(S.folder.path, false, false); };
$('btnFav').onclick = toggleFav;
$('btnLogout').onclick = async () => { try { await post('/api/logout', {}); } catch (e) { /* ignore */ } location.href = BASE + '/login'; };
// A mouse click leaves the focus on the button; drop it so that the keyboard shortcuts keep working (keyboard users keep their focus)
document.addEventListener('click', e => {
  const b = e.target.closest('#stars button, #top .ib, .tile, #cmpBar button, #nomatch button');      // (the magnet: Space = skip must not toggle it off again)
  if (b && e.detail > 0 && b.id !== 'btnUsers' && b.id !== 'btnMenu') b.blur();
});
document.addEventListener('click', e => {
  const th = e.target.closest('.th[data-d]');
  if (!th || S.locked) return;
  const d = +th.dataset.d, x = neighbour(d);
  if (!x) return;
  if (x.path) jumpTo(x); else go(S.i + d);          // a photo of another folder: open that folder at this photo
});
async function jumpTo(x) {
  S.locked = true;
  try { await loadFolder(x.path, x.id); }
  catch (e) { toast(t('folder_load_failed', {msg: e.message}), true, 4000); }
  finally { S.locked = false; }
}
const typing = el => !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' || el.isContentEditable);
addEventListener('keydown', e => {
  if (kid.on) return;                                     // child lock: no shortcut works
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const el = e.target;
  if (addOpen()) { if (e.key === 'Escape') { closeAdd(); e.preventDefault(); } return; }              // typing a key must not trigger shortcuts
  if (helpOpen()) { if (e.key === 'Escape' || e.key === '?') { closeHelp(); e.preventDefault(); } return; }
  if (mainMenuOpen()) { if (e.key === 'Escape') { closeMenu(); $('btnMenu').focus(); e.preventDefault(); } return; }   // shortcuts rest while a menu is open
  if (menuOpen()) { if (e.key === 'Escape') { closeUsers(); e.preventDefault(); } return; }
  if (filterOpen()) {                                                                      // ... and while the filter panel is open
    if (e.key === 'Escape' && closeStatusMenu()) { $('fStatusDd').querySelector('summary').focus(); e.preventDefault(); return; }
    if (e.key === 'Escape' || ((e.key === 'f' || e.key === 'F') && !typing(el))) { closeFilter(); e.preventDefault(); }
    return;
  }
  if ($('busy').classList.contains('show')) return;
  if ($('finder').classList.contains('show')) { if (e.key === 'Escape') closeFinder(); return; }
  if (typing(el)) return;
  // Space on a focused button / link activates it; do not skip as well
  if (e.key === ' ' && el && el.closest && el.closest('button, a, summary, [role="button"]')) return;
  const arrow = e.key === 'ArrowLeft' || e.key === 'ArrowRight';
  if (e.repeat && !arrow) return;
  if (e.key === '?') { openHelp(); e.preventDefault(); return; }
  if (S.locked) { if (e.key === ' ') e.preventDefault(); return; }
  if (/^[1-5]$/.test(e.key)) { rate(+e.key); e.preventDefault(); }
  else if (e.key === '0') { rate(null); e.preventDefault(); }
  else if (e.key === 'Delete' || e.key === 'x' || e.key === 'X') { trash(); e.preventDefault(); }
  else if (e.key === 'h' || e.key === 'H') { toggleFav(); e.preventDefault(); }
  else if (e.key === 'r' || e.key === 'R') { restoreCurrent(); e.preventDefault(); }
  else if (e.key === ' ') { if (S.folder) toNextOpen(false); e.preventDefault(); }
  else if (e.key === 'ArrowLeft') { step(-1); e.preventDefault(); }
  else if (e.key === 'ArrowRight') { if (!step(1)) toast(t('end_of_folder')); e.preventDefault(); }
  else if (e.key === 'k' || e.key === 'K') { toggleVideo(); e.preventDefault(); }
  else if (e.key === 'j' || e.key === 'J') { seekVideo(-10); e.preventDefault(); }
  else if (e.key === 'l' || e.key === 'L') { seekVideo(10); e.preventDefault(); }
  else if (e.key === 'Backspace' || e.key === 'u' || e.key === 'U') { undo(); e.preventDefault(); }
  else if (e.key === 'o' || e.key === 'O' || e.key === '/') { openFinder(); e.preventDefault(); }
  else if (e.key === 'f' || e.key === 'F') { openFilter(); e.preventDefault(); }
  else if (e.key === 'c' || e.key === 'C') { cmpToggle(); e.preventDefault(); }
  else if (e.key === 'Escape' && S.cmp.on) { cmpToggle(false); e.preventDefault(); }       // reached only when no dialog / menu / panel is open (see above)
});
// Swipe on phones
[$('frame')].forEach(r => {
  let x0 = null, y0 = 0;
  r.addEventListener('touchstart', e => { if (e.target.closest('#player')) { x0 = null; return; } x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, {passive: true});   // the player's own controls keep their gestures
  r.addEventListener('touchend', e => {
    if (x0 == null) return;
    const dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0; x0 = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 1.5 * Math.abs(dy) && !S.locked && !menuOpen() && !mainMenuOpen() && !helpOpen() && !addOpen() && !filterOpen()) step(dx < 0 ? 1 : -1);
  }, {passive: true});
});

// ---------------------------------------------------------------- start
async function refreshProgress() {
  try {
    const f = await api('/api/progress');
    setProgress(f); renderProgress();
  } catch (e) { /* ignore */ }
}
async function start() {
  $('fatal').className = '';
  S.locked = true;
  try {
    const st = await api('/api/status');
    if (!st.immich) { fatal(st.error || t('immich_unreachable'), start); return; }
    S.queue = remember(QUEUE_KEY) || [];
    syncUpdate();
    await loadUsers();
    try {                              // the sign-in page reduced the key's rights (or tried to): say so once
      const note = sessionStorage.getItem('iqr_note'); sessionStorage.removeItem('iqr_note');
      if (note === 'ok') toast(t('key_narrowed'), false, 5000); else if (note === 'failed') toast(t('key_narrow_failed'), true, 8000);
    } catch (e) { /* no storage */ }
    await loadFilters();
    refreshProgress();
    api('/api/recent').then(r => { S.undo = r.recent.map(x => ({id: x.id, uid: x.uid, path: x.path, old: x.old, new: x.new, trash: !!x.trash, name: x.name})).concat(S.undo); }).catch(() => {});
    if (S.queue.length) pump();
    const state = await api('/api/state');
    let ok = false;
    if (state && state.path) {
      try { await loadFolder(state.path, state.id || 'open'); ok = S.folder.images.some(isTarget); } catch (e) { if (e.code === 'offline') throw e; }
      if (ok && !isTarget(cur())) go(nextOpen(0));          // the saved photo no longer fits the filters (e.g. rated meanwhile)
    }
    if (!ok) { S.locked = false; await nextFolder(state && state.path || '', true, false); }
  } catch (e) { fatal(t('start_failed', {msg: e.message}), start); }
  finally { S.locked = false; }
}
start();
