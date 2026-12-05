"""Uji GUI otomatis: `PDFOfficeConverter --guitest <folder>`.

Membuka jendela sungguhan, menambah file, mengubah urutan, menghapus file,
menjalankan Gabung PDF lewat tombol Mulai, memeriksa urutan halaman hasilnya,
memeriksa pengaturan tersimpan, lalu menyimpan screenshot ke <folder>.
Dipakai CI di Windows dan macOS. Exit code 0 = lolos.
"""
import os
import sys
import tempfile
from pathlib import Path


def _make_pdf(path: Path, label: str):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), label, fontsize=24)
    doc.save(path)
    doc.close()


def run(out_dir: str) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="pdftool_guitest_"))
    # Pengaturan uji disimpan terpisah, tidak mengganggu pengaturan pengguna.
    os.environ["PDFTOOL_SETTINGS"] = str(tmp / "settings.ini")
    log = open(out / "guitest-log.txt", "w", encoding="utf-8")

    def say(msg):
        log.write(msg + "\n")
        log.flush()
        if sys.stdout:
            print(msg, flush=True)

    app = QApplication.instance() or QApplication(sys.argv)
    from .gui import MainWindow
    from .i18n import detect_lang, set_lang

    set_lang(detect_lang("id_ID"))
    # Dialog pesan tidak boleh memblokir uji.
    QMessageBox.warning = staticmethod(lambda *a, **k: say(f"WARNING DIALOG: {a[1:3]}"))
    QMessageBox.critical = staticmethod(lambda *a, **k: say(f"ERROR DIALOG: {a[1:3]}"))

    errors = []

    def check(cond, msg):
        say(("OK   " if cond else "FAIL ") + msg)
        if not cond:
            errors.append(msg)

    src = tmp / "input"
    src.mkdir()
    for name in ("A", "B", "C", "D"):
        _make_pdf(src / f"{name}.pdf", f"Halaman {name}")

    w = MainWindow()
    w.resize(900, 820)
    w.show()
    app.processEvents()

    for name in ("A", "B", "C", "D"):
        p = src / f"{name}.pdf"
        w._add_path(p, Path(p.name))
    w._add_path(src / "A.pdf", Path("A.pdf"))  # duplikat harus diabaikan
    w._refresh_input_label()
    names = lambda: [p.stem for p, _ in w.input_entries]
    check(names() == ["A", "B", "C", "D"], f"tambah file + abaikan duplikat: {names()}")

    w.file_list.setCurrentRow(2)  # C naik
    w._move_selected(-1)
    check(names() == ["A", "C", "B", "D"], f"naik: {names()}")
    w.file_list.setCurrentRow(0)  # A turun
    w._move_selected(1)
    check(names() == ["C", "A", "B", "D"], f"turun: {names()}")
    w.file_list.setCurrentRow(3)  # hapus D
    w._remove_selected()
    check(names() == ["C", "A", "B"], f"hapus: {names()}")
    w._add_path(src / "D.pdf", Path("D.pdf"))  # boleh ditambah lagi setelah dihapus
    check(names() == ["C", "A", "B", "D"], f"tambah lagi setelah hapus: {names()}")
    w.file_list.setCurrentRow(3)
    w._remove_selected()

    w.mode_combo.setCurrentIndex(w.mode_combo.findData("merge"))
    w.folder_name_edit.setText("HasilUji")
    w._set_output_parent(tmp / "output")
    w.dpi_spin.setValue(123)

    done = []
    w.signals.all_done.connect(lambda *a: (done.append(a), QTimer.singleShot(300, app.quit)))
    QTimer.singleShot(240000, app.quit)  # batas waktu
    w.btn_start.click()
    app.exec()
    check(bool(done) and done[0][0] == 1 and done[0][1] == 0, f"gabung selesai: {done}")

    merged = tmp / "output" / "HasilUji" / "merged.pdf"
    if merged.exists():
        import pymupdf

        doc = pymupdf.open(merged)
        texts = [doc[i].get_text().strip() for i in range(len(doc))]
        doc.close()
        check(texts == ["Halaman C", "Halaman A", "Halaman B"], f"urutan halaman hasil gabung: {texts}")
    else:
        check(False, f"file hasil gabung ada: {merged}")

    w.grab().save(str(out / "guitest-main.png"))
    w.close()  # simpan pengaturan
    app.processEvents()

    w2 = MainWindow()
    check(w2.mode_combo.currentData() == "merge", "pengaturan: mode diingat")
    check(w2.folder_name_edit.text() == "HasilUji", "pengaturan: nama folder diingat")
    check(w2.dpi_spin.value() == 123, "pengaturan: DPI diingat")
    check(w2.output_parent == tmp / "output", f"pengaturan: folder output diingat ({w2.output_parent})")
    w2.show()
    app.processEvents()
    w2.grab().save(str(out / "guitest-reopen.png"))
    w2.close()

    say(f"guitest: {'LOLOS' if not errors else 'GAGAL'} ({len(errors)} gagal)")
    log.close()
    return 1 if errors else 0
