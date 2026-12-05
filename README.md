# PDF & Office Converter

Aplikasi desktop untuk Windows dan macOS: konversi PDF, gambar, dan file Office, plus gabung, pisah, dan kompres PDF. Bisa banyak file sekaligus, struktur folder tetap dipertahankan.

Tampilan otomatis memakai Bahasa Indonesia kalau bahasa sistem Indonesia/Melayu, selain itu English.

| Dari | Ke |
|---|---|
| PDF | PNG, JPG, DOCX, XLSX, PPTX |
| Gambar (PNG, JPG, BMP, GIF, TIFF, WEBP) | PDF, PNG, JPG |
| Word, Excel, PowerPoint (juga ODT/ODS/ODP/RTF) | PDF |

## Download

Buka halaman **[Releases](https://github.com/kucingidaman/pdftool_idaman/releases/latest)**, lalu unduh sesuai komputer:

- **Windows 10/11**: `PDFOfficeConverter-Windows.zip`
- **Mac M1/M2/M3/M4**: `PDFOfficeConverter-macOS-AppleSilicon.zip`
- **Mac Intel** (Mac sebelum akhir 2020): `PDFOfficeConverter-macOS-Intel.zip`

Tidak yakin jenis Mac-nya? Klik menu Apple > **About This Mac**. Kalau tertulis "Chip Apple M...", pilih AppleSilicon. Kalau "Processor Intel...", pilih Intel.

### Windows

1. Ekstrak zip, jalankan `PDFOfficeConverter.exe`.
2. Kalau muncul "Windows protected your PC", klik **More info** > **Run anyway**. Ini muncul karena aplikasinya belum punya sertifikat berbayar, bukan karena virus.
3. Saat pertama dibuka, perlu beberapa detik sebelum jendelanya muncul.

Konversi Word/Excel/PowerPoint ke PDF memakai Microsoft Office kalau terpasang. Kalau tidak ada, pasang [LibreOffice](https://www.libreoffice.org/download/) (gratis).

### macOS

1. Klik dua kali file zip, lalu seret `PDFOfficeConverter.app` ke folder **Applications**.
2. Pertama kali: **klik kanan** aplikasinya > **Open** > **Open**. Kalau tetap ditolak, buka **System Settings > Privacy & Security**, gulir ke bawah, klik **Open Anyway**.
3. Kalau muncul pesan aplikasi "rusak" (damaged), buka Terminal lalu jalankan:
   ```
   xattr -cr /Applications/PDFOfficeConverter.app
   ```
   Setelah itu buka lagi.

Konversi Word/Excel/PowerPoint ke PDF di Mac butuh [LibreOffice](https://www.libreoffice.org/download/) (gratis). Fitur lain jalan tanpa LibreOffice.

## Cara pakai

1. **Pilih File** atau **Pilih Folder**, atau seret file/folder ke jendela.
2. Pilih **Aksi**: Konversi, Gabung jadi 1 PDF, Pisah PDF per halaman, atau Kompres PDF.
3. Untuk Konversi, centang format output.
4. Klik **Mulai**. Hasil masuk ke folder `Hasil` di sebelah file input, atau ke folder yang dipilih lewat **Pilih Folder Output**.

File asli tidak pernah ditimpa.

## Untuk developer

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip ...
python main.py                                # jalankan
python main.py --selftest                     # uji semua konversi tanpa jendela
```

Build lokal: `build.bat` (Windows) atau `./build_mac.sh` (macOS).

Build otomatis: setiap push ke `master` membuat build Windows dan macOS di tab **Actions**. Untuk menerbitkan rilis baru:

```
git tag v1.1.1
git push origin v1.1.1
```

GitHub Actions membuat exe/app, menguji dengan `--selftest`, lalu mengunggahnya ke Releases.
