@echo off
REM Starts MillDesk for everyone on the mill's Wi-Fi / LAN. Keep this window open (minimise it).
cd /d "%~dp0"
chcp 65001 >nul
title MillDesk - keep this window open
python manage.py backup
python manage.py migrate --noinput >nul
echo.
echo ================================================================
echo   MillDesk is running.
echo   On this PC open:            http://localhost:8000
echo   On other PCs / phones open:  http://THIS-PC-ADDRESS:8000
echo   This PC's address is the IPv4 number below (e.g. 192.168.1.20):
ipconfig | findstr /c:"IPv4"
echo   Owner app:                   add /owner/ to the address
echo   Closing this window stops MillDesk.
echo ================================================================
echo.
python -m waitress --listen=0.0.0.0:8000 --threads=8 config.wsgi:application
pause
