@echo off
REM Seret satu berkas .dump dari folder cadangan ke atas berkas ini.
cd /d "%~dp0"
if "%~1"=="" (
  echo Seret berkas .dump dari folder cadangan ke atas pulihkan-database.bat.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m medasst.db.cadangan pulihkan "%~1"
pause
