import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PLAYIT_PATH = BASE_DIR / "playit.exe"
RUNTIME_PATH = BASE_DIR / "estado_runtime.json"

# Patrones estándar de logs de Minecraft (Vanilla, Paper, Fabric)
# Patrones compatibles con Vanilla, Paper (<26 y 26.x+) y Fabric
REGEX_ANSI = re.compile(r"\x1b\[[0-9;]*m")
REGEX_JOIN = re.compile(r"INFO\]:\s*(?:System chat:\s*)?([\.\w]+)\s+joined the game\s*$", re.IGNORECASE)
REGEX_LEFT = re.compile(r"INFO\]:\s*(?:System chat:\s*)?([\.\w]+)\s+left the game\s*$", re.IGNORECASE)
MAX_REINTENTOS_CRASH = 3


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
        self._playit_proc: subprocess.Popen | None = None
        self.carpeta_actual: Path | None = None
        self.reiniciar_pendiente = False
        self._stop_solicitado = False
        self._reintentos_crash = 0
        self.jugadores_online: set[str] = set()
        self.on_log = on_log
        self.on_state_change = on_state_change
        self.on_players_change = on_players_change

    def _escribir_estado_runtime(self, servidor: str | None, estado: str, pid: int | None = None):
        tmp_path = RUNTIME_PATH.with_suffix(".tmp")
        try:
            payload = {"servidor": servidor, "estado": estado, "pid": pid}
            tmp_path.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(tmp_path, RUNTIME_PATH)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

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

        ruta_playit = PLAYIT_PATH.resolve()
        if not ruta_playit.exists():
            self.on_log(f"[!] No se encontró playit.exe en {ruta_playit.parent}")
            return

        with self._lock:
            p_playit = self._playit_proc
        if p_playit is not None and p_playit.poll() is None:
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
            playit_flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
            p = subprocess.Popen(
                [str(ruta_playit)],
                cwd=str(ruta_playit.parent),
                creationflags=playit_flags,
            )
            with self._lock:
                self._playit_proc = p

    def iniciar(self, carpeta_sv: Path, es_auto_reinicio: bool = False):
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
            self._stop_solicitado = False
            if not es_auto_reinicio:
                self._reintentos_crash = 0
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
            self._escribir_estado_runtime(carpeta_sv.name, "starting", proc.pid)
            self.on_state_change("starting")
            self.on_log(f"[+] Servidor '{carpeta_sv.name}' iniciándose...")
            threading.Thread(target=self._leer_salida, args=(proc,), daemon=True).start()
        except Exception as e:
            self.on_log(f"[X] Error al iniciar: {e}")
            self._escribir_estado_runtime(None, "off")
            self.on_state_change("off")

    def _leer_salida(self, proc: subprocess.Popen):
        debe_reiniciar = False
        es_crash = False
        intento_crash = 0
        reintentos_agotados = False
        stop_solicitado = False
        carpeta_reinicio = None
        online_emitido = False
        returncode = None
        try:
            if proc.stdout:
                for linea in proc.stdout:
                    texto = linea.rstrip()
                    texto_limpio = REGEX_ANSI.sub("", texto)
                    self.on_log(texto)

                    if not online_emitido and "Done (" in texto_limpio:
                        online_emitido = True
                        with self._lock:
                            self._reintentos_crash = 0
                            sv_actual = self.carpeta_actual.name if self.carpeta_actual else None
                        self._escribir_estado_runtime(sv_actual, "online", proc.pid)
                        self.on_state_change("online")

                    m_join = REGEX_JOIN.search(texto_limpio)
                    if m_join:
                        with self._lock:
                            self.jugadores_online.add(m_join.group(1))
                            snapshot = sorted(self.jugadores_online)
                        self._notificar_jugadores(snapshot)
                        continue

                    m_left = REGEX_LEFT.search(texto_limpio)
                    if m_left:
                        with self._lock:
                            self.jugadores_online.discard(m_left.group(1))
                            snapshot = sorted(self.jugadores_online)
                        self._notificar_jugadores(snapshot)
            returncode = proc.wait()
        except Exception as e:
            self.on_log(f"[X] Error leyendo salida del servidor: {e}")
            returncode = proc.poll()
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
                stop_solicitado = self._stop_solicitado
                if self.reiniciar_pendiente and self.carpeta_actual:
                    self.reiniciar_pendiente = False
                    debe_reiniciar = True
                    carpeta_reinicio = self.carpeta_actual
                elif returncode not in (None, 0) and not stop_solicitado and self.carpeta_actual:
                    if self._reintentos_crash < MAX_REINTENTOS_CRASH:
                        self._reintentos_crash += 1
                        intento_crash = self._reintentos_crash
                        debe_reiniciar = True
                        es_crash = True
                        carpeta_reinicio = self.carpeta_actual
                    else:
                        reintentos_agotados = True

            self._notificar_jugadores([])
            self.on_log("[■] El servidor se ha detenido.")

            if not debe_reiniciar:
                self._cerrar_playit()

            if debe_reiniciar and carpeta_reinicio:
                if es_crash:
                    self.on_log(
                        f"[!] El servidor se cerró inesperadamente (código {returncode}). "
                        f"Auto-reinicio ({intento_crash}/{MAX_REINTENTOS_CRASH}) en 2s..."
                    )
                    cancelado = False
                    for _ in range(10):
                        time.sleep(0.2)
                        with self._lock:
                            if self._stop_solicitado:
                                cancelado = True
                                break
                    if cancelado:
                        self._cerrar_playit()
                        self._escribir_estado_runtime(None, "off")
                        self.on_state_change("off")
                    else:
                        self.iniciar(carpeta_reinicio, es_auto_reinicio=True)
                else:
                    self.on_log("[↻] Reiniciando servidor...")
                    self.iniciar(carpeta_reinicio)
            else:
                if reintentos_agotados:
                    self.on_log(
                        f"[X] Se alcanzó el límite de auto-reinicios ({MAX_REINTENTOS_CRASH}). "
                        "El servidor permanece apagado."
                    )
                self._escribir_estado_runtime(None, "off")
                self.on_state_change("off")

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

    def _cerrar_playit(self):
        with self._lock:
            p_playit = self._playit_proc
            self._playit_proc = None
        if p_playit is None or p_playit.poll() is not None:
            return
        try:
            p_playit.terminate()
            p_playit.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                p_playit.kill()
                p_playit.wait(timeout=2)
            except Exception:
                pass
        except Exception:
            pass

    def detener(self):
        with self._lock:
            self.reiniciar_pendiente = False
            self._stop_solicitado = True
        if not self.esta_corriendo():
            self.on_log("[!] El servidor ya está apagado.")
            return
        self.on_log("[+] Enviando 'stop' para cerrar de forma segura...")
        self.enviar_comando("stop")

    def forzar_cierre(self):
        with self._lock:
            self.reiniciar_pendiente = False
            self._stop_solicitado = True
            proc = self.proceso
        if proc is None or proc.poll() is not None:
            self._cerrar_playit()
            self._escribir_estado_runtime(None, "off")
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
        self._cerrar_playit()
        self._escribir_estado_runtime(None, "off")

    def reiniciar(self):
        if not self.esta_corriendo():
            self.on_log("[!] El servidor no está encendido para reiniciar.")
            return
        with self._lock:
            self.reiniciar_pendiente = True
            self._stop_solicitado = False
        self.on_log("[+] Reinicio solicitado. Deteniendo servidor...")
        self.enviar_comando("stop")