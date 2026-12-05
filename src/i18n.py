"""Teks antarmuka dua bahasa. Bahasa dipilih otomatis dari sistem:
Indonesia/Melayu -> Bahasa Indonesia, selain itu -> English.
Bisa dipaksa lewat env PDFTOOL_LANG=id atau PDFTOOL_LANG=en.
"""
import os

_LANG = "en"

STRINGS = {
    # ---- jendela utama
    "app_name": ("PDF & Office Converter", "PDF & Office Converter"),
    "grp_input": ("Input", "Input"),
    "btn_files": ("Pilih File", "Add Files"),
    "btn_folder": ("Pilih Folder", "Add Folder"),
    "btn_clear": ("Kosongkan", "Clear"),
    "btn_remove": ("Hapus", "Remove"),
    "btn_up": ("Naik", "Move Up"),
    "btn_down": ("Turun", "Move Down"),
    "btn_sort": ("Urutkan A-Z", "Sort A-Z"),
    "tip_list": ("Seret untuk mengubah urutan (dipakai saat Gabung PDF). Tombol Delete untuk menghapus.",
                 "Drag to reorder (used when merging). Press Delete to remove."),
    "btn_reset_output": ("Default", "Default"),
    "tip_reset_output": ("Kembali ke default: di sebelah file/folder input",
                         "Back to default: next to the input files"),
    "input_empty": ("Belum ada file. Pilih file/folder atau seret ke jendela ini.",
                    "No files yet. Add files or a folder, or drag them onto this window."),
    "input_count": ("{n} file ({kinds})", "{n} files ({kinds})"),
    "kind_pdf": ("PDF", "PDF"),
    "kind_image": ("gambar", "images"),
    "kind_office": ("Office", "Office"),
    "kind_unknown": ("lainnya", "other"),
    "grp_mode": ("Mode", "Mode"),
    "lbl_action": ("Aksi:", "Action:"),
    "mode_convert": ("Konversi", "Convert"),
    "mode_merge": ("Gabung jadi 1 PDF", "Merge into one PDF"),
    "mode_split": ("Pisah PDF per halaman", "Split PDF into pages"),
    "mode_compress": ("Kompres PDF", "Compress PDF"),
    "grp_format": ("Format Output", "Output Format"),
    "grp_output": ("Output", "Output"),
    "lbl_folder_name": ("Nama folder output:", "Output folder name:"),
    "default_folder_name": ("Hasil", "Converted"),
    "btn_output": ("Pilih Folder Output", "Choose Output Folder"),
    "output_default": ("Belum dipilih (default: di sebelah file/folder input)",
                       "Not set (default: next to the input files)"),
    "grp_settings": ("Pengaturan", "Settings"),
    "lbl_dpi": ("DPI:", "DPI:"),
    "tip_dpi": ("Resolusi PDF ke gambar/PPTX. 150-200 cukup untuk layar, 300 untuk cetak.",
                "Resolution for PDF to image/PPTX. 150-200 for screen, 300 for print."),
    "lbl_quality": ("Kualitas JPG:", "JPG quality:"),
    "lbl_compress": ("Kompresi:", "Compression:"),
    "cmp_medium": ("Sedang", "Medium"),
    "cmp_high": ("Tinggi (file kecil)", "High (smallest file)"),
    "cmp_lossless": ("Lossless", "Lossless"),
    "tip_compress": ("Sedang/Tinggi memperkecil resolusi gambar di dalam PDF.",
                     "Medium/High lower the resolution of images inside the PDF."),
    "lbl_workers": ("Proses paralel:", "Parallel jobs:"),
    "btn_start": ("Mulai", "Start"),
    "btn_cancel": ("Batal", "Cancel"),
    "btn_open": ("Buka Folder Hasil", "Open Output Folder"),
    "log_placeholder": ("Log muncul di sini. Bisa juga seret file/folder ke jendela ini.",
                        "Progress appears here. You can also drag files or folders onto this window."),
    "dlg_pick_files": ("Pilih File", "Add Files"),
    "dlg_pick_folder": ("Pilih Folder", "Add Folder"),
    "dlg_pick_output": ("Pilih Folder Output", "Choose Output Folder"),
    "filter_supported": ("File didukung", "Supported files"),
    "filter_all": ("Semua file", "All files"),
    # ---- validasi
    "warn_no_input_t": ("Input kosong", "No input"),
    "warn_no_input": ("Pilih file atau folder dulu.", "Add some files or a folder first."),
    "warn_name_t": ("Nama folder", "Folder name"),
    "warn_name": ("Isi nama folder output yang valid.", "Enter a valid output folder name."),
    "warn_format_t": ("Format", "Format"),
    "warn_format": ("Pilih minimal satu format output.", "Choose at least one output format."),
    "office_t": ("Office ke PDF", "Office to PDF"),
    "office_hint_win": ("Install Microsoft Office atau LibreOffice.",
                        "Install Microsoft Office or LibreOffice."),
    "office_hint_other": ("Install LibreOffice dari libreoffice.org (gratis).",
                          "Install LibreOffice from libreoffice.org (free)."),
    "office_ask": ("Konversi file Office butuh aplikasi tambahan.\n{hint}\n\nLanjut tanpa file Office?",
                   "Converting Office files needs an extra app.\n{hint}\n\nContinue without the Office files?"),
    "no_jobs_t": ("Tidak ada job", "Nothing to do"),
    "no_jobs": ("Tidak ada file yang bisa diproses dengan pilihan ini.",
                "None of the files can be processed with these options."),
    "out_err_t": ("Folder output", "Output folder"),
    "out_err": ("Tidak bisa membuat folder output:\n{err}", "Cannot create the output folder:\n{err}"),
    "quit_t": ("Keluar", "Quit"),
    "quit_ask": ("Proses masih berjalan. Batalkan dan keluar?", "A job is still running. Cancel it and quit?"),
    # ---- log
    "log_start": ("Memulai {n} job dengan {w} proses...", "Starting {n} jobs with {w} processes..."),
    "log_output": ("Output: {path}", "Output: {path}"),
    "log_cancel": ("Membatalkan... job yang sedang berjalan diselesaikan dulu.",
                   "Cancelling... jobs already running will finish first."),
    "log_ok": ("OK     {msg}", "OK     {msg}"),
    "log_fail": ("GAGAL  {name}: {err}", "FAILED {name}: {err}"),
    "log_done": ("Selesai: {ok} berhasil, {fail} gagal, {sec:.1f} detik.",
                 "Done: {ok} succeeded, {fail} failed, {sec:.1f} s."),
    "log_cancelled": ("Dibatalkan: {ok} berhasil, {fail} gagal, {sec:.1f} detik.",
                      "Cancelled: {ok} succeeded, {fail} failed, {sec:.1f} s."),
    # ---- pesan dari worker
    "res_convert": ("{name} -> {fmt} ({n} file)", "{name} -> {fmt} ({n} files)"),
    "res_convert_1": ("{name} -> {fmt} ({n} file)", "{name} -> {fmt} ({n} file)"),
    "res_split_1": ("Pisah {name} -> {n} halaman", "Split {name} -> {n} page"),
    "input_count_1": ("{n} file ({kinds})", "{n} file ({kinds})"),
    "res_merge": ("Gabung {n} file -> {out}", "Merged {n} files -> {out}"),
    "res_split": ("Pisah {name} -> {n} halaman", "Split {name} -> {n} pages"),
    "res_compress": ("Kompres {name}: {before} -> {after} (-{pct:.0f}%)",
                     "Compressed {name}: {before} -> {after} (-{pct:.0f}%)"),
    "err_open_pdf": ("PDF tidak bisa dibuka: {err}", "Cannot open PDF: {err}"),
    "err_password": ("PDF terkunci password", "PDF is password-protected"),
    "err_empty_pdf": ("PDF kosong", "PDF has no pages"),
    "err_empty_image": ("Gambar kosong", "Image is empty"),
    "err_lo_timeout": ("LibreOffice timeout (>10 menit)", "LibreOffice timed out (>10 min)"),
    "err_lo_failed": ("LibreOffice gagal: {detail}", "LibreOffice failed: {detail}"),
    "err_office_fmt": ("Format Office tidak didukung: {ext}", "Unsupported Office format: {ext}"),
    "err_no_pywin32": ("pywin32 tidak tersedia", "pywin32 not available"),
    "err_no_office": ("Install Microsoft Office atau LibreOffice.", "Install Microsoft Office or LibreOffice."),
    "err_no_lo": ("Install LibreOffice (https://www.libreoffice.org) untuk konversi Office ke PDF.",
                  "Install LibreOffice (https://www.libreoffice.org) to convert Office files to PDF."),
    "err_to_pdf": ("Tidak bisa diubah ke PDF: {name}", "Cannot convert to PDF: {name}"),
    "err_unsupported": ("{name}: konversi ke {fmt} tidak didukung", "{name}: conversion to {fmt} is not supported"),
    "err_unknown_job": ("Job tidak dikenal: {t}", "Unknown job: {t}"),
}


def detect_lang(locale_name: str = "") -> str:
    forced = os.environ.get("PDFTOOL_LANG", "").lower()
    if forced in ("id", "en"):
        return forced
    name = (locale_name or "").lower()
    return "id" if name.startswith(("id", "in", "ms")) else "en"


def set_lang(lang: str) -> None:
    global _LANG
    _LANG = "id" if lang == "id" else "en"


def get_lang() -> str:
    return _LANG


def tr(key: str, **kwargs) -> str:
    if kwargs.get("n") == 1 and key + "_1" in STRINGS:
        key += "_1"  # bentuk tunggal (English)
    pair = STRINGS.get(key)
    if pair is None:
        return key
    text = pair[0] if _LANG == "id" else pair[1]
    return text.format(**kwargs) if kwargs else text
