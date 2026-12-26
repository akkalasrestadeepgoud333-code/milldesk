@echo off
REM One-time setup on the mill PC. Needs Python 3.12+ (free, python.org) with "Add to PATH" ticked.
cd /d "%~dp0"
chcp 65001 >nul
echo.
echo === MillDesk setup ===
python --version || (echo Python is not installed. Install it free from python.org, tick "Add python.exe to PATH", then run this again. & pause & exit /b 1)
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt || (echo Could not install packages. Check the internet connection. & pause & exit /b 1)
python manage.py migrate --noinput || (pause & exit /b 1)
python manage.py setup_mill --ask || (pause & exit /b 1)
python manage.py collectstatic --noinput >nul
echo.
echo Setup done. Write down the manager ID and password shown above.
python shortcuts.py
echo.
echo Next: double-click the MillDesk icon on the desktop.
pause
