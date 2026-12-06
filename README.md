# PDF & Office Converter

Aplikasi desktop untuk Windows dan macOS: konversi PDF, gambar, dan file Office, plus gabung, pisah, dan kompres PDF. Bisa banyak file sekaligus, struktur folder tetap dipertahankan.

Versi 2 ditulis ulang dengan Rust: file jauh lebih kecil (Windows 19 MB, Mac 7 MB; versi 1 sekitar 200 MB) dan langsung terbuka (versi 1 perlu beberapa detik). Mesin PDF-nya tetap MuPDF, jadi kualitas hasil sama.

Tampilan otomatis memakai Bahasa Indonesia kalau bahasa sistem Indonesia/Melayu, selain itu English.

| Dari | Ke |
|---|---|
| PDF | PNG, JPG, PPTX |
| Gambar (PNG, JPG, BMP, GIF, TIFF, WEBP) | PDF, PNG, JPG |
| Word, Excel, PowerPoint (juga ODT/ODS/ODP/RTF) | PDF |

**PDF ke Word/Excel** tidak ada lagi di versi 2 karena jarang dipakai. Kalau sesekali perlu, unduh versi 1 ([v1.1.0](https://github.com/kucingidaman/pdftool_idaman/releases/tag/v1.1.0)). Keduanya bisa dipasang bersamaan.

## Download

Buka halaman **[Releases](https://github.com/kucingidaman/pdftool_idaman/releases/latest)** dan unduh **satu file** saja:

| Komputer | File |
|---|---|
| Windows 10/11 | `PDFOfficeConverter-Windows.exe` |
| Mac M1/M2/M3/M4 (akhir 2020 ke atas) | `PDFOfficeConverter-macOS-AppleSilicon.dmg` |
| Mac Intel (mis. MacBook 2018), macOS 10.15 Catalina ke atas | `PDFOfficeConverter-macOS-Intel.dmg` |

Tidak yakin jenis Mac-nya? Klik menu Apple > **About This Mac**. "Chip Apple M..." berarti AppleSilicon, "Processor Intel..." berarti Intel. Versi macOS juga terlihat di jendela itu.

### Windows

1. Klik dua kali `PDFOfficeConverter-Windows.exe`. Tidak perlu install.
2. Kalau muncul "Windows protected your PC", klik **More info** > **Run anyway**. Ini muncul karena aplikasinya belum punya sertifikat berbayar, bukan karena virus.
3. Butuh Microsoft Edge WebView2, yang sudah ada di Windows 11 dan Windows 10 yang rutin di-update. Kalau jendelanya tidak muncul sama sekali, pasang [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) (gratis).

Konversi Word/Excel/PowerPoint ke PDF memakai Microsoft Office kalau terpasang. Kalau tidak ada, pasang [LibreOffice](https://www.libreoffice.org/download/) (gratis).

### macOS

1. Klik dua kali file `.dmg`, lalu seret **PDFOfficeConverter** ke folder **Applications**. Setelah itu eject disk "PDF Office Converter" dari sidebar Finder.
2. Buka pertama kali. Langkah ini cuma perlu sekali, karena aplikasinya belum punya sertifikat Apple berbayar:
   - **macOS 15 Sequoia atau lebih baru:** klik dua kali aplikasinya, lalu klik **Done** di peringatan. Buka **System Settings > Privacy & Security**, gulir ke bawah, klik **Open Anyway**, masukkan password, lalu klik **Open Anyway** lagi.
   - **macOS 10.15–14:** di Applications, **klik kanan** aplikasinya > **Open** > **Open**.
3. Kalau muncul pesan aplikasi "rusak" (damaged), buka Terminal lalu jalankan:
   ```
   xattr -cr /Applications/PDFOfficeConverter.app
   ```
   Setelah itu buka lagi.

Konversi Word/Excel/PowerPoint ke PDF di Mac butuh [LibreOffice](https://www.libreoffice.org/download/) (gratis). Fitur lain jalan tanpa LibreOffice.

## Cara pakai

1. **Pilih File** atau **Pilih Folder**, atau seret file/folder ke jendela. File muncul di daftar.
2. Atur daftar kalau perlu: seret untuk mengubah urutan (atau pakai **Naik**/**Turun**), **Hapus** atau tombol Delete untuk membuang file, **Urutkan A-Z** untuk mengurutkan nama. Urutan ini dipakai saat Gabung PDF.
3. Pilih **Aksi**: Konversi, Gabung jadi 1 PDF, Pisah PDF per halaman, atau Kompres PDF.
4. Untuk Konversi, centang format output.
5. Klik **Mulai**. Hasil masuk ke folder `Hasil` di sebelah file input, atau ke folder yang dipilih lewat **Pilih Folder Output** (tombol **Default** mengembalikannya).

Pengaturan terakhir (aksi, format, folder output, DPI, kualitas, ukuran jendela) diingat untuk pemakaian berikutnya. File asli tidak pernah ditimpa.

## Untuk developer

Kode versi 2 ada di folder `rust/`. Butuh [Rust](https://rustup.rs) dan clang/libclang (MuPDF dikompilasi dari source, sekitar 2 menit pertama kali).

```
cd rust
cargo test -p pdftool-core                       # uji semua konversi (tanpa jendela)
cargo run -p pdftool-core --example run -- '{"type":"split","input":"a.pdf","output_dir":"out"}'
cargo build --release -p pdfofficeconverter      # aplikasi (Windows/macOS)
target/release/PDFOfficeConverter --selftest     # uji hasil build
target/release/PDFOfficeConverter --guitest uji  # uji jendela + screenshot ke folder uji
```

Di macOS, bundle `.app` dibuat dengan `npx @tauri-apps/cli@2 build --bundles app` dari folder `rust/app`. Di Linux aplikasinya butuh paket webkit2gtk-4.1.

Build otomatis: setiap push ke `master` menguji dan membuat build Windows dan macOS di tab **Actions**. Untuk menerbitkan rilis baru, buat tag `v2.x.y` (lewat halaman Releases atau `git push origin v2.x.y`). GitHub Actions membuat exe/dmg, mengujinya dengan `--selftest` dan `--guitest`, lalu mengunggahnya ke Releases.

Versi 1 (Python) masih ada di `src/` dan `main.py`. Build-nya lewat workflow manual **Build Python (v1.x)** di tab Actions, atau `build.bat` / `./build_mac.sh`.
