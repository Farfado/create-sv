@echo off
title MC Server Creator
cd /d "%~dp0"
python -c "import requests, customtkinter" >nul 2>&1
if errorlevel 1 (
    python -m pip install requests customtkinter
    if errorlevel 1 (
        echo [X] Error al instalar dependencias ^(requests, customtkinter^).
        pause
        exit /b 1
    )
)
python gui.py
pause
