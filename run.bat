@echo off
REM Jalankan Medasst di Windows. Pertama kali: membuat virtualenv dan memasang dependensi.
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt
if not exist .env copy .env.example .env >nul
echo Buka http://127.0.0.1:8000 di browser
python -m uvicorn medasst.main:app --host 127.0.0.1 --port 8000
