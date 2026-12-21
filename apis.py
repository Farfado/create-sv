import os
from pathlib import Path
import requests


def descargar_archivo(url: str, destino: Path, on_progress=None, headers=None):
    """Descarga un archivo reportando el progreso (0.0 a 1.0) si se pasa on_progress."""
    print(f"\n[↓] Descargando desde: {url}")
    tmp_path = destino.with_suffix(".tmp")
    try:
        with requests.get(url, stream=True, timeout=60, headers=headers) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            descargado = 0

            with open(tmp_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        descargado += len(chunk)
                        if on_progress and total > 0:
                            on_progress(descargado / total)

        os.replace(tmp_path, destino)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    if on_progress:
        on_progress(1.0)
    print(f"[✓] Guardado en: {destino}")


def descargar_paper(version: str, destino: Path, on_progress=None):
    """Busca el último build estable de PaperMC (Fill v3) para la versión indicada y lo descarga."""
    headers = {"User-Agent": "mc-server-creator/1.0.0 (https://github.com/mc-server-creator)"}
    builds_url = f"https://fill.papermc.io/v3/projects/paper/versions/{version}/builds"
    res = requests.get(builds_url, headers=headers, timeout=30)
    if res.status_code == 404:
        raise ValueError(f"PaperMC no tiene la versión {version} disponible.")
    res.raise_for_status()

    builds = res.json()
    if not builds:
        raise ValueError(f"No se encontraron builds para Paper {version}.")

    con_descarga = [
        b for b in builds if b.get("downloads", {}).get("server:default", {}).get("url")
    ]
    if not con_descarga:
        raise ValueError(f"No se encontraron descargas de servidor para Paper {version}.")

    estables = [b for b in con_descarga if b.get("channel") == "STABLE"]
    build_elegido = max(estables or con_descarga, key=lambda b: b.get("id", 0))
    download_url = build_elegido["downloads"]["server:default"]["url"]

    descargar_archivo(download_url, destino, on_progress=on_progress, headers=headers)


def descargar_vanilla(version: str, destino: Path, on_progress=None):
    """Busca la versión en el manifiesto oficial de Mojang y descarga server.jar."""
    manifest_url = (
        "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
    )
    manifest_res = requests.get(manifest_url, timeout=30)
    manifest_res.raise_for_status()
    manifest = manifest_res.json()

    version_info = next(
        (v for v in manifest["versions"] if v["id"] == version), None
    )
    if not version_info:
        raise ValueError(f"Mojang no tiene la versión {version} en el manifiesto.")

    version_res = requests.get(version_info["url"], timeout=30)
    version_res.raise_for_status()
    version_data = version_res.json()
    server_url = version_data["downloads"]["server"]["url"]
    descargar_archivo(server_url, destino, on_progress=on_progress)


def descargar_fabric(version: str, destino: Path, on_progress=None):
    """Obtiene el último loader e installer de Fabric y descarga el server.jar ejecutable."""
    loaders_res = requests.get(
        f"https://meta.fabricmc.net/v2/versions/loader/{version}", timeout=30
    )
    loaders_res.raise_for_status()
    loaders = loaders_res.json()
    if not loaders:
        raise ValueError(f"Fabric no tiene soporte para la versión {version}.")
    loader_version = loaders[0]["loader"]["version"]

    installers_res = requests.get(
        "https://meta.fabricmc.net/v2/versions/installer", timeout=30
    )
    installers_res.raise_for_status()
    installers = installers_res.json()
    installer_version = installers[0]["version"]

    download_url = (
        f"https://meta.fabricmc.net/v2/versions/loader/"
        f"{version}/{loader_version}/{installer_version}/server/jar"
    )
    descargar_archivo(download_url, destino, on_progress=on_progress)

def descargar_desde_modrinth(
    slug: str, version_mc: str, loader: str, carpeta_destino: Path, on_log=None
) -> bool:
    """
    Descarga la última versión compatible de un mod o plugin desde Modrinth.
    loader: 'fabric', 'paper', 'spigot', 'forge', etc.
    """
    emit = on_log if on_log else print
    url = f"https://api.modrinth.com/v2/project/{slug}/version"
    params = {
        "game_versions": f'["{version_mc}"]',
        "loaders": f'["{loader}"]',
    }
    try:
        res = requests.get(
            url, params=params, timeout=20, headers={"User-Agent": "mc-server-creator/1.0"}
        )
        if res.status_code != 200:
            emit(f"[!] No se pudo consultar '{slug}' en Modrinth.")
            return False

        versiones = res.json()
        if not versiones:
            emit(f"[!] '{slug}' no tiene versión compatible para {loader} {version_mc}.")
            return False

        # Priorizar releases estables antes que beta/alpha
        estables = [v for v in versiones if v.get("version_type") == "release"]
        elegida = estables[0] if estables else versiones[0]

        archivo = elegida["files"][0]
        download_url = archivo["url"]
        nombre_archivo = archivo["filename"]

        carpeta_destino.mkdir(parents=True, exist_ok=True)
        destino = carpeta_destino / nombre_archivo
        descargar_archivo(download_url, destino)
        emit(f"[✓] {nombre_archivo} instalado.")
        return True
    except Exception as e:
        emit(f"[X] Error descargando '{slug}': {e}")
        return False


def instalar_esenciales(motor: str, version_mc: str, carpeta_sv: Path, on_log=None):
    """Instala automáticamente mods de optimización (Fabric) o plugins útiles (Paper)."""
    emit = on_log if on_log else print
    if motor == "fabric":
        destino = carpeta_sv / "mods"
        mods_esenciales = [
            "fabric-api",   # Requerido por casi todos los mods de Fabric
            "lithium",      # Optimización general del servidor
            "ferrite-core", # Reduce uso de memoria RAM
        ]
        # Phosphor solo aplica de 1.16 a 1.19.4
        partes = version_mc.split(".")
        if len(partes) >= 2 and partes[0] == "1" and partes[1].isdigit() and 16 <= int(partes[1]) <= 19:
            mods_esenciales.append("phosphor")
        emit("[+] Instalando mods de optimización para Fabric...")
        for mod in mods_esenciales:
            descargar_desde_modrinth(mod, version_mc, "fabric", destino, on_log=on_log)

    elif motor == "paper":
        destino = carpeta_sv / "plugins"
        plugins_esenciales = [
            "viaversion",   # Permite entrar con versiones más nuevas de MC
            "viabackwards", # Permite entrar con versiones más viejas
        ]
        emit("[+] Instalando plugins esenciales para PaperMC...")
        for plugin in plugins_esenciales:
            descargar_desde_modrinth(plugin, version_mc, "paper", destino, on_log=on_log)

    else:
        emit(f"[!] El instalador automático de esenciales no aplica para '{motor}'.")


def instalar_crossplay(motor: str, carpeta_sv: Path, version_mc: str = "", on_log=None) -> bool:
    """Instala GeyserMC y Floodgate en servidores Paper para permitir crossplay Java + Bedrock."""
    emit = on_log if on_log else print
    if motor != "paper":
        emit(f"[!] El crossplay automático solo está disponible para Paper (motor actual: '{motor}').")
        return False

    # Aviso de compatibilidad para versiones 26.x (Paper alpha)
    if version_mc and version_mc.split(".")[0].isdigit() and int(version_mc.split(".")[0]) >= 26:
        emit(
            f"[!] AVISO: Paper {version_mc} es muy reciente. Si Geyser-Spigot da "
            "ClassNotFoundException al iniciar, usá una versión estable 1.21.x."
        )

    plugins_dir = carpeta_sv / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "mc-server-creator/1.0.0"}
    descargas = [
        (
            "Geyser-Spigot.jar",
            "https://download.geysermc.org/v2/projects/geyser/versions/latest/builds/latest/downloads/spigot",
        ),
        (
            "floodgate-spigot.jar",
            "https://download.geysermc.org/v2/projects/floodgate/versions/latest/builds/latest/downloads/spigot",
        ),
    ]

    ok = True
    for nombre_jar, url in descargas:
        try:
            emit(f"[+] Descargando {nombre_jar}...")
            descargar_archivo(url, plugins_dir / nombre_jar, headers=headers)
            emit(f"[✓] {nombre_jar} instalado en plugins/.")
        except Exception as e:
            emit(f"[X] Error descargando {nombre_jar}: {e}")
            ok = False

    return ok


def obtener_versiones_minecraft() -> list[str]:
    """Devuelve todas las versiones estables (release) de Minecraft desde Mojang."""
    manifest_url = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
    try:
        res = requests.get(manifest_url, timeout=10)
        res.raise_for_status()
        data = res.json()
        return [v["id"] for v in data["versions"] if v["type"] == "release"]
    except Exception:
        # Lista de respaldo por si no hay internet al abrir la app
        return ["1.21.4", "1.21.1", "1.20.4", "1.20.1", "1.19.4", "1.18.2", "1.17.1", "1.16.5"]