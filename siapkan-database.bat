@echo off
REM Menyiapkan database PostgreSQL. Aman dijalankan ulang.
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python -m medasst.db.siapkan
pause
