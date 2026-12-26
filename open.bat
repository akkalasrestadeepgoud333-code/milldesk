@echo off
REM The MillDesk desktop icon opens this.
cd /d "%~dp0"
title Opening MillDesk
python open.py || pause
