/* Tampilan PDF & Office Converter. JS polos (ES2017) agar jalan di WebView macOS 10.15. */
'use strict';

var T = window.__TAURI__;
function invoke(cmd, args) { return T.core.invoke(cmd, args || {}); }
function $(id) { return document.getElementById(id); }

var S = {};            // teks bahasa aktif
var INIT = null;       // data dari backend
var entries = [];      // {path, rel, base, kind, sel}
var seen = {};         // path -> true, cegah duplikat
var anchor = -1;       // untuk Shift+klik
var outputParent = null;
var lastDir = '';
var running = false;
var total = 0, completed = 0, lastBase = null;
var doneWaiters = [];  // dipakai guitest

/* ------------------------------------------------------------ teks */
function tr(key, args) {
  args = args || {};
  var k = key;
  if (String(args.n) === '1' && S[key + '_1'] !== undefined) k = key + '_1';
  var s = S[k] !== undefined ? S[k] : key;
  Object.keys(args).forEach(function (a) { s = s.split('{' + a + '}').join(String(args[a])); });
  return s;
}

function applyTexts() {
  document.querySelectorAll('[data-t]').forEach(function (el) { el.textContent = tr(el.getAttribute('data-t')); });
  document.querySelectorAll('[data-tip]').forEach(function (el) { el.title = tr(el.getAttribute('data-tip')); });
  $('list').title = tr('tip_list');
  $('log').setAttribute('data-placeholder', tr('log_placeholder'));
  document.title = tr('app_name');
}

/* ------------------------------------------------------------ dialog */
function ask(title, text, buttons) {
  return new Promise(function (resolve) {
    $('modal-title').textContent = title;
    $('modal-text').textContent = text;
    var box = $('modal-buttons');
    box.innerHTML = '';
    buttons.forEach(function (label, i) {
      var b = document.createElement('button');
      b.textContent = label;
      if (i === buttons.length - 1) b.className = 'default';
      b.onclick = function () { $('modal').hidden = true; resolve(i); };
      box.appendChild(b);
    });
    $('modal').hidden = false;
    box.lastChild.focus();
  });
}
function warn(titleKey, textKey, args) { return ask(tr(titleKey), tr(textKey, args), ['OK']); }
function yesNo(title, text) {
  var yes = INIT.lang === 'id' ? 'Ya' : 'Yes', no = INIT.lang === 'id' ? 'Tidak' : 'No';
  return ask(title, text, [no, yes]).then(function (i) { return i === 1; });
}

/* ------------------------------------------------------------ daftar input */
function key(p) { return (INIT.is_windows || INIT.is_mac) ? p.toLowerCase() : p; }

function addEntries(list) {
  var added = 0;
  list.forEach(function (e) {
    var k = key(e.path);
    if (seen[k]) return;
    seen[k] = true;
    e.sel = false;
    entries.push(e);
    added++;
  });
  renderList();
  return added;
}

function dirname(p) {
  var i = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\'));
  return i > 0 ? p.slice(0, i) : p;
}

function renderList() {
  var list = $('list');
  Array.prototype.slice.call(list.querySelectorAll('.item')).forEach(function (n) { n.remove(); });
  entries.forEach(function (e, i) {
    var row = document.createElement('div');
    row.className = 'item' + (e.sel ? ' sel' : '');
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', e.sel ? 'true' : 'false');
    row.dataset.index = i;
    row.title = e.path;
    var idx = document.createElement('span'); idx.className = 'idx'; idx.textContent = i + 1;
    var name = document.createElement('span'); name.className = 'name'; name.textContent = e.rel;
    var kind = document.createElement('span'); kind.className = 'kind'; kind.textContent = tr('kind_' + e.kind);
    row.appendChild(idx); row.appendChild(name); row.appendChild(kind);
    list.appendChild(row);
  });
  $('list-empty').hidden = entries.length > 0;
  refreshLabel();
  refreshButtons();
}

function refreshLabel() {
  if (!entries.length) { $('input-label').textContent = tr('input_empty'); return; }
  var counts = {}, order = [];
  entries.forEach(function (e) { if (!counts[e.kind]) { counts[e.kind] = 0; order.push(e.kind); } counts[e.kind]++; });
  var kinds = order.map(function (k) { return counts[k] + ' ' + tr('kind_' + k); }).join(', ');
  $('input-label').textContent = tr('input_count', { n: entries.length, kinds: kinds });
}

function selectedIdx() {
  var r = [];
  entries.forEach(function (e, i) { if (e.sel) r.push(i); });
  return r;
}

function selectOnly(i) {
  entries.forEach(function (e, j) { e.sel = j === i; });
  anchor = i;
  renderList();
}

function moveSelected(delta) {
  var rows = selectedIdx();
  if (!rows.length) return;
  if (delta < 0 && rows[0] === 0) return;
  if (delta > 0 && rows[rows.length - 1] === entries.length - 1) return;
  var order = delta < 0 ? rows : rows.slice().reverse();
  order.forEach(function (r) {
    var e = entries.splice(r, 1)[0];
    entries.splice(r + delta, 0, e);
  });
  renderList();
  scrollToIndex(rows[0] + delta);
  scheduleSave();
}

function removeSelected() {
  if (running) return;
  entries = entries.filter(function (e) {
    if (e.sel) delete seen[key(e.path)];
    return !e.sel;
  });
  anchor = -1;
  renderList();
}

function clearInputs() {
  if (running) return;
  entries = []; seen = {}; anchor = -1;
  renderList();
}

function sortInputs() {
  entries.sort(function (a, b) { return a.rel.localeCompare(b.rel, undefined, { numeric: true, sensitivity: 'base' }); });
  renderList();
}

function scrollToIndex(i) {
  var el = $('list').querySelector('.item[data-index="' + i + '"]');
  if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
}

/* Klik untuk memilih, seret untuk mengubah urutan (mouse biasa, bukan drag HTML5:
   drag HTML5 bentrok dengan seret-lepas file dari luar di Windows). */
var drag = null;
function onListMouseDown(ev) {
  if (running || ev.button !== 0) return;
  var row = ev.target.closest ? ev.target.closest('.item') : null;
  $('list').focus();
  if (!row) { entries.forEach(function (e) { e.sel = false; }); renderList(); return; }
  var i = Number(row.dataset.index);
  if (ev.shiftKey && anchor >= 0) {
    var a = Math.min(anchor, i), b = Math.max(anchor, i);
    entries.forEach(function (e, j) { e.sel = j >= a && j <= b; });
    renderList();
    return;
  }
  if (ev.ctrlKey || ev.metaKey) {
    entries[i].sel = !entries[i].sel;
    anchor = i;
    renderList();
    return;
  }
  if (!entries[i].sel) selectOnly(i);
  drag = { from: i, startY: ev.clientY, active: false, to: i };
  ev.preventDefault();
}

function dropIndexAt(y) {
  var rows = $('list').querySelectorAll('.item');
  for (var k = 0; k < rows.length; k++) {
    var r = rows[k].getBoundingClientRect();
    if (y < r.top + r.height / 2) return k;
  }
  return rows.length;
}

function showDropLine(to) {
  var list = $('list');
  var line = list.querySelector('.drop-line');
  if (!line) { line = document.createElement('div'); line.className = 'drop-line'; list.appendChild(line); }
  var rows = list.querySelectorAll('.item');
  var top = 0;
  if (rows.length) {
    var ref = to < rows.length ? rows[to] : rows[rows.length - 1];
    top = ref.offsetTop + (to < rows.length ? 0 : ref.offsetHeight) - 1;
  }
  line.style.top = top + 'px';
}

function onMouseMove(ev) {
  if (!drag) return;
  if (!drag.active && Math.abs(ev.clientY - drag.startY) < 4) return;
  drag.active = true;
  drag.to = dropIndexAt(ev.clientY);
  showDropLine(drag.to);
  var list = $('list'), r = list.getBoundingClientRect();
  if (ev.clientY < r.top + 16) list.scrollTop -= 8;
  else if (ev.clientY > r.bottom - 16) list.scrollTop += 8;
}

function onMouseUp() {
  if (!drag) return;
  var d = drag;
  drag = null;
  var line = $('list').querySelector('.drop-line');
  if (line) line.remove();
  if (!d.active) { selectOnly(d.from); return; }
  moveItem(d.from, d.to);
}

/* Pindahkan entri `from` ke posisi sisip `to` (0..length). */
function moveItem(from, to) {
  if (to === from || to === from + 1) return;
  var e = entries.splice(from, 1)[0];
  entries.splice(to > from ? to - 1 : to, 0, e);
  entries.forEach(function (x) { x.sel = x === e; });
  anchor = entries.indexOf(e);
  renderList();
}

function onListKey(ev) {
  if (ev.key === 'Delete' || ev.key === 'Backspace') { removeSelected(); ev.preventDefault(); }
  else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a') {
    entries.forEach(function (e) { e.sel = true; }); renderList(); ev.preventDefault();
  } else if (ev.altKey && ev.key === 'ArrowUp') { moveSelected(-1); ev.preventDefault(); }
  else if (ev.altKey && ev.key === 'ArrowDown') { moveSelected(1); ev.preventDefault(); }
  else if (ev.key === 'ArrowUp' || ev.key === 'ArrowDown') {
    var rows = selectedIdx();
    var cur = rows.length ? rows[ev.key === 'ArrowUp' ? 0 : rows.length - 1] : -1;
    var next = Math.max(0, Math.min(entries.length - 1, cur + (ev.key === 'ArrowUp' ? -1 : 1)));
    if (entries.length) { selectOnly(next); scrollToIndex(next); }
    ev.preventDefault();
  }
}

function pickFiles() {
  if (running) return;
  invoke('pick_files', { start: lastDir || null }).then(function (list) {
    if (list.length) lastDir = dirname(list[0].path);
    addEntries(list);
    scheduleSave();
  });
}

function pickFolder() {
  if (running) return;
  invoke('pick_folder', { purpose: 'input', start: lastDir || null }).then(function (dir) {
    if (!dir) return;
    lastDir = dirname(dir);
    return invoke('scan', { paths: [dir] }).then(addEntries);
  }).then(scheduleSave);
}

/* ------------------------------------------------------------ output & mode */
function setOutputParent(p) {
  outputParent = p || null;
  $('output-label').textContent = outputParent || tr('output_default');
  $('output-label').title = outputParent || '';
  $('btn-reset-output').hidden = !outputParent;
}

function pickOutput() {
  invoke('pick_folder', { purpose: 'output', start: outputParent || lastDir || null }).then(function (dir) {
    if (dir) { setOutputParent(dir); scheduleSave(); }
  });
}

function formats() {
  return Array.prototype.slice.call(document.querySelectorAll('input[name=fmt]:checked')).map(function (c) { return c.value; });
}

function onModeChanged() {
  var mode = $('mode').value;
  var fmt = mode === 'convert';
  $('grp-format').classList.toggle('disabled', !fmt);
  document.querySelectorAll('input[name=fmt]').forEach(function (c) { c.disabled = !fmt || running; });
  $('compress').disabled = mode !== 'compress' || running;
}

function refreshButtons() {
  var has = entries.length > 0, sel = selectedIdx().length > 0;
  $('btn-up').disabled = running || !sel;
  $('btn-down').disabled = running || !sel;
  $('btn-remove').disabled = running || !sel;
  $('btn-sort').disabled = running || entries.length < 2;
  $('btn-clear').disabled = running || !has;
}

function setRunning(r) {
  running = r;
  ['btn-start', 'btn-files', 'btn-folder', 'btn-output', 'btn-reset-output', 'mode', 'folder-name', 'dpi', 'quality', 'workers']
    .forEach(function (id) { $(id).disabled = r; });
  $('list').classList.toggle('disabled', r);
  $('btn-cancel').disabled = !r;
  if (r) $('btn-open').disabled = true;
  onModeChanged();
  refreshButtons();
}

/* ------------------------------------------------------------ pengaturan */
function clampInt(v, lo, hi, def) {
  var n = parseInt(v, 10);
  if (isNaN(n)) return def;
  return Math.max(lo, Math.min(hi, n));
}

function maxWorkers() { return Math.max(2, INIT.cpus); }
function defaultWorkers() { return Math.max(1, Math.min(INIT.cpus - 1, 6)); }

function currentSettings() {
  return {
    mode: $('mode').value,
    formats: formats(),
    folder_name: $('folder-name').value.trim(),
    output_dir: outputParent || '',
    dpi: clampInt($('dpi').value, 72, 1200, 200),
    quality: clampInt($('quality').value, 50, 100, 90),
    compress: $('compress').value,
    workers: clampInt($('workers').value, 1, maxWorkers(), defaultWorkers()),
    last_dir: lastDir
  };
}

function loadSettings(st) {
  if (['convert', 'merge', 'split', 'compress'].indexOf(st.mode) >= 0) $('mode').value = st.mode;
  var f = Array.isArray(st.formats) ? st.formats : ['png'];
  document.querySelectorAll('input[name=fmt]').forEach(function (c) { c.checked = f.indexOf(c.value) >= 0; });
  $('folder-name').value = (typeof st.folder_name === 'string' && st.folder_name.trim()) ? st.folder_name : tr('default_folder_name');
  setOutputParent(typeof st.output_dir === 'string' && st.output_dir ? st.output_dir : null);
  $('dpi').value = clampInt(st.dpi, 72, 1200, 200);
  $('quality').value = clampInt(st.quality, 50, 100, 90);
  if (['medium', 'high', 'lossless'].indexOf(st.compress) >= 0) $('compress').value = st.compress;
  $('workers').max = maxWorkers();
  $('workers').value = clampInt(st.workers, 1, maxWorkers(), defaultWorkers());
  lastDir = typeof st.last_dir === 'string' ? st.last_dir : '';
  onModeChanged();
}

var saveTimer = null;
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveSettings, 400);
}
function saveSettings() {
  clearTimeout(saveTimer);
  return invoke('save_settings', { settings: currentSettings() }).catch(function (e) { console.error(e); });
}

/* ------------------------------------------------------------ proses */
function logLine(text, cls) {
  var log = $('log');
  var div = document.createElement('div');
  if (cls) div.className = cls;
  div.textContent = text;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}

function setProgress(done, all) {
  $('progress-bar').style.width = all ? (100 * done / all) + '%' : '0';
  $('progress-text').textContent = done + ' / ' + all;
}

function invalidName(n) {
  return !n || n === '.' || n === '..' || /[<>:"\/\\|?*\u0000-\u001f]/.test(n);
}

function startJobs() {
  if (running) return Promise.resolve(false);
  var st = currentSettings();
  if (!entries.length) return warn('warn_no_input_t', 'warn_no_input').then(function () { return false; });
  if (invalidName(st.folder_name)) return warn('warn_name_t', 'warn_name').then(function () { return false; });
  if (st.mode === 'convert' && !st.formats.length) return warn('warn_format_t', 'warn_format').then(function () { return false; });
  var needsOffice = entries.some(function (e) { return e.kind === 'office'; }) &&
    (st.mode === 'merge' || (st.mode === 'convert' && st.formats.indexOf('pdf') >= 0));
  var gate = Promise.resolve(true);
  if (needsOffice && !INIT.office_available) {
    var hint = tr(INIT.is_windows ? 'office_hint_win' : 'office_hint_other');
    gate = yesNo(tr('office_t'), tr('office_ask', { hint: hint }));
  }
  return gate.then(function (go) {
    if (!go) return false;
    var req = {
      entries: entries.map(function (e) { return { path: e.path, rel: e.rel, base: e.base, kind: e.kind }; }),
      mode: st.mode,
      formats: st.formats,
      dpi: st.dpi,
      quality: st.quality,
      level: st.compress,
      folder_name: st.folder_name,
      output_parent: outputParent
    };
    return saveSettings().then(function () {
      return invoke('start', { req: req, workers: st.workers });
    }).then(function (res) {
      if (!res.jobs) { warn('no_jobs_t', 'no_jobs'); return false; }
      total = res.jobs; completed = 0; lastBase = res.base_output;
      $('log').innerHTML = '';
      setProgress(0, total);
      setRunning(true);
      if (total === 1) logLine(tr('log_start_1'));
      else logLine(tr('log_start', { n: total, w: Math.min(st.workers, total) }));
      logLine(tr('log_output', { path: lastBase }));
      return true;
    }).catch(function (e) {
      ask(tr('out_err_t'), String(e), ['OK']);
      return false;
    });
  });
}

function onJob(ev) {
  completed++;
  setProgress(completed, total);
  logLine(ev.payload.text, ev.payload.ok ? 'ok' : 'err');
}

function onDone(ev) {
  var d = ev.payload;
  setRunning(false);
  $('btn-open').disabled = !lastBase;
  if (!d.cancelled) setProgress(total, total);
  var sec = d.secs.toFixed(1);
  logLine(tr(d.cancelled ? 'log_cancelled' : 'log_done', { ok: d.ok, fail: d.fail, sec: sec }), d.fail ? 'err' : 'ok');
  var w = doneWaiters; doneWaiters = [];
  w.forEach(function (f) { f(d); });
}

function cancelJobs() {
  if (!running) return;
  logLine(tr('log_cancel'));
  $('btn-cancel').disabled = true;
  invoke('cancel');
}

/* ------------------------------------------------------------ mulai */
function bind() {
  $('btn-files').onclick = pickFiles;
  $('btn-folder').onclick = pickFolder;
  $('btn-clear').onclick = clearInputs;
  $('btn-up').onclick = function () { moveSelected(-1); };
  $('btn-down').onclick = function () { moveSelected(1); };
  $('btn-sort').onclick = sortInputs;
  $('btn-remove').onclick = removeSelected;
  $('btn-output').onclick = pickOutput;
  $('btn-reset-output').onclick = function () { setOutputParent(null); scheduleSave(); };
  $('btn-start').onclick = startJobs;
  $('btn-cancel').onclick = cancelJobs;
  $('btn-open').onclick = function () { if (lastBase) invoke('open_folder', { path: lastBase }); };
  $('mode').onchange = function () { onModeChanged(); scheduleSave(); };
  ['folder-name', 'dpi', 'quality', 'workers', 'compress'].forEach(function (id) { $(id).addEventListener('change', scheduleSave); });
  document.querySelectorAll('input[name=fmt]').forEach(function (c) { c.addEventListener('change', scheduleSave); });

  var list = $('list');
  list.addEventListener('mousedown', onListMouseDown);
  list.addEventListener('keydown', onListKey);
  window.addEventListener('mousemove', onMouseMove);
  window.addEventListener('mouseup', onMouseUp);
  window.addEventListener('keydown', function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'o') { pickFiles(); ev.preventDefault(); }
    if (ev.key === 'Escape' && !$('modal').hidden) {
      var btns = $('modal-buttons').querySelectorAll('button');
      if (btns.length) btns[0].click();
    }
  });
  // Menu klik kanan bawaan webview tidak berguna di sini.
  document.addEventListener('contextmenu', function (ev) {
    if (!ev.target.closest || !ev.target.closest('input, .log')) ev.preventDefault();
  });

  // Seret-lepas file/folder dari Finder/Explorer.
  T.webview.getCurrentWebview().onDragDropEvent(function (ev) {
    var p = ev.payload;
    if (p.type === 'over' || p.type === 'enter') list.classList.toggle('drop-target', !running);
    else if (p.type === 'leave') list.classList.remove('drop-target');
    else if (p.type === 'drop') {
      list.classList.remove('drop-target');
      if (running || !p.paths || !p.paths.length) return;
      invoke('scan', { paths: p.paths }).then(addEntries);
    }
  });

  T.event.listen('job', onJob);
  T.event.listen('done', onDone);
  T.event.listen('confirm-quit', function () {
    yesNo(tr('quit_t'), tr('quit_ask')).then(function (yes) { if (yes) invoke('quit'); });
  });
}

function boot() {
  return invoke('init').then(function (init) {
    INIT = init;
    S = init.strings;
    document.documentElement.lang = init.lang;
    applyTexts();
    $('version').textContent = 'v' + init.version;
    bind();
    loadSettings(init.settings || {});
    renderList();
    setProgress(0, 0);
    if (init.guitest && window.runGuiTest) window.runGuiTest();
  });
}

document.addEventListener('DOMContentLoaded', function () {
  boot().catch(function (e) {
    document.body.textContent = 'Error: ' + e;
  });
});
