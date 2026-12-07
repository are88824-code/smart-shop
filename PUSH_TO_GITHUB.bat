@echo off
chcp 65001 >nul
cd /d "%~dp0"
title One-Click Deploy: GitHub + Render
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0push_to_github.ps1"
echo.
pause
