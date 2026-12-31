import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Callable, Optional, Set

import discord
from discord import app_commands
from discord.ext import commands

from server_runner import ServerRunner

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"

def listar_servidores() -> list[str]:
    if not SERVERS_DIR.exists(): return []
    return sorted(d.name for d in SERVERS_DIR.iterdir() if d.is_dir() and (d / "server_info.json").exists())

def leer_info(nombre: str) -> dict:
    p = SERVERS_DIR / nombre / "server_info.json"
    if not p.exists(): return {}
    try: return json.loads(p.read_text(encoding="utf-8"))
    except: return {}

class DiscordBotController:
    def __init__(self, runner: ServerRunner, on_log: Optional[Callable[[str], None]] = None):
        self.runner = runner
        self.on_log = on_log or (lambda msg: None)
        self._bot: Optional[commands.Bot] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._allowed_users: Set[int] = set()
        self._running = False

    def _log(self, msg: str): self.on_log(f"[DiscordBot] {msg}")

    def es_autorizado(self, user_id: int) -> bool:
        return user_id in self._allowed_users if self._allowed_users else False

    def _crear_embed_servidor(self, nombre: str) -> discord.Embed:
        info = leer_info(nombre)
        online = self.runner.esta_corriendo() and self.runner.carpeta_actual and self.runner.carpeta_actual.name == nombre
        color = discord.Color.green() if online else discord.Color.red()
        embed = discord.Embed(title=f"Servidor: {nombre}", description=f"Estado: **{'🟢 ONLINE' if online else '🔴 OFFLINE'}**", color=color)
        embed.add_field(name="Motor / Versión", value=f"{info.get('motor', '?').capitalize()} {info.get('version', '?')}", inline=True)
        if online:
            jugadores = sorted(self.runner.jugadores_online)
            embed.add_field(name="Jugadores", value=", ".join(jugadores) if jugadores else "Ninguno", inline=False)
        embed.add_field(name="Java", value=f"`{info.get('direccion', 'Sin IP')}`", inline=False)
        return embed

    async def _autocomplete_servidores(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return [app_commands.Choice(name=s, value=s) for s in listar_servidores() if current.lower() in s.lower()][:25]

    async def _on_ready(self):
        try:
            synced = await self._bot.tree.sync()
            self._log(f"Bot conectado: {self._bot.user} | {len(synced)} comandos sincronizados.")
        except Exception as e: self._log(f"Error sync: {e}")

    def start(self, token: str, allowed_users: list[int]):
        if self._running: return
        self._allowed_users = set(allowed_users)

        def run_bot():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())

            @self._bot.event
            async def on_ready(): await self._on_ready()

            @self._bot.tree.command(name="lista", description="Muestra servidores")
            async def lista(interaction: discord.Interaction):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔ No permiso", ephemeral=True)
                svs = listar_servidores()
                embed = discord.Embed(title="Servidores", color=discord.Color.blurple())
                for s in svs:
                    info = leer_info(s)
                    online = self.runner.esta_corriendo() and self.runner.carpeta_actual and self.runner.carpeta_actual.name == s
                    estado = "🟢" if online else "🔴"
                    val = f"{info.get('motor', '?')} {info.get('version', '?')}"
                    if online: val += f"\nJugadores: {len(self.runner.jugadores_online)}"
                    embed.add_field(name=f"{estado} {s}", value=val, inline=False)
                await interaction.response.send_message(embed=embed)

            @self._bot.tree.command(name="start", description="Inicia servidor")
            @app_commands.autocomplete(nombre=self._autocomplete_servidores)
            async def start(interaction: discord.Interaction, nombre: str):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
                if self.runner.esta_corriendo(): return await interaction.response.send_message("⚠️ Ya corre uno", ephemeral=True)
                self.runner.iniciar(SERVERS_DIR / nombre)
                await interaction.response.send_message(f"Iniciando {nombre}...")

            @self._bot.tree.command(name="stop", description="Detiene servidor")
            @app_commands.autocomplete(nombre=self._autocomplete_servidores)
            async def stop(interaction: discord.Interaction, nombre: str):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
                if not self.runner.esta_corriendo() or self.runner.carpeta_actual.name != nombre:
                    return await interaction.response.send_message("❌ No está corriendo este sv", ephemeral=True)
                self.runner.detener()
                await interaction.response.send_message(f"Deteniendo {nombre}...")

            @self._bot.tree.command(name="cmd", description="Comando consola")
            @app_commands.autocomplete(nombre=self._autocomplete_servidores)
            async def cmd(interaction: discord.Interaction, nombre: str, comando: str):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
                if not self.runner.esta_corriendo() or self.runner.carpeta_actual.name != nombre:
                    return await interaction.response.send_message("❌ No activo", ephemeral=True)
                self.runner.enviar_comando(comando.strip())
                await interaction.response.send_message(f"✅ Enviado: `{comando}`")

            @self._bot.tree.command(name="panel", description="Panel de control")
            @app_commands.autocomplete(nombre=self._autocomplete_servidores)
            async def panel(interaction: discord.Interaction, nombre: str):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
                from discord_bot import ControlesServidorView
                await interaction.response.send_message(embed=self._crear_embed_servidor(nombre), view=ControlesServidorView(nombre, self))

            @self._bot.tree.command(name="ip", description="Muestra IP")
            @app_commands.autocomplete(nombre=self._autocomplete_servidores)
            async def ip(interaction: discord.Interaction, nombre: str):
                if not self.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
                await interaction.response.send_message(embed=self._crear_embed_servidor(nombre))

            self._running = True
            try: self._loop.run_until_complete(self._bot.start(token))
            except Exception as e: self._log(f"Error bot: {e}")
            finally:
                self._running = False
                try: self._loop.close()
                except: pass

        self._thread = threading.Thread(target=run_bot, daemon=True)
        self._thread.start()

    def stop(self):
        if self._bot and self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._bot.close(), self._loop)

class ControlesServidorView(discord.ui.View):
    def __init__(self, nombre: str, controller: DiscordBotController):
        super().__init__(timeout=300)
        self.nombre, self.controller = nombre, controller
    @discord.ui.button(label="Iniciar", style=discord.ButtonStyle.success, emoji="▶️")
    async def btn_iniciar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.controller.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
        if self.controller.runner.esta_corriendo(): return await interaction.response.send_message("⚠️ Activo", ephemeral=True)
        self.controller.runner.iniciar(SERVERS_DIR / self.nombre)
        await interaction.response.send_message("Iniciando...")
    @discord.ui.button(label="Detener", style=discord.ButtonStyle.danger, emoji="⏹️")
    async def btn_detener(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.controller.es_autorizado(interaction.user.id): return await interaction.response.send_message("⛔", ephemeral=True)
        self.controller.runner.detener()
        await interaction.response.send_message("Deteniendo...")
    @discord.ui.button(label="Actualizar", style=discord.ButtonStyle.secondary, emoji="🔄")
    async def btn_refrescar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.controller._crear_embed_servidor(self.nombre))

def cargar_config():
    p = Path("bot_config.json")
    if p.exists():
        try: return json.loads(p.read_text(encoding="utf-8"))
        except: pass
    return {"token": os.getenv("DISCORD_BOT_TOKEN", ""), "allowed_users": []}
