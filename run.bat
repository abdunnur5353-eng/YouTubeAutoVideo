@echo off
rem Brauzerda ishga tushirish. O'z oynasida ochish uchun run_desktop.bat, tayyor .exe uchun build_exe.bat.
chcp 65001 >nul
cd /d "%~dp0"
if not exist app.py goto noextract

set PY=python
where py >nul 2>nul && set PY=py -3
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

if not exist venv\Scripts\python.exe (
  echo Virtual muhit yaratilmoqda...
  %PY% -m venv venv
)
if not exist venv\Scripts\python.exe goto novenv

echo Kutubxonalar tekshirilmoqda, birinchi marta bir necha daqiqa oladi...
venv\Scripts\python.exe -m pip install -q -U -r requirements.txt
if errorlevel 1 echo OGOHLANTIRISH: kutubxonalarni yangilab bo'lmadi. Internetni tekshiring.

echo.
echo Dastur ishga tushmoqda: http://127.0.0.1:8000
echo Bu oynani yopmang.
venv\Scripts\python.exe app.py
pause
exit /b

:noextract
echo Avval zip faylni oching: o'ng tugma, keyin "Extract All".
pause
exit /b 1

:nopython
echo Python 3.10 yoki yangisi topilmadi.
echo python.org dan o'rnating va "Add Python to PATH" ni belgilang.
pause
exit /b 1

:novenv
echo Virtual muhit yaratilmadi. Python'ni qayta o'rnatib ko'ring.
pause
exit /b 1
