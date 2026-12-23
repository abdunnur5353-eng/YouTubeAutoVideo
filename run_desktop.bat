@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 goto nopython
if not exist venv\Scripts\python.exe (
  echo Virtual muhit yaratilmoqda...
  %PY% -m venv venv
)
echo Kutubxonalar tekshirilmoqda, birinchi marta bir necha daqiqa oladi...
venv\Scripts\python.exe -m pip install -q -U -r requirements.txt
if errorlevel 1 echo OGOHLANTIRISH: kutubxonalarni yangilab bo'lmadi. Internetni tekshiring.
start "" venv\Scripts\pythonw.exe desktop.py
exit /b 0
:nopython
echo Python 3.10 yoki yangisi topilmadi. python.org dan o'rnating ("Add Python to PATH" belgisi bilan).
pause
exit /b 1
