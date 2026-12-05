# AGENTS.md

## Project
PDF & Office Converter, aplikasi desktop untuk Windows dan macOS (Linux juga jalan). Python 3.12+, PySide6, PyMuPDF, Pillow, python-docx, openpyxl, python-pptx, pdf2docx, pdfplumber, pywin32 (hanya Windows), PyInstaller.

## Commands
- Jalankan dari source: `python main.py`
- Build Windows: `build.bat` -> `dist\PDFOfficeConverter.exe`
- Build macOS: `./build_mac.sh` -> `dist/PDFOfficeConverter.dmg` (berisi .app)
- Uji tanpa GUI: `python main.py --selftest` (juga dipakai CI pada exe/app hasil build)
- Uji GUI: `python main.py --guitest <folder>`: buka jendela, tambah/urut/hapus file, gabung PDF, cek pengaturan tersimpan, simpan screenshot. CI menjalankannya di Windows & macOS dan mengunggah artifact `guitest-*`.
- Mac Intel (macOS 12+) pakai `requirements-macos-intel.txt` (versi lebih lama: PyMuPDF 1.28.2, PySide6 6.9.3, OpenCV 4.10, pdfplumber 0.11.10). Kode harus tetap kompatibel dengan versi itu. CI memaksa wheel macOS 12 dan menolak biner yang butuh macOS lebih baru.
- Rilis: push tag `vX.Y.Z` -> `.github/workflows/build.yml` build Windows + macOS (Apple Silicon & Intel) dan unggah ke Releases
- Install deps: `.venv\Scripts\python.exe -m pip install -r requirements.txt` (macOS: `.venv/bin/python -m pip install -r requirements.txt`)

## Struktur
- `src/converters.py`: semua logika konversi, tanpa Qt. `run_job()` dijalankan di proses worker.
- `src/gui.py`: jendela PySide6. Daftar input = `FileList` (urutan bisa diseret, dipakai untuk Gabung). Pengaturan disimpan via `QSettings` (env `PDFTOOL_SETTINGS` = file ini terpisah untuk uji). Job dikirim ke `ProcessPoolExecutor` (spawn).
- `src/i18n.py`: teks UI Indonesia/English, dipilih dari bahasa sistem (paksa: env `PDFTOOL_LANG=id|en`). Teks baru wajib ditambah di sini, jangan hardcode.
- `main.py`: entry point. `multiprocessing.freeze_support()` harus tetap paling awal, kalau tidak build PyInstaller membuka jendela berulang.

## Git
- Remote: https://github.com/kucingidaman/pdftool_idaman
- Push source updates to `master` after every change.
- Exe/dmg is not committed to repo (too large). Dibagikan sebagai satu file per platform di GitHub Releases (`.exe` Windows, `.dmg` macOS).

## Notes
- Office ke PDF: Windows pakai Microsoft Office (COM), fallback LibreOffice. macOS/Linux pakai LibreOffice. Path soffice bisa di-set lewat env `SOFFICE_PATH`.
- Batch folder conversion preserves directory structure.
- File sumber tidak pernah ditimpa; nama yang bentrok diberi akhiran `_1`, `_2`, dst.
