import sys
from pathlib import Path
from typing import List, Dict, Any, Tuple

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QPushButton, QLabel, QLineEdit, QComboBox, QCheckBox,
    QSpinBox, QProgressBar, QPlainTextEdit, QFileDialog, QMessageBox
)
from PySide6.QtCore import QObject, Signal, Qt, QThread
from PySide6.QtGui import QFont

from .converters import (
    SUPPORTED_INPUT, OUTPUT_FORMATS, get_input_kind, compatible_outputs,
    convert_file, merge_to_pdf, split_pdf, compress_pdf
)


class WorkerSignals(QObject):
    progress = Signal(int)
    file_done = Signal(str)
    file_error = Signal(str, str)
    all_done = Signal()


class ConversionThread(QThread):
    def __init__(self, jobs: List[Dict[str, Any]], workers: int, signals: WorkerSignals, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.workers = workers
        self.signals = signals

    def run(self):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            futures = [executor.submit(self._run_job, job) for job in self.jobs]
            for future in as_completed(futures):
                future.result()
        self.signals.all_done.emit()

    def _run_job(self, job: Dict[str, Any]):
        try:
            if job["type"] == "convert":
                convert_file(job["input"], job["output_dir"], job["format"], job["dpi"], job["quality"])
                self.signals.file_done.emit(f"{job['input'].name} -> {job['format']}")
            elif job["type"] == "merge":
                merge_to_pdf(job["inputs"], job["output_path"])
                self.signals.file_done.emit(f"Merge -> {job['output_path'].name}")
            elif job["type"] == "split":
                split_pdf(job["input"], job["output_dir"])
                self.signals.file_done.emit(f"Split {job['input'].name}")
            elif job["type"] == "compress":
                compress_pdf(job["input"], job["output_path"])
                self.signals.file_done.emit(f"Compress {job['input'].name}")
        except Exception as e:
            name = job.get("input", job.get("output_path", job.get("inputs", [None])[0]))
            self.signals.file_error.emit(str(name), str(e))
        finally:
            self.signals.progress.emit(1)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PDF & Office Converter")
        self.setMinimumSize(760, 640)
        self.input_entries: List[Tuple[Path, Path]] = []
        self._seen_paths: set = set()
        self.output_parent: Path = None
        self.signals = WorkerSignals()
        self.signals.progress.connect(self._on_progress)
        self.signals.file_done.connect(self._on_file_done)
        self.signals.file_error.connect(self._on_file_error)
        self.signals.all_done.connect(self._on_all_done)
        self._thread: ConversionThread = None
        self._completed = 0
        self._total_jobs = 0
        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel("PDF & Office Converter")
        title_font = QFont("Segoe UI", 16, QFont.Weight.Bold)
        title.setFont(title_font)
        layout.addWidget(title)

        input_group = QGroupBox("Input")
        input_layout = QVBoxLayout(input_group)
        btn_row = QHBoxLayout()
        self.btn_files = QPushButton("Pilih File")
        self.btn_folder = QPushButton("Pilih Folder")
        self.btn_files.clicked.connect(self._pick_files)
        self.btn_folder.clicked.connect(self._pick_folder)
        btn_row.addWidget(self.btn_files)
        btn_row.addWidget(self.btn_folder)
        btn_row.addStretch()
        input_layout.addLayout(btn_row)
        self.input_label = QLabel("Belum ada file dipilih")
        self.input_label.setWordWrap(True)
        input_layout.addWidget(self.input_label)
        layout.addWidget(input_group)

        mode_group = QGroupBox("Mode")
        mode_layout = QHBoxLayout(mode_group)
        mode_layout.addWidget(QLabel("Aksi:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Konversi", "convert")
        self.mode_combo.addItem("Gabung PDF", "merge")
        self.mode_combo.addItem("Pisah PDF", "split")
        self.mode_combo.addItem("Kompres PDF", "compress")
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)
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
        format_layout.addStretch()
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
        self.output_label = QLabel("Belum dipilih")
        self.output_label.setWordWrap(True)
        folder_row.addWidget(self.output_label)
        output_layout.addLayout(folder_row)
        layout.addWidget(output_group)

        settings_group = QGroupBox("Pengaturan")
        settings_layout = QHBoxLayout(settings_group)
        settings_layout.addWidget(QLabel("DPI:"))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 1200)
        self.dpi_spin.setValue(300)
        settings_layout.addWidget(self.dpi_spin)
        settings_layout.addWidget(QLabel("Parallel:"))
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 8)
        self.workers_spin.setValue(4)
        settings_layout.addWidget(self.workers_spin)
        settings_layout.addWidget(QLabel("Kualitas JPG:"))
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(50, 100)
        self.quality_spin.setValue(95)
        settings_layout.addWidget(self.quality_spin)
        settings_layout.addStretch()
        layout.addWidget(settings_group)

        self.btn_start = QPushButton("Start")
        self.btn_start.setMinimumHeight(40)
        self.btn_start.clicked.connect(self._start)
        layout.addWidget(self.btn_start)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Log akan muncul di sini")
        layout.addWidget(self.log)

        self._on_mode_changed(self.mode_combo.currentText())

    def _pick_files(self):
        filters = "Supported Files (*.pdf *.png *.jpg *.jpeg *.bmp *.gif *.tiff *.webp *.docx *.xlsx *.pptx)"
        paths, _ = QFileDialog.getOpenFileNames(self, "Pilih File", "", filters)
        if paths:
            for p in paths:
                path = Path(p)
                if path not in self._seen_paths:
                    self._seen_paths.add(path)
                    self.input_entries.append((path, Path(path.name)))
            self._refresh_input_label()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder")
        if folder:
            self._scan_folder(Path(folder))
            self._refresh_input_label()

    def _scan_folder(self, folder: Path):
        exts = tuple("." + e for e in SUPPORTED_INPUT.keys())
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix.lower() in exts:
                if path not in self._seen_paths:
                    self._seen_paths.add(path)
                    rel = path.relative_to(folder)
                    self.input_entries.append((path, rel))

    def _refresh_input_label(self):
        if not self.input_entries:
            self.input_label.setText("Belum ada file dipilih")
            return
        kinds = {}
        for path, _ in self.input_entries:
            kind = get_input_kind(path)
            kinds[kind] = kinds.get(kind, 0) + 1
        kind_text = ", ".join(f"{v} {k}" for k, v in kinds.items())
        self.input_label.setText(f"{len(self.input_entries)} file ({kind_text})")

    def _pick_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Pilih Folder Output")
        if folder:
            self.output_parent = Path(folder)
            self.output_label.setText(str(self.output_parent))

    def _on_mode_changed(self, _):
        mode = self.mode_combo.currentData()
        is_convert = mode == "convert"
        for cb in self.format_checks.values():
            cb.setEnabled(is_convert)
        if is_convert:
            self.format_checks.get("png").setChecked(True)

    def _log(self, msg: str):
        self.log.appendPlainText(msg)

    def _validate(self) -> bool:
        if not self.input_entries:
            QMessageBox.warning(self, "Input kosong", "Pilih file atau folder dulu.")
            return False
        if self.output_parent is None:
            QMessageBox.warning(self, "Output kosong", "Pilih folder output dulu.")
            return False
        folder_name = self.folder_name_edit.text().strip()
        if not folder_name:
            QMessageBox.warning(self, "Nama folder", "Isi nama folder output.")
            return False
        mode = self.mode_combo.currentData()
        if mode == "convert":
            selected = [fmt for fmt, cb in self.format_checks.items() if cb.isChecked()]
            if not selected:
                QMessageBox.warning(self, "Format", "Pilih minimal satu format output.")
                return False
        return True

    def _build_jobs(self) -> List[Dict[str, Any]]:
        mode = self.mode_combo.currentData()
        folder_name = self.folder_name_edit.text().strip()
        base_output = self.output_parent / folder_name
        dpi = self.dpi_spin.value()
        quality = self.quality_spin.value()
        jobs: List[Dict[str, Any]] = []

        def out_dir_for(rel: Path) -> Path:
            return base_output.joinpath(*rel.parent.parts)

        if mode == "convert":
            selected = [fmt for fmt, cb in self.format_checks.items() if cb.isChecked()]
            for input_path, rel in self.input_entries:
                for fmt in selected:
                    if fmt in compatible_outputs(input_path):
                        jobs.append({
                            "type": "convert",
                            "input": input_path,
                            "output_dir": out_dir_for(rel),
                            "format": fmt,
                            "dpi": dpi,
                            "quality": quality,
                        })
        elif mode == "merge":
            out_path = base_output / "merged.pdf"
            jobs.append({
                "type": "merge",
                "inputs": [path for path, _ in self.input_entries],
                "output_path": out_path,
            })
        elif mode == "split":
            for input_path, rel in self.input_entries:
                if input_path.suffix.lower() == ".pdf":
                    jobs.append({
                        "type": "split",
                        "input": input_path,
                        "output_dir": out_dir_for(rel),
                    })
        elif mode == "compress":
            for input_path, rel in self.input_entries:
                if input_path.suffix.lower() == ".pdf":
                    out_dir = out_dir_for(rel)
                    jobs.append({
                        "type": "compress",
                        "input": input_path,
                        "output_path": out_dir / input_path.name,
                    })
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
        base_output = self.output_parent / self.folder_name_edit.text().strip()
        base_output.mkdir(parents=True, exist_ok=True)
        self.btn_start.setEnabled(False)
        self.progress.setValue(0)
        self.log.clear()
        self._completed = 0
        self._total_jobs = len(jobs)
        self._log(f"Memulai {len(jobs)} job...")
        self._thread = ConversionThread(jobs, self.workers_spin.value(), self.signals, self)
        self._thread.start()

    def _on_progress(self, _):
        pass

    def _on_file_done(self, msg: str):
        self._log(f"OK: {msg}")
        self._completed += 1
        if self._total_jobs:
            self.progress.setValue(int(self._completed / self._total_jobs * 100))

    def _on_file_error(self, name: str, error: str):
        self._log(f"ERROR {name}: {error}")
        self._completed += 1
        if self._total_jobs:
            self.progress.setValue(int(self._completed / self._total_jobs * 100))

    def _on_all_done(self):
        self.btn_start.setEnabled(True)
        self.progress.setValue(100)
        self._log("Selesai.")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
