#!/usr/bin/env bash
# Build aplikasi macOS (.app) untuk Mac yang menjalankan build ini (Apple Silicon atau Intel).
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
    echo "Membuat virtual environment..."
    "$PY" -m venv .venv || { echo "Gagal membuat virtual environment. Pastikan Python 3 terinstall (brew install python)."; exit 1; }
fi

echo "Install dependencies..."
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt

echo "Build aplikasi..."
.venv/bin/python -m PyInstaller --noconfirm --windowed \
    --name "PDFOfficeConverter" \
    --osx-bundle-identifier "id.kucingidaman.pdfofficeconverter" \
    main.py

# Tanda tangan ad-hoc agar bisa dibuka di Mac lain tanpa error "rusak".
codesign --force --deep --sign - "dist/PDFOfficeConverter.app" 2>/dev/null || true

echo "Uji hasil build..."
"dist/PDFOfficeConverter.app/Contents/MacOS/PDFOfficeConverter" --selftest

echo
echo "Build selesai: dist/PDFOfficeConverter.app"
echo "Untuk konversi Word/Excel/PowerPoint ke PDF, install LibreOffice: brew install --cask libreoffice"
