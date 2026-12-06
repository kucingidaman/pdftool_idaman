/* Uji GUI otomatis (`--guitest <folder>`), hanya aktif dalam mode uji.
   Fase 1: tambah file, abaikan duplikat, naik/turun/seret/hapus, Gabung lewat tombol Mulai,
           cek urutan halaman hasil, screenshot, lalu muat ulang tampilan.
   Fase 2: cek pengaturan diingat setelah dibuka ulang, screenshot, selesai. */
'use strict';

(function () {
  var errors = 0;
  function log(line) { return invoke('guitest_log', { line: line }); }
  function check(cond, msg) {
    if (!cond) errors++;
    return log((cond ? 'OK   ' : 'FAIL ') + msg);
  }
  function names() { return entries.map(function (e) { return e.rel.replace(/\.pdf$/i, ''); }).join(','); }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function base(p) { return p.split(/[\\/]/).pop(); }
  function join(a, b) { return a + (INIT.is_windows ? '\\' : '/') + b; }

  function finish() {
    return log('guitest: ' + (errors ? 'GAGAL (' + errors + ' gagal)' : 'LOLOS')).then(function () {
      return invoke('guitest_finish', { passed: errors === 0 });
    });
  }

  function screenshot(name) {
    return sleep(500).then(function () {
      return invoke('guitest_screenshot', { name: name });
    }).then(function (p) { return log('info screenshot ' + p); }, function (e) { return log('info screenshot gagal: ' + e); });
  }

  /* Seret baris `from` ke posisi `to` dengan event mouse sungguhan. */
  function mouseDrag(from, to) {
    var rows = $('list').querySelectorAll('.item');
    var r0 = rows[from].getBoundingClientRect();
    var target = to < rows.length ? rows[to].getBoundingClientRect().top + 2 : rows[rows.length - 1].getBoundingClientRect().bottom - 2;
    var x = r0.left + 20;
    rows[from].dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, clientX: x, clientY: r0.top + 4 }));
    window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: x, clientY: r0.top + 12 }));
    window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, clientX: x, clientY: target }));
    window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, button: 0, clientX: x, clientY: target }));
  }

  function phase1() {
    var fx;
    return log('guitest fase 1 (' + navigator.userAgent + ')').then(function () {
      return invoke('guitest_fixtures');
    }).then(function (f) {
      fx = f;
      // Jalur yang sama dengan seret-lepas: scan lalu tambah.
      return invoke('scan', { paths: fx.files });
    }).then(function (list) {
      addEntries(list);
      return invoke('scan', { paths: [fx.files[0]] });
    }).then(function (dup) {
      addEntries(dup);
      check(names() === 'A,B,C,D', 'tambah file + abaikan duplikat: ' + names());

      selectOnly(2); $('btn-up').click();
      check(names() === 'A,C,B,D', 'naik: ' + names());
      selectOnly(0); $('btn-down').click();
      check(names() === 'C,A,B,D', 'turun: ' + names());
      mouseDrag(3, 0);
      check(names() === 'D,C,A,B', 'seret D ke atas: ' + names());
      selectOnly(0); $('btn-remove').click();
      check(names() === 'C,A,B', 'hapus: ' + names());
      return invoke('scan', { paths: [fx.files[3]] });
    }).then(function (d) {
      addEntries(d);
      check(names() === 'C,A,B,D', 'tambah lagi setelah hapus: ' + names());
      selectOnly(3);
      $('list').dispatchEvent(new KeyboardEvent('keydown', { key: 'Delete', bubbles: true }));
      check(names() === 'C,A,B', 'hapus dengan tombol Delete: ' + names());

      $('mode').value = 'merge'; $('mode').onchange();
      $('folder-name').value = 'HasilUji';
      setOutputParent(fx.output_parent);
      $('dpi').value = 123;

      var done = new Promise(function (resolve) { doneWaiters.push(resolve); });
      $('btn-start').click();
      var timeout = sleep(240000).then(function () { return null; });
      return Promise.race([done, timeout]);
    }).then(function (d) {
      check(d && d.ok === 1 && d.fail === 0, 'gabung selesai: ' + JSON.stringify(d));
      check(!$('btn-open').disabled, 'tombol Buka folder aktif');
      var merged = join(join(fx.output_parent, 'HasilUji'), 'merged.pdf');
      return invoke('guitest_page_texts', { path: merged }).then(function (texts) {
        check(texts.join('|') === 'Halaman C|Halaman A|Halaman B', 'urutan halaman hasil gabung: ' + JSON.stringify(texts));
      }, function (e) { check(false, 'file hasil gabung: ' + e); });
    }).then(function () {
      return check(base(lastBase) === 'HasilUji', 'folder output: ' + lastBase);
    }).then(function () {
      return screenshot('guitest-main');
    }).then(function () {
      return saveSettings();
    }).then(function () {
      location.reload();
    });
  }

  function phase2() {
    return log('guitest fase 2: pengaturan setelah dibuka ulang').then(function () {
      return invoke('guitest_fixtures');
    }).then(function (fx) {
      check($('mode').value === 'merge', 'pengaturan: mode diingat (' + $('mode').value + ')');
      check($('folder-name').value === 'HasilUji', 'pengaturan: nama folder diingat');
      check(String($('dpi').value) === '123', 'pengaturan: DPI diingat (' + $('dpi').value + ')');
      check(outputParent === fx.output_parent, 'pengaturan: folder output diingat (' + outputParent + ')');
      check(entries.length === 0, 'daftar input kosong setelah dibuka ulang');
      check(document.querySelectorAll('input[name=fmt]')[0].disabled, 'format nonaktif di mode Gabung');
      return screenshot('guitest-reopen');
    });
  }

  window.runGuiTest = function () {
    var guard = setTimeout(function () { errors++; log('FAIL batas waktu uji habis').then(finish); }, 300000);
    invoke('guitest_phase').then(function (phase) {
      return phase === 0 ? phase1() : phase2().then(function () { clearTimeout(guard); return finish(); });
    }).catch(function (e) {
      errors++;
      clearTimeout(guard);
      log('FAIL error: ' + (e && e.stack ? e.stack : e)).then(finish);
    });
  };
})();
