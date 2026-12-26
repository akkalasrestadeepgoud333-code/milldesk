@echo off
REM Starts MillDesk for everyone on the mill's Wi-Fi / LAN. Keep this window open (minimise it).
REM First it installs a new version if one is published. The books in the data folder are never replaced.
cd /d "%~dp0"
chcp 65001 >nul
title MillDesk - keep this window open
REM The brackets make Windows read all of this first, so an update may safely replace this file while it runs.
(
  python update.py
  call "%~dp0run.bat"
  exit /b
)
