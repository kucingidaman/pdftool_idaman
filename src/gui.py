import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QByteArray, QItemSelectionModel, QLocale, QObject, QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .converters import (
    IS_MAC, OUTPUT_FORMATS, SUPPORTED_INPUT, compatible_outputs, get_input_kind,
    office_backend_available, run_job,
)
from .i18n import detect_lang, get_lang, set_lang, tr

APP_NAME = "PDF & Office Converter"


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


class FileList(QListWidget):
    """Daftar file input. Urutan bisa diubah dengan seret; file dari luar juga bisa diseret masuk."""

    external_drop = Signal(list)
    delete_pressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setAcceptDrops(True)
        self.setAlternatingRowColors(True)

    def _is_external(self, event) -> bool:
        return event.source() is not self and event.mimeData().hasUrls()

    def dragEnterEvent(self, event):
        if self._is_external(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self._is_external(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if self._is_external(event):
            event.acceptProposedAction()
            self.external_drop.emit(list(event.mimeData().urls()))
        else:
            super().dropEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_pressed.emit()
        else:
            super().keyPressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(780, 680)
        self.setAcceptDrops(True)
        ini = os.environ.get("PDFTOOL_SETTINGS")  # dipakai --guitest agar tidak menyentuh pengaturan asli
        self.settings = (QSettings(ini, QSettings.Format.IniFormat) if ini
                         else QSettings("kucingidaman", "PDFOfficeConverter"))
        self._last_dir = ""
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
        self._load_settings()

    @property
    def input_entries(self) -> List[Tuple[Path, Path]]:
        """(path, rel) sesuai urutan di daftar."""
        return [self.file_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.file_list.count())]

    # ------------------------------------------------------------------ pengaturan
    def _load_settings(self):
        st = self.settings

        def get(key, default, cast):
            val = st.value(key, default)
            try:
                return cast(val)
            except (TypeError, ValueError):
                return default

        geo = st.value("geometry")
        if isinstance(geo, QByteArray):
            self.restoreGeometry(geo)
        idx = self.mode_combo.findData(get("mode", "convert", str))
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        formats = st.value("formats")
        if formats is not None:
            if isinstance(formats, str):
                formats = [formats] if formats else []
            for fmt, cb in self.format_checks.items():
                cb.setChecked(fmt in formats)
        name = get("folder_name", "", str).strip()
        if name:
            self.folder_name_edit.setText(name)
        out = get("output_dir", "", str)
        if out and Path(out).is_dir():
            self._set_output_parent(Path(out))
        self.dpi_spin.setValue(get("dpi", self.dpi_spin.value(), int))
        self.quality_spin.setValue(get("quality", self.quality_spin.value(), int))
        idx = self.compress_combo.findData(get("compress", "medium", str))
        if idx >= 0:
            self.compress_combo.setCurrentIndex(idx)
        self.workers_spin.setValue(get("workers", self.workers_spin.value(), int))
        self._last_dir = get("last_dir", "", str)
        self._on_mode_changed()

    def _save_settings(self):
        st = self.settings
        st.setValue("geometry", self.saveGeometry())
        st.setValue("mode", self.mode_combo.currentData())
        st.setValue("formats", [f for f, cb in self.format_checks.items() if cb.isChecked()])
        st.setValue("folder_name", self.folder_name_edit.text().strip())
        st.setValue("output_dir", str(self.output_parent) if self.output_parent else "")
        st.setValue("dpi", self.dpi_spin.value())
        st.setValue("quality", self.quality_spin.value())
        st.setValue("compress", self.compress_combo.currentData())
        st.setValue("workers", self.workers_spin.value())
        st.setValue("last_dir", self._last_dir)
        st.sync()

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

        input_group = QGroupBox(tr("grp_input"))
        input_layout = QVBoxLayout(input_group)
        btn_row = QHBoxLayout()
        self.btn_files = QPushButton(tr("btn_files"))
        self.btn_folder = QPushButton(tr("btn_folder"))
        self.btn_clear = QPushButton(tr("btn_clear"))
        self.btn_files.clicked.connect(self._pick_files)
        self.btn_folder.clicked.connect(self._pick_folder)
        self.btn_clear.clicked.connect(self._clear_inputs)
        btn_row.addWidget(self.btn_files)
        btn_row.addWidget(self.btn_folder)
        btn_row.addStretch()
        input_layout.addLayout(btn_row)

        self.file_list = FileList()
        self.file_list.setToolTip(tr("tip_list"))
        self.file_list.setMinimumHeight(120)
        self.file_list.external_drop.connect(self._add_urls)
        self.file_list.delete_pressed.connect(self._remove_selected)
        self.file_list.model().rowsMoved.connect(lambda *_: self._refresh_input_label())
        input_layout.addWidget(self.file_list, 1)

        list_row = QHBoxLayout()
        self.input_label = QLabel()
        self.input_label.setWordWrap(True)
        list_row.addWidget(self.input_label, 1)
        self.btn_up = QPushButton(tr("btn_up"))
        self.btn_down = QPushButton(tr("btn_down"))
        self.btn_sort = QPushButton(tr("btn_sort"))
        self.btn_remove = QPushButton(tr("btn_remove"))
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_down.clicked.connect(lambda: self._move_selected(1))
        self.btn_sort.clicked.connect(self._sort_inputs)
        self.btn_remove.clicked.connect(self._remove_selected)
        for b in (self.btn_up, self.btn_down, self.btn_sort, self.btn_remove, self.btn_clear):
            list_row.addWidget(b)
        input_layout.addLayout(list_row)
        layout.addWidget(input_group, 2)

        mode_group = QGroupBox(tr("grp_mode"))
        mode_layout = QHBoxLayout(mode_group)
        mode_layout.addWidget(QLabel(tr("lbl_action")))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(tr("mode_convert"), "convert")
        self.mode_combo.addItem(tr("mode_merge"), "merge")
        self.mode_combo.addItem(tr("mode_split"), "split")
        self.mode_combo.addItem(tr("mode_compress"), "compress")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_layout.addWidget(self.mode_combo)
        mode_layout.addStretch()
        layout.addWidget(mode_group)

        format_group = QGroupBox(tr("grp_format"))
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

        output_group = QGroupBox(tr("grp_output"))
        output_layout = QVBoxLayout(output_group)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel(tr("lbl_folder_name")))
        self.folder_name_edit = QLineEdit(tr("default_folder_name"))
        name_row.addWidget(self.folder_name_edit)
        output_layout.addLayout(name_row)
        folder_row = QHBoxLayout()
        self.btn_output = QPushButton(tr("btn_output"))
        self.btn_output.clicked.connect(self._pick_output_folder)
        folder_row.addWidget(self.btn_output)
        self.output_label = QLabel(tr("output_default"))
        self.output_label.setWordWrap(True)
        folder_row.addWidget(self.output_label, 1)
        self.btn_reset_output = QPushButton(tr("btn_reset_output"))
        self.btn_reset_output.setToolTip(tr("tip_reset_output"))
        self.btn_reset_output.clicked.connect(lambda: self._set_output_parent(None))
        self.btn_reset_output.setVisible(False)
        folder_row.addWidget(self.btn_reset_output)
        output_layout.addLayout(folder_row)
        layout.addWidget(output_group)

        settings_group = QGroupBox(tr("grp_settings"))
        settings_layout = QHBoxLayout(settings_group)
        settings_layout.addWidget(QLabel(tr("lbl_dpi")))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 1200)
        self.dpi_spin.setValue(200)
        self.dpi_spin.setToolTip(tr("tip_dpi"))
        settings_layout.addWidget(self.dpi_spin)
        settings_layout.addWidget(QLabel(tr("lbl_quality")))
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(50, 100)
        self.quality_spin.setValue(90)
        settings_layout.addWidget(self.quality_spin)
        settings_layout.addWidget(QLabel(tr("lbl_compress")))
        self.compress_combo = QComboBox()
        self.compress_combo.addItem(tr("cmp_medium"), "medium")
        self.compress_combo.addItem(tr("cmp_high"), "high")
        self.compress_combo.addItem(tr("cmp_lossless"), "lossless")
        self.compress_combo.setToolTip(tr("tip_compress"))
        settings_layout.addWidget(self.compress_combo)
        settings_layout.addWidget(QLabel(tr("lbl_workers")))
        self.workers_spin = QSpinBox()
        cpu = os.cpu_count() or 2
        self.workers_spin.setRange(1, max(2, cpu))
        self.workers_spin.setValue(max(1, min(cpu - 1, 6)))
        settings_layout.addWidget(self.workers_spin)
        settings_layout.addStretch()
        layout.addWidget(settings_group)

        action_row = QHBoxLayout()
        self.btn_start = QPushButton(tr("btn_start"))
        self.btn_start.setMinimumHeight(40)
        self.btn_start.setDefault(True)
        self.btn_start.setStyleSheet(
            "QPushButton{background:#9F1239;color:white;border-radius:4px;font-weight:600;padding:0 24px}"
            "QPushButton:hover{background:#881337}"
            "QPushButton:disabled{background:#D6D3D1;color:#57534E}"
        )
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel = QPushButton(tr("btn_cancel"))
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open = QPushButton(tr("btn_open"))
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
        self.log.setPlaceholderText(tr("log_placeholder"))
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.setMinimumHeight(90)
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
        item = QListWidgetItem(str(rel))
        item.setData(Qt.ItemDataRole.UserRole, (path, rel))
        item.setToolTip(str(path))
        self.file_list.addItem(item)
        if self._default_parent is None:
            self._default_parent = path.parent

    def _pick_files(self):
        patterns = " ".join(f"*.{e}" for e in SUPPORTED_INPUT)
        filters = f"{tr('filter_supported')} ({patterns});;{tr('filter_all')} (*)"
        paths, _ = QFileDialog.getOpenFileNames(self, tr("dlg_pick_files"), self._last_dir, filters)
        if paths:
            self._last_dir = str(Path(paths[0]).parent)
        for p in paths:
            path = Path(p)
            if get_input_kind(path) != "unknown":
                self._add_path(path, Path(path.name))
        self._refresh_input_label()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("dlg_pick_folder"), self._last_dir)
        if folder:
            self._last_dir = str(Path(folder).parent)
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
        self.file_list.clear()
        self._seen_paths.clear()
        self._default_parent = None
        self._refresh_input_label()

    def _remove_selected(self):
        if self._thread and self._thread.isRunning():
            return
        for item in self.file_list.selectedItems():
            path, _ = item.data(Qt.ItemDataRole.UserRole)
            self._seen_paths.discard(os.path.normcase(str(path.resolve())))
            self.file_list.takeItem(self.file_list.row(item))
        if self.file_list.count() == 0:
            self._default_parent = None
        self._refresh_input_label()

    def _move_selected(self, delta: int):
        rows = sorted(self.file_list.row(i) for i in self.file_list.selectedItems())
        if not rows:
            return
        if delta < 0 and rows[0] == 0:
            return
        if delta > 0 and rows[-1] == self.file_list.count() - 1:
            return
        order = rows if delta < 0 else reversed(rows)
        for r in order:
            item = self.file_list.takeItem(r)
            self.file_list.insertItem(r + delta, item)
        self.file_list.clearSelection()
        for r in rows:
            self.file_list.item(r + delta).setSelected(True)
        self.file_list.setCurrentRow(rows[0] + delta, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _sort_inputs(self):
        self.file_list.sortItems(Qt.SortOrder.AscendingOrder)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self._add_urls(list(event.mimeData().urls()))

    def _add_urls(self, urls):
        for url in urls:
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
            self.input_label.setText(tr("input_empty"))
            return
        kinds: Dict[str, int] = {}
        for path, _ in self.input_entries:
            kind = get_input_kind(path)
            kinds[kind] = kinds.get(kind, 0) + 1
        kind_text = ", ".join(f"{v} {tr('kind_' + k)}" for k, v in kinds.items())
        self.input_label.setText(tr("input_count", n=len(self.input_entries), kinds=kind_text))

    def _pick_output_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, tr("dlg_pick_output"), str(self.output_parent or self._last_dir or ""))
        if folder:
            self._set_output_parent(Path(folder))

    def _set_output_parent(self, folder: Optional[Path]):
        self.output_parent = folder
        self.output_label.setText(str(folder) if folder else tr("output_default"))
        self.btn_reset_output.setVisible(folder is not None)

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
            QMessageBox.warning(self, tr("warn_no_input_t"), tr("warn_no_input"))
            return False
        folder_name = self.folder_name_edit.text().strip()
        if not folder_name or any(c in folder_name for c in '<>:"/\\|?*'):
            QMessageBox.warning(self, tr("warn_name_t"), tr("warn_name"))
            return False
        mode = self.mode_combo.currentData()
        if mode == "convert":
            if not any(cb.isChecked() for cb in self.format_checks.values()):
                QMessageBox.warning(self, tr("warn_format_t"), tr("warn_format"))
                return False
        needs_office = any(get_input_kind(p) == "office" for p, _ in self.input_entries) and (
            mode == "merge" or (mode == "convert" and self.format_checks["pdf"].isChecked()))
        if needs_office and not office_backend_available():
            hint = tr("office_hint_win") if sys.platform == "win32" else tr("office_hint_other")
            ans = QMessageBox.question(self, tr("office_t"), tr("office_ask", hint=hint))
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

        lang = get_lang()
        for job in jobs:
            job["lang"] = lang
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
            QMessageBox.warning(self, tr("no_jobs_t"), tr("no_jobs"))
            return
        self._save_settings()
        base_output = self._base_output()
        try:
            base_output.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.critical(self, tr("out_err_t"), tr("out_err", err=e))
            return
        self._set_running(True)
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.log.clear()
        self._completed = 0
        self._total_jobs = len(jobs)
        self._log(tr("log_start", n=len(jobs), w=min(self.workers_spin.value(), len(jobs))))
        self._log(tr("log_output", path=base_output))
        self._thread = ConversionThread(jobs, self.workers_spin.value(), self.signals, self)
        self._thread.start()

    def _cancel(self):
        if self._thread and self._thread.isRunning():
            self._log(tr("log_cancel"))
            self.btn_cancel.setEnabled(False)
            self._thread.cancel()

    def _set_running(self, running: bool):
        for w in (self.btn_start, self.btn_files, self.btn_folder, self.btn_clear,
                  self.btn_output, self.btn_reset_output, self.mode_combo, self.file_list,
                  self.btn_up, self.btn_down, self.btn_sort, self.btn_remove):
            w.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        if running:
            self.btn_open.setEnabled(False)

    def _step(self):
        self._completed += 1
        self.progress.setValue(self._completed)

    def _on_file_done(self, msg: str):
        self._log(tr("log_ok", msg=msg))
        self._step()

    def _on_file_error(self, name: str, error: str):
        self._log(tr("log_fail", name=name, err=error))
        self._step()

    def _on_all_done(self, ok: int, fail: int, seconds: float, cancelled: bool):
        self._set_running(False)
        self.btn_open.setEnabled(True)
        if not cancelled:
            self.progress.setValue(self.progress.maximum())
        self._log(tr("log_cancelled" if cancelled else "log_done", ok=ok, fail=fail, sec=seconds))

    def _open_output(self):
        path = self._base_output()
        if not path.exists():
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            if IS_MAC:
                subprocess.Popen(["open", str(path)])

    def closeEvent(self, event):
        if self._thread and self._thread.isRunning():
            ans = QMessageBox.question(self, tr("quit_t"), tr("quit_ask"))
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._thread.cancel()
            self._thread.wait(5000)
        self._save_settings()
        event.accept()


def main():
    if hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    set_lang(detect_lang(QLocale.system().name()))
    if not IS_MAC:
        app.setStyle("Fusion")  # macOS pakai gaya native
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
