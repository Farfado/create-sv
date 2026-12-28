import os
import re
import subprocess
from pathlib import Path


def java_requerido(version_mc: str) -> int:
    """Determina la versión mínima de Java según la versión de Minecraft."""
    partes = version_mc.split(".")
    if len(partes) < 2 or not partes[0].isdigit() or not partes[1].isdigit():
        return 17
    major = int(partes[0])
    minor = int(partes[1])
    patch = int(partes[2]) if len(partes) > 2 and partes[2].isdigit() else 0

    if major >= 26:
        return 25  # Nuevo esquema de versiones 26.x en adelante
    if minor <= 12:
        return 8   # 1.12.2 y anteriores requieren Java 8
    elif minor <= 16:
        return 11  # 1.13 a 1.16.5 (Java 8 o 11)
    elif minor == 17 or (minor == 20 and patch < 5) or (18 <= minor <= 19):
        return 17  # 1.17 a 1.20.4
    else:
        return 21  # 1.20.5 en adelante (incluye 1.21)


def obtener_version_java(ruta_java: str) -> int | None:
    """Ejecuta `java -version` y devuelve el número mayor (8, 11, 17, 21)."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        res = subprocess.run(
            [ruta_java, "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            creationflags=flags,
        )
        salida = res.stderr + res.stdout
        match = re.search(r'version "(\d+)(?:\.(\d+))?', salida)
        if not match:
            return None
        major = int(match.group(1))
        # En Java 8 el formato es "1.8.0_xxx"
        if major == 1 and match.group(2):
            return int(match.group(2))
        return major
    except Exception:
        return None

def instalar_java(version_objetivo: int, on_log=None) -> bool:
    """Instala Java (Eclipse Temurin JRE) usando winget en Windows."""
    emit = on_log if on_log else (lambda msg: None)
    paquetes = {
        8: "EclipseAdoptium.Temurin.8.JRE",
        11: "EclipseAdoptium.Temurin.11.JRE",
        17: "EclipseAdoptium.Temurin.17.JRE",
        21: "EclipseAdoptium.Temurin.21.JRE",
        25: "EclipseAdoptium.Temurin.25.JRE",
    }
    pkg_id = paquetes.get(version_objetivo, "EclipseAdoptium.Temurin.21.JRE")
    emit(f"[+] Instalando Java {version_objetivo} ({pkg_id}) con winget...")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        res = subprocess.run(
            [
                "winget",
                "install",
                "--id",
                pkg_id,
                "-e",
                "--silent",
                "--accept-package-agreements",
                "--accept-source-agreements",
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=300,
            creationflags=flags,
        )
        if res.returncode == 0:
            emit(f"[✓] Java {version_objetivo} instalado correctamente.")
            return True
        emit(f"[!] winget devolvió código {res.returncode}. Probá instalarlo manualmente.")
        return False
    except subprocess.TimeoutExpired:
        emit("[X] Tiempo de espera agotado al instalar Java con winget.")
        return False
    except FileNotFoundError:
        emit("[X] No se encontró 'winget' en el sistema.")
        return False
    except Exception as e:
        emit(f"[X] Error al instalar Java: {e}")
        return False

def buscar_java_instalado(version_objetivo: int) -> str | None:
    """Busca un ejecutable java.exe compatible en Windows."""
    candidatos = ["java"]  # Primero el Java del PATH

    rutas_base = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Java",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Eclipse Adoptium",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "AdoptOpenJDK",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Java",
    ]

    for base in rutas_base:
        if base.exists():
            try:
                for exe in base.rglob("java.exe"):
                    candidatos.append(str(exe))
            except PermissionError:
                continue

    for ruta in candidatos:
        ver = obtener_version_java(ruta)
        if ver == version_objetivo:
            return ruta
        # Si pide Java 11, Java 8 también suele servir para 1.16.5
        if version_objetivo == 11 and ver == 8:
            return ruta

    return None