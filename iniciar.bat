@echo off
title MC Server Creator
cd /d "%~dp0"
python -c "import requests, customtkinter" >nul 2>&1 || python -m pip install requests customtkinter
python gui.py
pause
