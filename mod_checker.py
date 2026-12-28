import json
import re
import zipfile
from pathlib import Path
import requests

try:
    import tomllib  # Python 3.11+
except ImportError:
    tomllib = None

MODS_IGNORADOS = {"java", "minecraft", "fabricloader", "forge", "neoforge", "fabric"}


def _parse_ver(v: str) -> tuple:
    """Convierte '1.21.4', '0.110.0+1.21.4' o '26.3' en tupla numérica comparable."""
    limpia = v.split("+")[0].split("-")[0].strip()
    partes = []
    for p in limpia.split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        if num:
            partes.append(int(num))
    return tuple(partes) if partes else (0,)


def _cumple_condicion(ver_actual: str, condicion: str) -> bool:
    """
    Evalúa una condición simple o múltiple de Fabric/Forge.
    Ej: '>=1.21', '<1.21.5', '1.21.x', '*', '[1.21,1.21.5)', '>=0.100.0 <=0.120.0'
    """
    cond = str(condicion).strip()
    if not cond or cond == "*":
        return True

    v_act = _parse_ver(ver_actual)

    # Notación Maven/Forge: [1.21,1.21.5) o [1.21,)
    if (cond.startswith("[") or cond.startswith("(")) and "," in cond:
        inc_min = cond.startswith("[")
        inc_max = cond.endswith("]")
        interior = cond[1:-1]
        min_s, max_s = [p.strip() for p in interior.split(",", 1)]
        if min_s:
            v_min = _parse_ver(min_s)
            if (v_act < v_min) if inc_min else (v_act <= v_min):
                return False
        if max_s:
            v_max = _parse_ver(max_s)
            if (v_act > v_max) if inc_max else (v_act >= v_max):
                return False
        return True

    # Condiciones tipo Fabric: ">=1.21 <1.21.5" o "1.21.x"
    for parte in cond.split():
        p = parte.strip()
        if p.endswith(".x") or p.endswith(".*"):
            prefijo = p[:-2]
            if not (ver_actual == prefijo or ver_actual.startswith(prefijo + ".")):
                return False
        elif p.startswith(">="):
            if v_act < _parse_ver(p[2:]):
                return False
        elif p.startswith("<="):
            if v_act > _parse_ver(p[2:]):
                return False
        elif p.startswith(">"):
            if v_act <= _parse_ver(p[1:]):
                return False
        elif p.startswith("<"):
            if v_act >= _parse_ver(p[1:]):
                return False
        elif p.startswith("=="):
            if v_act != _parse_ver(p[2:]):
                return False
        elif p.startswith("="):
            if v_act != _parse_ver(p[1:]):
                return False
        elif p.startswith("~") or p.startswith("^"):
            base = _parse_ver(p[1:])
            if v_act < base or (len(base) >= 1 and v_act[0] != base[0]):
                return False
        else:
            # Coincidencia exacta o de prefijo
            if v_act != _parse_ver(p) and not ver_actual.startswith(p):
                return False
    return True


def _cumple_rango(ver_actual: str, requisito) -> bool:
    """Fabric permite que un requisito sea string o lista (OR)."""
    if isinstance(requisito, list):
        return any(_cumple_condicion(ver_actual, r) for r in requisito)
    return _cumple_condicion(ver_actual, str(requisito))


def _leer_version_manifest(zf: zipfile.ZipFile) -> str | None:
    if "META-INF/MANIFEST.MF" not in zf.namelist():
        return None
    manifest = zf.read("META-INF/MANIFEST.MF").decode("utf-8", errors="ignore")
    for linea in manifest.splitlines():
        if linea.lower().startswith("implementation-version:"):
            val = linea.split(":", 1)[1].strip()
            if val:
                return val
    return None


def leer_metadata_mod(ruta_jar: Path) -> dict | None:
    """Lee fabric.mod.json o META-INF/mods.toml / neoforge.mods.toml dentro del .jar."""
    try:
        with zipfile.ZipFile(ruta_jar, "r") as zf:
            nombres = set(zf.namelist())

            # Caso Fabric
            if "fabric.mod.json" in nombres:
                data = json.loads(zf.read("fabric.mod.json").decode("utf-8", errors="ignore"))
                return {
                    "archivo": ruta_jar.name,
                    "ruta": ruta_jar,
                    "loader": "fabric",
                    "id": str(data.get("id", ruta_jar.stem)).lower(),
                    "nombre": str(data.get("name", ruta_jar.stem)),
                    "version": str(data.get("version", "0")),
                    "depends": {k.lower(): v for k, v in (data.get("depends") or {}).items()},
                    "breaks": {k.lower(): v for k, v in (data.get("breaks") or {}).items()},
                    "conflicts": {k.lower(): v for k, v in (data.get("conflicts") or {}).items()},
                }

            # Caso Forge / NeoForge
            toml_path = None
            loader = None
            if "META-INF/neoforge.mods.toml" in nombres:
                toml_path = "META-INF/neoforge.mods.toml"
                loader = "neoforge"
            elif "META-INF/mods.toml" in nombres:
                toml_path = "META-INF/mods.toml"
                loader = "forge"

            if toml_path and tomllib is not None:
                raw = zf.read(toml_path).decode("utf-8", errors="ignore")
                data = tomllib.loads(raw)
                mods_list = data.get("mods", [])
                if not mods_list:
                    return None
                m = mods_list[0]
                mod_id = str(m.get("modId", ruta_jar.stem)).lower()
                ver_mod = str(m.get("version", "0"))
                if "${" in ver_mod:
                    ver_mod = _leer_version_manifest(zf) or "0"
                deps_raw = (data.get("dependencies") or {}).get(mod_id, [])
                depends = {}
                for d in deps_raw:
                    if d.get("mandatory", True):
                        dep_id = str(d.get("modId", "")).lower()
                        if dep_id:
                            depends[dep_id] = str(d.get("versionRange", "*"))
                return {
                    "archivo": ruta_jar.name,
                    "ruta": ruta_jar,
                    "loader": loader,
                    "id": mod_id,
                    "nombre": str(m.get("displayName", mod_id)),
                    "version": ver_mod,
                    "depends": depends,
                    "breaks": {},
                    "conflicts": {},
                }
    except Exception:
        return None
    return None


def recomendar_version_modrinth(slug_o_id: str, version_mc: str, loader: str) -> dict | None:
    """
    Consulta Modrinth para recomendar la versión más reciente compatible
    de un mod/dependencia para una versión de Minecraft y loader dados.
    """
    url = f"https://api.modrinth.com/v2/project/{slug_o_id}/version"
    params = {
        "game_versions": json.dumps([version_mc]),
        "loaders": json.dumps([loader]),
    }
    headers = {"User-Agent": "mc-server-creator/1.0"}
    try:
        r = requests.get(url, params=params, headers=headers, timeout=8)
        if r.status_code != 200:
            return None
        versiones = r.json()
        if not versiones:
            return None
        estables = [v for v in versiones if v.get("version_type") == "release"]
        elegida = estables[0] if estables else versiones[0]
        files = elegida.get("files") or []
        if not files:
            return None
        archivo = next((f for f in files if f.get("primary")), files[0])
        return {
            "version_number": elegida.get("version_number", "?"),
            "filename": archivo.get("filename", ""),
            "url": archivo.get("url", ""),
        }
    except Exception:
        return None


def analizar_mods(rutas_jar: list[Path], version_mc: str, loader: str) -> list[dict]:
    """
    Analiza una lista de archivos .jar y devuelve una lista de problemas detectados:
      {"nivel": "error"|"warning", "mod": nombre, "mensaje": texto, "recomendacion": dict|None}
    """
    problemas = []
    cargados: dict[str, dict] = {}
    lista_mods: list[dict] = []

    for ruta in rutas_jar:
        meta = leer_metadata_mod(Path(ruta))
        if not meta:
            problemas.append({
                "nivel": "warning",
                "mod": Path(ruta).name,
                "mensaje": f"No se pudo leer la metadata de '{Path(ruta).name}'.",
                "recomendacion": None,
            })
            continue
        lista_mods.append(meta)
        cargados[meta["id"]] = meta

    loader_l = loader.lower()
    for mod in lista_mods:
        # 1. Loader distinto (ej. metieron un mod de Forge en un server Fabric)
        if mod["loader"] != loader_l and not (loader_l == "forge" and mod["loader"] == "neoforge"):
            problemas.append({
                "nivel": "error",
                "mod": mod["nombre"],
                "mensaje": f"'{mod['nombre']}' es para {mod['loader']}, pero el server es {loader}.",
                "recomendacion": None,
            })

        # 2. Compatibilidad con la versión de Minecraft
        req_mc = mod["depends"].get("minecraft")
        if req_mc and not _cumple_rango(version_mc, req_mc):
            problemas.append({
                "nivel": "error",
                "mod": mod["nombre"],
                "mensaje": f"'{mod['nombre']}' pide Minecraft {req_mc} (elegiste {version_mc}).",
                "recomendacion": None,
            })

        # 3. Dependencias faltantes o desactualizadas
        for dep_id, req_ver in mod["depends"].items():
            if dep_id in MODS_IGNORADOS:
                continue
            if dep_id not in cargados:
                rec = recomendar_version_modrinth(dep_id, version_mc, loader_l)
                msg = f"'{mod['nombre']}' requiere '{dep_id}' ({req_ver}) y no está en la lista."
                if rec:
                    msg += f" Recomendado: {rec['version_number']} ({rec['filename']})."
                problemas.append({
                    "nivel": "error",
                    "mod": mod["nombre"],
                    "mensaje": msg,
                    "recomendacion": rec,
                })
            else:
                ver_dep = cargados[dep_id]["version"]
                if ver_dep != "0" and not _cumple_rango(ver_dep, req_ver):
                    rec = recomendar_version_modrinth(dep_id, version_mc, loader_l)
                    msg = (
                        f"'{mod['nombre']}' pide '{dep_id}' {req_ver}, "
                        f"pero cargaste la versión {ver_dep}."
                    )
                    if rec:
                        msg += f" Recomendado: {rec['version_number']} ({rec['filename']})."
                    problemas.append({
                        "nivel": "error",
                        "mod": mod["nombre"],
                        "mensaje": msg,
                        "recomendacion": rec,
                    })

        # 4. Incompatibilidades / conflictos entre mods
        for grupo in ("breaks", "conflicts"):
            for conf_id, conf_ver in mod[grupo].items():
                if conf_id in cargados:
                    ver_otro = cargados[conf_id]["version"]
                    if _cumple_rango(ver_otro, conf_ver):
                        problemas.append({
                            "nivel": "error",
                            "mod": mod["nombre"],
                            "mensaje": (
                                f"'{mod['nombre']}' es incompatible con '{cargados[conf_id]['nombre']}' "
                                f"({ver_otro})."
                            ),
                            "recomendacion": None,
                        })

    return problemas