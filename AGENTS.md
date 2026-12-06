# AGENTS.md

## Project
PDF & Office Converter, aplikasi desktop untuk Windows dan macOS.
- **v2 (utama, folder `rust/`)**: Rust. Mesin PDF = crate `mupdf` 0.8 (MuPDF dikompilasi dari source). Tampilan = Tauri 2 + HTML/CSS/JS polos (tanpa npm/framework). Tidak punya PDF ke DOCX/XLSX.
- **v1 (lama, `src/` + `main.py`)**: Python/PySide6/PyMuPDF. Masih dipertahankan untuk PDF ke Word/Excel. Jangan dihapus.

## Commands (v2, dari folder `rust/`)
- Uji semua konversi: `cargo test -p pdftool-core` (jalan di Linux, butuh clang + libclang).
- Satu job dari JSON: `cargo run -p pdftool-core --example run -- '<json Job>'`.
- Build aplikasi: `cargo build --release -p pdfofficeconverter` -> `target/release/PDFOfficeConverter(.exe)`. Feature `custom-protocol` selalu aktif, jadi UI diambil dari `app/ui` tanpa server dev.
- Bundle macOS: `npx @tauri-apps/cli@2 build --bundles app` dari `rust/app`.
- Uji hasil build: `PDFOfficeConverter --selftest [folder]` (tanpa jendela) dan `PDFOfficeConverter --guitest <folder>` (buka jendela, skrip `ui/guitest.js` menambah/mengurutkan/menghapus file, gabung PDF, cek urutan halaman, muat ulang, cek pengaturan, screenshot). Exit code 0 = lolos. Log: `selftest-log.txt` / `guitest-log.txt` di folder itu.
- Di Linux tanpa webkit2gtk, app hanya bisa di-`cargo check` dengan file `.pc` palsu (PKG_CONFIG_PATH). Tampilan bisa diuji di Chromium/Playwright dengan `window.__TAURI__` tiruan.
- Rilis: tag `vX.Y.Z` -> `.github/workflows/build.yml` (test Linux, Windows, macOS Apple Silicon & Intel) lalu unggah ke Releases. Build v1 Python: `.github/workflows/build-python.yml`, manual (workflow_dispatch).

## Struktur v2
- `rust/core`: semua konversi, tanpa GUI.
  - `lib.rs`: `Job` (serde, tag `type`), `run_job`, `Ctx` (bahasa + tanda batal).
  - `pdf.rs`: PDF -> PNG/JPG (halaman dirender paralel, satu `Document` per thread karena `Document` tidak Send), gabung (bookmark per file), pisah, kompres.
  - `shim/compress.c`: memanggil `pdf_clean_file` (rewrite gambar + subset font) di dalam `fz_try`. Header diambil dari source `mupdf-sys` (`build.rs`; versi dikunci `=0.8.0`).
  - `image_conv.rs`: gambar -> PDF (JPEG apa adanya, sisanya PNG lossless; DPI dan EXIF), PNG <-> JPG.
  - `pptx.rs`: PDF -> PPTX dari template `assets/pptx-template.pptx` (python-pptx, MIT).
  - `office.rs`: Office -> PDF. Windows: PowerShell COM, fallback LibreOffice. macOS/Linux: LibreOffice (`SOFFICE_PATH` untuk path manual).
  - `plan.rs`: scan folder + susun job dari pilihan tampilan (diuji di sini, bukan di JS).
  - `selftest.rs`: dipakai `--selftest` dan bahan uji `--guitest`.
- `rust/app`: Tauri. `src/main.rs` = command (`init`, `scan`, `pick_files`, `pick_folder`, `start`, `cancel`, `save_settings`, `open_folder`, `guitest_*`). Job jalan di pool rayon; progres lewat event `job` dan `done`. Pengaturan = JSON di folder config aplikasi (env `PDFTOOL_SETTINGS` untuk path lain).
- `rust/app/ui`: `index.html`, `style.css`, `app.js`, `guitest.js`. Wajib jalan di WebKit macOS 10.15 (Safari 13): ES2017, tanpa `?.`/`??`, tanpa flex `gap`, tanpa `inset`, tanpa `<dialog>`. Urutan daftar diubah dengan event mouse biasa, bukan drag HTML5 (bentrok dengan seret file dari luar di Windows).
- `rust/i18n.json`: semua teks Indonesia/English, dipakai backend dan tampilan. Teks baru wajib ditambah di sini, jangan hardcode. Bentuk tunggal: kunci `<key>_1` dipakai kalau `n` = 1. Bahasa dari sistem (paksa: env `PDFTOOL_LANG=id|en`).

## Git
- Remote: https://github.com/kucingidaman/pdftool_idaman
- Push source updates to `master` after every change.
- Exe/dmg is not committed to repo (too large). Dibagikan sebagai satu file per platform di GitHub Releases (`.exe` Windows, `.dmg` macOS).

## Notes
- Mac Intel: `MACOSX_DEPLOYMENT_TARGET=10.15`; CI menolak biner yang butuh macOS lebih baru.
- Windows: exe mentah butuh WebView2 (bawaan Windows 11 / Windows 10 yang ter-update).
- Batch folder conversion preserves directory structure.
- File sumber tidak pernah ditimpa; nama yang bentrok diberi akhiran `_1`, `_2`, dst.
- Lisensi AGPL (MuPDF).
