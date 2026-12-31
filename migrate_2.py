import re
from pathlib import Path

f = Path('gui.py')
content = f.read_text(encoding='utf-8')

# Reemplazar _toggle_discord_bot
old_toggle = re.search(r'    def _toggle_discord_bot\(self\):.*?messagebox\.showerror\("Error al iniciar bot", str\(e\)\)', content, re.DOTALL).group(0)
new_toggle = """    def _toggle_discord_bot(self):
        if self.bot_controller._running:
            self.bot_controller.stop()
            self.btn_discord_bot.configure(text="Bot Discord: OFF", fg_color="#3a3f4b")
        else:
            from discord_bot import cargar_config
            cfg = cargar_config()
            token = cfg.get("token", "")
            users = []
            for u in cfg.get("allowed_users", []):
                try: users.append(int(u))
                except: pass
            
            if not token:
                messagebox.showerror("Error", "No hay token en bot_config.json")
                return
                
            self.bot_controller.start(token, users)
            self.btn_discord_bot.configure(text="Bot Discord: ON", fg_color="#5865F2")"""

content = content.replace(old_toggle, new_toggle)

# Reemplazar cierres de app
content = re.sub(r'if self\.bot_proc and self\.bot_proc\.poll\(\) is None:.*?threading\.Thread\(target=self\._cerrar_bot_y_salir, daemon=True\)\.start\(\)\n            return', 
                 'if self.bot_controller._running:\n            self.bot_controller.stop()', content, flags=re.DOTALL)

content = content.replace('self._cerrar_bot_bloqueante()', 'self.bot_controller.stop()')

# Eliminar métodos obsoletos
content = re.sub(r'    def _cerrar_bot_bloqueante\(self\):.*?self\.bot_proc = None\n', '', content, flags=re.DOTALL)
content = re.sub(r'    def _vigilar_bot\(self, proc: subprocess\.Popen\):.*?self\.bot_proc = None\n', '', content, flags=re.DOTALL)

f.write_text(content, encoding='utf-8')
