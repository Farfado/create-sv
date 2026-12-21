import json
import os
import subprocess
from pathlib import Path
import discord
from discord.ext import commands

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"

# Configuracion (podes usar variables de entorno o pegarlo en bot_config.json)
CONFIG_PATH = BASE_DIR / "bot_config.json"


def cargar_config():
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "token": os.getenv("DISCORD_BOT_TOKEN", ""),
        "allowed_users": [],  # Lista de IDs numericos de Discord (ej: [123456789012345678])
        "prefix": "!",
    }


cfg = cargar_config()
TOKEN = cfg.get("token", "").strip()
ALLOWED_USERS = set(int(x) for x in cfg.get("allowed_users", []))
PREFIX = cfg.get("prefix", "!")

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents)

# Diccionario de procesos activos: { "nombre_sv": subprocess.Popen }
PROCESOS: dict[str, subprocess.Popen] = {}


def es_autorizado(ctx: commands.Context) -> bool:
    if not ALLOWED_USERS:
        return True  # Si la lista esta vacia, avisa abajo, pero mejor completarla
    return ctx.author.id in ALLOWED_USERS


def listar_servidores() -> list[str]:
    if not SERVERS_DIR.exists():
        return []
    return sorted(
        d.name for d in SERVERS_DIR.iterdir() if d.is_dir() and (d / "server_info.json").exists()
    )


def leer_info(nombre: str) -> dict:
    p = SERVERS_DIR / nombre / "server_info.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def esta_corriendo(nombre: str) -> bool:
    proc = PROCESOS.get(nombre)
    return proc is not None and proc.poll() is None


@bot.event
async def on_ready():
    print(f"[✓] Bot conectado como {bot.user}")
    if not ALLOWED_USERS:
        print("[!] AVISO: 'allowed_users' esta vacio en bot_config.json. Agrega tu ID de Discord.")


@bot.command(name="lista")
async def cmd_lista(ctx: commands.Context):
    """Lista los servidores creados y su estado."""
    if not es_autorizado(ctx):
        return await ctx.send("⛔ No tenés permiso para usar este bot.")

    svs = listar_servidores()
    if not svs:
        return await ctx.send("No hay servidores creados en `servers/`.")

    lineas = []
    for nombre in svs:
        info = leer_info(nombre)
        estado = "🟢 ONLINE" if esta_corriendo(nombre) else "🔴 OFFLINE"
        motor = info.get("motor", "?").capitalize()
        ver = info.get("version", "?")
        lineas.append(f"{estado} — **{nombre}** ({motor} {ver})")

    await ctx.send("\n".join(lineas))


@bot.command(name="ip")
async def cmd_ip(ctx: commands.Context, nombre: str):
    """Muestra los datos de conexión guardados de un servidor."""
    if not es_autorizado(ctx):
        return await ctx.send("⛔ No tenés permiso para usar este bot.")

    info = leer_info(nombre)
    if not info:
        return await ctx.send(f"No existe el servidor `{nombre}`.")

    ip_java = info.get("direccion") or "Sin IP pública configurada (usá LAN o playit.gg)"
    msg = f"**{nombre}**\nJava: `{ip_java}`"
    if info.get("crossplay"):
        ip_bd = info.get("direccion_bedrock") or info.get("direccion") or "Sin IP pública"
        puerto = info.get("puerto_bedrock") or "19132"
        msg += f"\nBedrock: `{ip_bd}:{puerto}`"

    await ctx.send(msg)


@bot.command(name="start")
async def cmd_start(ctx: commands.Context, nombre: str):
    """Inicia un servidor de la carpeta servers/."""
    if not es_autorizado(ctx):
        return await ctx.send("⛔ No tenés permiso para usar este bot.")

    carpeta = SERVERS_DIR / nombre
    if not carpeta.exists():
        return await ctx.send(f"No existe el servidor `{nombre}`.")
    if esta_corriendo(nombre):
        return await ctx.send(f"El servidor `{nombre}` ya está encendido.")

    bat = carpeta / "iniciar.bat"
    jar = carpeta / "server.jar"
    info = leer_info(nombre)
    ram = info.get("ram", "2G")

    try:
        if bat.exists():
            proc = subprocess.Popen(
                ["cmd", "/c", str(bat)],
                cwd=str(carpeta),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        elif jar.exists():
            proc = subprocess.Popen(
                ["java", f"-Xmx{ram}", f"-Xms{ram}", "-jar", "server.jar", "nogui"],
                cwd=str(carpeta),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        else:
            return await ctx.send(f"No encontré `iniciar.bat` ni `server.jar` en `{nombre}`.")

        PROCESOS[nombre] = proc
        await ctx.send(f"🟢 Iniciando **{nombre}**...")
    except Exception as e:
        await ctx.send(f"❌ Error al iniciar `{nombre}`: `{e}`")


@bot.command(name="stop")
async def cmd_stop(ctx: commands.Context, nombre: str):
    """Detiene un servidor iniciado por el bot."""
    if not es_autorizado(ctx):
        return await ctx.send("⛔ No tenés permiso para usar este bot.")

    proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        return await ctx.send(f"El servidor `{nombre}` no fue iniciado por el bot o ya está apagado.")

    try:
        if proc.stdin:
            proc.stdin.write("stop\n")
            proc.stdin.flush()
        await ctx.send(f"🛑 Enviando `stop` a **{nombre}**...")
    except Exception as e:
        await ctx.send(f"❌ Error enviando stop: `{e}`")


@bot.command(name="cmd")
async def cmd_enviar(ctx: commands.Context, nombre: str, *, comando: str):
    """Manda un comando a la consola del servidor. Ej: !cmd survival say Hola"""
    if not es_autorizado(ctx):
        return await ctx.send("⛔ No tenés permiso para usar este bot.")

    proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        return await ctx.send(f"El servidor `{nombre}` no está corriendo desde el bot.")

    try:
        if proc.stdin:
            proc.stdin.write(f"{comando}\n")
            proc.stdin.flush()
        await ctx.send(f"✅ Comando enviado a **{nombre}**: `{comando}`")
    except Exception as e:
        await ctx.send(f"❌ Error enviando comando: `{e}`")


if __name__ == "__main__":
    if not TOKEN:
        print("[X] Falta el token del bot en bot_config.json o DISCORD_BOT_TOKEN.")
    else:
        bot.run(TOKEN)