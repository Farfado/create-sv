import subprocess
from pathlib import Path
from apis import descargar_paper, descargar_vanilla, descargar_fabric
from java_utils import java_requerido, buscar_java_instalado

def iniciar_servidor_existente():
    carpeta_servers = Path("servers")
    if not carpeta_servers.exists():
        print("\n[!] Todavía no creaste ningún servidor.")
        return

    # Lista solo las carpetas que tengan iniciar.bat adentro
    servidores = [
        d for d in sorted(carpeta_servers.iterdir())
        if d.is_dir() and (d / "iniciar.bat").exists()
    ]

    if not servidores:
        print("\n[!] No se encontraron servidores con 'iniciar.bat'.")
        return

    print("\n=== SERVIDORES DISPONIBLES ===")
    for i, sv in enumerate(servidores, start=1):
        print(f"   [{i}] {sv.name}")

    opcion = input("\nElegí el número del servidor a iniciar (Enter para cancelar): ").strip()
    if not opcion.isdigit():
        return

    indice = int(opcion) - 1
    if 0 <= indice < len(servidores):
        sv_elegido = servidores[indice]
        print(f"\n[+] Iniciando '{sv_elegido.name}'...")
        # Ejecuta iniciar.bat en una ventana nueva dentro de su propia carpeta
        subprocess.Popen(
            ["cmd", "/c", "start", "", "iniciar.bat"],
            cwd=sv_elegido.resolve(),
        )
    else:
        print("[!] Opción inválida.")

def pedir_datos():
    print("=== CREADOR AUTOMÁTICO DE SERVIDORES DE MINECRAFT ===\n")

    nombre = input("1. Nombre del servidor (ej. survival-amigos): ").strip()
    while not nombre:
        nombre = input("   El nombre no puede estar vacío: ").strip()

    version = input("2. Versión de Minecraft (ej. 1.16.5): ").strip()
    while not version:
        version = input("   Ingresá una versión válida: ").strip()

    print("\n3. Elegí el motor / software:")
    print("   [1] PaperMC (Plugins, máximo rendimiento)")
    print("   [2] Fabric  (Mods ligeros)")
    print("   [3] Forge   (Mods pesados - descarga manual)")
    print("   [4] Vanilla (Oficial de Mojang)")

    opcion = input("   Opción (1-4): ").strip()
    motores = {"1": "paper", "2": "fabric", "3": "forge", "4": "vanilla"}
    motor = motores.get(opcion, "paper")

    ram = input("\n4. Memoria RAM a asignar (ej. 2G, 4G) [Enter = 2G]: ").strip().upper()
    if not ram:
        ram = "2G"
    elif not (ram.endswith("G") or ram.endswith("M")):
        ram += "G"

    playit_resp = input("\n5. ¿Querés integrar el arranque de playit.gg en el .bat? (s/n): ").strip().lower()
    usar_playit = playit_resp == "s"

    return nombre, version, motor, ram, usar_playit


def crear_servidor(nombre, version, motor, ram, usar_playit):
    carpeta_sv = Path("servers") / nombre
    carpeta_sv.mkdir(parents=True, exist_ok=True)
    jar_path = carpeta_sv / "server.jar"

    # Crear subcarpeta correspondiente
    if motor == "paper":
        (carpeta_sv / "plugins").mkdir(exist_ok=True)
        descargar_paper(version, jar_path)
    elif motor == "fabric":
        (carpeta_sv / "mods").mkdir(exist_ok=True)
        descargar_fabric(version, jar_path)
    elif motor == "vanilla":
        descargar_vanilla(version, jar_path)
    elif motor == "forge":
        (carpeta_sv / "mods").mkdir(exist_ok=True)
        print(
            "\n[!] Para Forge: descargá el instalador de tu versión desde "
            "files.minecraftforge.net y ejecutalo apuntando a esta carpeta."
        )

    # Aceptar EULA
    (carpeta_sv / "eula.txt").write_text("eula=true\n", encoding="utf-8")

    # Crear server.properties base
    properties = (
        f"motd={nombre} ({version} - {motor})\n"
        f"online-mode=false\n"
        f"difficulty=normal\n"
        f"max-players=10\n"
    )
    (carpeta_sv / "server.properties").write_text(properties, encoding="utf-8")

# Detectar versión de Java necesaria
    req_java = java_requerido(version)
    ruta_java = buscar_java_instalado(req_java)

    if ruta_java:
        print(f"\n[✓] Java {req_java} detectado en: {ruta_java}")
        comando_java = f'"{ruta_java}"' if ruta_java != "java" else "java"
    else:
        print(
            f"\n[!] ATENCIÓN: Minecraft {version} requiere Java {req_java}, "
            f"pero no se encontró instalado en tu PC."
        )
        print(
            f"    Descargalo desde Adoptium (adoptium.net) antes de iniciar el server."
        )
        comando_java = "java"

    # Generar iniciar.bat
    lineas_bat = ["@echo off", f"title Servidor MC - {nombre}"]

    if usar_playit:
        ruta_playit = Path("playit.exe").resolve()
        if not ruta_playit.exists():
            print(
                f"\n[!] AVISO: No se encontró 'playit.exe' en la carpeta raíz ({ruta_playit.parent})."
            )
            print("    Copiá tu ejecutable ahí para que el .bat lo pueda iniciar automáticamente.")

        lineas_bat.extend([
            "",
            'tasklist /FI "IMAGENAME eq playit.exe" 2>NUL | find /I /N "playit.exe">NUL',
            'if "%ERRORLEVEL%"=="0" (',
            "    echo [✓] playit.gg ya esta en ejecucion.",
            ") else (",
            f'    if exist "{ruta_playit}" (',
            "        echo [+] Iniciando tunel playit.gg...",
            f'        start "Playit Tunnel" "{ruta_playit}"',
            "        timeout /t 3 /nobreak >nul",
            "    ) else (",
            f'        echo [!] No se encontro playit.exe en: {ruta_playit}',
            "    )",
            ")",
            "",
        ])

    lineas_bat.append(f"{comando_java} -Xms{ram} -Xmx{ram} -jar server.jar nogui")
    lineas_bat.append("pause")

    (carpeta_sv / "iniciar.bat").write_text("\n".join(lineas_bat), encoding="utf-8")


def menu_principal():
    while True:
        print("\n=== CREADOR Y GESTOR DE SERVIDORES DE MINECRAFT ===")
        print("   [1] Crear servidor nuevo")
        print("   [2] Iniciar servidor existente")
        print("   [3] Salir")

        opcion = input("\nElegí una opción: ").strip()
        if opcion == "1":
            datos = pedir_datos()
            try:
                crear_servidor(*datos)
            except Exception as e:
                print(f"\n[X] Ocurrió un error: {e}")
        elif opcion == "2":
            iniciar_servidor_existente()
        elif opcion == "3":
            break
        else:
            print("[!] Opción no válida.")


if __name__ == "__main__":
    menu_principal()