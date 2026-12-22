@echo off
REM Membuat pengguna admin pertama. Jalankan siapkan-database.bat dulu.
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python -m medasst.auth.cli buat-admin
pause
