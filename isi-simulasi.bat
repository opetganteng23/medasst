@echo off
REM Mengisi data contoh dan satu akun per role. Jangan dipakai bersama data pasien asli.
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
python -m medasst.db.simulasi
pause
