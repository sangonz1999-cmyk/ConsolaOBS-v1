"""Arma los ZIP de la Release (stdlib only, doble clic vía armar_release.bat).

  ConsolaOBS-Consola.zip -> carpeta `ConsolaOBS/`: exes + código + assets
      completos (PC del sonidista).
  ConsolaOBS-Programa.zip -> lo mismo SIN `assets/` ni `config/`: paquete
      liviano que baja el updater por defecto (nunca borra tus datos).
  ConsolaOBS-OBS.zip     -> carpeta `OBS/`: Lua + mini servidor + `assets/`
      con sonidos y música (PC del OBS, ahí no se instala nada).

Reglas (iguales a las Releases anteriores):
  - Sin `config/` (cada instalación genera la suya), sin `*.log`,
    sin `*.zip`, sin temporales (`_build_*`, `*.spec`, `__pycache__`,
    `.git/`, `.venv/`).
  - El ZIP de OBS lleva Sondidos_pad + Musica (sin imágenes ni iconos:
    allá sólo hacen falta los audios) y el Lua que arranca el sync.
  - Los LEEME.txt de raíz no existen en el repo: se generan acá con la
    versión incluida, igual que antes.
"""
import os
import re
import sys
import zipfile

RAIZ = os.path.dirname(os.path.abspath(__file__))
ZIP_CONSOLA = os.path.join(RAIZ, "ConsolaOBS-Consola.zip")
ZIP_PROGRAMA = os.path.join(RAIZ, "ConsolaOBS-Programa.zip")
ZIP_OBS = os.path.join(RAIZ, "ConsolaOBS-OBS.zip")

TOP_CONSOLA = [
    "ConsolaOBS.exe",
    "updater.exe",
    "main.py",
    "updater.py",
    "requirements.txt",
    "compilar.bat",
    "armar_release.bat",
    "armar_release.py",
    "instalar.bat",
    "instalar.sh",
    "sincronizar_assets.bat",
    "sincronizar_version.py",
    "version_info.txt",
    "updater_version.txt",
    "README.md",
]
IGNORAR_DIRS = {".git", ".venv", "__pycache__", "_build_tmp", "_build_upd_tmp"}
IGNORAR_EXT = (".pyc", ".pyo", ".log", ".zip", ".spec", ".tmp", ".part")
IGNORAR_BASE = {"Thumbs.db", ".DS_Store"}
NO_EN_OBS = ("sync_server.exe", "sync_server_embedded.py",
             "launch_sync.vbs", "health_check_")

LEEME_CONSOLA = """CONSOLAOBS - PC DEL SONIDISTA (consola/laptop)
==============================================
Versión incluida: {version}

1. Descomprimí esta carpeta donde quieras (ej: C:\\ConsolaOBS).
2. Abrí ConsolaOBS.exe con doble clic.
3. En OBS (puede estar en otra PC): Herramientas -> WebSocket ->
   habilitar, puerto 4455.
4. En la consola: engranaje -> Conexión -> CONECTAR.

Las versiones nuevas llegan solas con la actualización automática
(engranaje -> Actualización). Por defecto baja el paquete "solo programa":
no toca tus assets/ ni tu configuración. Si querés el paquete completo
(con todos los assets), elegilo en el cartel de actualización.

Si actualizás desde 1.2.5 o anterior, copiá updater.exe nuevo a mano
dentro de la carpeta de instalación una sola vez (el viejo no puede
reemplazarse a sí mismo). Desde 1.2.6 en adelante se actualiza solo.

Si Windows SmartScreen avisa por ser un .exe sin firma:
Más información -> Ejecutar de todos modos.
"""

LEEME_OBS = """CONSOLAOBS - PC DEL OBS (la principal)
=====================================
Esta carpeta tiene SOLO los sonidos (.mp3 de efectos y música) más:
  - obs_sync_panel.lua  (script para OBS)
  - sync_server_mini.py (servidor de sync, Python puro, sin .exe)
Acá no se instala el programa completo: solo OBS + esta carpeta.

REGLA DE ORO: esta carpeta tiene que quedar en la MISMA RUTA que la
carpeta assets de la PC del sonidista (ej: las dos en C:\\ConsolaOBS,
o sea que esta carpeta sea C:\\ConsolaOBS\\assets).
Cuando el sonidista dispara un efecto, el OBS lo busca EN SU PROPIO
DISCO: si el archivo no está acá, el stream queda en silencio.

SINCRONIZAR SIN COPIAR A MANO:
  1. En OBS: Herramientas > Scripts > + > elegir obs_sync_panel.lua.
     El script arranca sync_server_mini.py con pythonw (sin ventana y sin
     pedir permisos). Necesita Python 3 en el PATH; si no, indicá la
     ruta a pythonw.exe en las propiedades del script.
  2. Panel: http://127.0.0.1:4456/panel
     (View > Docks > Custom Browser Docks).
  3. En la consola: Ajustes > Sincronización > BUSCAR PCS > VINCULAR >
     SINCRONIZAR. O poné la IP de esta PC, puerto 4456 y la misma clave.
  4. "Detener" en el panel (o el archivo sync.stop) cierra el servidor.

Firewall en esta PC (sólo LAN):
  Windows:
    netsh advfirewall firewall add rule name="ConsolaOBS Sync" dir=in action=allow protocol=TCP localport=4456 profile=private,domain
    netsh advfirewall firewall add rule name="ConsolaOBS Sync UDP" dir=in action=allow protocol=UDP localport=4457 profile=private,domain
  Linux:
    sudo ufw allow 4456/tcp && sudo ufw allow 4457/udp
"""


def version_incluida():
    try:
        with open(os.path.join(RAIZ, "consola_obs", "update", "version.py"),
                  encoding="utf-8") as f:
            m = re.search(r'VERSION\s*=\s*["\']([^"\']+)["\']', f.read())
            if m:
                return m.group(1)
    except Exception:
        pass
    return "?"


def _ignorado(ruta_abs):
    partes = os.path.relpath(ruta_abs, RAIZ).split(os.sep)
    if partes[0] in ("config",):
        return True
    if any(p in IGNORAR_DIRS for p in partes):
        return True
    base = partes[-1]
    if base in IGNORAR_BASE or base.endswith(IGNORAR_EXT):
        return True
    return False


def _agregar_archivo(z, ruta_abs, arcname):
    z.write(ruta_abs, arcname, compress_type=zipfile.ZIP_DEFLATED, compresslevel=1)


def _agregar_texto(z, arcname, texto):
    z.writestr(arcname, texto.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED,
               compresslevel=9)


def _agregar_arbol(z, subcarpeta, prefijo_zip):
    n = 0
    base = os.path.join(RAIZ, subcarpeta)
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORAR_DIRS)
        for fn in sorted(filenames):
            ruta = os.path.join(dirpath, fn)
            if _ignorado(ruta):
                continue
            rel = os.path.relpath(ruta, RAIZ).replace(os.sep, "/")
            _agregar_archivo(z, ruta, prefijo_zip + rel)
            n += 1
            if n % 100 == 0:
                # Nombres con unicode raro (ej FF5C) rompen la consola
                # cp1252: sólo el contador.
                print(f"  ... {n} archivos", flush=True)
    return n


def _armar_zip_consola(ruta_zip, incluir_assets, version):
    """Completo o solo programa: la única diferencia es `assets/`."""
    try:
        if os.path.exists(ruta_zip):
            os.remove(ruta_zip)
    except Exception:
        pass
    n = 0
    with zipfile.ZipFile(ruta_zip, "w") as z:
        for fn in TOP_CONSOLA:
            ruta = os.path.join(RAIZ, fn)
            if not os.path.isfile(ruta):
                print(f"  AVISO: no existe {fn}, se saltea.")
                continue
            _agregar_archivo(z, ruta, "ConsolaOBS/" + fn)
            n += 1
        _agregar_texto(z, "ConsolaOBS/LEEME.txt",
                       LEEME_CONSOLA.format(version=version))
        n += 1
        n += _agregar_arbol(z, "consola_obs", "ConsolaOBS/")
        if incluir_assets:
            n += _agregar_arbol(z, "assets", "ConsolaOBS/")
    return n


def main():
    version = version_incluida()
    print(f"Armando zips de la v{version} ...", flush=True)

    faltan = [f for f in ("ConsolaOBS.exe", "updater.exe")
              if not os.path.isfile(os.path.join(RAIZ, f))]
    if faltan:
        print(f"FALTA(N): {', '.join(faltan)}: corre compilar.bat primero.")
        return 1

    # 1) Consola completa (programa + todos los assets).
    n = _armar_zip_consola(ZIP_CONSOLA, True, version)
    print(f"Consola: {n} entradas -> {os.path.getsize(ZIP_CONSOLA) / 1e9:.2f} GB",
          flush=True)

    # 2) Programa solo (sin assets ni config): lo baja el updater.
    n = _armar_zip_consola(ZIP_PROGRAMA, False, version)
    print(f"Programa: {n} entradas -> {os.path.getsize(ZIP_PROGRAMA) / 1e9:.2f} GB",
          flush=True)

    # 3) OBS (Lua + mini servidor + audios, sin programa completo).
    try:
        if os.path.exists(ZIP_OBS):
            os.remove(ZIP_OBS)
    except Exception:
        pass
    m = 0
    with zipfile.ZipFile(ZIP_OBS, "w") as z:
        for sub in ("assets/Sondidos_pad", "assets/Musica"):
            m += _agregar_arbol(z, sub, "OBS/")
        _agregar_texto(z, "OBS/LEEME.txt", LEEME_OBS)
        m += 1
        for nombre in ("sync_server_mini.py", "obs_sync_panel.lua"):
            ruta = os.path.join(RAIZ, nombre)
            if os.path.isfile(ruta):
                _agregar_archivo(z, ruta, "OBS/" + nombre)
                m += 1
            else:
                print(f"  AVISO: no existe {nombre}, el ZIP sale sin él.")
    print(f"OBS: {m} entradas -> {os.path.getsize(ZIP_OBS) / 1e9:.2f} GB", flush=True)

    # 4) Verificación mínima de lo armado.
    errores = []
    claves_consola = ("ConsolaOBS/ConsolaOBS.exe", "ConsolaOBS/updater.exe",
                      "ConsolaOBS/main.py", "ConsolaOBS/LEEME.txt",
                      "ConsolaOBS/consola_obs/update/version.py",
                      "ConsolaOBS/assets/Sondidos_pad")
    with zipfile.ZipFile(ZIP_CONSOLA) as z:
        nombres = set(z.namelist())
        for clave in claves_consola:
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"Consola sin {clave}")
        with z.open("ConsolaOBS/consola_obs/update/version.py") as f:
            if version not in f.read().decode("utf-8"):
                errores.append("version.py del zip Consola no coincide")

    with zipfile.ZipFile(ZIP_PROGRAMA) as z:
        nombres = set(z.namelist())
        for clave in claves_consola:
            if clave.startswith("ConsolaOBS/assets/"):
                continue
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"Programa sin {clave}")
        if any(x.startswith("ConsolaOBS/assets/") for x in nombres):
            errores.append("Programa NO debe traer assets/")
        with z.open("ConsolaOBS/consola_obs/update/version.py") as f:
            if version not in f.read().decode("utf-8"):
                errores.append("version.py del zip Programa no coincide")

    with zipfile.ZipFile(ZIP_OBS) as z:
        nombres = set(z.namelist())
        for clave in ("OBS/LEEME.txt", "OBS/obs_sync_panel.lua",
                      "OBS/sync_server_mini.py", "OBS/assets/Sondidos_pad",
                      "OBS/assets/Musica"):
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"OBS sin {clave}")
        if any("/config/" in x or x.endswith(".exe") for x in nombres):
            errores.append("OBS trae cosas de más (config o exe)")
        if any(any(n in x for n in NO_EN_OBS) for x in nombres):
            errores.append("OBS trae restos del sync viejo (.exe/.vbs/embedded)")
    if errores:
        print("VERIFICACIÓN FALLIDA:")
        for e in errores:
            print("  -", e)
        return 1
    print("Verificación OK: estructura + versión adentro correctas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
