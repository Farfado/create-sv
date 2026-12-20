import os
import re
import subprocess
import threading
from pathlib import Path

# Patrones estándar de logs de Minecraft (Vanilla, Paper, Fabric)
REGEX_JOIN = re.compile(r"INFO\]: ([\.\w]+) joined the game")
REGEX_LEFT = re.compile(r"INFO\]: ([\.\w]+) left the game")


def leer_comando_java_desde_bat(carpeta_sv: Path) -> list[str] | None:
    """Extrae el comando de Java (ruta, RAM y jar) desde iniciar.bat."""
    bat = carpeta_sv / "iniciar.bat"
    if not bat.exists():
        return None

    for linea in bat.read_text(encoding="utf-8", errors="ignore").splitlines():
        l = linea.strip()
        l_low = l.lower()
        if l_low.startswith(("rem ", "rem\t", "::", "echo ", "echo.")) or l_low in ("rem", "echo"):
            continue
        if "-jar" in l and "server.jar" in l:
            partes = re.findall(r'"[^"]*"|\S+', l)
            return [p.strip('"') for p in partes]
    return None


class ServerRunner:
    def __init__(self, on_log, on_state_change, on_players_change=None):
        self._lock = threading.Lock()
        self.proceso: subprocess.Popen | None = None
        self.carpeta_actual: Path | None = None
        self.reiniciar_pendiente = False
        self.jugadores_online: set[str] = set()
        self.on_log = on_log
        self.on_state_change = on_state_change
        self.on_players_change = on_players_change

    def _notificar_jugadores(self, snapshot: list[str] | None = None):
        if self.on_players_change:
            if snapshot is None:
                with self._lock:
                    snapshot = sorted(self.jugadores_online)
            self.on_players_change(snapshot)

    def esta_corriendo(self) -> bool:
        with self._lock:
            proc = self.proceso
        return proc is not None and proc.poll() is None

    def _iniciar_playit_si_aplica(self, carpeta_sv: Path):
        bat = carpeta_sv / "iniciar.bat"
        if not bat.exists():
            return
        contenido = bat.read_text(encoding="utf-8", errors="ignore")
        if "playit.exe" not in contenido.lower():
            return

        ruta_playit = Path("playit.exe").resolve()
        if not ruta_playit.exists():
            self.on_log(f"[!] No se encontró playit.exe en {ruta_playit.parent}")
            return

        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        check = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq playit.exe"],
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=flags,
        )
        if "playit.exe" not in check.stdout.lower():
            self.on_log("[+] Iniciando túnel playit.gg...")
            subprocess.Popen(f'start "Playit Tunnel" "{ruta_playit}"', shell=True)

    def iniciar(self, carpeta_sv: Path):
        if self.esta_corriendo():
            self.on_log("[!] Ya hay un servidor en ejecución.")
            return

        cmd = leer_comando_java_desde_bat(carpeta_sv)
        if not cmd:
            self.on_log(f"[X] No se pudo leer el comando de Java desde {carpeta_sv / 'iniciar.bat'}.")
            return

        with self._lock:
            self.carpeta_actual = carpeta_sv
            self.reiniciar_pendiente = False
            self.jugadores_online.clear()
        self._notificar_jugadores([])
        self._iniciar_playit_si_aplica(carpeta_sv)

        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=carpeta_sv.resolve(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )
            with self._lock:
                self.proceso = proc
            self.on_state_change(True)
            self.on_log(f"[+] Servidor '{carpeta_sv.name}' iniciándose...")
            threading.Thread(target=self._leer_salida, args=(proc,), daemon=True).start()
        except Exception as e:
            self.on_log(f"[X] Error al iniciar: {e}")
            self.on_state_change(False)

    def _leer_salida(self, proc: subprocess.Popen):
        debe_reiniciar = False
        carpeta_reinicio = None
        try:
            if proc.stdout:
                for linea in proc.stdout:
                    texto = linea.rstrip()
                    self.on_log(texto)

                    m_join = REGEX_JOIN.search(texto)
                    if m_join:
                        with self._lock:
                            self.jugadores_online.add(m_join.group(1))
                            snapshot = sorted(self.jugadores_online)
                        self._notificar_jugadores(snapshot)
                        continue

                    m_left = REGEX_LEFT.search(texto)
                    if m_left:
                        with self._lock:
                            self.jugadores_online.discard(m_left.group(1))
                            snapshot = sorted(self.jugadores_online)
                        self._notificar_jugadores(snapshot)
            proc.wait()
        except Exception as e:
            self.on_log(f"[X] Error leyendo salida del servidor: {e}")
        finally:
            for stream in (proc.stdout, proc.stdin):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
            with self._lock:
                if self.proceso is proc:
                    self.proceso = None
                self.jugadores_online.clear()
                if self.reiniciar_pendiente and self.carpeta_actual:
                    self.reiniciar_pendiente = False
                    debe_reiniciar = True
                    carpeta_reinicio = self.carpeta_actual

            self._notificar_jugadores([])
            self.on_log("[■] El servidor se ha detenido.")

            if debe_reiniciar and carpeta_reinicio:
                self.on_log("[↻] Reiniciando servidor...")
                self.iniciar(carpeta_reinicio)
            else:
                self.on_state_change(False)

    def enviar_comando(self, comando: str):
        with self._lock:
            proc = self.proceso
        if proc is None or proc.poll() is not None or not proc.stdin:
            self.on_log("[!] El servidor no está encendido.")
            return
        cmd = comando.strip().lstrip("/")
        if not cmd:
            return
        try:
            proc.stdin.write(cmd + "\n")
            proc.stdin.flush()
            self.on_log(f"> {cmd}")
        except Exception as e:
            self.on_log(f"[X] Error al enviar comando: {e}")

    def detener(self):
        if not self.esta_corriendo():
            self.on_log("[!] El servidor ya está apagado.")
            return
        with self._lock:
            self.reiniciar_pendiente = False
        self.on_log("[+] Enviando 'stop' para cerrar de forma segura...")
        self.enviar_comando("stop")

    def forzar_cierre(self):
        with self._lock:
            self.reiniciar_pendiente = False
            proc = self.proceso
        if proc is None or proc.poll() is not None:
            return
        self.on_log("[!] El servidor no respondió a 'stop'. Forzando cierre...")
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception as e:
                self.on_log(f"[X] Error al forzar cierre: {e}")
        except Exception as e:
            self.on_log(f"[X] Error al cerrar proceso: {e}")

    def reiniciar(self):
        if not self.esta_corriendo():
            self.on_log("[!] El servidor no está encendido para reiniciar.")
            return
        with self._lock:
            self.reiniciar_pendiente = True
        self.on_log("[+] Reinicio solicitado. Deteniendo servidor...")
        self.enviar_comando("stop")