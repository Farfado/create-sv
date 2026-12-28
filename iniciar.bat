@echo off
title MC Server Creator
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import requests, customtkinter, discord" >nul 2>&1
if errorlevel 1 (
    if exist "requirements.txt" (
        "%PY%" -m pip install -r requirements.txt
    ) else (
        "%PY%" -m pip install requests customtkinter discord.py
    )
    if errorlevel 1 (
        echo [X] Error al instalar dependencias.
        pause
        exit /b 1
    )
)
"%PY%" gui.py
pause
