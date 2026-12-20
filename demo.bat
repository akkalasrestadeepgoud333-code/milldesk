@echo off
REM Demo with two months of sample data, kept in a SEPARATE file (data\demo.sqlite3). Real books are never touched.
cd /d "%~dp0"
chcp 65001 >nul
title MillDesk DEMO
set MILLDESK_DB=demo
python manage.py migrate --noinput >nul
python manage.py seed_demo
echo.
echo DEMO running at http://localhost:8001   (logins: manager / clerk / owner, password demo1234)
start "" http://localhost:8001
python -m waitress --listen=0.0.0.0:8001 config.wsgi:application
pause
