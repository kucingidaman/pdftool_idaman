@echo off
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo Membuat virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Gagal membuat virtual environment. Pastikan Python terinstall.
        exit /b 1
    )
)

echo Install dependencies...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

echo Build executable...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name PDFOfficeConverter --hidden-import win32com.client --hidden-import pythoncom main.py
if errorlevel 1 exit /b 1

echo.
echo Build selesai. File ada di: dist\PDFOfficeConverter.exe
pause
