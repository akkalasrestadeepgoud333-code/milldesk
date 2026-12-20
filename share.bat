@echo off
REM Share the DEMO over the internet with a free Cloudflare link (no account needed).
REM The link works only while this window is open and this PC is on. It changes every time.
cd /d "%~dp0"
chcp 65001 >nul
title MillDesk DEMO - online link (keep open)
set CF=%USERPROFILE%\tools\cloudflared\cloudflared.exe
if not exist "%CF%" (
  echo Downloading Cloudflare tunnel ^(free, one time^)...
  mkdir "%USERPROFILE%\tools\cloudflared" 2>nul
  powershell -NoProfile -Command "Invoke-WebRequest -UseBasicParsing 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe' -OutFile '%CF%'"
)
set MILLDESK_DB=demo
set MILLDESK_ORIGINS=https://*.trycloudflare.com
python manage.py migrate --noinput >nul
python manage.py seed_demo
start "MillDesk demo server" /min python -m waitress --listen=127.0.0.1:8001 --threads=8 config.wsgi:application
echo.
echo ================================================================
echo  Wait a few seconds. Your link is the line ending in .trycloudflare.com below.
echo  Logins: manager / clerk / owner   password: demo1234
echo  Closing this window stops the link.
echo ================================================================
"%CF%" tunnel --no-autoupdate --url http://127.0.0.1:8001
