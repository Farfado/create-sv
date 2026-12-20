# MC Server Creator

Script en Python para crear y gestionar servidores locales de Minecraft (PaperMC, Fabric, Vanilla y Forge).

## Características
- Descarga automática del `server.jar` desde APIs oficiales.
- Detección automática de la versión de Java necesaria (11, 17 o 21).
- Integración con un único `playit.exe` en la carpeta raíz.
- Menú para crear e iniciar servidores existentes.

## Uso
1. Instalar dependencias: `pip install requests`
2. (Opcional) Colocar `playit.exe` en la carpeta raíz.
3. Ejecutar: `python main.py`