# AGENTS.md

## Project
PDF & Office Converter desktop app for Windows. Built with Python 3.14, PySide6, PyMuPDF, Pillow, python-docx, openpyxl, python-pptx, pdf2docx, pdfplumber, pywin32, PyInstaller.

## Commands
- Build exe: `build.bat`
- Run exe: `dist\PDFOfficeConverter.exe`
- Install deps: `.venv\Scripts\python.exe -m pip install -r requirements.txt`

## Git
- Remote: https://github.com/kucingidaman/pdftool_idaman
- Push source updates to `master` after every change.
- Exe is not committed to repo (too large). Upload exe as GitHub release asset instead.

## Notes
- Office to PDF requires Microsoft Office installed.
- Batch folder conversion preserves directory structure.
