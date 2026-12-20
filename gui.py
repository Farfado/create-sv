import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
import customtkinter as ctk
from tkinter import TclError, messagebox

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

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class MCServerGUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("MC Server Creator")
        self.geometry("880x620")
        self.minsize(820, 560)

        self._cerrando = False

        self.runner = ServerRunner(
            on_log=lambda msg: self._safe_after(lambda m=msg: self.log_consola(m)),
            on_state_change=lambda activo: self._safe_after(lambda a=activo: self._actualizar_estado_sv(a)),
            on_players_change=lambda lista: self._safe_after(lambda l=lista: self._renderizar_jugadores(l)),
        )

        titulo = ctk.CTkLabel(
            self, text="MC Server Creator", font=ctk.CTkFont(size=22, weight="bold")
        )
        titulo.pack(pady=(12, 6))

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
                self.btn_iniciar.configure(state="disabled")
                self.btn_reiniciar.configure(state="disabled")
                self.btn_apagar.configure(state="disabled")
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
                    self._safe_after(self.destroy)

                threading.Thread(target=_esperar_y_cerrar, daemon=True).start()
                return
            if not messagebox.askyesno(
                "Confirmar salida",
                "Si salís sin detenerlo, el proceso de Java quedará corriendo en segundo plano.\n¿Salir igualmente?",
            ):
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

    def log_consola(self, texto: str):
        self.consola_box.configure(state="normal")
        self.consola_box.insert("end", texto + "\n")
        lineas = int(self.consola_box.index("end-1c").split(".")[0])
        if lineas > 1000:
            self.consola_box.delete("1.0", f"{lineas - 1000 + 1}.0")
        self.consola_box.see("end")
        self.consola_box.configure(state="disabled")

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
        self.lbl_jugadores.configure(text=f"Jugadores ({len(jugadores)})")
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
        self.combo_motor = ctk.CTkOptionMenu(form, values=["paper", "fabric", "vanilla", "forge"], width=260)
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
            form, text="Habilitar Crossplay (Bedrock + Java con Geyser/Floodgate)", variable=self.var_crossplay
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=15, pady=6)

        self.btn_crear = ctk.CTkButton(form, text="Crear Servidor", width=220, height=38, command=self._iniciar_creacion)
        self.btn_crear.grid(row=8, column=0, columnspan=2, pady=12)

        self.progress = ctk.CTkProgressBar(f, width=540)
        self.progress.set(0)
        self.progress.pack(pady=(4, 6))

        self.log_box = ctk.CTkTextbox(f, width=540, height=90)
        self.log_box.pack(pady=(0, 8))
        self.log("Listo para crear servidores.")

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

        self.btn_crear.configure(state="disabled", text="Creando...")
        threading.Thread(
            target=self._crear_servidor_worker,
            args=(
                nombre,
                version,
                self.combo_motor.get(),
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

    def _crear_servidor_worker(
        self, nombre, version, motor, ram, usar_playit, premium, esenciales, usar_crossplay=False
    ):
        def log_safe(msg: str):
            self._safe_after(lambda m=msg: self.log(m))

        try:
            carpeta_sv = Path("servers") / nombre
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
                    instalar_crossplay("paper", carpeta_sv, on_log=log_safe)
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

            req_java = java_requerido(version)
            ruta_java = buscar_java_instalado(req_java)
            if ruta_java:
                log_safe(f"[✓] Java {req_java} detectado.")
                comando_java = f'"{ruta_java}"' if ruta_java != "java" else "java"
            else:
                log_safe(f"[!] No se encontró Java {req_java}. Se usará 'java' por defecto.")
                comando_java = "java"

            lineas_bat = ["@echo off", f"title Servidor MC - {nombre}"]
            if usar_playit:
                ruta_playit = Path("playit.exe").resolve()
                if not ruta_playit.exists():
                    log_safe(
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
            lineas_bat.append("pause")
            (carpeta_sv / "iniciar.bat").write_text("\n".join(lineas_bat), encoding="utf-8")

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

            log_safe(f"[✓] ¡Servidor '{nombre}' listo!")
            if crossplay_activo:
                log_safe(
                    "[!] Crossplay (Bedrock): creá un túnel UDP en playit.gg (puerto 19132) "
                    "apuntando a 127.0.0.1:19132. Tras el primer arranque, verificá "
                    "'auth-type: floodgate' en plugins/Geyser-Spigot/config.yml si hace falta."
                )
            self._safe_after(self._refrescar_lista)
        except Exception as e:
            self._actualizar_progreso(0.0)
            log_safe(f"[X] Error: {e}")
        finally:
            self._safe_after(lambda: self.btn_crear.configure(state="normal", text="Crear Servidor"))

    # ---------------- TAB GESTIÓN (CONSOLA EN VIVO) ----------------
    def _construir_tab_gestion(self):
        f = self.tab_gestion

        # Barra superior
        top = ctk.CTkFrame(f)
        top.pack(fill="x", padx=8, pady=(6, 8))

        self.combo_servers = ctk.CTkOptionMenu(
            top,
            values=["(ninguno)"],
            width=180,
            command=lambda _: self._actualizar_info_sv(),
        )
        self.combo_servers.pack(side="left", padx=(10, 6), pady=8)

        self.lbl_estado = ctk.CTkLabel(
            top, text="● Apagado", text_color="#ef4444", font=ctk.CTkFont(weight="bold")
        )
        self.lbl_estado.pack(side="left", padx=8)

        self.btn_iniciar = ctk.CTkButton(
            top, text="▶ Iniciar", width=85, fg_color="#16a34a", hover_color="#15803d", command=self._lanzar_sv
        )
        self.btn_iniciar.pack(side="left", padx=4)

        self.btn_reiniciar = ctk.CTkButton(
            top, text="↻ Reiniciar", width=90, fg_color="#d97706", hover_color="#b45309", state="disabled", command=self.runner.reiniciar
        )
        self.btn_reiniciar.pack(side="left", padx=4)

        self.btn_apagar = ctk.CTkButton(
            top, text="■ Apagar", width=85, fg_color="#dc2626", hover_color="#b91c1c", state="disabled", command=self.runner.detener
        )
        self.btn_apagar.pack(side="left", padx=4)

        ctk.CTkButton(
            top, text="↻ Lista", width=65, fg_color="gray35", command=self._refrescar_lista
        ).pack(side="right", padx=(4, 10))

        ctk.CTkButton(
            top, text="Premium / NP", width=100, fg_color="gray35", command=self._alternar_premium
        ).pack(side="right", padx=4)

        # Franja compacta de información del servidor seleccionado
        self.barra_info = ctk.CTkFrame(f, fg_color=("gray85", "gray17"))
        self.barra_info.pack(fill="x", padx=8, pady=(0, 8))

        self.lbl_info_sv = ctk.CTkLabel(
            self.barra_info,
            text="Seleccioná un servidor para ver sus detalles.",
            font=ctk.CTkFont(size=12),
            anchor="w",
        )
        self.lbl_info_sv.pack(side="left", padx=12, pady=6)

        ctk.CTkButton(
            self.barra_info,
            text="Ver detalles / Mods",
            width=135,
            height=26,
            font=ctk.CTkFont(size=11),
            command=self._abrir_detalles_sv,
        ).pack(side="right", padx=(4, 10), pady=5)

        ctk.CTkButton(
            self.barra_info,
            text="Abrir carpeta",
            width=100,
            height=26,
            font=ctk.CTkFont(size=11),
            fg_color="gray35",
            command=self._abrir_carpeta_sv,
        ).pack(side="right", padx=4, pady=5)

        ctk.CTkButton(
            self.barra_info,
            text="Editar",
            width=75,
            height=26,
            font=ctk.CTkFont(size=11),
            fg_color="gray35",
            command=self._abrir_editar_sv,
        ).pack(side="right", padx=4, pady=5)

        # Cuerpo en 2 columnas
        cuerpo = ctk.CTkFrame(f, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        cuerpo.grid_columnconfigure(0, weight=7)
        cuerpo.grid_columnconfigure(1, weight=3)
        cuerpo.grid_rowconfigure(0, weight=1)

        # Columna izquierda: consola en vivo
        col_consola = ctk.CTkFrame(cuerpo)
        col_consola.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.consola_box = ctk.CTkTextbox(
            col_consola, font=ctk.CTkFont(family="Consolas", size=12), state="disabled"
        )
        self.consola_box.pack(fill="both", expand=True, padx=8, pady=(8, 6))

        barra_cmd = ctk.CTkFrame(col_consola, fg_color="transparent")
        barra_cmd.pack(fill="x", padx=8, pady=(0, 8))

        self.entry_cmd = ctk.CTkEntry(barra_cmd, placeholder_text="Escribí un comando (ej. say Hola, op TuNombre)...")
        self.entry_cmd.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.entry_cmd.bind("<Return>", lambda e: self._enviar_cmd_desde_input())

        ctk.CTkButton(barra_cmd, text="Enviar", width=80, command=self._enviar_cmd_desde_input).pack(side="right")

        # Columna derecha: acciones rápidas
        col_acciones = ctk.CTkFrame(cuerpo)
        col_acciones.grid(row=0, column=1, sticky="nsew")

        ctk.CTkLabel(
            col_acciones, text="Acciones del mundo", font=ctk.CTkFont(size=14, weight="bold")
        ).pack(pady=(12, 8))

        acciones = [
            ("☀ Hacer de día", "time set day"),
            ("🌙 Hacer de noche", "time set night"),
            ("🌤 Clima despejado", "weather clear"),
            ("💾 Guardar mundo", "save-all"),
        ]
        for texto, cmd in acciones:
            ctk.CTkButton(
                col_acciones,
                text=texto,
                height=34,
                command=lambda c=cmd: self.runner.enviar_comando(c),
            ).pack(fill="x", padx=12, pady=4)

        ctk.CTkButton(
            col_acciones,
            text="Limpiar consola",
            height=28,
            fg_color="gray35",
            command=self._limpiar_consola,
        ).pack(fill="x", padx=12, pady=(16, 4))

        

        self.lbl_jugadores = ctk.CTkLabel(
            col_acciones, text="Jugadores (0)", font=ctk.CTkFont(size=14, weight="bold")
        )
        self.lbl_jugadores.pack(pady=(14, 4))

        self.frame_jugadores = ctk.CTkScrollableFrame(col_acciones, height=180)
        self.frame_jugadores.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self._renderizar_jugadores([])
        
        self._refrescar_lista()

    def _actualizar_estado_sv(self, activo: bool):
        if activo:
            self.lbl_estado.configure(text="● En línea", text_color="#22c55e")
            self.btn_iniciar.configure(state="disabled")
            self.btn_reiniciar.configure(state="normal")
            self.btn_apagar.configure(state="normal")
            self.combo_servers.configure(state="disabled")
        else:
            self.lbl_estado.configure(text="● Apagado", text_color="#ef4444")
            self.btn_iniciar.configure(state="normal")
            self.btn_reiniciar.configure(state="disabled")
            self.btn_apagar.configure(state="disabled")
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
        carpeta = Path("servers")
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
        self.runner.iniciar(Path("servers") / nombre)

    def _alternar_premium(self):
        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            return
        props_path = Path("servers") / nombre / "server.properties"
        if not props_path.exists():
            return
        lineas = props_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        nuevo = "false"
        encontrado = False
        for i, linea in enumerate(lineas):
            if linea.strip().startswith("online-mode="):
                actual = linea.split("=", 1)[1].strip().lower()
                nuevo = "false" if actual == "true" else "true"
                lineas[i] = f"online-mode={nuevo}"
                encontrado = True
                break
        if not encontrado:
            lineas.append(f"online-mode={nuevo}")
        props_path.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        estado = "Premium" if nuevo == "true" else "No Premium"
        self.log_consola(f"[✓] '{nombre}' cambiado a modo {estado} (online-mode={nuevo}).")
        self._actualizar_info_sv()
        if self.runner.esta_corriendo():
            messagebox.showinfo(
                "Reinicio requerido",
                "El servidor está encendido. Reinicialo para aplicar el cambio de modo Premium / No Premium.",
            )

    def _obtener_info_sv(self, nombre: str) -> dict:
        carpeta = Path("servers") / nombre
        info = {
            "nombre": nombre,
            "version": "?",
            "motor": "?",
            "ram": "?",
            "online_mode": "?",
            "crossplay": False,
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

        return info

    def _actualizar_info_sv(self):
        nombre = self.combo_servers.get()
        if nombre == "(ninguno)":
            self.lbl_info_sv.configure(text="No hay servidores creados.")
            return

        info = self._obtener_info_sv(nombre)
        motor_txt = info["motor"].capitalize()
        partes = [
            f"Versión: {info['version']}",
            f"Motor: {motor_txt}",
            f"RAM: {info['ram']}",
            f"Modo: {info['online_mode']}",
        ]
        if info["crossplay"]:
            partes.append("Crossplay: Sí")
        if info["mods"]:
            partes.append(f"Mods: {len(info['mods'])}")
        elif info["plugins"]:
            partes.append(f"Plugins: {len(info['plugins'])}")

        self.lbl_info_sv.configure(text="   |   ".join(partes))

    def _abrir_carpeta_sv(self, nombre: str | None = None):
        if nombre is None:
            nombre = self.combo_servers.get()
        if not nombre or nombre == "(ninguno)":
            return

        carpeta = (Path("servers") / nombre).resolve()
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
        es_plugins = info["motor"].lower() in ("paper", "spigot") or (
            len(info["plugins"]) > 0 and len(info["mods"]) == 0
        )
        titulo_lista = f"Plugins ({len(info['plugins'])})" if es_plugins else f"Mods ({len(info['mods'])})"
        items = info["plugins"] if es_plugins else info["mods"]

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

        carpeta = Path("servers") / nombre
        if not carpeta.exists():
            messagebox.showwarning("Error", f"No se encontró la carpeta del servidor '{nombre}'.")
            self._refrescar_lista()
            return

        info = self._obtener_info_sv(nombre)
        props_path = carpeta / "server.properties"
        props = self._leer_properties(props_path)

        ventana = ctk.CTkToplevel(self)
        ventana.title(f"Editar servidor - {nombre}")
        ventana.geometry("440x520")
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
            origen = Path("servers") / actual
            destino = Path("servers") / nuevo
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

            # Actualizar server_info.json si existe
            json_path = destino / "server_info.json"
            if json_path.exists():
                try:
                    datos = json.loads(json_path.read_text(encoding="utf-8"))
                    datos["nombre"] = nuevo
                    json_path.write_text(
                        json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
                except Exception:
                    pass

            # Actualizar title en iniciar.bat
            bat_path = destino / "iniciar.bat"
            if bat_path.exists():
                try:
                    lineas_bat = bat_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                    for idx, linea in enumerate(lineas_bat):
                        if linea.strip().lower().startswith("title servidor mc - "):
                            lineas_bat[idx] = f"title Servidor MC - {nuevo}"
                            break
                    bat_path.write_text("\n".join(lineas_bat), encoding="utf-8")
                except Exception:
                    pass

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

        var_prem = ctk.BooleanVar(value=props.get("online-mode", "false").lower() == "true")
        ctk.CTkCheckBox(
            sec_cfg, text="Solo usuarios Premium (online-mode=true)", variable=var_prem
        ).pack(anchor="w", padx=12, pady=(8, 10))

        def _guardar():
            if not _verificar_apagado():
                return
            actual = estado["nombre"]
            carp = Path("servers") / actual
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
            nuevo_online = "true" if var_prem.get() else "false"

            try:
                # 1. Actualizar server.properties
                self._actualizar_properties(
                    carp / "server.properties",
                    {
                        "motd": nuevo_motd,
                        "max-players": max_txt,
                        "difficulty": nueva_dif,
                        "online-mode": nuevo_online,
                    },
                )

                # 2. Actualizar -Xms / -Xmx en iniciar.bat
                bat_path = carp / "iniciar.bat"
                if bat_path.exists():
                    lineas_bat = bat_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                    for idx, linea in enumerate(lineas_bat):
                        l_low = linea.strip().lower()
                        if l_low.startswith(("rem ", "rem\t", "::", "echo ", "echo.")) or l_low in ("rem", "echo"):
                            continue
                        if "-jar" in linea and "server.jar" in linea:
                            linea = re.sub(r"-Xms\S+", f"-Xms{nueva_ram}", linea)
                            linea = re.sub(r"-Xmx\S+", f"-Xmx{nueva_ram}", linea)
                            lineas_bat[idx] = linea
                            break
                    bat_path.write_text("\n".join(lineas_bat), encoding="utf-8")

                # 3. Actualizar server_info.json si existe
                json_path = carp / "server_info.json"
                if json_path.exists():
                    try:
                        datos = json.loads(json_path.read_text(encoding="utf-8"))
                        datos["ram"] = nueva_ram
                        json_path.write_text(
                            json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8"
                        )
                    except Exception:
                        pass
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
            carp = Path("servers") / actual
            if not messagebox.askyesno(
                "Eliminar servidor",
                f"¿Seguro que querés eliminar '{actual}'?\n\nSe borrará toda la carpeta y el mundo para siempre. Esta acción es irreversible.",
                icon="warning",
                parent=ventana,
            ):
                return
            try:
                if carp.exists():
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


if __name__ == "__main__":
    app = MCServerGUI()
    app.mainloop()