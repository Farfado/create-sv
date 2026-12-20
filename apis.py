from pathlib import Path
import requests


def descargar_archivo(url: str, destino: Path):
    """Descarga un archivo desde una URL y lo guarda en destino."""
    print(f"\n[↓] Descargando desde: {url}")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(destino, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
    print(f"[✓] Guardado en: {destino}")


def descargar_paper(version: str, destino: Path):
    """Busca el último build de PaperMC para la versión indicada y lo descarga."""
    base_url = f"https://api.papermc.io/v2/projects/paper/versions/{version}"
    res = requests.get(base_url, timeout=30)
    if res.status_code == 404:
        raise ValueError(f"PaperMC no tiene la versión {version} disponible.")
    res.raise_for_status()

    builds = res.json().get("builds", [])
    if not builds:
        raise ValueError(f"No se encontraron builds para Paper {version}.")

    ultimo_build = builds[-1]
    build_url = f"{base_url}/builds/{ultimo_build}"
    build_data = requests.get(build_url, timeout=30).json()
    nombre_jar = build_data["downloads"]["application"]["name"]

    download_url = f"{build_url}/downloads/{nombre_jar}"
    descargar_archivo(download_url, destino)


def descargar_vanilla(version: str, destino: Path):
    """Busca la versión en el manifiesto oficial de Mojang y descarga server.jar."""
    manifest_url = (
        "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
    )
    manifest = requests.get(manifest_url, timeout=30).json()

    version_info = next(
        (v for v in manifest["versions"] if v["id"] == version), None
    )
    if not version_info:
        raise ValueError(f"Mojang no tiene la versión {version} en el manifiesto.")

    version_data = requests.get(version_info["url"], timeout=30).json()
    server_url = version_data["downloads"]["server"]["url"]
    descargar_archivo(server_url, destino)


def descargar_fabric(version: str, destino: Path):
    """Obtiene el último loader e installer de Fabric y descarga el server.jar ejecutable."""
    loaders = requests.get(
        f"https://meta.fabricmc.net/v2/versions/loader/{version}", timeout=30
    ).json()
    if not loaders:
        raise ValueError(f"Fabric no tiene soporte para la versión {version}.")
    loader_version = loaders[0]["loader"]["version"]

    installers = requests.get(
        "https://meta.fabricmc.net/v2/versions/installer", timeout=30
    ).json()
    installer_version = installers[0]["version"]

    download_url = (
        f"https://meta.fabricmc.net/v2/versions/loader/"
        f"{version}/{loader_version}/{installer_version}/server/jar"
    )
    descargar_archivo(download_url, destino)