@echo off
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Gagal membuat virtual environment. Pastikan Python terinstall.
        exit /b 1
    )
)

echo Installing dependencies...
.venv\Scripts\python.exe -m pip install -r requirements.txt

echo Building executable...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --name PDFOfficeConverter --hidden-import win32com.client --hidden-import pythoncom main.py

echo.
echo Build selesai. File ada di: dist\PDFOfficeConverter.exe
pause
