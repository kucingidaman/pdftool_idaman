# PDF & Office Converter

Aplikasi desktop untuk Windows dan macOS: konversi PDF, gambar, dan file Office, plus gabung, pisah, dan kompres PDF. Bisa banyak file sekaligus, struktur folder tetap dipertahankan.

Tampilan otomatis memakai Bahasa Indonesia kalau bahasa sistem Indonesia/Melayu, selain itu English.

| Dari | Ke |
|---|---|
| PDF | PNG, JPG, DOCX, XLSX, PPTX |
| Gambar (PNG, JPG, BMP, GIF, TIFF, WEBP) | PDF, PNG, JPG |
| Word, Excel, PowerPoint (juga ODT/ODS/ODP/RTF) | PDF |

## Download

Buka halaman **[Releases](https://github.com/kucingidaman/pdftool_idaman/releases/latest)** dan unduh **satu file** saja:

| Komputer | File |
|---|---|
| Windows 10/11 | `PDFOfficeConverter-Windows.exe` |
| Mac M1/M2/M3/M4 (akhir 2020 ke atas) | `PDFOfficeConverter-macOS-AppleSilicon.dmg` |
| Mac Intel (mis. MacBook 2018), macOS 12 Monterey ke atas | `PDFOfficeConverter-macOS-Intel.dmg` |

Tidak yakin jenis Mac-nya? Klik menu Apple > **About This Mac**. "Chip Apple M..." berarti AppleSilicon, "Processor Intel..." berarti Intel. Versi macOS juga terlihat di jendela itu.

### Windows

1. Klik dua kali `PDFOfficeConverter-Windows.exe`. Tidak perlu install.
2. Kalau muncul "Windows protected your PC", klik **More info** > **Run anyway**. Ini muncul karena aplikasinya belum punya sertifikat berbayar, bukan karena virus.
3. Saat dibuka, perlu beberapa detik sebelum jendelanya muncul.

Konversi Word/Excel/PowerPoint ke PDF memakai Microsoft Office kalau terpasang. Kalau tidak ada, pasang [LibreOffice](https://www.libreoffice.org/download/) (gratis).

### macOS

1. Klik dua kali file `.dmg`, lalu seret **PDFOfficeConverter** ke folder **Applications**. Setelah itu eject disk "PDF Office Converter" dari sidebar Finder.
2. Buka pertama kali. Langkah ini cuma perlu sekali, karena aplikasinya belum punya sertifikat Apple berbayar:
   - **macOS 15 Sequoia atau lebih baru:** klik dua kali aplikasinya, lalu klik **Done** di peringatan. Buka **System Settings > Privacy & Security**, gulir ke bawah, klik **Open Anyway**, masukkan password, lalu klik **Open Anyway** lagi.
   - **macOS 12–14:** di Applications, **klik kanan** aplikasinya > **Open** > **Open**.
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

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip ...
python main.py                                # jalankan
python main.py --selftest                     # uji semua konversi tanpa jendela
python main.py --guitest hasil-uji            # uji jendela + screenshot ke folder hasil-uji
```

Build lokal: `build.bat` (Windows) atau `./build_mac.sh` (macOS).

Build otomatis: setiap push ke `master` membuat build Windows dan macOS di tab **Actions**. Untuk menerbitkan rilis baru:

```
git tag v1.1.1
git push origin v1.1.1
```

GitHub Actions membuat exe/app, menguji dengan `--selftest`, lalu mengunggahnya ke Releases.
