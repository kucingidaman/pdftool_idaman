import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .converters import (
    IS_MAC, OUTPUT_FORMATS, SUPPORTED_INPUT, compatible_outputs, get_input_kind,
    office_backend_available, run_job,
)

APP_NAME = "PDF & Office Converter"
KIND_LABEL = {"pdf": "PDF", "image": "gambar", "office": "Office", "unknown": "lainnya"}


class WorkerSignals(QObject):
    file_done = Signal(str)
    file_error = Signal(str, str)
    all_done = Signal(int, int, float, bool)


def _job_name(job: Dict[str, Any]) -> str:
    if "input" in job:
        return job["input"].name
    if "output_path" in job:
        return job["output_path"].name
    return "job"


class ConversionThread(QThread):
    """Menjalankan job di beberapa proses agar konversi berat benar-benar paralel."""

    def __init__(self, jobs: List[Dict[str, Any]], workers: int, signals: WorkerSignals, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.workers = max(1, min(workers, len(jobs)))
        self.signals = signals
        self._cancel = False
        self._executor: Optional[ProcessPoolExecutor] = None

    def cancel(self):
        self._cancel = True
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def run(self):
        start = time.perf_counter()
        ok = fail = 0
        ctx = multiprocessing.get_context("spawn")
        try:
            with ProcessPoolExecutor(max_workers=self.workers, mp_context=ctx) as executor:
                self._executor = executor
                futures = {executor.submit(run_job, job): job for job in self.jobs}
                for future in as_completed(futures):
                    if future.cancelled():
                        continue
                    job = futures[future]
                    try:
                        msg = future.result()
                        ok += 1
                        self.signals.file_done.emit(msg)
                    except Exception as e:  # noqa: BLE001
                        if self._cancel and future.cancelled():
                            continue
                        fail += 1
                        self.signals.file_error.emit(_job_name(job), str(e) or e.__class__.__name__)
        except Exception as e:  # noqa: BLE001
            if not self._cancel:
                self.signals.file_error.emit("worker", str(e))
        finally:
            self._executor = None
            self.signals.all_done.emit(ok, fail, time.perf_counter() - start, self._cancel)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(780, 680)
        self.setAcceptDrops(True)
        self.input_entries: List[Tuple[Path, Path]] = []
        self._seen_paths: set = set()
        self.output_parent: Optional[Path] = None
        self._default_parent: Optional[Path] = None
        self.signals = WorkerSignals()
        self.signals.file_done.connect(self._on_file_done)
        self.signals.file_error.connect(self._on_file_error)
        self.signals.all_done.connect(self._on_all_done)
        self._thread: Optional[ConversionThread] = None
        self._completed = 0
        self._total_jobs = 0
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel(APP_NAME)
        title_font = QFont(self.font())
        title_font.setPointSize(title_font.pointSize() + 6)
        title_font.setWeight(QFont.Weight.DemiBold)
        title.setFont(title_font)
        layout.addWidget(title)

        input_group = QGroupBox("Input")
        input_layout = QVBoxLayout(input_group)
        btn_row = QHBoxLayout()
        self.btn_files = QPushButton("Pilih File")
        self.btn_folder = QPushButton("Pilih Folder")
        self.btn_clear = QPushButton("Kosongkan")
        self.btn_files.clicked.connect(self._pick_files)
        self.btn_folder.clicked.connect(self._pick_folder)
        self.btn_clear.clicked.connect(self._clear_inputs)
        btn_row.addWidget(self.btn_files)
        btn_row.addWidget(self.btn_folder)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        input_layout.addLayout(btn_row)
        self.input_label = QLabel()
        self.input_label.setWordWrap(True)
        input_layout.addWidget(self.input_label)
        layout.addWidget(input_group)

        mode_group = QGroupBox("Mode")
        mode_layout = QHBoxLayout(mode_group)
        mode_layout.addWidget(QLabel("Aksi:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Konversi", "convert")
        self.mode_combo.addItem("Gabung jadi 1 PDF", "merge")
        self.mode_combo.addItem("Pisah PDF per halaman", "split")
        self.mode_combo.addItem("Kompres PDF", "compress")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_layout.addWidget(self.mode_combo)
        mode_layout.addStretch()
        layout.addWidget(mode_group)

        format_group = QGroupBox("Format Output")
        format_layout = QHBoxLayout(format_group)
        self.format_checks: Dict[str, QCheckBox] = {}
        for fmt in OUTPUT_FORMATS:
            cb = QCheckBox(fmt.upper())
            self.format_checks[fmt] = cb
            format_layout.addWidget(cb)
        self.format_checks["png"].setChecked(True)
        format_layout.addStretch()
        self.format_group = format_group
        layout.addWidget(format_group)

        output_group = QGroupBox("Output")
        output_layout = QVBoxLayout(output_group)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Nama folder output:"))
        self.folder_name_edit = QLineEdit("Converted")
        name_row.addWidget(self.folder_name_edit)
        output_layout.addLayout(name_row)
        folder_row = QHBoxLayout()
        self.btn_output = QPushButton("Pilih Folder Output")
        self.btn_output.clicked.connect(self._pick_output_folder)
        folder_row.addWidget(self.btn_output)
        self.output_label = QLabel("Belum dipilih (default: di sebelah file/folder input)")
        self.output_label.setWordWrap(True)
        folder_row.addWidget(self.output_label, 1)
        output_layout.addLayout(folder_row)
        layout.addWidget(output_group)

        settings_group = QGroupBox("Pengaturan")
        settings_layout = QHBoxLayout(settings_group)
        settings_layout.addWidget(QLabel("DPI:"))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 1200)
        self.dpi_spin.setValue(200)
        self.dpi_spin.setToolTip("Resolusi PDF ke gambar/PPTX. 150-200 cukup untuk layar, 300 untuk cetak.")
        settings_layout.addWidget(self.dpi_spin)
        settings_layout.addWidget(QLabel("Kualitas JPG:"))
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(50, 100)
        self.quality_spin.setValue(90)
        settings_layout.addWidget(self.quality_spin)
        settings_layout.addWidget(QLabel("Kompresi:"))
        self.compress_combo = QComboBox()
        self.compress_combo.addItem("Sedang", "medium")
        self.compress_combo.addItem("Tinggi (file kecil)", "high")
        self.compress_combo.addItem("Lossless", "lossless")
        self.compress_combo.setToolTip("Sedang/Tinggi memperkecil resolusi gambar di dalam PDF.")
        settings_layout.addWidget(self.compress_combo)
        settings_layout.addWidget(QLabel("Proses paralel:"))
        self.workers_spin = QSpinBox()
        cpu = os.cpu_count() or 2
        self.workers_spin.setRange(1, max(2, cpu))
        self.workers_spin.setValue(max(1, min(cpu - 1, 6)))
        settings_layout.addWidget(self.workers_spin)
        settings_layout.addStretch()
        layout.addWidget(settings_group)

        action_row = QHBoxLayout()
        self.btn_start = QPushButton("Mulai")
        self.btn_start.setMinimumHeight(40)
        self.btn_start.setDefault(True)
        self.btn_start.setStyleSheet(
            "QPushButton{background:#9F1239;color:white;border-radius:4px;font-weight:600;padding:0 24px}"
            "QPushButton:hover{background:#881337}"
            "QPushButton:disabled{background:#D6D3D1;color:#57534E}"
        )
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel = QPushButton("Batal")
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open = QPushButton("Buka Folder Hasil")
        self.btn_open.setMinimumHeight(40)
        self.btn_open.setEnabled(False)
        self.btn_open.clicked.connect(self._open_output)
        action_row.addWidget(self.btn_start, 1)
        action_row.addWidget(self.btn_cancel)
        action_row.addWidget(self.btn_open)
        layout.addLayout(action_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%v / %m")
        layout.addWidget(self.progress)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Log muncul di sini. Bisa juga seret file/folder ke jendela ini.")
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.log, 1)

        QShortcut(QKeySequence.StandardKey.Open, self, activated=self._pick_files)

        self._refresh_input_label()
        self._on_mode_changed()

    # ------------------------------------------------------------------ input
    def _add_path(self, path: Path, rel: Path):
        key = os.path.normcase(str(path.resolve()))
        if key in self._seen_paths:
            return
        self._seen_paths.add(key)
        self.input_entries.append((path, rel))
        if self._default_parent is None:
            self._default_parent = path.parent

    def _pick_files(self):
        patterns = " ".join(f"*.{e}" for e in SUPPORTED_INPUT)
        filters = f"File didukung ({patterns});;Semua file (*)"
        paths, _ = QFileDialog.getOpenFileNames(self, "Pilih File", "", filters)
        for p in paths:
            path = Path(p)
            if get_input_kind(path) != "unknown":
                self._add_path(path, Path(path.name))
        self._refresh_input_label()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder")
        if folder:
            self._scan_folder(Path(folder))
            self._refresh_input_label()

    def _scan_folder(self, folder: Path):
        exts = {"." + e for e in SUPPORTED_INPUT}
        if self._default_parent is None:
            self._default_parent = folder.parent
        for path in sorted(folder.rglob("*")):
            name = path.name
            # Lewati file tersembunyi / file kunci Office (~$doc.docx) / ._ macOS
            if name.startswith((".", "~$")):
                continue
            if path.suffix.lower() in exts and path.is_file():
                # Struktur subfolder dipertahankan di output.
                self._add_path(path, path.relative_to(folder))

    def _clear_inputs(self):
        self.input_entries.clear()
        self._seen_paths.clear()
        self._default_parent = None
        self._refresh_input_label()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_dir():
                self._scan_folder(path)
            elif path.is_file() and get_input_kind(path) != "unknown":
                self._add_path(path, Path(path.name))
        self._refresh_input_label()

    def _refresh_input_label(self):
        if not self.input_entries:
            self.input_label.setText("Belum ada file. Pilih file/folder atau seret ke jendela ini.")
            return
        kinds: Dict[str, int] = {}
        for path, _ in self.input_entries:
            kind = get_input_kind(path)
            kinds[kind] = kinds.get(kind, 0) + 1
        kind_text = ", ".join(f"{v} {KIND_LABEL.get(k, k)}" for k, v in kinds.items())
        self.input_label.setText(f"{len(self.input_entries)} file ({kind_text})")

    def _pick_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder Output")
        if folder:
            self.output_parent = Path(folder)
            self.output_label.setText(str(self.output_parent))

    def _on_mode_changed(self, *_):
        mode = self.mode_combo.currentData()
        self.format_group.setEnabled(mode == "convert")
        self.compress_combo.setEnabled(mode == "compress")

    def _log(self, msg: str):
        self.log.appendPlainText(msg)

    # ------------------------------------------------------------------ jobs
    def _output_parent(self) -> Optional[Path]:
        if self.output_parent is not None:
            return self.output_parent
        return self._default_parent

    def _base_output(self) -> Path:
        return self._output_parent() / self.folder_name_edit.text().strip()

    def _validate(self) -> bool:
        if not self.input_entries:
            QMessageBox.warning(self, "Input kosong", "Pilih file atau folder dulu.")
            return False
        folder_name = self.folder_name_edit.text().strip()
        if not folder_name or any(c in folder_name for c in '<>:"/\\|?*'):
            QMessageBox.warning(self, "Nama folder", "Isi nama folder output yang valid.")
            return False
        mode = self.mode_combo.currentData()
        if mode == "convert":
            if not any(cb.isChecked() for cb in self.format_checks.values()):
                QMessageBox.warning(self, "Format", "Pilih minimal satu format output.")
                return False
        needs_office = any(get_input_kind(p) == "office" for p, _ in self.input_entries) and (
            mode == "merge" or (mode == "convert" and self.format_checks["pdf"].isChecked()))
        if needs_office and not office_backend_available():
            hint = ("Install LibreOffice dari libreoffice.org (gratis)."
                    if sys.platform != "win32" else "Install Microsoft Office atau LibreOffice.")
            ans = QMessageBox.question(
                self, "Office ke PDF",
                f"Konversi file Office butuh aplikasi tambahan.\n{hint}\n\nLanjut tanpa file Office?")
            if ans != QMessageBox.StandardButton.Yes:
                return False
        return True

    def _build_jobs(self) -> List[Dict[str, Any]]:
        mode = self.mode_combo.currentData()
        base_output = self._base_output()
        dpi = self.dpi_spin.value()
        quality = self.quality_spin.value()
        jobs: List[Dict[str, Any]] = []
        office_ok = office_backend_available()

        def out_dir_for(rel: Path) -> Path:
            return base_output.joinpath(*rel.parent.parts)

        if mode == "convert":
            selected = [fmt for fmt, cb in self.format_checks.items() if cb.isChecked()]
            for input_path, rel in self.input_entries:
                if get_input_kind(input_path) == "office" and not office_ok:
                    continue
                compat = compatible_outputs(input_path)
                for fmt in selected:
                    if fmt in compat:
                        jobs.append({"type": "convert", "input": input_path,
                                     "output_dir": out_dir_for(rel), "format": fmt,
                                     "dpi": dpi, "quality": quality})
        elif mode == "merge":
            inputs = [p for p, _ in self.input_entries
                      if get_input_kind(p) != "office" or office_ok]
            if inputs:
                jobs.append({"type": "merge", "inputs": inputs,
                             "output_path": base_output / "merged.pdf"})
        elif mode == "split":
            for input_path, rel in self.input_entries:
                if get_input_kind(input_path) == "pdf":
                    jobs.append({"type": "split", "input": input_path,
                                 "output_dir": out_dir_for(rel)})
        elif mode == "compress":
            level = self.compress_combo.currentData()
            for input_path, rel in self.input_entries:
                if get_input_kind(input_path) == "pdf":
                    jobs.append({"type": "compress", "input": input_path, "level": level,
                                 "output_path": out_dir_for(rel) / input_path.name})

        # Jangan pernah menimpa file sumber.
        sources = {os.path.normcase(str(p.resolve())) for p, _ in self.input_entries}
        for job in jobs:
            if job["type"] in ("merge", "compress"):
                out = job["output_path"]
                if os.path.normcase(str(out.resolve())) in sources or out.exists():
                    i = 1
                    while True:
                        cand = out.with_name(f"{out.stem}_{i}{out.suffix}")
                        if not cand.exists() and os.path.normcase(str(cand.resolve())) not in sources:
                            job["output_path"] = cand
                            break
                        i += 1
        # Job berat (docx/office) duluan agar total waktu lebih pendek.
        weight = {"docx": 0, "pdf": 1, "xlsx": 2, "pptx": 3}
        jobs.sort(key=lambda j: weight.get(j.get("format", ""), 5))
        return jobs

    def _start(self):
        if self._thread and self._thread.isRunning():
            return
        if not self._validate():
            return
        jobs = self._build_jobs()
        if not jobs:
            QMessageBox.warning(self, "Tidak ada job", "Tidak ada file yang bisa diproses dengan pilihan ini.")
            return
        base_output = self._base_output()
        try:
            base_output.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.critical(self, "Folder output", f"Tidak bisa membuat folder output:\n{e}")
            return
        self._set_running(True)
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.log.clear()
        self._completed = 0
        self._total_jobs = len(jobs)
        self._log(f"Memulai {len(jobs)} job dengan {min(self.workers_spin.value(), len(jobs))} proses...")
        self._log(f"Output: {base_output}")
        self._thread = ConversionThread(jobs, self.workers_spin.value(), self.signals, self)
        self._thread.start()

    def _cancel(self):
        if self._thread and self._thread.isRunning():
            self._log("Membatalkan... job yang sedang berjalan diselesaikan dulu.")
            self.btn_cancel.setEnabled(False)
            self._thread.cancel()

    def _set_running(self, running: bool):
        for w in (self.btn_start, self.btn_files, self.btn_folder, self.btn_clear,
                  self.btn_output, self.mode_combo):
            w.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        if running:
            self.btn_open.setEnabled(False)

    def _step(self):
        self._completed += 1
        self.progress.setValue(self._completed)

    def _on_file_done(self, msg: str):
        self._log(f"OK     {msg}")
        self._step()

    def _on_file_error(self, name: str, error: str):
        self._log(f"GAGAL  {name}: {error}")
        self._step()

    def _on_all_done(self, ok: int, fail: int, seconds: float, cancelled: bool):
        self._set_running(False)
        self.btn_open.setEnabled(True)
        if not cancelled:
            self.progress.setValue(self.progress.maximum())
        status = "Dibatalkan" if cancelled else "Selesai"
        self._log(f"{status}: {ok} berhasil, {fail} gagal, {seconds:.1f} detik.")

    def _open_output(self):
        path = self._base_output()
        if not path.exists():
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            if IS_MAC:
                subprocess.Popen(["open", str(path)])

    def closeEvent(self, event):
        if self._thread and self._thread.isRunning():
            ans = QMessageBox.question(self, "Keluar", "Proses masih berjalan. Batalkan dan keluar?")
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._thread.cancel()
            self._thread.wait(5000)
        event.accept()


def main():
    if hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    if not IS_MAC:
        app.setStyle("Fusion")  # macOS pakai gaya native
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
