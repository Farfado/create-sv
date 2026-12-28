@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MC Server Creator - Instalador

echo ==========================================
echo        MC Server Creator - Inicio
echo ==========================================
echo.

:: 1. Verificar Python
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [X] No se encontro Python en el sistema.
    echo     Instalalo desde https://www.python.org/downloads/
    echo     Recorda marcar la casilla "Add Python to PATH".
    pause
    exit /b 1
)

:: 2. Crear entorno virtual si no existe
if not exist ".venv\Scripts\python.exe" (
    echo [+] Creando entorno virtual .venv...
    python -m venv .venv
    if %errorlevel% neq 0 (
        echo [X] Error al crear el entorno virtual.
        pause
        exit /b 1
    )
)

:: 3. Instalar dependencias
echo [+] Verificando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
if exist "requirements.txt" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
) else (
    ".venv\Scripts\python.exe" -m pip install customtkinter requests discord.py --quiet
)

if %errorlevel% neq 0 (
    echo [X] Error al instalar las dependencias.
    pause
    exit /b 1
)

:: 4. Verificar playit.exe (opcional)
if not exist "playit.exe" (
    echo.
    echo [!] AVISO: No se encontro "playit.exe" en esta carpeta.
    echo     El tunel automatico no va a funcionar hasta que lo descargues en:
    echo     https://playit.gg/download
    echo     (y lo pongas en esta misma carpeta).
    echo.
    pause
)

:: 5. Abrir el panel sin ventana negra de consola
echo [OK] Iniciando panel...
start "" ".venv\Scripts\pythonw.exe" gui.py
exit /b 0