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
REQ=requirements.txt
if [ "$(uname -m)" = "x86_64" ]; then
    REQ=requirements-macos-intel.txt  # Mac Intel: versi pustaka yang masih mendukung Intel
fi
.venv/bin/python -m pip install -r "$REQ"
.venv/bin/python -m pip install pyinstaller==6.22.3

echo "Build aplikasi..."
.venv/bin/python -m PyInstaller --noconfirm --windowed \
    --name "PDFOfficeConverter" \
    --osx-bundle-identifier "id.kucingidaman.pdfofficeconverter" \
    main.py

# Tanda tangan ad-hoc agar bisa dibuka di Mac lain tanpa error "rusak".
codesign --force --deep --sign - "dist/PDFOfficeConverter.app" 2>/dev/null || true

echo "Uji hasil build..."
"dist/PDFOfficeConverter.app/Contents/MacOS/PDFOfficeConverter" --selftest

echo "Membuat file .dmg..."
rm -rf dist/dmg dist/PDFOfficeConverter.dmg
mkdir -p dist/dmg
cp -R dist/PDFOfficeConverter.app dist/dmg/
ln -s /Applications dist/dmg/Applications
hdiutil create -volname "PDF Office Converter" -srcfolder dist/dmg -ov -format UDZO dist/PDFOfficeConverter.dmg
rm -rf dist/dmg

echo
echo "Build selesai: dist/PDFOfficeConverter.dmg (satu file, siap dibagikan)"
echo "Untuk konversi Word/Excel/PowerPoint ke PDF, install LibreOffice: brew install --cask libreoffice"
