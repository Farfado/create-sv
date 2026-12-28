import json
import os
import queue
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
from tkinter import TclError, messagebox, filedialog

from apis import (
    descargar_paper,
    descargar_vanilla,
    descargar_fabric,
    instalar_crossplay,
    instalar_esenciales,
    obtener_mejor_version_crossplay,
    obtener_versiones_minecraft,
    verificar_compatibilidad_crossplay,
)
from java_utils import java_requerido, buscar_java_instalado, instalar_java
from mod_checker import analizar_mods
from server_runner import ServerRunner

BASE_DIR = Path(__file__).resolve().parent
SERVERS_DIR = BASE_DIR / "servers"
PLAYIT_PATH = BASE_DIR / "playit.exe"
BACKUPS_DIR = BASE_DIR / "backups"
BOT_RUNTIME_PATH = BASE_DIR / "bot_runtime.json"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme(str(BASE_DIR / "theme.json"))

class MCServerGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("MC Server Creator")
        self.geometry("1040x680")
        self.minsize(980, 640)
        self.bot_proc = None
        self._bot_cerrando_manual = False
        self._cerrando = False
        self._backup_en_curso = False
        self._consultando_geyser = False
        self._info_geyser = None
        self._ruta_mundo_cargar: Path | None = None
        self._mods_cargar: list[Path] = []
        self._historial_cmd: list[str] = []
        self._historial_idx: int = 0
        self._consola_buffer: list[str] = []
        self._filtro_consola: str = "Todo"
        self._cola_consola: queue.Queue[str] = queue.Queue()
        self._timer_forzar_id: str | None = None
        self._modo_forzar_cierre: bool = False

        self.runner = ServerRunner(
            on_log=self._cola_consola.put,
            on_state_change=lambda estado: self._safe_after(lambda e=estado: self._actualizar_estado_sv(e)),
            on_players_change=lambda lista: self._safe_after(lambda l=lista: self._renderizar_jugadores(l)),
        )
        self.runner._escribir_estado_runtime(None, "off")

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

        self.after(100, self._procesar_cola_consola)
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
                self._cancelar_timer_forzar()
                self.btn_iniciar.configure(state="disabled", fg_color="gray30")
                self.btn_reiniciar.configure(state="disabled", fg_color="gray30")
                self.btn_apagar.configure(state="disabled", text="■ Apagar", fg_color="gray30")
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
                    self._cerrar_bot_bloqueante()
                    self._safe_after(self.destroy)

                threading.Thread(target=_esperar_y_cerrar, daemon=True).start()
                return
            if not messagebox.askyesno(
                "Confirmar salida",
                "Si salís sin detenerlo, el proceso de Java quedará corriendo en segundo plano.\n¿Salir igualmente?",
            ):
                return
        if self.bot_proc and self.bot_proc.poll() is None:
            self._cerrando = True
            self.btn_discord_bot.configure(state="disabled", text="Cerrando bot...")

            def _cerrar_bot_y_salir():
                self._cerrar_bot_bloqueante()
                self._safe_after(self.destroy)

            threading.Thread(target=_cerrar_bot_y_salir, daemon=True).start()
            return
        self.destroy()

    def _cargar_versiones(self):
        versiones = obtener_versiones_minecraft()
        if versiones:
            self.versiones_mc = versiones
            self._safe_after(lambda: self.version_elegida.set(versiones[0]))

    def log(self, texto: str):
        self.log_box.insert("end", texto + "\n")
        self.log_box.see("end")

    def _linea_coincide_filtro(self, linea: str) -> bool:
        if self._filtro_consola == "Todo":
            return True
        l_low = linea.lower()
        if self._filtro_consola == "WARN/ERR":
            return any(
                tok in l_low
                for tok in ("warn]", "/warn", "warn:", "error]", "/error", "error:", "[x]", "[!]", "exception", "traceback")
            )
        if self._filtro_consola == "Chat":
            return (
                "[chat]" in l_low
                or "system chat:" in l_low
                or "joined the game" in l_low
                or "left the game" in l_low
                or bool(re.search(r":\s*(?:\[Not Secure\]\s*)?<[^>]+>", linea))
                or bool(re.search(r":\s*\[Server\]", linea))
            )
        return True

    def _cambiar_filtro_consola(self, valor: str):
        self._filtro_consola = valor
        filtradas = [l for l in self._consola_buffer if self._linea_coincide_filtro(l)][-1000:]
        self.consola_box.configure(state="normal")
        self.consola_box.delete("1.0", "end")
        if filtradas:
            self.consola_box.insert("end", "\n".join(filtradas) + "\n")
        self.consola_box.see("end")
        self.consola_box.configure(state="disabled")

    def log_consola(self, texto: str):
        self._cola_consola.put(texto)

    def _procesar_cola_consola(self):
        try:
            if not self.winfo_exists():
                return
        except (TclError, RuntimeError):
            return

        lote = []
        for _ in range(200):
            try:
                lote.append(self._cola_consola.get_nowait())
            except queue.Empty:
                break

        if lote:
            visibles = []
            for raw in lote:
                limpia = re.sub(r"\x1b\[[0-9;]*m", "", raw)
                if (
                    "Preparing spawn area:" in limpia
                    and self._consola_buffer
                    and "Preparing spawn area:" in self._consola_buffer[-1]
                ):
                    self._consola_buffer[-1] = limpia
                else:
                    self._consola_buffer.append(limpia)

                if self._linea_coincide_filtro(limpia):
                    if (
                        "Preparing spawn area:" in limpia
                        and visibles
                        and "Preparing spawn area:" in visibles[-1]
                    ):
                        visibles[-1] = limpia
                    else:
                        visibles.append(limpia)

            if len(self._consola_buffer) > 1000:
                del self._consola_buffer[:-1000]

            if visibles:
                estaba_abajo = (
                    self.consola_box.index("end-1c") == "1.0"
                    or self.consola_box.yview()[1] >= 0.99
                )
                self.consola_box.configure(state="normal")
                if "Preparing spawn area:" in visibles[0]:
                    ultima_linea = self.consola_box.get("end-2c linestart", "end-1c")
                    if "Preparing spawn area:" in ultima_linea:
                        self.consola_box.delete("end-2c linestart", "end-1c")
                self.consola_box.insert("end", "\n".join(visibles) + "\n")
                lineas = int(self.consola_box.index("end-1c").split(".")[0])
                if lineas > 1000:
                    self.consola_box.delete("1.0", f"{lineas - 1000 + 1}.0")
                if estaba_abajo:
                    self.consola_box.see("end")
                self.consola_box.configure(state="disabled")

        try:
            if self.winfo_exists():
                self.after(100, self._procesar_cola_consola)
        except (TclError, RuntimeError):
            pass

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

        sv_sel = self.combo_servers.get() if hasattr(self, "combo_servers") else ""
        es_crossplay = (
            bool(self._obtener_info_sv(sv_sel).get("crossplay", False))
            if sv_sel and sv_sel != "(ninguno)"
            else False
        )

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

            cmd_wl = (
                f"whitelist add {nombre[1:]}"
                if (es_crossplay and nombre.startswith(".") and len(nombre) > 1)
                else f"whitelist add {nombre}"
            )
            ctk.CTkButton(
                fila_btns,
                text="WL+ (Whitelist)",
                height=22,
                font=ctk.CTkFont(size=10),
                fg_color="#0891b2",
                command=lambda c=cmd_wl: self.runner.enviar_comando(c),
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
        self.version_elegida.trace_add("write", self._al_cambiar_compat_inputs)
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
            command=self._al_cambiar_compat_inputs,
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

        self.lbl_aviso_crossplay = ctk.CTkLabel(
            form,
            text="",
            wraplength=460,
            justify="left",
            text_color="#f59e0b",
        )
        self.lbl_aviso_crossplay.grid(row=8, column=0, columnspan=2, sticky="w", padx=15, pady=(0, 4))

        self.btn_recomendar_crossplay = ctk.CTkButton(
            form,
            text="Usar recomendada para Crossplay",
            height=28,
            command=self._aplicar_recomendada_crossplay,
        )
        # Se muestra solo cuando hace falta con .grid()

        self.lbl_aviso_compat = ctk.CTkLabel(
            form,
            text="",
            text_color="#d97706",  # ámbar
            font=ctk.CTkFont(family="Segoe UI", size=12),
            wraplength=500,
            justify="left",
            anchor="w",
        )
        self.lbl_aviso_compat.grid(row=10, column=0, columnspan=2, sticky="w", padx=15, pady=(2, 6))

        fila_mundo = ctk.CTkFrame(form, fg_color="transparent")
        fila_mundo.grid(row=11, column=0, columnspan=2, sticky="ew", padx=15, pady=(6, 4))

        ctk.CTkButton(
            fila_mundo,
            text="Cargar mundo (.zip/carpeta)",
            width=190,
            height=28,
            fg_color="#333333",
            hover_color="#3d3d3d",
            command=self._seleccionar_mundo,
        ).pack(side="left", padx=(0, 8))

        self.lbl_mundo_sel = ctk.CTkLabel(
            fila_mundo, text="Mundo nuevo por defecto", text_color="#9ca3af"
        )
        self.lbl_mundo_sel.pack(side="left", fill="x", expand=True)

        # --- Cargar mods + Verificar compatibilidad ---
        fila_mods = ctk.CTkFrame(form, fg_color="transparent")
        fila_mods.grid(row=12, column=0, columnspan=2, sticky="ew", padx=15, pady=(4, 6))

        self.btn_cargar_mods = ctk.CTkButton(
            fila_mods,
            text="Agregar mods (.jar)",
            width=150,
            height=28,
            fg_color="#333333",
            hover_color="#3d3d3d",
            command=self._seleccionar_mods,
        )
        self.btn_cargar_mods.pack(side="left", padx=(0, 8))

        self.btn_verificar_mods = ctk.CTkButton(
            fila_mods,
            text="Verificar mods",
            width=120,
            height=28,
            fg_color="#1f6aa5",
            hover_color="#2578b8",
            command=self._verificar_mods_ui,
        )
        self.btn_verificar_mods.pack(side="left", padx=(0, 8))

        self.lbl_mods_sel = ctk.CTkLabel(
            fila_mods, text="0 mods", text_color="#9ca3af"
        )
        self.lbl_mods_sel.pack(side="left")

        self.btn_crear = ctk.CTkButton(form, text="Crear Servidor", width=220, height=38, command=self._iniciar_creacion)
        self.btn_crear.grid(row=13, column=0, columnspan=2, pady=(12, 16))

        self.progress = ctk.CTkProgressBar(f, width=540)
        self.progress.set(0)
        self.progress.pack(pady=(4, 6))

        self.log_box = ctk.CTkTextbox(f, width=540, height=90)
        self.log_box.pack(pady=(0, 8))
        self.log("Listo para crear servidores.")
        self._actualizar_aviso_compat()

    def _al_cambiar_compat_inputs(self, *_):
        self._actualizar_aviso_compat()
        if hasattr(self, "var_crossplay") and self.var_crossplay.get():
            self._actualizar_aviso_crossplay()

    def _actualizar_aviso_compat(self, *_):
        version = self.version_elegida.get().strip()
        motor = self.combo_motor.get().split()[0].strip().lower()
        crossplay = bool(self.var_crossplay.get())

        avisos = []
        major = int(version.split(".")[0]) if version.split(".")[0].isdigit() else 0

        if major >= 26:
            avisos.append("• Esta versión usa Java 25 (se instalará si no lo tenés).")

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
        self._actualizar_aviso_crossplay()

    def _validar_nombre_sv(self, nombre: str) -> bool:
        reservados = (
            {"CON", "PRN", "AUX", "NUL"}
            | {f"COM{i}" for i in range(1, 10)}
            | {f"LPT{i}" for i in range(1, 10)}
        )
        return bool(
            nombre
            and not re.search(r'[<>:"/\\|?*\x00-\x1f&^%()]', nombre)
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

        carpeta_sv = SERVERS_DIR / nombre
        if carpeta_sv.exists():
            info_path = carpeta_sv / "server_info.json"
            if not info_path.exists():
                reemplazar = messagebox.askyesno(
                    "Carpeta incompleta",
                    f"Existe una carpeta '{nombre}' sin completar (sin server_info.json).\n"
                    "¿Querés borrarla y crear el servidor de nuevo?",
                )
                if reemplazar:
                    try:
                        shutil.rmtree(carpeta_sv)
                    except Exception as e:
                        messagebox.showerror("Error", f"No se pudo limpiar la carpeta:\n{e}")
                        return
                else:
                    return
            else:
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
        ram = self.combo_ram.get()
        usar_playit = self.var_playit.get()
        premium = self.var_premium.get()
        esenciales = self.var_esenciales.get()
        usar_crossplay = self.var_crossplay.get()
        mundo_sel = self._ruta_mundo_cargar
        mods_sel = list(self._mods_cargar)

        self.btn_crear.configure(state="disabled", text="Verificando Java...")

        def _preparar_java():
            req_java = java_requerido(version)
            tiene_java = bool(buscar_java_instalado(req_java))

            def _continuar():
                instalar_si_falta = False
                if not tiene_java:
                    instalar_si_falta = messagebox.askyesno(
                        f"Falta Java {req_java}",
                        f"No se encontró Java {req_java} instalado en el sistema.\n"
                        f"¿Querés descargarlo e instalarlo automáticamente con winget?",
                    )
                self.btn_crear.configure(state="disabled", text="Creando...")
                threading.Thread(
                    target=self._crear_servidor_worker,
                    args=(
                        nombre,
                        version,
                        motor,
                        ram,
                        usar_playit,
                        premium,
                        esenciales,
                        usar_crossplay,
                        instalar_si_falta,
                        mundo_sel,
                        mods_sel,
                    ),
                    daemon=True,
                ).start()

            self._safe_after(_continuar)

        threading.Thread(target=_preparar_java, daemon=True).start()

    def _actualizar_progreso(self, valor: float):
        self._safe_after(lambda v=valor: self.progress.set(v))

    def _generar_bat(self, carpeta_sv: Path, info: dict, on_log=None, instalar_si_falta: bool = False):
        emit = on_log if on_log else (lambda msg: None)
        nombre = info.get("nombre", carpeta_sv.name)
        version = info.get("version", "")
        ram = info.get("ram", "2G")
        usar_playit = bool(info.get("playit", False))

        req_java = java_requerido(version)
        ruta_java = buscar_java_instalado(req_java)
        if not ruta_java and instalar_si_falta:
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

    def _extraer_zip_seguro(self, ruta_zip: Path, destino: Path):
        destino_res = destino.resolve()
        with zipfile.ZipFile(ruta_zip, "r") as zf:
            for miembro in zf.infolist():
                target = (destino_res / miembro.filename).resolve()
                if not target.is_relative_to(destino_res):
                    raise ValueError(f"Ruta insegura en el archivo .zip: {miembro.filename}")
            zf.extractall(destino_res)

    def _crear_servidor_worker(
        self,
        nombre,
        version,
        motor,
        ram,
        usar_playit,
        premium,
        esenciales,
        usar_crossplay=False,
        instalar_si_falta=False,
        mundo_sel: Path | None = None,
        mods_sel: list[Path] | tuple[Path, ...] = (),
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

            if mundo_sel and mundo_sel.exists():
                destino_world = carpeta_sv / "world"
                log_safe(f"[+] Importando mundo '{mundo_sel.name}'...")
                if mundo_sel.is_dir():
                    shutil.copytree(mundo_sel, destino_world, dirs_exist_ok=True)
                elif mundo_sel.suffix.lower() == ".zip":
                    tmp_world = carpeta_sv / "_tmp_world"
                    if tmp_world.exists():
                        shutil.rmtree(tmp_world)
                    self._extraer_zip_seguro(mundo_sel, tmp_world)
                    level_dat = next(tmp_world.rglob("level.dat"), None)
                    if level_dat:
                        raiz_mundo = level_dat.parent
                        shutil.copytree(raiz_mundo, destino_world, dirs_exist_ok=True)
                        for dim, dst_dim in (("nether", "world_nether"), ("the_end", "world_the_end")):
                            extra = next(
                                (
                                    p for p in (
                                        raiz_mundo.parent / f"{raiz_mundo.name}_{dim}",
                                        raiz_mundo.parent / f"world_{dim}",
                                    )
                                    if p.is_dir()
                                ),
                                None,
                            )
                            if extra:
                                shutil.copytree(extra, carpeta_sv / dst_dim, dirs_exist_ok=True)
                        log_safe("[✓] Mundo importado correctamente.")
                    else:
                        log_safe("[!] El .zip no contiene 'level.dat'. Se creará un mundo nuevo.")
                    shutil.rmtree(tmp_world, ignore_errors=True)

            if mods_sel:
                if motor in ("fabric", "forge"):
                    mods_dir = carpeta_sv / "mods"
                    mods_dir.mkdir(exist_ok=True)
                    copiados = 0
                    for jar in mods_sel:
                        if jar.exists():
                            shutil.copy2(jar, mods_dir / jar.name)
                            copiados += 1
                    log_safe(f"[✓] {copiados} mods copiados a mods/.")
                else:
                    log_safe(f"[!] Mods omitidos: '{motor}' no usa carpeta mods/.")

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

            self._generar_bat(carpeta_sv, info, on_log=log_safe, instalar_si_falta=instalar_si_falta)

            log_safe(f"[✓] ¡Servidor '{nombre}' listo!")
            if crossplay_activo:
                log_safe(
                    "[!] Crossplay (Bedrock): creá un túnel UDP en playit.gg (puerto 19132) "
                    "apuntando a 127.0.0.1:19132. Tras el primer arranque, verificá "
                    "'auth-type: floodgate' en plugins/Geyser-Spigot/config.yml si hace falta."
                )

            def _limpiar_seleccion_exitosa():
                self._ruta_mundo_cargar = None
                self._mods_cargar = []
                self.lbl_mundo_sel.configure(text="Mundo nuevo por defecto", text_color="#9ca3af")
                self.lbl_mods_sel.configure(text="0 mods", text_color="#9ca3af")
                self._refrescar_lista(seleccionar=nombre)

            self._safe_after(_limpiar_seleccion_exitosa)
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
            command=self._accion_apagar_o_forzar,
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

        self.seg_filtro_consola = ctk.CTkSegmentedButton(
            header_consola,
            values=["Todo", "Chat", "WARN/ERR"],
            height=24,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            command=self._cambiar_filtro_consola,
        )
        self.seg_filtro_consola.set("Todo")
        self.seg_filtro_consola.pack(side="right", padx=(0, 8))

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
        self.entry_cmd.bind("<Up>", lambda e: self._navegar_historial(-1))
        self.entry_cmd.bind("<Down>", lambda e: self._navegar_historial(1))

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

    def _cancelar_timer_forzar(self):
        if self._timer_forzar_id is not None:
            try:
                self.after_cancel(self._timer_forzar_id)
            except (TclError, RuntimeError):
                pass
            self._timer_forzar_id = None
        self._modo_forzar_cierre = False

    def _habilitar_forzar_cierre(self):
        self._timer_forzar_id = None
        if self.runner.esta_corriendo() and not self._cerrando:
            self._modo_forzar_cierre = True
            self.btn_apagar.configure(text="⚠ Forzar")

    def _accion_apagar_o_forzar(self):
        if not self._modo_forzar_cierre:
            self.runner.detener()
            self._cancelar_timer_forzar()
            try:
                if self.winfo_exists():
                    self._timer_forzar_id = self.after(30000, self._habilitar_forzar_cierre)
            except (TclError, RuntimeError):
                pass
            return

        if messagebox.askyesno(
            "Forzar cierre",
            "El servidor no respondió tras 30 segundos.\n"
            "¿Querés forzar el cierre del proceso? (Podrían perderse cambios recientes del mundo)",
            icon="warning",
        ):
            self._cancelar_timer_forzar()
            self.btn_apagar.configure(state="disabled", text="■ Apagar", fg_color="gray30")
            threading.Thread(target=self.runner.forzar_cierre, daemon=True).start()

    def _actualizar_estado_sv(self, estado: str):
        if estado == "starting":
            self.lbl_estado.configure(text="● Iniciando...", text_color="#eab308")
            self.btn_iniciar.configure(state="disabled", fg_color="gray30")
            self.btn_reiniciar.configure(state="normal", fg_color="#d97706")
            self.btn_apagar.configure(
                state="normal",
                text="⚠ Forzar" if self._modo_forzar_cierre else "■ Apagar",
                fg_color="#dc2626",
            )
            self.combo_servers.configure(state="disabled")
        elif estado == "online":
            self.lbl_estado.configure(text="● En línea", text_color="#22c55e")
            self.btn_iniciar.configure(state="disabled", fg_color="gray30")
            self.btn_reiniciar.configure(state="normal", fg_color="#d97706")
            self.btn_apagar.configure(
                state="normal",
                text="⚠ Forzar" if self._modo_forzar_cierre else "■ Apagar",
                fg_color="#dc2626",
            )
            self.combo_servers.configure(state="disabled")
        else:
            self._cancelar_timer_forzar()
            self.lbl_estado.configure(text="● Apagado", text_color="#ef4444")
            self.btn_iniciar.configure(state="normal", fg_color="#16a34a")
            self.btn_reiniciar.configure(state="disabled", fg_color="gray30")
            self.btn_apagar.configure(state="disabled", text="■ Apagar", fg_color="gray30")
            self.combo_servers.configure(state="normal")

    def _navegar_historial(self, delta: int):
        if not self._historial_cmd:
            return "break"
        nuevo_idx = max(0, min(len(self._historial_cmd), self._historial_idx + delta))
        self._historial_idx = nuevo_idx
        self.entry_cmd.delete(0, "end")
        if nuevo_idx < len(self._historial_cmd):
            self.entry_cmd.insert(0, self._historial_cmd[nuevo_idx])
        return "break"

    def _enviar_cmd_desde_input(self):
        cmd = self.entry_cmd.get().strip()
        if cmd:
            if not self._historial_cmd or self._historial_cmd[-1] != cmd:
                self._historial_cmd.append(cmd)
            self._historial_idx = len(self._historial_cmd)
            self.runner.enviar_comando(cmd)
            self.entry_cmd.delete(0, "end")

    def _limpiar_consola(self):
        while not self._cola_consola.empty():
            try:
                self._cola_consola.get_nowait()
            except queue.Empty:
                break
        self._consola_buffer.clear()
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

    def _servidor_activo_en_bot(self, nombre: str) -> bool:
        if not self.bot_proc or self.bot_proc.poll() is not None:
            return False
        if not BOT_RUNTIME_PATH.exists():
            return False
        try:
            datos = json.loads(BOT_RUNTIME_PATH.read_text(encoding="utf-8"))
            return nombre in (datos.get("activos") or [])
        except Exception:
            return False

    def _lanzar_sv(self):
        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            return
        if self._backup_en_curso:
            messagebox.showwarning("Backup en curso", "Esperá a que termine el backup antes de iniciar.")
            return
        if self._servidor_activo_en_bot(nombre):
            messagebox.showwarning(
                "Servidor encendido en Discord",
                f"El servidor '{nombre}' ya está corriendo desde el bot de Discord.\n"
                "Detenelo desde Discord (o apagá el bot) antes de iniciarlo aquí.",
            )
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
            "server_port": "25565",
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
                elif l.startswith("server-port="):
                    puerto_val = l.split("=", 1)[1].strip()
                    if puerto_val.isdigit():
                        info["server_port"] = puerto_val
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
        if self._backup_en_curso:
            messagebox.showinfo("Backup en curso", "Ya se está creando un backup. Esperá un momento.")
            return
        if self.runner.esta_corriendo() or self._servidor_activo_en_bot(nombre):
            messagebox.showwarning(
                "Servidor encendido",
                "Apagá el servidor primero para hacer un backup seguro del mundo.",
            )
            return

        self._backup_en_curso = True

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
            finally:
                def _fin():
                    self._backup_en_curso = False
                self._safe_after(_fin)

        threading.Thread(target=_worker, daemon=True).start()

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
            return

        info = self._obtener_info_sv(nombre)
        motor_txt = (info.get("motor") or "?").capitalize()
        chips = [
            info["version"],
            motor_txt,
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
        puerto_java = info.get("server_port") or "25565"
        ip_mostrar = info["direccion"] or f"{self._obtener_ip_local()}:{puerto_java}"
        etiqueta_java = "Java · Público" if info["direccion"] else "Java · LAN"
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
            bedrock_addr = f"{ip_bedrock}:{puerto_bedrock}"
            self._crear_pildora_ip(self.fila_ips, etiqueta_bd, bedrock_addr).pack(
                side="left", padx=(0, 8)
            )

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

        motor_str = info.get("motor") or "?"
        resumen = (
            f"Versión: {info['version']}   |   Motor: {motor_str.capitalize()}\n"
            f"RAM: {info['ram']}   |   Modo: {info['online_mode']}"
        )
        ctk.CTkLabel(ventana, text=resumen, text_color="gray80").pack(pady=(0, 10))

        # Lista de mods o plugins
        es_vanilla = motor_str.lower() == "vanilla"
        es_plugins = motor_str.lower() in ("paper", "spigot") or (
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

        fila_acciones_det = ctk.CTkFrame(ventana, fg_color="transparent")
        fila_acciones_det.pack(pady=(0, 14))

        ctk.CTkButton(
            fila_acciones_det,
            text="Abrir carpeta del servidor",
            command=lambda n=nombre: self._abrir_carpeta_sv(n),
        ).pack(side="left", padx=4)

        if motor_str.lower() == "paper":
            sv_encendido = self.runner.esta_corriendo() or self._servidor_activo_en_bot(nombre)

            def _actualizar_paper():
                if self.runner.esta_corriendo() or self._servidor_activo_en_bot(nombre):
                    messagebox.showwarning(
                        "Servidor encendido",
                        "Apagá el servidor antes de actualizar Paper.",
                        parent=ventana,
                    )
                    return
                if info["version"] == "?":
                    messagebox.showwarning(
                        "Versión desconocida",
                        "No se pudo determinar la versión de Minecraft de este servidor.",
                        parent=ventana,
                    )
                    return
                if not messagebox.askyesno(
                    "Actualizar Paper",
                    f"¿Descargar la última build de Paper para {info['version']} y reemplazar server.jar?",
                    parent=ventana,
                ):
                    return

                btn_act_paper.configure(state="disabled", text="Actualizando...")

                def _worker():
                    self._safe_after(
                        lambda: self.log_consola(
                            f"[+] Actualizando Paper {info['version']} para '{nombre}'..."
                        )
                    )
                    try:
                        descargar_paper(info["version"], SERVERS_DIR / nombre / "server.jar")
                        self._safe_after(
                            lambda: self.log_consola(
                                f"[✓] Paper actualizado a la última build ({info['version']})."
                            )
                        )
                        self._safe_after(
                            lambda: messagebox.showinfo(
                                "Paper actualizado",
                                f"Se descargó la última build de Paper {info['version']}.",
                                parent=ventana,
                            )
                            if ventana.winfo_exists()
                            else None
                        )
                    except Exception as e:
                        self._safe_after(
                            lambda err=e: self.log_consola(f"[X] Error actualizando Paper: {err}")
                        )
                        self._safe_after(
                            lambda err=e: messagebox.showerror(
                                "Error al actualizar", str(err), parent=ventana
                            )
                            if ventana.winfo_exists()
                            else None
                        )
                    finally:
                        self._safe_after(
                            lambda: btn_act_paper.configure(
                                state="disabled"
                                if (self.runner.esta_corriendo() or self._servidor_activo_en_bot(nombre))
                                else "normal",
                                text="Actualizar Paper",
                            )
                            if ventana.winfo_exists()
                            else None
                        )

                threading.Thread(target=_worker, daemon=True).start()

            btn_act_paper = ctk.CTkButton(
                fila_acciones_det,
                text="Actualizar Paper",
                state="disabled" if sv_encendido else "normal",
                command=_actualizar_paper,
            )
            btn_act_paper.pack(side="left", padx=4)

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
        if self.runner.esta_corriendo() or self._servidor_activo_en_bot(nombre):
            messagebox.showwarning(
                "Servidor encendido",
                "Apagá el servidor antes de renombrarlo, editarlo o eliminarlo.",
            )
            return
        if self._backup_en_curso:
            messagebox.showwarning("Backup en curso", "Esperá a que termine el backup antes de editar.")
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
            if self.runner.esta_corriendo() or self._servidor_activo_en_bot(estado["nombre"]):
                messagebox.showwarning(
                    "Servidor encendido",
                    "Apagá el servidor antes de realizar esta acción.",
                    parent=ventana,
                )
                return False
            if self._backup_en_curso:
                messagebox.showwarning(
                    "Backup en curso",
                    "Esperá a que termine el backup antes de realizar esta acción.",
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
    def _cerrar_bot_bloqueante(self):
        proc = self.bot_proc
        if not proc or proc.poll() is not None:
            self.bot_proc = None
            return
        self._bot_cerrando_manual = True
        try:
            if proc.stdin:
                proc.stdin.write("SHUTDOWN\n")
                proc.stdin.flush()
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        except Exception:
            pass
        self.bot_proc = None

    def _vigilar_bot(self, proc: subprocess.Popen):
        ultimas_lineas = []
        try:
            if proc.stdout:
                for linea in proc.stdout:
                    txt = linea.rstrip()
                    if txt:
                        ultimas_lineas.append(txt)
                        if len(ultimas_lineas) > 5:
                            ultimas_lineas.pop(0)
                        self._safe_after(lambda m=txt: self.log_consola(f"[Bot] {m}"))
            rc = proc.wait()
        except Exception:
            rc = proc.poll()
        finally:
            for s in (proc.stdout, proc.stdin):
                if s:
                    try:
                        s.close()
                    except Exception:
                        pass

        def _al_finalizar():
            manual = self._bot_cerrando_manual
            self._bot_cerrando_manual = False
            if self.bot_proc is proc:
                self.bot_proc = None
            self.btn_discord_bot.configure(state="normal", text="Bot Discord: OFF", fg_color="#3a3f4b")
            if not manual and rc not in (0, None):
                detalle = "\n".join(ultimas_lineas) or f"Código de salida: {rc}"
                messagebox.showerror("Bot de Discord detenido", f"El bot se cerró con un error:\n\n{detalle}")

        self._safe_after(_al_finalizar)

    def _toggle_discord_bot(self):
        if self.bot_proc and self.bot_proc.poll() is None:
            self.btn_discord_bot.configure(state="disabled", text="Cerrando bot...")
            threading.Thread(target=self._cerrar_bot_bloqueante, daemon=True).start()
        else:
            self._bot_cerrando_manual = False
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discord_bot.py")
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                proc = subprocess.Popen(
                    [sys.executable, script],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=flags,
                )
            except Exception as e:
                messagebox.showerror("Error al iniciar bot", str(e))
                return
            self.bot_proc = proc
            self.btn_discord_bot.configure(text="Bot Discord: ON", fg_color="#2e7d32")
            threading.Thread(target=self._vigilar_bot, args=(proc,), daemon=True).start()

    def _actualizar_aviso_crossplay(self):
        if not self.var_crossplay.get():
            self.lbl_aviso_crossplay.configure(text="")
            self.btn_recomendar_crossplay.grid_remove()
            return

        if self._info_geyser is None:
            self.lbl_aviso_crossplay.configure(
                text="Consultando compatibilidad con GeyserMC...",
                text_color="#9ca3af",
            )
            if not self._consultando_geyser:
                self._consultando_geyser = True

                def _fetch():
                    info = obtener_mejor_version_crossplay()

                    def _aplicar():
                        self._info_geyser = info
                        self._consultando_geyser = False
                        self._actualizar_aviso_crossplay()

                    self._safe_after(_aplicar)

                threading.Thread(target=_fetch, daemon=True).start()
            return

        motor = self.combo_motor.get().split()[0] if hasattr(self, "combo_motor") else "paper"
        ver = self.version_elegida.get() if hasattr(self, "version_elegida") else ""
        diag = verificar_compatibilidad_crossplay(motor, ver, self._info_geyser)

        colores = {"ok": "#22c55e", "info": "#38bdf8", "warning": "#f59e0b"}
        self.lbl_aviso_crossplay.configure(
            text=diag["mensaje"],
            text_color=colores.get(diag["nivel"], "#f59e0b"),
        )
        if diag["nivel"] != "ok" and diag["version_recomendada"]:
            self.btn_recomendar_crossplay.grid(
                row=9, column=0, columnspan=2, sticky="w", padx=15, pady=(0, 6)
            )
        else:
            self.btn_recomendar_crossplay.grid_remove()

    def _aplicar_recomendada_crossplay(self):
        if not self._info_geyser or not self._info_geyser.get("version_soportada"):
            self._info_geyser = obtener_mejor_version_crossplay()

        ver_rec = self._info_geyser.get("version_soportada")
        if not ver_rec:
            self.lbl_aviso_crossplay.configure(
                text="⚠ No se pudo obtener la versión recomendada. Revisá tu conexión.",
                text_color="#f59e0b",
            )
            return

        if hasattr(self, "combo_motor"):
            self.combo_motor.set("paper")
        self.version_elegida.set(ver_rec)
        self._actualizar_aviso_crossplay()

    def _seleccionar_mundo(self):
        eleccion = messagebox.askyesnocancel(
            "Importar mundo",
            "¿Querés importar el mundo desde un archivo .zip?\n\n"
            "• Sí: elegir archivo .zip\n"
            "• No: elegir carpeta del mundo (con level.dat)\n"
            "• Cancelar: volver a mundo nuevo por defecto",
        )
        if eleccion is None:
            self._ruta_mundo_cargar = None
            self.lbl_mundo_sel.configure(text="Mundo nuevo por defecto", text_color="#9ca3af")
            return

        if eleccion:
            ruta = filedialog.askopenfilename(
                title="Elegir mundo (.zip)",
                filetypes=[("Archivo ZIP", "*.zip")],
            )
            if not ruta:
                return
            ruta_p = Path(ruta)
            if not zipfile.is_zipfile(ruta_p):
                messagebox.showwarning("Archivo inválido", "El archivo seleccionado no es un .zip válido.")
                return
            try:
                with zipfile.ZipFile(ruta_p, "r") as zf:
                    nombres = zf.namelist()
                    for m in nombres:
                        p_m = Path(m)
                        if p_m.is_absolute() or ".." in p_m.parts:
                            messagebox.showwarning(
                                "ZIP inseguro",
                                "El archivo .zip contiene rutas no permitidas.",
                            )
                            return
                    if not any(Path(m).name == "level.dat" for m in nombres):
                        messagebox.showwarning(
                            "Mundo inválido",
                            "El archivo .zip no contiene ningún 'level.dat'.",
                        )
                        return
            except Exception as e:
                messagebox.showwarning("Error al leer .zip", str(e))
                return
            self._ruta_mundo_cargar = ruta_p
        else:
            carpeta = filedialog.askdirectory(title="Elegir carpeta del mundo (con level.dat)")
            if not carpeta:
                return
            ruta_p = Path(carpeta)
            if not (ruta_p / "level.dat").exists():
                messagebox.showwarning(
                    "Carpeta inválida", "La carpeta elegida no contiene 'level.dat'."
                )
                return
            self._ruta_mundo_cargar = ruta_p

        self.lbl_mundo_sel.configure(
            text=f"Mundo: {self._ruta_mundo_cargar.name}", text_color="#22c55e"
        )

    def _seleccionar_mods(self):
        archivos = filedialog.askopenfilenames(
            title="Seleccionar mods (.jar)",
            filetypes=[("Mods Java", "*.jar")],
        )
        if not archivos:
            return
        self._mods_cargar = [Path(a) for a in archivos]
        self.lbl_mods_sel.configure(
            text=f"{len(self._mods_cargar)} mods", text_color="#22c55e"
        )

    def _verificar_mods_ui(self):
        if not self._mods_cargar:
            messagebox.showinfo("Sin mods", "Primero agregá uno o más archivos .jar.")
            return
        motor = self.combo_motor.get().split()[0].lower()
        version = self.version_elegida.get().strip()
        if motor not in ("fabric", "forge", "neoforge"):
            messagebox.showinfo(
                "Motor no compatible",
                f"La verificación de mods aplica a Fabric/Forge (motor actual: {motor}).",
            )
            return

        mods_snapshot = list(self._mods_cargar)
        self.log(f"[+] Verificando {len(mods_snapshot)} mods para {motor} {version}...")

        def _worker():
            problemas = analizar_mods(mods_snapshot, version, motor)
            def _mostrar():
                if not problemas:
                    self.log("[✓] Todos los mods son compatibles entre sí y con la versión.")
                    messagebox.showinfo(
                        "Sin conflictos",
                        f"Los {len(mods_snapshot)} mods pasaron la verificación para {motor} {version}.",
                    )
                    return
                for p in problemas:
                    prefijo = "[X]" if p["nivel"] == "error" else "[!]"
                    self.log(f"{prefijo} {p['mensaje']}")
                messagebox.showwarning(
                    f"{len(problemas)} problema(s) detectado(s)",
                    "Revisá el registro de abajo para ver las incompatibilidades y recomendaciones de Modrinth.",
                )
            self._safe_after(_mostrar)

        threading.Thread(target=_worker, daemon=True).start()

if __name__ == "__main__":
    app = MCServerGUI()
    app.mainloop()