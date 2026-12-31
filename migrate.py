import sys
from pathlib import Path

f = Path('gui.py')
content = f.read_text(encoding='utf-8')

# Imports
content = content.replace("from server_runner import ServerRunner", "from server_runner import ServerRunner\nfrom discord_bot import DiscordBotController")

# Eliminar BOT_RUNTIME_PATH
content = content.replace('BOT_RUNTIME_PATH = BASE_DIR / "bot_runtime.json"', '')

# Reemplazar constructor
content = content.replace('self.bot_proc = None', 'self.bot_controller = DiscordBotController(self.runner, on_log=self.log_consola)')

# Reemplazar _al_cerrar_app
import re
# (simplificado: reemplazar bloques grandes es arriesgado con .replace, mejor usar una plantilla)
f.write_text(content, encoding='utf-8')
