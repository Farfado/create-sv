import json
import os
import sys
import subprocess
import socket
import re
import shutil
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
import customtkinter as ctk
from tkinter import TclError, messagebox
from java_utils import java_requerido, buscar_java_instalado, instalar_java

from apis import (
    descargar_paper,
    descargar_vanilla,
    descargar_fabric,
    instalar_crossplay,
    instalar_esenciales,
    obtener_versiones_minecraft,
)
from java_utils import java_requerido, buscar_java_instalado
from server_runner import ServerRunner

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"
PLAYIT_PATH = BASE_DIR / "playit.exe"
BACKUPS_DIR = BASE_DIR / "backups"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme(str(BASE_DIR / "theme.json"))

class MCServerGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("MC Server Creator")
        self.geometry("880x620")
        self.minsize(820, 560)
        self.bot_proc = None
        self._cerrando = False

        self.runner = ServerRunner(
            on_log=lambda msg: self._safe_after(lambda m=msg: self.log_consola(m)),
            on_state_change=lambda estado: self._safe_after(lambda e=estado: self._actualizar_estado_sv(e)),
            on_players_change=lambda lista: self._safe_after(lambda l=lista: self._renderizar_jugadores(l)),
        )

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(12, 4))

        titulo = ctk.CTkLabel(
            header, text="MC Server Creator", font=ctk.CTkFont(size=22, weight="bold")
        )
        titulo.pack(side="left")

        self.btn_discord_bot = ctk.CTkButton(
            header,
            text="Bot Discord: OFF",
            width=150,
            fg_color="#3a3f4b",
            command=self._toggle_discord_bot,
        )
        self.btn_discord_bot.pack(side="right")

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        self.tab_gestion = self.tabs.add("Mis Servidores")
        self.tab_crear = self.tabs.add("Crear Servidor")

        self._construir_tab_gestion()
        self._construir_tab_crear()

        self.protocol("WM_DELETE_WINDOW", self._al_cerrar_app)

    def _safe_after(self, fn):
        def _wrapped():
            try:
                if self.winfo_exists():
                    fn()
            except (TclError, RuntimeError):
                pass

        try:
            if self.winfo_exists():
                self.after(0, _wrapped)
        except (TclError, RuntimeError):
            pass

    def _al_cerrar_app(self):
        if self._cerrando:
            return
        if self.runner.esta_corriendo():
            respuesta = messagebox.askyesno(
                "Servidor encendido",
                "Hay un servidor corriendo. ¿Querés cerrarlo de forma segura antes de salir?",
            )
            if respuesta:
                self._cerrando = True
                self.btn_iniciar.configure(state="disabled", fg_color="gray30")
                self.btn_reiniciar.configure(state="disabled", fg_color="gray30")
                self.btn_apagar.configure(state="disabled", fg_color="gray30")
                self.btn_crear.configure(state="disabled")
                self.combo_servers.configure(state="disabled")
                self.lbl_estado.configure(text="● Cerrando...", text_color="#f59e0b")
                self.runner.detener()

                def _esperar_y_cerrar():
                    deadline = time.monotonic() + 12.0
                    while self.runner.esta_corriendo() and time.monotonic() < deadline:
                        time.sleep(0.2)
                    if self.runner.esta_corriendo():
                        self.runner.forzar_cierre()
                    if self.bot_proc and self.bot_proc.poll() is None:
                        self.bot_proc.terminate()
                    self._safe_after(self.destroy)

                threading.Thread(target=_esperar_y_cerrar, daemon=True).start()
                return
            if not messagebox.askyesno(
                "Confirmar salida",
                "Si salís sin detenerlo, el proceso de Java quedará corriendo en segundo plano.\n¿Salir igualmente?",
            ):
                return
        if self.bot_proc and self.bot_proc.poll() is None:
            self.bot_proc.terminate()
        self.destroy()

    def _cargar_versiones(self):
        versiones = obtener_versiones_minecraft()
        if versiones:
            self.versiones_mc = versiones
            self._safe_after(lambda: self.version_elegida.set(versiones[0]))

    def log(self, texto: str):
        self.log_box.insert("end", texto + "\n")
        self.log_box.see("end")

    def log_consola(self, texto: str):
        self.consola_box.configure(state="normal")
        reemplazado = False
        if "Preparing spawn area:" in texto:
            ultima_linea = self.consola_box.get("end-2c linestart", "end-1c")
            if "Preparing spawn area:" in ultima_linea:
                self.consola_box.delete("end-2c linestart", "end-1c")
                reemplazado = True
        self.consola_box.insert("end", texto + "\n")
        if not reemplazado:
            lineas = int(self.consola_box.index("end-1c").split(".")[0])
            if lineas > 1000:
                self.consola_box.delete("1.0", f"{lineas - 1000 + 1}.0")
        self.consola_box.see("end")
        self.consola_box.configure(state="disabled")
        texto = re.sub(r"\x1b\[[0-9;]*m", "", texto)

    def _abrir_selector_version(self):
        if not self.versiones_mc:
            return

        ventana = ctk.CTkToplevel(self)
        ventana.title("Elegir versión")
        ventana.geometry("420x420")
        ventana.focus()

        entry_buscar = ctk.CTkEntry(ventana, placeholder_text="Buscar versión (ej. 1.16)...")
        entry_buscar.pack(fill="x", padx=12, pady=(12, 6))

        scroll = ctk.CTkScrollableFrame(ventana)
        scroll.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        def seleccionar(v):
            self.version_elegida.set(v)
            ventana.destroy()

        def renderizar(filtro=""):
            for widget in scroll.winfo_children():
                widget.destroy()
            for v in self.versiones_mc:
                if filtro in v:
                    ctk.CTkButton(
                        scroll,
                        text=v,
                        height=28,
                        fg_color="transparent",
                        anchor="w",
                        command=lambda ver=v: seleccionar(ver),
                    ).pack(fill="x", pady=1)

        entry_buscar.bind("<KeyRelease>", lambda e: renderizar(entry_buscar.get().strip()))
        renderizar()

    def _renderizar_jugadores(self, jugadores: list[str]):
        self.lbl_jugadores.configure(text=str(len(jugadores)))
        for widget in self.frame_jugadores.winfo_children():
            widget.destroy()

        if not jugadores:
            ctk.CTkLabel(
                self.frame_jugadores,
                text="Nadie conectado",
                text_color="gray",
            ).pack(pady=10)
            return

        for nombre in jugadores:
            card = ctk.CTkFrame(self.frame_jugadores)
            card.pack(fill="x", pady=4, padx=2)

            ctk.CTkLabel(
                card, text=f"● {nombre}", text_color="#22c55e", font=ctk.CTkFont(weight="bold")
            ).pack(anchor="w", padx=8, pady=(4, 2))

            fila_btns = ctk.CTkFrame(card, fg_color="transparent")
            fila_btns.pack(fill="x", padx=6, pady=(0, 6))
            fila_btns.grid_columnconfigure((0, 1, 2), weight=1)

            acciones_jugador = [
                ("OP", f"op {nombre}", "#2563eb"),
                ("DeOP", f"deop {nombre}", "gray40"),
                ("GM C", f"gamemode creative {nombre}", "#7c3aed"),
                ("GM S", f"gamemode survival {nombre}", "#0d9488"),
                ("Kick", f"kick {nombre}", "#d97706"),
                ("Ban", f"ban {nombre}", "#dc2626"),
            ]
            for i, (texto, cmd, color) in enumerate(acciones_jugador):
                ctk.CTkButton(
                    fila_btns,
                    text=texto,
                    width=52,
                    height=22,
                    font=ctk.CTkFont(size=10),
                    fg_color=color,
                    command=lambda c=cmd: self.runner.enviar_comando(c),
                ).grid(row=i // 3, column=i % 3, padx=2, pady=2, sticky="ew")

            ctk.CTkButton(
                fila_btns,
                text="WL+ (Whitelist)",
                height=22,
                font=ctk.CTkFont(size=10),
                fg_color="#0891b2",
                command=lambda n=nombre: self.runner.enviar_comando(f"whitelist add {n}"),
            ).grid(row=2, column=0, columnspan=3, padx=2, pady=2, sticky="ew")
        
    # ---------------- TAB CREAR ----------------
    def _construir_tab_crear(self):
        f = self.tab_crear

        form = ctk.CTkFrame(f, fg_color="transparent")
        form.pack(pady=10)

        ctk.CTkLabel(form, text="Nombre del servidor:").grid(row=0, column=0, sticky="w", padx=15, pady=8)
        self.entry_nombre = ctk.CTkEntry(form, width=260, placeholder_text="ej. survival-amigos")
        self.entry_nombre.grid(row=0, column=1, padx=15, pady=8)

        ctk.CTkLabel(form, text="Versión de Minecraft:").grid(row=1, column=0, sticky="w", padx=15, pady=8)
        self.versiones_mc = []
        self.version_elegida = ctk.StringVar(value="Cargando...")
        self.version_elegida.trace_add("write", lambda *_: self._actualizar_aviso_compat())
        self.btn_version = ctk.CTkButton(
            form,
            textvariable=self.version_elegida,
            width=260,
            fg_color=("gray75", "gray25"),
            hover_color=("gray65", "gray35"),
            command=self._abrir_selector_version,
        )
        self.btn_version.grid(row=1, column=1, padx=15, pady=8)
        threading.Thread(target=self._cargar_versiones, daemon=True).start()

        ctk.CTkLabel(form, text="Motor / Software:").grid(row=2, column=0, sticky="w", padx=15, pady=8)
        self.combo_motor = ctk.CTkOptionMenu(
            form,
            values=["paper", "fabric", "vanilla", "forge (manual)"],
            width=260,
            command=self._actualizar_aviso_compat,
        )
        self.combo_motor.set("paper")
        self.combo_motor.grid(row=2, column=1, padx=15, pady=8)

        ctk.CTkLabel(form, text="Memoria RAM:").grid(row=3, column=0, sticky="w", padx=15, pady=8)
        self.combo_ram = ctk.CTkOptionMenu(form, values=["1G", "2G", "3G", "4G", "6G", "8G"], width=260)
        self.combo_ram.set("2G")
        self.combo_ram.grid(row=3, column=1, padx=15, pady=8)

        self.var_playit = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(form, text="Integrar túnel playit.gg automático", variable=self.var_playit).grid(
            row=4, column=0, columnspan=2, sticky="w", padx=15, pady=6
        )

        self.var_premium = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(form, text="Solo usuarios Premium (online-mode=true)", variable=self.var_premium).grid(
            row=5, column=0, columnspan=2, sticky="w", padx=15, pady=6
        )

        self.var_esenciales = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            form, text="Instalar mods/plugins esenciales (Lithium, ViaVersion...)", variable=self.var_esenciales
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=15, pady=6)

        self.var_crossplay = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            form,
            text="Habilitar Crossplay (Bedrock + Java, solo Paper)",
            variable=self.var_crossplay,
            command=self._al_cambiar_crossplay,
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=15, pady=6)

        self.var_crossplay = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            form,
            text="Habilitar Crossplay (Bedrock + Java, solo Paper)",
            variable=self.var_crossplay,
            command=self._al_cambiar_crossplay,
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=15, pady=6)

        self.lbl_aviso_compat = ctk.CTkLabel(
            form,
            text="",
            text_color="#d97706",  # ámbar
            font=ctk.CTkFont(family="Segoe UI", size=12),
            wraplength=500,
            justify="left",
            anchor="w",
        )
        self.lbl_aviso_compat.grid(row=8, column=0, columnspan=2, sticky="w", padx=15, pady=(2, 6))

        self.btn_crear = ctk.CTkButton(form, text="Crear Servidor", width=220, height=38, command=self._iniciar_creacion)
        self.btn_crear.grid(row=9, column=0, columnspan=2, pady=12)

        self.progress = ctk.CTkProgressBar(f, width=540)
        self.progress.set(0)
        self.progress.pack(pady=(4, 6))

        self.log_box = ctk.CTkTextbox(f, width=540, height=90)
        self.log_box.pack(pady=(0, 8))
        self.log("Listo para crear servidores.")
        self._actualizar_aviso_compat()

    def _actualizar_aviso_compat(self, *_):
        version = self.version_elegida.get().strip()
        motor = self.combo_motor.get().strip().lower()
        crossplay = bool(self.var_crossplay.get())

        avisos = []
        major = int(version.split(".")[0]) if version.split(".")[0].isdigit() else 0

        if major >= 26:
            avisos.append("• Esta versión usa Java 25 (se instalará si no lo tenés).")
            if motor == "paper" and crossplay:
                avisos.append(
                    "• Crossplay en Paper 26.x es experimental (Geyser-Spigot puede fallar). "
                    "Para estabilidad total se recomienda 1.21.4 o 1.21.1."
                )

        if motor == "forge":
            avisos.append("• Forge requiere ejecutar el instalador manual en la carpeta creada.")
        elif crossplay and motor != "paper":
            avisos.append("• El Crossplay automático solo funciona con el motor Paper.")

        if avisos:
            self.lbl_aviso_compat.configure(text="\n".join(avisos))
        else:
            self.lbl_aviso_compat.configure(text="")

    def _al_cambiar_crossplay(self):
        if self.var_crossplay.get():
            self.combo_motor.set("paper")
            self.combo_motor.configure(state="disabled")
        else:
            self.combo_motor.configure(state="normal")
        self._actualizar_aviso_compat()

    def _validar_nombre_sv(self, nombre: str) -> bool:
        reservados = (
            {"CON", "PRN", "AUX", "NUL"}
            | {f"COM{i}" for i in range(1, 10)}
            | {f"LPT{i}" for i in range(1, 10)}
        )
        return bool(
            nombre
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', nombre)
            and ".." not in nombre
            and not nombre.endswith((".", " "))
            and nombre.rstrip(" .").upper() not in reservados
        )

    def _iniciar_creacion(self):
        nombre = self.entry_nombre.get().strip()
        version = self.version_elegida.get().strip()
        if not nombre or not version or version == "Cargando...":
            messagebox.showwarning("Faltan datos", "Completá el nombre y esperá a que cargue la versión.")
            return

        if not self._validar_nombre_sv(nombre):
            messagebox.showwarning(
                "Nombre inválido",
                "El nombre contiene caracteres inválidos para Windows o '..'.",
            )
            return

        if (SERVERS_DIR / nombre).exists():
            messagebox.showwarning(
                "Nombre en uso",
                f"Ya existe un servidor llamado '{nombre}'. Elegí otro nombre.",
            )
            return

        if self.var_playit.get() and not PLAYIT_PATH.exists():
            continuar = messagebox.askyesno(
                "Falta playit.exe",
                f"No se encontró 'playit.exe' en la carpeta raíz:\n{PLAYIT_PATH.parent}\n\n"
                "¿Querés crear el servidor igualmente (sin túnel automático)?",
            )
            if not continuar:
                return

        motor = self.combo_motor.get().split()[0]  # "forge (manual)" -> "forge"
        self.btn_crear.configure(state="disabled", text="Creando...")
        threading.Thread(
            target=self._crear_servidor_worker,
            args=(
                nombre,
                version,
                motor,
                self.combo_ram.get(),
                self.var_playit.get(),
                self.var_premium.get(),
                self.var_esenciales.get(),
                self.var_crossplay.get(),
            ),
            daemon=True,
        ).start()

    def _actualizar_progreso(self, valor: float):
        self._safe_after(lambda v=valor: self.progress.set(v))

    def _generar_bat(self, carpeta_sv: Path, info: dict, on_log=None):
        emit = on_log if on_log else (lambda msg: None)
        nombre = info.get("nombre", carpeta_sv.name)
        version = info.get("version", "")
        ram = info.get("ram", "2G")
        usar_playit = bool(info.get("playit", False))

        req_java = java_requerido(version)
        ruta_java = buscar_java_instalado(req_java)
        if not ruta_java:
            if messagebox.askyesno(
                f"Falta Java {req_java}",
                f"No se encontró Java {req_java} instalado en el sistema.\n"
                f"¿Querés descargarlo e instalarlo automáticamente con winget?",
            ):
                if instalar_java(req_java, on_log=emit):
                    ruta_java = buscar_java_instalado(req_java)

        if ruta_java:
            emit(f"[✓] Java {req_java} detectado.")
            comando_java = f'"{ruta_java}"' if ruta_java != "java" else "java"
        else:
            emit(f"[!] No se encontró Java {req_java}. Se usará 'java' por defecto.")
            comando_java = "java"

        lineas_bat = ["@echo off", f"title Servidor MC - {nombre}"]
        if usar_playit:
            ruta_playit = PLAYIT_PATH.resolve()
            if not ruta_playit.exists():
                emit(
                    f"[!] AVISO: No se encontró 'playit.exe' en la carpeta raíz ({ruta_playit.parent})."
                )
            lineas_bat.extend([
                "",
                'tasklist /FI "IMAGENAME eq playit.exe" 2>NUL | find /I /N "playit.exe">NUL',
                'if "%ERRORLEVEL%"=="0" (',
                "    echo [OK] playit.gg ya esta en ejecucion.",
                ") else (",
                f'    if exist "{ruta_playit}" (',
                "        echo [+] Iniciando tunel playit.gg...",
                f'        start "Playit Tunnel" "{ruta_playit}"',
                "        timeout /t 3 /nobreak >nul",
                "    )",
                ")",
                "",
            ])
        lineas_bat.append(f"{comando_java} -Xms{ram} -Xmx{ram} -jar server.jar nogui")
        if usar_playit:
            lineas_bat.append("echo [+] Cerrando tunel playit.gg...")
            lineas_bat.append("taskkill /F /IM playit.exe >nul 2>&1")
        lineas_bat.append("pause")
        (carpeta_sv / "iniciar.bat").write_text("\n".join(lineas_bat), encoding="utf-8")

    def _crear_servidor_worker(
        self, nombre, version, motor, ram, usar_playit, premium, esenciales, usar_crossplay=False
    ):
        def log_safe(msg: str):
            self._safe_after(lambda m=msg: self.log(m))

        carpeta_sv = SERVERS_DIR / nombre
        carpeta_creada = False
        try:
            if not carpeta_sv.exists():
                carpeta_sv.mkdir(parents=True, exist_ok=True)
                carpeta_creada = True
            else:
                carpeta_sv.mkdir(parents=True, exist_ok=True)
            jar_path = carpeta_sv / "server.jar"

            log_safe(f"[+] Creando '{nombre}' ({motor} {version})...")
            self._actualizar_progreso(0.0)

            if motor == "paper":
                (carpeta_sv / "plugins").mkdir(exist_ok=True)
                descargar_paper(version, jar_path, on_progress=self._actualizar_progreso)
            elif motor == "fabric":
                (carpeta_sv / "mods").mkdir(exist_ok=True)
                descargar_fabric(version, jar_path, on_progress=self._actualizar_progreso)
            elif motor == "vanilla":
                descargar_vanilla(version, jar_path, on_progress=self._actualizar_progreso)
            elif motor == "forge":
                (carpeta_sv / "mods").mkdir(exist_ok=True)
                log_safe("[!] Para Forge, ejecutá el instalador manual en la carpeta creada.")

            if esenciales and motor in ("fabric", "paper"):
                log_safe("[+] Descargando mods/plugins esenciales desde Modrinth...")
                instalar_esenciales(motor, version, carpeta_sv, on_log=log_safe)

            crossplay_activo = bool(usar_crossplay and motor == "paper")
            if usar_crossplay:
                if motor == "paper":
                    log_safe("[+] Instalando Crossplay (GeyserMC + Floodgate)...")
                    instalar_crossplay("paper", carpeta_sv, version_mc=version, on_log=log_safe)
                else:
                    log_safe("[!] Crossplay automático omitido: solo está disponible para el motor Paper.")

            (carpeta_sv / "eula.txt").write_text("eula=true\n", encoding="utf-8")
            online_mode = "true" if premium else "false"
            properties = (
                f"motd={nombre} ({version} - {motor})\n"
                f"online-mode={online_mode}\n"
                f"difficulty=normal\n"
                f"max-players=10\n"
            )
            (carpeta_sv / "server.properties").write_text(properties, encoding="utf-8")

            info = {
                "nombre": nombre,
                "version": version,
                "motor": motor,
                "ram": ram,
                "playit": usar_playit,
                "crossplay": crossplay_activo,
            }
            (carpeta_sv / "server_info.json").write_text(
                json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8"
            )

            self._generar_bat(carpeta_sv, info, on_log=log_safe)

            log_safe(f"[✓] ¡Servidor '{nombre}' listo!")
            if crossplay_activo:
                log_safe(
                    "[!] Crossplay (Bedrock): creá un túnel UDP en playit.gg (puerto 19132) "
                    "apuntando a 127.0.0.1:19132. Tras el primer arranque, verificá "
                    "'auth-type: floodgate' en plugins/Geyser-Spigot/config.yml si hace falta."
                )
            self._safe_after(self._refrescar_lista)
        except Exception as e:
            if carpeta_creada and carpeta_sv.exists():
                shutil.rmtree(carpeta_sv, ignore_errors=True)
            self._actualizar_progreso(0.0)
            log_safe(f"[X] Error: {e}")
        finally:
            self._safe_after(lambda: self.btn_crear.configure(state="normal", text="Crear Servidor"))

    # ---------------- TAB GESTIÓN (CONSOLA EN VIVO) ----------------
    def _construir_tab_gestion(self):
        f = self.tab_gestion

        # ---------------- FILA 1: Identidad y control ----------------
        top = ctk.CTkFrame(
            f, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=12
        )
        top.pack(fill="x", padx=12, pady=(8, 6))
        top.grid_columnconfigure(4, weight=1)  # espaciador entre izquierda y derecha

        self.combo_servers = ctk.CTkOptionMenu(
            top,
            values=["(ninguno)"],
            width=200,
            height=36,
            corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            command=lambda _: self._actualizar_info_sv(),
        )
        self.combo_servers.grid(row=0, column=0, padx=(12, 6), pady=10)

        self.btn_editar_top = ctk.CTkButton(
            top,
            text="✎",
            width=34,
            height=34,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            command=self._abrir_editar_sv,
        )
        self.btn_editar_top.grid(row=0, column=1, padx=(0, 6), pady=10)

        ctk.CTkButton(
            top,
            text="📁",
            width=34,
            height=34,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            command=self._abrir_carpeta_sv,
        ).grid(row=0, column=2, padx=(0, 10), pady=10)

        self.lbl_estado = ctk.CTkLabel(
            top,
            text="● Apagado",
            text_color="#ef4444",
            fg_color="#1f1f1f",
            corner_radius=10,
            padx=10,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        )
        self.lbl_estado.grid(row=0, column=3, padx=4, pady=10)

        self.btn_iniciar = ctk.CTkButton(
            top,
            text="▶ Iniciar",
            width=92,
            height=36,
            corner_radius=8,
            fg_color="#16a34a",
            hover_color="#15803d",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            command=self._lanzar_sv,
        )
        self.btn_iniciar.grid(row=0, column=5, padx=(4, 6), pady=10)

        self.btn_reiniciar = ctk.CTkButton(
            top,
            text="↻ Reiniciar",
            width=96,
            height=36,
            corner_radius=8,
            fg_color="#2f2f2f",
            hover_color="#b45309",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            state="disabled",
            command=self.runner.reiniciar,
        )
        self.btn_reiniciar.grid(row=0, column=6, padx=4, pady=10)

        self.btn_apagar = ctk.CTkButton(
            top,
            text="■ Apagar",
            width=92,
            height=36,
            corner_radius=8,
            fg_color="#2f2f2f",
            hover_color="#dc2626",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            state="disabled",
            command=self.runner.detener,
        )
        self.btn_apagar.grid(row=0, column=7, padx=(4, 12), pady=10)

        # ---------------- FILA 2: Chips (qué es) ----------------
        barra_chips = ctk.CTkFrame(f, fg_color="transparent")
        barra_chips.pack(fill="x", padx=12, pady=(0, 6))
        barra_chips.grid_columnconfigure(0, weight=1)

        self.fila_chips = ctk.CTkFrame(barra_chips, fg_color="transparent")
        self.fila_chips.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            barra_chips,
            text="Detalles / Mods",
            width=120,
            height=26,
            corner_radius=8,
            fg_color="transparent",
            border_width=1,
            border_color="#3a3a3a",
            hover_color="#333333",
            text_color="#e5e7eb",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._abrir_detalles_sv,
        ).grid(row=0, column=1, sticky="e")

        # ---------------- FILA 3: Píldoras de conexión (IPs) ----------------
        self.fila_ips = ctk.CTkFrame(f, fg_color="transparent")
        self.fila_ips.pack(fill="x", padx=12, pady=(0, 8))

        # Compatibilidad con atributos previos si alguna función los consulta
        self._direccion_actual = ""
        self._bedrock_actual = ""

        # ---------------- CUERPO EN 2 COLUMNAS ----------------
        cuerpo = ctk.CTkFrame(f, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        cuerpo.grid_columnconfigure(0, weight=3)
        cuerpo.grid_columnconfigure(1, weight=1, minsize=310)
        cuerpo.grid_rowconfigure(0, weight=1)

        # ---- Columna izquierda: Consola en vivo ----
        col_consola = ctk.CTkFrame(
            cuerpo, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=12
        )
        col_consola.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        header_consola = ctk.CTkFrame(col_consola, fg_color="transparent")
        header_consola.pack(fill="x", padx=12, pady=(10, 6))

        ctk.CTkLabel(
            header_consola,
            text="CONSOLA",
            text_color="#9ca3af",
            font=ctk.CTkFont(family="Segoe UI Semibold", size=12),
        ).pack(side="left")

        ctk.CTkButton(
            header_consola,
            text="Limpiar",
            width=68,
            height=24,
            corner_radius=6,
            fg_color="transparent",
            border_width=1,
            border_color="#3a3a3a",
            hover_color="#333333",
            text_color="#9ca3af",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            command=self._limpiar_consola,
        ).pack(side="right")

        self.consola_box = ctk.CTkTextbox(
            col_consola,
            fg_color="#1a1a1a",
            border_width=1,
            border_color="#3a3a3a",
            corner_radius=8,
            font=ctk.CTkFont(family="Consolas", size=12),
            state="disabled",
        )
        self.consola_box.pack(fill="both", expand=True, padx=12, pady=(0, 8))

        barra_cmd = ctk.CTkFrame(col_consola, fg_color="transparent")
        barra_cmd.pack(fill="x", padx=12, pady=(0, 12))

        self.entry_cmd = ctk.CTkEntry(
            barra_cmd,
            height=34,
            corner_radius=8,
            placeholder_text="Escribí un comando (ej. say Hola, op TuNombre)...",
        )
        self.entry_cmd.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry_cmd.bind("<Return>", lambda e: self._enviar_cmd_desde_input())

        ctk.CTkButton(
            barra_cmd,
            text="Enviar",
            width=80,
            height=34,
            corner_radius=8,
            fg_color="#1f6aa5",
            hover_color="#2578b8",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            command=self._enviar_cmd_desde_input,
        ).pack(side="right")

        # ---- Columna derecha: Mundo, Datos y Jugadores ----
        col_derecha = ctk.CTkFrame(cuerpo, fg_color="transparent")
        col_derecha.grid(row=0, column=1, sticky="nsew")
        col_derecha.grid_columnconfigure(0, weight=1)
        col_derecha.grid_rowconfigure(2, weight=1)

        # Tarjeta MUNDO
        card_mundo = ctk.CTkFrame(
            col_derecha, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=12
        )
        card_mundo.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        ctk.CTkLabel(
            card_mundo,
            text="MUNDO",
            text_color="#9ca3af",
            font=ctk.CTkFont(family="Segoe UI Semibold", size=12),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        fila_mundo = ctk.CTkFrame(card_mundo, fg_color="transparent")
        fila_mundo.pack(fill="x", padx=12, pady=(0, 12))
        fila_mundo.grid_columnconfigure((0, 1, 2), weight=1)

        self.btn_dia = ctk.CTkButton(
            fila_mundo,
            text="Día",
            height=32,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=lambda: self.runner.enviar_comando("time set day"),
        )
        self.btn_dia.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        self.btn_noche = ctk.CTkButton(
            fila_mundo,
            text="Noche",
            height=32,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=lambda: self.runner.enviar_comando("time set night"),
        )
        self.btn_noche.grid(row=0, column=1, padx=4, sticky="ew")

        self.btn_despejado = ctk.CTkButton(
            fila_mundo,
            text="Despejado",
            height=32,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=lambda: self.runner.enviar_comando("weather clear"),
        )
        self.btn_despejado.grid(row=0, column=2, padx=(4, 0), sticky="ew")

        # Tarjeta DATOS
        card_datos = ctk.CTkFrame(
            col_derecha, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=12
        )
        card_datos.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        ctk.CTkLabel(
            card_datos,
            text="DATOS",
            text_color="#9ca3af",
            font=ctk.CTkFont(family="Segoe UI Semibold", size=12),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        fila_datos = ctk.CTkFrame(card_datos, fg_color="transparent")
        fila_datos.pack(fill="x", padx=12, pady=(0, 12))
        fila_datos.grid_columnconfigure((0, 1), weight=1)

        self.btn_guardar = ctk.CTkButton(
            fila_datos,
            text="Guardar",
            height=32,
            corner_radius=8,
            fg_color="#333333",
            hover_color="#3d3d3d",
            text_color_disabled="#6b7280",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=lambda: self.runner.enviar_comando("save-all"),
        )
        self.btn_guardar.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        ctk.CTkButton(
            fila_datos,
            text="Backup",
            height=32,
            corner_radius=8,
            fg_color="#1f6aa5",
            hover_color="#2578b8",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            command=self._accion_backup,
        ).grid(row=0, column=1, padx=(4, 0), sticky="ew")

        # Tarjeta JUGADORES
        card_jugadores = ctk.CTkFrame(
            col_derecha, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=12
        )
        card_jugadores.grid(row=2, column=0, sticky="nsew")

        header_jug = ctk.CTkFrame(card_jugadores, fg_color="transparent")
        header_jug.pack(fill="x", padx=12, pady=(10, 6))

        ctk.CTkLabel(
            header_jug,
            text="JUGADORES",
            text_color="#9ca3af",
            font=ctk.CTkFont(family="Segoe UI Semibold", size=12),
        ).pack(side="left")

        self.lbl_jugadores = ctk.CTkLabel(
            header_jug,
            text="0",
            fg_color="#333333",
            text_color="#e5e7eb",
            corner_radius=10,
            padx=8,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        )
        self.lbl_jugadores.pack(side="right")

        self.frame_jugadores = ctk.CTkScrollableFrame(
            card_jugadores,
            fg_color="#1f1f1f",
            scrollbar_button_color="#2b2b2b",
            scrollbar_button_hover_color="#3a3a3a",
            corner_radius=8,
        )
        self.frame_jugadores.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self._renderizar_jugadores([])
        self._refrescar_lista()

    def _actualizar_estado_sv(self, estado: str):
        if estado == "starting":
            self.lbl_estado.configure(text="● Iniciando...", text_color="#eab308")
            self.btn_iniciar.configure(state="disabled", fg_color="gray30")
            self.btn_reiniciar.configure(state="normal", fg_color="#d97706")
            self.btn_apagar.configure(state="normal", fg_color="#dc2626")
            self.combo_servers.configure(state="disabled")
        elif estado == "online":
            self.lbl_estado.configure(text="● En línea", text_color="#22c55e")
            self.btn_iniciar.configure(state="disabled", fg_color="gray30")
            self.btn_reiniciar.configure(state="normal", fg_color="#d97706")
            self.btn_apagar.configure(state="normal", fg_color="#dc2626")
            self.combo_servers.configure(state="disabled")
        else:
            self.lbl_estado.configure(text="● Apagado", text_color="#ef4444")
            self.btn_iniciar.configure(state="normal", fg_color="#16a34a")
            self.btn_reiniciar.configure(state="disabled", fg_color="gray30")
            self.btn_apagar.configure(state="disabled", fg_color="gray30")
            self.combo_servers.configure(state="normal")

    def _enviar_cmd_desde_input(self):
        cmd = self.entry_cmd.get()
        if cmd.strip():
            self.runner.enviar_comando(cmd)
            self.entry_cmd.delete(0, "end")

    def _limpiar_consola(self):
        self.consola_box.configure(state="normal")
        self.consola_box.delete("1.0", "end")
        self.consola_box.configure(state="disabled")

    def _refrescar_lista(self, seleccionar: str | None = None):
        objetivo = seleccionar if seleccionar is not None else self.combo_servers.get()
        carpeta = SERVERS_DIR
        if not carpeta.exists():
            self.combo_servers.configure(values=["(ninguno)"])
            self.combo_servers.set("(ninguno)")
            self._actualizar_info_sv()
            return
        svs = [d.name for d in sorted(carpeta.iterdir()) if d.is_dir() and (d / "iniciar.bat").exists()]
        if svs:
            self.combo_servers.configure(values=svs)
            self.combo_servers.set(objetivo if objetivo in svs else svs[0])
        else:
            self.combo_servers.configure(values=["(ninguno)"])
            self.combo_servers.set("(ninguno)")
        self._actualizar_info_sv()

    def _lanzar_sv(self):
        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            return
        self.runner.iniciar(SERVERS_DIR / nombre)

    def _obtener_ip_local(self) -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                return s.getsockname()[0]
        except Exception:
            return "127.0.0.1"

    def _obtener_info_sv(self, nombre: str) -> dict:
        carpeta = SERVERS_DIR / nombre
        info = {
            "nombre": nombre,
            "version": "?",
            "motor": "?",
            "ram": "?",
            "online_mode": "?",
            "crossplay": False,
            "direccion": "",
            "direccion_bedrock": "",
            "puerto_bedrock": "",
            "mods": [],
            "plugins": [],
        }

        # 1. Leer server_info.json si existe
        json_path = carpeta / "server_info.json"
        if json_path.exists():
            try:
                datos = json.loads(json_path.read_text(encoding="utf-8"))
                info["version"] = datos.get("version", "?")
                info["motor"] = datos.get("motor", "?")
                info["ram"] = datos.get("ram", "?")
                info["crossplay"] = bool(datos.get("crossplay", False))
                info["direccion"] = str(datos.get("direccion", "")).strip()
                info["direccion_bedrock"] = str(datos.get("direccion_bedrock", "")).strip()
                info["puerto_bedrock"] = str(datos.get("puerto_bedrock", "")).strip()
            except Exception:
                pass

        # 2. Leer online-mode (y fallback de versión/motor desde motd)
        props_path = carpeta / "server.properties"
        if props_path.exists():
            for linea in props_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                l = linea.strip()
                if l.startswith("online-mode="):
                    val = l.split("=", 1)[1].strip().lower()
                    info["online_mode"] = "Premium" if val == "true" else "No Premium"
                elif l.startswith("motd=") and (info["version"] == "?" or info["motor"] == "?"):
                    m = re.search(r"\(([^()]+?)\s*-\s*([^()]+?)\)", l)
                    if m:
                        if info["version"] == "?":
                            info["version"] = m.group(1).strip()
                        if info["motor"] == "?":
                            info["motor"] = m.group(2).strip()

        # 3. Fallback de RAM desde iniciar.bat
        bat_path = carpeta / "iniciar.bat"
        if info["ram"] == "?" and bat_path.exists():
            m = re.search(r"-Xmx(\S+)", bat_path.read_text(encoding="utf-8", errors="ignore"))
            if m:
                info["ram"] = m.group(1)

        # 4. Escanear mods y plugins en vivo
        mods_dir = carpeta / "mods"
        if mods_dir.exists():
            info["mods"] = sorted(p.name for p in mods_dir.glob("*.jar"))

        plugins_dir = carpeta / "plugins"
        if plugins_dir.exists():
            info["plugins"] = sorted(p.name for p in plugins_dir.glob("*.jar"))

        if not info["crossplay"] and "Geyser-Spigot.jar" in info["plugins"]:
            info["crossplay"] = True

        if info["crossplay"] and not info["puerto_bedrock"]:
            info["puerto_bedrock"] = "19132"

        return info

    def _copiar_ip_sv(self):
        direccion = self._direccion_actual
        if not direccion:
            return
        self.clipboard_clear()
        self.clipboard_append(direccion)
        self.btn_copiar_ip.configure(text="✓ Copiado")
        self.log_consola(f"[✓] Dirección copiada al portapapeles: {direccion}")
        self.after(
            1500,
            lambda: self.btn_copiar_ip.configure(text="Copiar IP")
            if self.winfo_exists()
            else None,
        )

    def _crear_backup(self, nombre_sv: str) -> Path | None:
        carpeta_sv = SERVERS_DIR / nombre_sv
        if not carpeta_sv.exists():
            return None

        props = self._leer_properties(carpeta_sv / "server.properties")
        level_name = props.get("level-name", "world") or "world"
        candidatas = [level_name, f"{level_name}_nether", f"{level_name}_the_end"]
        carpetas_mundo = [carpeta_sv / c for c in candidatas if (carpeta_sv / c).is_dir()]
        if not carpetas_mundo:
            return None

        destino_dir = BACKUPS_DIR / nombre_sv
        destino_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        destino_zip = destino_dir / f"{timestamp}.zip"

        try:
            with zipfile.ZipFile(destino_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for carpeta_m in carpetas_mundo:
                    for archivo in carpeta_m.rglob("*"):
                        if archivo.is_file():
                            zf.write(archivo, archivo.relative_to(carpeta_sv))
        except Exception:
            if destino_zip.exists():
                destino_zip.unlink(missing_ok=True)
            raise

        zips = sorted(destino_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime)
        while len(zips) > 5:
            viejo = zips.pop(0)
            viejo.unlink(missing_ok=True)

        return destino_zip

    def _accion_backup(self):
        nombre = self.combo_servers.get()
        if not nombre or nombre == "(ninguno)":
            return
        if self.runner.esta_corriendo():
            messagebox.showwarning(
                "Servidor encendido",
                "Apagá el servidor primero para hacer un backup seguro del mundo.",
            )
            return

        def _worker():
            self._safe_after(lambda: self.log_consola(f"[+] Creando backup de '{nombre}'..."))
            try:
                ruta_zip = self._crear_backup(nombre)
                if ruta_zip:
                    self._safe_after(
                        lambda r=ruta_zip: self.log_consola(f"[✓] Backup guardado: backups/{nombre}/{r.name}")
                    )
                else:
                    self._safe_after(
                        lambda: self.log_consola(f"[!] No se encontraron carpetas de mundo en '{nombre}'.")
                    )
            except Exception as e:
                self._safe_after(lambda err=e: self.log_consola(f"[X] Error al crear backup: {err}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _copiar_bedrock_sv(self):
        if not self._bedrock_actual:
            return
        self.clipboard_clear()
        self.clipboard_append(self._bedrock_actual)
        self.btn_copiar_bedrock.configure(text="✓ Copiado")
        self.log_consola(f"[✓] Copiado al portapapeles (Bedrock): {self._bedrock_actual}")
        self.after(
            1500,
            lambda: self.btn_copiar_bedrock.configure(text=self._texto_btn_bedrock)
            if self.winfo_exists()
            else None,
        )

    def _crear_chip(self, parent, texto: str, click_cmd=None):
        if click_cmd:
            return ctk.CTkButton(
                parent,
                text=texto,
                height=24,
                width=0,
                corner_radius=10,
                fg_color="#333333",
                hover_color="#3d3d3d",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                command=click_cmd,
            )
        return ctk.CTkLabel(
            parent,
            text=texto,
            height=24,
            corner_radius=10,
            fg_color="#333333",
            text_color="#e5e7eb",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            padx=10,
        )

    def _crear_pildora_ip(self, parent, etiqueta: str, direccion: str):
        pill = ctk.CTkFrame(
            parent, fg_color="#2b2b2b", border_width=1, border_color="#3a3a3a", corner_radius=8
        )
        ctk.CTkLabel(
            pill, text=etiqueta, text_color="#9ca3af", font=ctk.CTkFont(family="Segoe UI", size=12)
        ).pack(side="left", padx=(10, 6), pady=4)
        ctk.CTkLabel(
            pill, text=direccion, text_color="#e5e7eb", font=ctk.CTkFont(family="Consolas", size=12)
        ).pack(side="left", padx=(0, 8), pady=4)

        btn = ctk.CTkButton(
            pill,
            text="⧉",
            width=28,
            height=24,
            corner_radius=6,
            fg_color="#333333",
            hover_color="#3d3d3d",
            font=ctk.CTkFont(size=12),
        )
        btn.pack(side="left", padx=(0, 6), pady=4)

        def _copiar():
            self.clipboard_clear()
            self.clipboard_append(direccion)
            btn.configure(text="✓ Copiado", width=76, fg_color="#16a34a")
            self.log_consola(f"[✓] Copiado al portapapeles ({etiqueta}): {direccion}")
            self.after(
                1500,
                lambda: btn.configure(text="⧉", width=28, fg_color="#333333")
                if self.winfo_exists()
                else None,
            )

        btn.configure(command=_copiar)
        return pill

    def _actualizar_info_sv(self):
        for w in self.fila_chips.winfo_children():
            w.destroy()
        for w in self.fila_ips.winfo_children():
            w.destroy()

        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            self._crear_chip(self.fila_chips, "No hay servidores creados").pack(side="left")
            self._direccion_actual = ""
            self._bedrock_actual = ""
            return

        info = self._obtener_info_sv(nombre)
        chips = [
            info["version"],
            info["motor"].capitalize(),
            info["ram"],
            info["online_mode"],
        ]
        if info["crossplay"]:
            chips.append("Crossplay")

        for texto in chips:
            self._crear_chip(self.fila_chips, texto).pack(side="left", padx=(0, 6))

        if info["mods"]:
            self._crear_chip(
                self.fila_chips, f"{len(info['mods'])} mods ›", click_cmd=self._abrir_detalles_sv
            ).pack(side="left", padx=(0, 6))
        elif info["plugins"]:
            self._crear_chip(
                self.fila_chips, f"{len(info['plugins'])} plugins ›", click_cmd=self._abrir_detalles_sv
            ).pack(side="left", padx=(0, 6))

        # Píldoras de IP
        ip_mostrar = info["direccion"] or f"{self._obtener_ip_local()}:25565"
        etiqueta_java = "Java · Público" if info["direccion"] else "Java · LAN"
        self._direccion_actual = ip_mostrar
        self._crear_pildora_ip(self.fila_ips, etiqueta_java, ip_mostrar).pack(
            side="left", padx=(0, 8)
        )

        if info["crossplay"]:
            ip_bedrock = info["direccion_bedrock"] or info["direccion"] or self._obtener_ip_local()
            puerto_bedrock = info["puerto_bedrock"] or "19132"
            etiqueta_bd = (
                "Bedrock · Público"
                if (info["direccion_bedrock"] or info["direccion"])
                else "Bedrock · LAN"
            )
            self._bedrock_actual = f"{ip_bedrock}:{puerto_bedrock}"
            self._crear_pildora_ip(self.fila_ips, etiqueta_bd, self._bedrock_actual).pack(
                side="left", padx=(0, 8)
            )
        else:
            self._bedrock_actual = ""

    def _abrir_carpeta_sv(self, nombre: str | None = None):
        if nombre is None:
            nombre = self.combo_servers.get()
        if not nombre or nombre == "(ninguno)":
            return

        carpeta = (SERVERS_DIR / nombre).resolve()
        if not carpeta.exists():
            messagebox.showwarning("Error", f"No se encontró la carpeta:\n{carpeta}")
            return

        try:
            subprocess.Popen(["explorer", str(carpeta)])
        except Exception as e:
            messagebox.showerror("Error al abrir carpeta", str(e))

    def _abrir_detalles_sv(self):
        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            return

        info = self._obtener_info_sv(nombre)
        ventana = ctk.CTkToplevel(self)
        ventana.title(f"Detalles - {nombre}")
        ventana.geometry("420x420")
        ventana.grab_set()

        ctk.CTkLabel(
            ventana, text=nombre, font=ctk.CTkFont(size=18, weight="bold")
        ).pack(pady=(14, 6))

        resumen = (
            f"Versión: {info['version']}   |   Motor: {info['motor'].capitalize()}\n"
            f"RAM: {info['ram']}   |   Modo: {info['online_mode']}"
        )
        ctk.CTkLabel(ventana, text=resumen, text_color="gray80").pack(pady=(0, 10))

        # Lista de mods o plugins
        es_vanilla = info["motor"].lower() == "vanilla"
        es_plugins = info["motor"].lower() in ("paper", "spigot") or (
            len(info["plugins"]) > 0 and len(info["mods"]) == 0
        )
        if es_vanilla:
            titulo_lista = "Sin mods (Vanilla)"
            items = []
        elif es_plugins:
            titulo_lista = f"Plugins ({len(info['plugins'])})"
            items = info["plugins"]
        else:
            titulo_lista = f"Mods ({len(info['mods'])})"
            items = info["mods"]

        ctk.CTkLabel(
            ventana, text=titulo_lista, font=ctk.CTkFont(size=14, weight="bold")
        ).pack(anchor="w", padx=16, pady=(4, 2))

        scroll = ctk.CTkScrollableFrame(ventana, height=220)
        scroll.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        if not items:
            ctk.CTkLabel(
                scroll, text="No hay archivos .jar instalados.", text_color="gray"
            ).pack(pady=10)
        else:
            for archivo in items:
                ctk.CTkLabel(scroll, text=f"• {archivo}", anchor="w").pack(fill="x", padx=6, pady=2)

        ctk.CTkButton(
            ventana,
            text="Abrir carpeta del servidor",
            command=lambda n=nombre: self._abrir_carpeta_sv(n),
        ).pack(pady=(0, 14))

    def _leer_properties(self, props_path: Path) -> dict[str, str]:
        props: dict[str, str] = {}
        if not props_path.exists():
            return props
        for linea in props_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            l = linea.strip()
            if not l or l.startswith("#") or "=" not in l:
                continue
            clave, valor = l.split("=", 1)
            props[clave.strip()] = valor.strip()
        return props

    def _actualizar_properties(self, props_path: Path, cambios: dict[str, str]):
        lineas = (
            props_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if props_path.exists()
            else []
        )
        restantes = dict(cambios)
        for i, linea in enumerate(lineas):
            l = linea.strip()
            if not l or l.startswith("#") or "=" not in l:
                continue
            clave = l.split("=", 1)[0].strip()
            if clave in restantes:
                lineas[i] = f"{clave}={restantes.pop(clave)}"
        for clave, valor in restantes.items():
            lineas.append(f"{clave}={valor}")
        props_path.write_text("\n".join(lineas) + "\n", encoding="utf-8")

    def _abrir_editar_sv(self):
        nombre = self.combo_servers.get()
        if not nombre or nombre == "(ninguno)":
            return
        if self.runner.esta_corriendo():
            messagebox.showwarning(
                "Servidor encendido",
                "Apagá el servidor antes de renombrarlo, editarlo o eliminarlo.",
            )
            return

        carpeta = SERVERS_DIR / nombre
        if not carpeta.exists():
            messagebox.showwarning("Error", f"No se encontró la carpeta del servidor '{nombre}'.")
            self._refrescar_lista()
            return

        info = self._obtener_info_sv(nombre)
        props_path = carpeta / "server.properties"
        props = self._leer_properties(props_path)

        ventana = ctk.CTkToplevel(self)
        ventana.title(f"Editar servidor - {nombre}")
        ventana.geometry("440x685" if info["crossplay"] else "440x610")
        ventana.grab_set()

        estado = {"nombre": nombre}

        def _verificar_apagado() -> bool:
            if self.runner.esta_corriendo():
                messagebox.showwarning(
                    "Servidor encendido",
                    "Apagá el servidor antes de realizar esta acción.",
                    parent=ventana,
                )
                return False
            return True

        # --- Sección Renombrar ---
        sec_ren = ctk.CTkFrame(ventana)
        sec_ren.pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            sec_ren, text="Renombrar servidor", font=ctk.CTkFont(size=14, weight="bold")
        ).pack(anchor="w", padx=12, pady=(10, 4))

        fila_ren = ctk.CTkFrame(sec_ren, fg_color="transparent")
        fila_ren.pack(fill="x", padx=12, pady=(0, 12))

        entry_nuevo_nombre = ctk.CTkEntry(fila_ren)
        entry_nuevo_nombre.insert(0, nombre)
        entry_nuevo_nombre.pack(side="left", fill="x", expand=True, padx=(0, 8))

        def _renombrar():
            if not _verificar_apagado():
                return
            actual = estado["nombre"]
            nuevo = entry_nuevo_nombre.get().strip()
            if nuevo == actual:
                return
            if not self._validar_nombre_sv(nuevo):
                messagebox.showwarning(
                    "Nombre inválido",
                    "El nombre contiene caracteres inválidos para Windows o '..'.",
                    parent=ventana,
                )
                return
            origen = SERVERS_DIR / actual
            destino = SERVERS_DIR / nuevo
            if not origen.exists():
                messagebox.showerror("Error", f"No se encontró '{actual}'.", parent=ventana)
                return
            if destino.exists():
                messagebox.showwarning(
                    "Nombre en uso",
                    f"Ya existe un servidor llamado '{nuevo}'.",
                    parent=ventana,
                )
                return

            try:
                origen.rename(destino)
            except Exception as e:
                messagebox.showerror("Error al renombrar", str(e), parent=ventana)
                return

            json_path = destino / "server_info.json"
            datos = None
            if json_path.exists():
                try:
                    datos = json.loads(json_path.read_text(encoding="utf-8"))
                except Exception:
                    datos = None
            if datos is None:
                info_actual = self._obtener_info_sv(nuevo)
                bat_actual = destino / "iniciar.bat"
                usa_playit = (
                    "playit.exe" in bat_actual.read_text(encoding="utf-8", errors="ignore").lower()
                    if bat_actual.exists()
                    else False
                )
                datos = {
                    "nombre": nuevo,
                    "version": info_actual["version"],
                    "motor": info_actual["motor"],
                    "ram": info_actual["ram"] if info_actual["ram"] != "?" else "2G",
                    "playit": usa_playit,
                    "crossplay": info_actual["crossplay"],
                }
            else:
                datos["nombre"] = nuevo
            try:
                json_path.write_text(
                    json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                self._generar_bat(destino, datos)
            except Exception as e:
                messagebox.showerror("Error al regenerar iniciar.bat", str(e), parent=ventana)

            estado["nombre"] = nuevo
            ventana.title(f"Editar servidor - {nuevo}")
            self._refrescar_lista(seleccionar=nuevo)
            self.log_consola(f"[✓] Servidor renombrado: '{actual}' -> '{nuevo}'.")

        ctk.CTkButton(fila_ren, text="Renombrar", width=95, command=_renombrar).pack(side="right")

        # --- Sección Configuración ---
        sec_cfg = ctk.CTkFrame(ventana)
        sec_cfg.pack(fill="x", padx=16, pady=8)

        ctk.CTkLabel(
            sec_cfg, text="Configuración", font=ctk.CTkFont(size=14, weight="bold")
        ).pack(anchor="w", padx=12, pady=(10, 6))

        grid = ctk.CTkFrame(sec_cfg, fg_color="transparent")
        grid.pack(fill="x", padx=12)
        grid.grid_columnconfigure(1, weight=1)

        opciones_ram = ["1G", "2G", "3G", "4G", "6G", "8G"]
        ram_actual = info["ram"] if info["ram"] != "?" else "2G"
        if ram_actual not in opciones_ram:
            opciones_ram.append(ram_actual)

        ctk.CTkLabel(grid, text="Memoria RAM:").grid(row=0, column=0, sticky="w", pady=6, padx=(0, 10))
        combo_ram = ctk.CTkOptionMenu(grid, values=opciones_ram)
        combo_ram.set(ram_actual)
        combo_ram.grid(row=0, column=1, sticky="ew", pady=6)

        ctk.CTkLabel(grid, text="MOTD:").grid(row=1, column=0, sticky="w", pady=6, padx=(0, 10))
        entry_motd = ctk.CTkEntry(grid)
        entry_motd.insert(0, props.get("motd", ""))
        entry_motd.grid(row=1, column=1, sticky="ew", pady=6)

        ctk.CTkLabel(grid, text="Max. jugadores:").grid(row=2, column=0, sticky="w", pady=6, padx=(0, 10))
        entry_max = ctk.CTkEntry(grid)
        entry_max.insert(0, props.get("max-players", "10"))
        entry_max.grid(row=2, column=1, sticky="ew", pady=6)

        opciones_dif = ["peaceful", "easy", "normal", "hard"]
        dif_actual = props.get("difficulty", "normal").lower()
        if dif_actual not in opciones_dif:
            dif_actual = "normal"

        ctk.CTkLabel(grid, text="Dificultad:").grid(row=3, column=0, sticky="w", pady=6, padx=(0, 10))
        combo_dif = ctk.CTkOptionMenu(grid, values=opciones_dif)
        combo_dif.set(dif_actual)
        combo_dif.grid(row=3, column=1, sticky="ew", pady=6)

        label_dir = "Dirección pública (Java):" if info["crossplay"] else "Dirección pública:"
        ctk.CTkLabel(grid, text=label_dir).grid(row=4, column=0, sticky="w", pady=6, padx=(0, 10))
        entry_direccion = ctk.CTkEntry(grid, placeholder_text="ej. abc.gl.joinmc.link (opcional)")
        if info["direccion"]:
            entry_direccion.insert(0, info["direccion"])
        entry_direccion.grid(row=4, column=1, sticky="ew", pady=6)

        entry_dir_bedrock = None
        entry_puerto_bedrock = None
        if info["crossplay"]:
            ctk.CTkLabel(grid, text="Dirección Bedrock:").grid(row=5, column=0, sticky="w", pady=6, padx=(0, 10))
            entry_dir_bedrock = ctk.CTkEntry(grid, placeholder_text="opcional si es igual a Java")
            if info["direccion_bedrock"]:
                entry_dir_bedrock.insert(0, info["direccion_bedrock"])
            entry_dir_bedrock.grid(row=5, column=1, sticky="ew", pady=6)

            ctk.CTkLabel(grid, text="Puerto Bedrock:").grid(row=6, column=0, sticky="w", pady=6, padx=(0, 10))
            entry_puerto_bedrock = ctk.CTkEntry(grid, placeholder_text="19132")
            entry_puerto_bedrock.insert(0, info["puerto_bedrock"] or "19132")
            entry_puerto_bedrock.grid(row=6, column=1, sticky="ew", pady=6)

        var_prem = ctk.BooleanVar(value=props.get("online-mode", "false").lower() == "true")
        ctk.CTkCheckBox(
            sec_cfg, text="Solo usuarios Premium (online-mode=true)", variable=var_prem
        ).pack(anchor="w", padx=12, pady=(8, 4))

        var_wl = ctk.BooleanVar(value=props.get("white-list", "false").lower() == "true")
        ctk.CTkCheckBox(
            sec_cfg, text="Whitelist activa (white-list)", variable=var_wl
        ).pack(anchor="w", padx=12, pady=(4, 10))

        def _guardar():
            if not _verificar_apagado():
                return
            actual = estado["nombre"]
            carp = SERVERS_DIR / actual
            if not carp.exists():
                messagebox.showerror("Error", f"No se encontró '{actual}'.", parent=ventana)
                return

            max_txt = entry_max.get().strip()
            if not max_txt.isdigit() or int(max_txt) < 1:
                messagebox.showwarning(
                    "Valor inválido",
                    "Max. jugadores debe ser un número entero mayor o igual a 1.",
                    parent=ventana,
                )
                return

            nueva_ram = combo_ram.get()
            nuevo_motd = entry_motd.get().strip()
            nueva_dif = combo_dif.get()
            nueva_direccion = entry_direccion.get().strip()
            nueva_dir_bedrock = entry_dir_bedrock.get().strip() if entry_dir_bedrock else ""
            nuevo_puerto_bedrock = (
                (entry_puerto_bedrock.get().strip() or "19132") if entry_puerto_bedrock else ""
            )
            nuevo_online = "true" if var_prem.get() else "false"
            nueva_wl = "true" if var_wl.get() else "false"

            try:
                self._actualizar_properties(
                    carp / "server.properties",
                    {
                        "motd": nuevo_motd,
                        "max-players": max_txt,
                        "difficulty": nueva_dif,
                        "online-mode": nuevo_online,
                        "white-list": nueva_wl,
                        "enforce-whitelist": nueva_wl,
                    },
                )

                json_path = carp / "server_info.json"
                datos = None
                if json_path.exists():
                    try:
                        datos = json.loads(json_path.read_text(encoding="utf-8"))
                    except Exception:
                        datos = None
                if datos is None:
                    info_actual = self._obtener_info_sv(actual)
                    bat_actual = carp / "iniciar.bat"
                    usa_playit = (
                        "playit.exe" in bat_actual.read_text(encoding="utf-8", errors="ignore").lower()
                        if bat_actual.exists()
                        else False
                    )
                    datos = {
                        "nombre": actual,
                        "version": info_actual["version"],
                        "motor": info_actual["motor"],
                        "ram": nueva_ram,
                        "playit": usa_playit,
                        "crossplay": info_actual["crossplay"],
                        "direccion": nueva_direccion,
                    }
                else:
                    datos["ram"] = nueva_ram
                    datos["direccion"] = nueva_direccion

                if info["crossplay"]:
                    datos["direccion_bedrock"] = nueva_dir_bedrock
                    datos["puerto_bedrock"] = nuevo_puerto_bedrock

                json_path.write_text(
                    json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                self._generar_bat(carp, datos)
            except Exception as e:
                messagebox.showerror("Error al guardar", str(e), parent=ventana)
                return

            self._actualizar_info_sv()
            self.log_consola(f"[✓] Configuración de '{actual}' guardada.")
            ventana.destroy()

        ctk.CTkButton(sec_cfg, text="Guardar cambios", height=34, command=_guardar).pack(
            fill="x", padx=12, pady=(0, 12)
        )

        # --- Sección Eliminar ---
        sec_del = ctk.CTkFrame(ventana)
        sec_del.pack(fill="x", padx=16, pady=(8, 14))

        def _eliminar():
            if not _verificar_apagado():
                return
            actual = estado["nombre"]
            carp = SERVERS_DIR / actual
            if not messagebox.askyesno(
                "Eliminar servidor",
                f"¿Seguro que querés eliminar '{actual}'?\n\n"
                f"Se guardará un backup automático del mundo en backups/{actual}/ antes de borrar la carpeta definitivamente.",
                icon="warning",
                parent=ventana,
            ):
                return
            try:
                if carp.exists():
                    try:
                        ruta_bk = self._crear_backup(actual)
                        if ruta_bk:
                            self.log_consola(
                                f"[✓] Backup automático guardado antes de eliminar: backups/{actual}/{ruta_bk.name}"
                            )
                    except Exception as e_bk:
                        if not messagebox.askyesno(
                            "Error en backup automático",
                            f"No se pudo crear el backup previo:\n{e_bk}\n\n¿Eliminar el servidor igualmente?",
                            icon="warning",
                            parent=ventana,
                        ):
                            return
                    shutil.rmtree(carp)
            except Exception as e:
                messagebox.showerror("Error al eliminar", str(e), parent=ventana)
                return

            self.log_consola(f"[✓] Servidor '{actual}' eliminado.")
            ventana.destroy()
            self._refrescar_lista()

        ctk.CTkButton(
            sec_del,
            text="Eliminar servidor",
            height=34,
            fg_color="#dc2626",
            hover_color="#b91c1c",
            command=_eliminar,
        ).pack(fill="x", padx=12, pady=12)
    def _toggle_discord_bot(self):
        if self.bot_proc and self.bot_proc.poll() is None:
            self.bot_proc.terminate()
            self.bot_proc = None
            self.btn_discord_bot.configure(text="Bot Discord: OFF", fg_color="#3a3f4b")
        else:
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discord_bot.py")
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.bot_proc = subprocess.Popen([sys.executable, script], creationflags=flags)
            self.btn_discord_bot.configure(text="Bot Discord: ON", fg_color="#2e7d32")


if __name__ == "__main__":
    app = MCServerGUI()
    app.mainloop()