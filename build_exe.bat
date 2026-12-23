@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo  YouTube Auto Video: kompyuter ilovasini (.exe) yig'ish
echo ============================================================

set PY=python
where py >nul 2>nul && set PY=py -3
%PY% -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

if not exist venv\Scripts\python.exe (
  echo Virtual muhit yaratilmoqda...
  %PY% -m venv venv
)
if not exist venv\Scripts\python.exe goto novenv

echo Kutubxonalar o'rnatilmoqda (birinchi marta bir necha daqiqa)...
venv\Scripts\python.exe -m pip install -q -U pip
venv\Scripts\python.exe -m pip install -q -U -r requirements.txt -r requirements-build.txt
if errorlevel 1 goto pipfail

venv\Scripts\python.exe make_icon.py
echo.
echo PyInstaller ishlamoqda (5-10 daqiqa olishi mumkin)...
venv\Scripts\python.exe -m PyInstaller --noconfirm --clean YouTubeAutoVideo.spec
if errorlevel 1 goto fail

echo.
echo ============================================================
echo  TAYYOR:  dist\YouTubeAutoVideo\YouTubeAutoVideo.exe
echo ============================================================

set ISCC=
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not defined ISCC goto noiscc
echo O'rnatuvchi yig'ilmoqda...
"%ISCC%" installer.iss
if not errorlevel 1 echo O'RNATUVCHI: Output\YouTubeAutoVideo-Setup.exe
goto end
:noiscc
echo Setup.exe kerak bo'lsa: jrsoftware.org dan Inno Setup 6 ni o'rnating va shu faylni qayta ishga tushiring.
:end
echo.
pause
exit /b 0

:nopython
echo Python 3.10 - 3.13 topilmadi. python.org dan o'rnating ("Add Python to PATH" belgisi bilan).
pause
exit /b 1
:novenv
echo Virtual muhit yaratilmadi.
pause
exit /b 1
:pipfail
echo Kutubxonalarni o'rnatib bo'lmadi. Internetni tekshiring.
pause
exit /b 1
:fail
echo Yig'ishda xato chiqdi. Yuqoridagi xabarni o'qing.
pause
exit /b 1