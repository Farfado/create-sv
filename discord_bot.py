import asyncio
import atexit
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

from java_utils import buscar_java_instalado, java_requerido
from server_runner import leer_comando_java_desde_bat

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"
PLAYIT_PATH = BASE_DIR / "playit.exe"
CONFIG_PATH = BASE_DIR / "bot_config.json"
RUNTIME_PATH = BASE_DIR / "estado_runtime.json"
BOT_RUNTIME_PATH = BASE_DIR / "bot_runtime.json"


def cargar_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[!] Error leyendo bot_config.json: {e}")
    return {
        "token": os.getenv("DISCORD_BOT_TOKEN", ""),
        "allowed_users": [],
    }


cfg = cargar_config()
TOKEN = str(cfg.get("token", "")).strip()
ALLOWED_USERS: set[int] = set()
for _uid in cfg.get("allowed_users", []):
    try:
        ALLOWED_USERS.add(int(_uid))
    except (TypeError, ValueError):
        pass

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

# Procesos activos iniciados por el bot: { "nombre_sv": subprocess.Popen }
PROCESOS: dict[str, subprocess.Popen] = {}
_LOCK = threading.Lock()


def _actualizar_bot_runtime():
    with _LOCK:
        activos = [n for n, p in PROCESOS.items() if p.poll() is None]
    tmp = BOT_RUNTIME_PATH.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps({"activos": activos}), encoding="utf-8")
        os.replace(tmp, BOT_RUNTIME_PATH)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except Exception:
            pass


def es_autorizado(user_id: int) -> bool:
    if not ALLOWED_USERS:
        return False
    return user_id in ALLOWED_USERS


def listar_servidores() -> list[str]:
    if not SERVERS_DIR.exists():
        return []
    return sorted(
        d.name for d in SERVERS_DIR.iterdir()
        if d.is_dir() and (d / "server_info.json").exists()
    )


def leer_info(nombre: str) -> dict:
    p = SERVERS_DIR / nombre / "server_info.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def esta_corriendo(nombre: str) -> bool:
    with _LOCK:
        proc = PROCESOS.get(nombre)
        if proc is not None and proc.poll() is None:
            return True
        if proc is not None and proc.poll() is not None:
            PROCESOS.pop(nombre, None)
    _actualizar_bot_runtime()
    if RUNTIME_PATH.exists():
        try:
            datos = json.loads(RUNTIME_PATH.read_text(encoding="utf-8"))
            return datos.get("servidor") == nombre and datos.get("estado") in ("starting", "online")
        except Exception:
            return False
    return False


def _iniciar_playit_si_aplica(carpeta: Path, info: dict):
    bat = carpeta / "iniciar.bat"
    usa_playit = bool(info.get("playit", False))
    if not usa_playit and bat.exists():
        usa_playit = "playit.exe" in bat.read_text(encoding="utf-8", errors="ignore").lower()
    if not usa_playit or not PLAYIT_PATH.exists():
        return
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        check = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq playit.exe"],
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=flags,
        )
        if "playit.exe" not in check.stdout.lower():
            subprocess.Popen(f'start "Playit Tunnel" "{PLAYIT_PATH.resolve()}"', shell=True)
    except Exception:
        pass


def iniciar_servidor(nombre: str) -> tuple[bool, str]:
    if nombre not in listar_servidores():
        return False, f"No existe el servidor `{nombre}`."
    carpeta = SERVERS_DIR / nombre
    if esta_corriendo(nombre):
        return False, f"El servidor `{nombre}` ya está encendido."

    info = leer_info(nombre)
    ram = info.get("ram", "2G")
    ver = str(info.get("version", ""))
    cmd = leer_comando_java_desde_bat(carpeta)
    if not cmd:
        jar = carpeta / "server.jar"
        if not jar.exists():
            return False, f"No encontré `iniciar.bat` ni `server.jar` en `{nombre}`."
        ruta_java = buscar_java_instalado(java_requerido(ver)) or "java"
        cmd = [ruta_java, f"-Xmx{ram}", f"-Xms{ram}", "-jar", "server.jar", "nogui"]

    _iniciar_playit_si_aplica(carpeta, info)

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(carpeta),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        with _LOCK:
            PROCESOS[nombre] = proc
        _actualizar_bot_runtime()
        return True, f"Iniciando **{nombre}**..."
    except Exception as e:
        return False, f"Error al iniciar `{nombre}`: `{e}`"


def detener_servidor(nombre: str) -> tuple[bool, str]:
    if nombre not in listar_servidores():
        return False, f"No existe el servidor `{nombre}`."
    with _LOCK:
        proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        _actualizar_bot_runtime()
        return False, f"El servidor `{nombre}` no fue iniciado por el bot o ya está apagado."
    try:
        if proc.stdin:
            proc.stdin.write("stop\n")
            proc.stdin.flush()
        return True, f"Enviando `stop` a **{nombre}**..."
    except Exception as e:
        return False, f"Error enviando stop: `{e}`"


def cerrar_todos_los_servidores():
    """Detiene limpiamente solo los procesos de servidor iniciados por este bot."""
    with _LOCK:
        activos = [(n, p) for n, p in PROCESOS.items() if p.poll() is None]
    if not activos:
        _actualizar_bot_runtime()
        return

    print(f"[+] Cerrando {len(activos)} servidor(es) iniciado(s) por el bot...")
    for _, proc in activos:
        try:
            if proc.stdin:
                proc.stdin.write("stop\n")
                proc.stdin.flush()
        except Exception:
            pass

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if all(p.poll() is not None for _, p in activos):
            break
        time.sleep(0.25)

    for nombre, proc in activos:
        if proc.poll() is None:
            print(f"[!] Forzando cierre de '{nombre}'...")
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
            except Exception:
                pass

    with _LOCK:
        PROCESOS.clear()
    _actualizar_bot_runtime()


def crear_embed_servidor(nombre: str) -> discord.Embed:
    info = leer_info(nombre)
    online = esta_corriendo(nombre)
    color = discord.Color.green() if online else discord.Color.red()
    estado = "🟢 ONLINE" if online else "🔴 OFFLINE"

    embed = discord.Embed(
        title=f"Servidor: {nombre}",
        description=f"Estado: **{estado}**",
        color=color,
    )
    motor = str(info.get("motor") or "?").capitalize()
    ver = info.get("version") or "?"
    ram = info.get("ram") or "?"
    embed.add_field(name="Motor / Versión", value=f"{motor} {ver}", inline=True)
    embed.add_field(name="RAM", value=f"{ram}", inline=True)

    ip_java = info.get("direccion") or "Sin IP pública (usá LAN o playit.gg)"
    embed.add_field(name="Java", value=f"`{ip_java}`", inline=False)
    if info.get("crossplay"):
        ip_bd = info.get("direccion_bedrock") or info.get("direccion") or "Sin IP pública"
        puerto = info.get("puerto_bedrock") or "19132"
        embed.add_field(name="Bedrock", value=f"`{ip_bd}:{puerto}`", inline=False)

    return embed


class ControlesServidorView(discord.ui.View):
    def __init__(self, nombre: str):
        super().__init__(timeout=300)
        self.nombre = nombre

    @discord.ui.button(label="Iniciar", style=discord.ButtonStyle.success, emoji="▶️")
    async def btn_iniciar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not es_autorizado(interaction.user.id):
            return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
        ok, msg = iniciar_servidor(self.nombre)
        await interaction.response.send_message(msg, ephemeral=not ok)
        if interaction.message:
            try:
                await interaction.message.edit(embed=crear_embed_servidor(self.nombre), view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Detener", style=discord.ButtonStyle.danger, emoji="⏹️")
    async def btn_detener(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not es_autorizado(interaction.user.id):
            return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
        ok, msg = detener_servidor(self.nombre)
        await interaction.response.send_message(msg, ephemeral=not ok)
        if interaction.message:
            try:
                await interaction.message.edit(embed=crear_embed_servidor(self.nombre), view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="Actualizar", style=discord.ButtonStyle.secondary, emoji="🔄")
    async def btn_refrescar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not es_autorizado(interaction.user.id):
            return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
        await interaction.response.edit_message(embed=crear_embed_servidor(self.nombre), view=self)


async def autocomplete_servidores(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    svs = listar_servidores()
    return [
        app_commands.Choice(name=s, value=s)
        for s in svs if current.lower() in s.lower()
    ][:25]


@bot.event
async def on_ready():
    try:
        synced = await bot.tree.sync()
        print(f"[✓] Bot conectado como {bot.user} | {len(synced)} comandos / sincronizados.")
    except Exception as e:
        print(f"[X] Error sincronizando comandos: {e}")


@bot.tree.command(name="lista", description="Muestra todos los servidores y su estado")
async def slash_lista(interaction: discord.Interaction):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)

    svs = listar_servidores()
    if not svs:
        return await interaction.response.send_message("No hay servidores creados en `servers/`.")

    embed = discord.Embed(title="Mis servidores de Minecraft", color=discord.Color.blurple())
    for nombre in svs:
        info = leer_info(nombre)
        estado = "🟢 ONLINE" if esta_corriendo(nombre) else "🔴 OFFLINE"
        motor = info.get("motor", "?").capitalize()
        ver = info.get("version", "?")
        embed.add_field(name=f"{estado} — {nombre}", value=f"{motor} {ver}", inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="panel", description="Abre un panel con botones para controlar un servidor")
@app_commands.describe(nombre="Elegí el servidor")
@app_commands.autocomplete(nombre=autocomplete_servidores)
async def slash_panel(interaction: discord.Interaction, nombre: str):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
    if nombre not in listar_servidores():
        return await interaction.response.send_message(f"No existe el servidor `{nombre}`.", ephemeral=True)
    await interaction.response.send_message(
        embed=crear_embed_servidor(nombre),
        view=ControlesServidorView(nombre),
    )


@bot.tree.command(name="start", description="Enciende un servidor")
@app_commands.autocomplete(nombre=autocomplete_servidores)
async def slash_start(interaction: discord.Interaction, nombre: str):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
    ok, msg = iniciar_servidor(nombre)
    await interaction.response.send_message(msg, ephemeral=not ok)


@bot.tree.command(name="stop", description="Detiene un servidor iniciado por el bot")
@app_commands.autocomplete(nombre=autocomplete_servidores)
async def slash_stop(interaction: discord.Interaction, nombre: str):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
    ok, msg = detener_servidor(nombre)
    await interaction.response.send_message(msg, ephemeral=not ok)


@bot.tree.command(name="ip", description="Muestra la IP y datos de conexión de un servidor")
@app_commands.autocomplete(nombre=autocomplete_servidores)
async def slash_ip(interaction: discord.Interaction, nombre: str):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
    if nombre not in listar_servidores():
        return await interaction.response.send_message(f"No existe el servidor `{nombre}`.", ephemeral=True)
    await interaction.response.send_message(embed=crear_embed_servidor(nombre))


@bot.tree.command(name="cmd", description="Manda un comando a la consola del servidor")
@app_commands.autocomplete(nombre=autocomplete_servidores)
@app_commands.describe(nombre="Elegí el servidor", comando="Ej: say Hola a todos")
async def slash_cmd(interaction: discord.Interaction, nombre: str, comando: str):
    if not es_autorizado(interaction.user.id):
        return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
    if nombre not in listar_servidores():
        return await interaction.response.send_message(f"No existe el servidor `{nombre}`.", ephemeral=True)
    cmd_limpio = comando.replace("\r", " ").replace("\n", " ").strip()
    if not cmd_limpio:
        return await interaction.response.send_message("El comando no puede estar vacío.", ephemeral=True)
    with _LOCK:
        proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        return await interaction.response.send_message(f"El servidor `{nombre}` no está corriendo desde el bot.", ephemeral=True)
    try:
        if proc.stdin:
            proc.stdin.write(f"{cmd_limpio}\n")
            proc.stdin.flush()
        await interaction.response.send_message(f"✅ Comando enviado a **{nombre}**: `{cmd_limpio}`")
    except Exception as e:
        await interaction.response.send_message(f"❌ Error enviando comando: `{e}`", ephemeral=True)


def _vigilar_stdin_cierre():
    """Permite a la GUI solicitar cierre limpio vía stdin sin matar otros procesos Java."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return
        for linea in sys.stdin:
            if linea.strip().upper() == "SHUTDOWN":
                break
    except Exception:
        return
    cerrar_todos_los_servidores()
    try:
        if not bot.is_closed():
            asyncio.run_coroutine_threadsafe(bot.close(), bot.loop)
    except Exception:
        pass


if __name__ == "__main__":
    atexit.register(cerrar_todos_los_servidores)
    if not TOKEN:
        print("[X] Falta el token del bot en bot_config.json o DISCORD_BOT_TOKEN.")
        sys.exit(1)
    if not ALLOWED_USERS:
        print("[!] AVISO: 'allowed_users' está vacío en bot_config.json; nadie podrá usar comandos.")
    _actualizar_bot_runtime()
    threading.Thread(target=_vigilar_stdin_cierre, daemon=True).start()
    try:
        bot.run(TOKEN)
    finally:
        cerrar_todos_los_servidores()