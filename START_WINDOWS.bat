@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Gae Sang Chan Song - Local Demo v1.4
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 server.py
    goto finish
)
where python >nul 2>&1
if %errorlevel%==0 (
    python server.py
    goto finish
)
echo Python 3.10 or newer is required.
echo Download it from https://www.python.org/downloads/
echo Enable Add Python to PATH during installation.
:finish
pause
