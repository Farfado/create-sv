import json
import os
import subprocess
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"
CONFIG_PATH = BASE_DIR / "bot_config.json"


def cargar_config():
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "token": os.getenv("DISCORD_BOT_TOKEN", ""),
        "allowed_users": [],
    }


cfg = cargar_config()
TOKEN = cfg.get("token", "").strip()
ALLOWED_USERS = set(int(x) for x in cfg.get("allowed_users", []))

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

# Procesos activos: { "nombre_sv": subprocess.Popen }
PROCESOS: dict[str, subprocess.Popen] = {}


def es_autorizado(user_id: int) -> bool:
    if not ALLOWED_USERS:
        return True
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
    return json.loads(p.read_text(encoding="utf-8"))


def esta_corriendo(nombre: str) -> bool:
    proc = PROCESOS.get(nombre)
    return proc is not None and proc.poll() is None


def iniciar_servidor(nombre: str) -> tuple[bool, str]:
    carpeta = SERVERS_DIR / nombre
    if not carpeta.exists():
        return False, f"No existe el servidor `{nombre}`."
    if esta_corriendo(nombre):
        return False, f"El servidor `{nombre}` ya está encendido."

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
            return False, f"No encontré `iniciar.bat` ni `server.jar` en `{nombre}`."

        PROCESOS[nombre] = proc
        return True, f"Iniciando **{nombre}**..."
    except Exception as e:
        return False, f"Error al iniciar `{nombre}`: `{e}`"


def detener_servidor(nombre: str) -> tuple[bool, str]:
    proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        return False, f"El servidor `{nombre}` no fue iniciado por el bot o ya está apagado."
    try:
        if proc.stdin:
            proc.stdin.write("stop\n")
            proc.stdin.flush()
        return True, f"Enviando `stop` a **{nombre}**..."
    except Exception as e:
        return False, f"Error enviando stop: `{e}`"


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
    motor = info.get("motor", "?").capitalize()
    ver = info.get("version", "?")
    ram = info.get("ram", "?")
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
        await interaction.message.edit(embed=crear_embed_servidor(self.nombre), view=self)

    @discord.ui.button(label="Detener", style=discord.ButtonStyle.danger, emoji="⏹️")
    async def btn_detener(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not es_autorizado(interaction.user.id):
            return await interaction.response.send_message("⛔ No tenés permiso.", ephemeral=True)
        ok, msg = detener_servidor(self.nombre)
        await interaction.response.send_message(msg, ephemeral=not ok)
        await interaction.message.edit(embed=crear_embed_servidor(self.nombre), view=self)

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
    proc = PROCESOS.get(nombre)
    if not proc or proc.poll() is not None:
        return await interaction.response.send_message(f"El servidor `{nombre}` no está corriendo desde el bot.", ephemeral=True)
    try:
        if proc.stdin:
            proc.stdin.write(f"{comando}\n")
            proc.stdin.flush()
        await interaction.response.send_message(f"✅ Comando enviado a **{nombre}**: `{comando}`")
    except Exception as e:
        await interaction.response.send_message(f"❌ Error enviando comando: `{e}`", ephemeral=True)


if __name__ == "__main__":
    if not TOKEN:
        print("[X] Falta el token del bot en bot_config.json o DISCORD_BOT_TOKEN.")
    else:
        bot.run(TOKEN)