"""Arma los ZIP de la Release (stdlib only, doble clic via armar_release.bat).

  ConsolaOBS-Consola.zip -> carpeta `ConsolaOBS/`: exes + codigo + assets
      completos + Lua + sync_server_mini.py + start_sync.sh (PC del sonidista).
      PUEDEN SER SERVIDOR O CLIENTE: llevan todo lo necesario para correr
      el sync server en Windows (Lua + pythonw) o Linux (start_sync.sh).
  ConsolaOBS-Actualizacion.zip -> lo mismo SIN `assets/` ni `config/`: paquete
      liviano que baja el updater por defecto (nunca borra tus datos).
  ConsolaOBS-OBS.zip     -> carpeta `OBS/`: Lua + mini servidor + start_sync.sh
      + `assets/` con sonidos y musica (PC del OBS, ahi no se instala nada).
      IGUAL QUE EL DE CONSOLA: los dos lados tienen lo mismo para poder
      intercambiar roles (servidor/cliente) sin reinstalar.

Reglas (iguales a las Releases anteriores):
  - Sin `config/` (cada instalacion genera la suya), sin `*.log`,
    sin `*.zip`, sin temporales (`_build_*`, `*.spec`, `__pycache__`,
    `.git/`, `.venv/`).
  - Ambos ZIPs (Consola y OBS) llevan Lua + sync_server_mini.py + start_sync.sh.
  - El ZIP de OBS lleva Sondidos_pad + Musica (sin imagenes ni iconos:
    alla solo hacen falta los audios).
  - Los LEEME.txt de raiz no existen en el repo: se generan aca con la
    version incluida, igual que antes.
"""
import os
import re
import sys
import shutil
import zipfile

RAIZ = os.path.dirname(os.path.abspath(__file__))
ZIP_CONSOLA = os.path.join(RAIZ, "ConsolaOBS-Consola.zip")
ZIP_ACTUALIZACION = os.path.join(RAIZ, "ConsolaOBS-Actualizacion.zip")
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
=============================================
Version incluida: {version}

1. Descomprimi esta carpeta donde quieras (ej: C:\\ConsolaOBS).
2. Abri ConsolaOBS.exe con doble clic.
3. En OBS (puede estar en otra PC): Herramientas -> WebSocket ->
   habilitar, puerto 4455.
4. En la consola: engranaje -> Conexion -> CONECTAR.

Esta carpeta TAMBIEN incluye los archivos para ser SERVIDOR de sync:
  - obs_sync_panel.lua       (script para OBS en Windows)
  - sync_server_mini.py      (servidor de sync, Python puro)
  - start_sync.sh            (launcher para Linux)
Si en algun momento queres que ESTA PC sea la del OBS (y la otra la consola),
ya tenes todo listo: solo copiá esta carpeta a la otra maquina.

Las versiones nuevas llegan solas con la actualizacion automatica
(engranaje -> Actualizacion). Por defecto baja el paquete "solo programa" (ConsolaOBS-Actualizacion.zip):
no toca tus assets/ ni tu configuracion. Si queres el paquete completo
(con todos los assets), elegilo en el cartel de actualizacion.

Si actualizas desde 1.2.5 o anterior, copiá updater.exe nuevo a mano
dentro de la carpeta de instalacion una sola vez (el viejo no puede
reemplazarse a si mismo). Desde 1.2.6 en adelante se actualiza solo.

Si Windows SmartScreen avisa por ser un .exe sin firma:
Mas informacion -> Ejecutar de todos modos.
"""

LEEME_OBS = """CONSOLAOBS - PC DEL OBS (la principal)
=====================================
Esta carpeta tiene los sonidos (.mp3 de efectos y musica) mas:
  - obs_sync_panel.lua       (script para OBS en Windows)
  - sync_server_mini.py      (servidor de sync, Python puro, sin .exe)
  - start_sync.sh            (launcher para Linux)
Aca no se instala el programa completo: solo OBS + esta carpeta.

REGLA DE ORO: esta carpeta tiene que quedar en la MISMA RUTA que la
carpeta assets de la PC del sonidista (ej: las dos en C:\\ConsolaOBS,
o sea que esta carpeta sea C:\\ConsolaOBS\\assets).
Cuando el sonidista dispara un efecto, el OBS lo busca EN SU PROPIO
DISCO: si el archivo no esta aca, el stream queda en silencio.

SINCRONIZAR SIN COPIAR A MANO:
  WINDOWS (OBS en Windows):
    1. En OBS: Herramientas > Scripts > + > elegir obs_sync_panel.lua.
       El script arranca sync_server_mini.py con pythonw (sin ventana y sin
       pedir permisos). Necesita Python 3 en el PATH; si no, indica la
       ruta a pythonw.exe en las propiedades del script.
  LINUX (OBS en Linux):
    1. ./start_sync.sh [--dir /ruta/assets] [--port 4456]
       (usa nohup; para servicio persistente, usa systemd user).
  AMBOS:
    2. Panel: http://127.0.0.1:4456/panel
       (View > Docks > Custom Browser Docks).
    3. En la consola: Ajustes > Sincronizacion > BUSCAR PCS > VINCULAR >
       SINCRONIZAR. O poné la IP de esta PC, puerto 4456 y la misma clave.
    4. "Detener" en el panel (o el archivo sync.stop) cierra el servidor.

Firewall en esta PC (solo LAN):
  Windows:
    netsh advfirewall firewall add rule name="ConsolaOBS Sync" dir=in action=allow protocol=TCP localport=4456 profile=private,domain
    netsh advfirewall firewall add rule name="ConsolaOBS Sync UDP" dir=in action=allow protocol=UDP localport=4457 profile=private,domain
  Linux:
    sudo ufw allow 4456/tcp && sudo ufw allow 4457/udp

NOTA: Esta carpeta es IDENTICA a la que va en la PC del sonidista.
Cualquiera de las dos puede ser servidor o cliente; solo cambia
quien inicia el sync.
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
                print(f"  ... {n} archivos", flush=True)
    return n


# Archivos de sync que van en AMBOS zips (Consola y OBS)
SYNC_ARCHIVOS = ("obs_sync_panel.lua", "sync_server_mini.py", "start_sync.sh")

def _agregar_sync_archivos(z, prefijo, version):
    """Agrega Lua + mini + start_sync.sh al zip dado."""
    n = 0
    for nombre in SYNC_ARCHIVOS:
        ruta = os.path.join(RAIZ, nombre)
        if os.path.isfile(ruta):
            _agregar_archivo(z, ruta, prefijo + nombre)
            n += 1
        else:
            print(f"  AVISO: no existe {nombre}, el ZIP sale sin el.")
    return n


def _armar_zip_consola(ruta_zip, incluir_assets, version):
    """Completo o solo programa: la unica diferencia es `assets/`."""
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
        # Archivos de sync (Lua + mini + start_sync.sh) en AMBOS zips
        n += _agregar_sync_archivos(z, "ConsolaOBS/", version)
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

    # 2) Actualizacion (solo programa, sin assets ni config): lo baja el updater.
    n = _armar_zip_consola(ZIP_ACTUALIZACION, False, version)
    print(f"Actualizacion: {n} entradas -> {os.path.getsize(ZIP_ACTUALIZACION) / 1e9:.2f} GB",
          flush=True)
    # Copia con nombre viejo para compatibilidad con clientes antiguos
    # (<=1.2.9 buscaban ConsolaOBS-Programa.zip). Mismo contenido.
    zip_legacy = os.path.join(RAIZ, "ConsolaOBS-Programa.zip")
    try:
        if os.path.exists(zip_legacy):
            os.remove(zip_legacy)
        shutil.copy2(ZIP_ACTUALIZACION, zip_legacy)
        print(f"Compat: copia legacy -> {os.path.basename(zip_legacy)}", flush=True)
    except Exception as e:
        print(f"AVISO: no se pudo crear copia legacy {zip_legacy}: {e}")

    # 3) OBS (Lua + mini servidor + start_sync.sh + audios, sin programa completo).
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
        # Archivos de sync (Lua + mini + start_sync.sh) - MISMOS que en Consola
        m += _agregar_sync_archivos(z, "OBS/", version)
    print(f"OBS: {m} entradas -> {os.path.getsize(ZIP_OBS) / 1e9:.2f} GB", flush=True)

    # 4) Verificacion minima de lo armado.
    errores = []
    claves_consola = ("ConsolaOBS/ConsolaOBS.exe", "ConsolaOBS/updater.exe",
                      "ConsolaOBS/main.py", "ConsolaOBS/LEEME.txt",
                      "ConsolaOBS/consola_obs/update/version.py",
                      "ConsolaOBS/assets/Sondidos_pad")
    # Archivos de sync que deben estar en AMBOS zips (Consola y OBS)
    claves_sync = ("ConsolaOBS/obs_sync_panel.lua", "ConsolaOBS/sync_server_mini.py",
                   "ConsolaOBS/start_sync.sh")
    claves_sync_obs = ("OBS/obs_sync_panel.lua", "OBS/sync_server_mini.py",
                       "OBS/start_sync.sh")

    with zipfile.ZipFile(ZIP_CONSOLA) as z:
        nombres = set(z.namelist())
        for clave in claves_consola:
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"Consola sin {clave}")
        for clave in claves_sync:
            if not any(x == clave for x in nombres):
                errores.append(f"Consola sin {clave}")
        with z.open("ConsolaOBS/consola_obs/update/version.py") as f:
            if version not in f.read().decode("utf-8"):
                errores.append("version.py del zip Consola no coincide")

    with zipfile.ZipFile(ZIP_ACTUALIZACION) as z:
        nombres = set(z.namelist())
        for clave in claves_consola:
            if clave.startswith("ConsolaOBS/assets/"):
                continue
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"Actualizacion sin {clave}")
        for clave in claves_sync:
            if not any(x == clave for x in nombres):
                errores.append(f"Actualizacion sin {clave}")
        if any(x.startswith("ConsolaOBS/assets/") for x in nombres):
            errores.append("Actualizacion NO debe traer assets/")
        with z.open("ConsolaOBS/consola_obs/update/version.py") as f:
            if version not in f.read().decode("utf-8"):
                errores.append("version.py del zip Actualizacion no coincide")

    with zipfile.ZipFile(ZIP_OBS) as z:
        nombres = set(z.namelist())
        for clave in ("OBS/LEEME.txt", "OBS/assets/Sondidos_pad",
                      "OBS/assets/Musica"):
            if not any(x == clave or x.startswith(clave + "/") for x in nombres):
                errores.append(f"OBS sin {clave}")
        for clave in claves_sync_obs:
            if not any(x == clave for x in nombres):
                errores.append(f"OBS sin {clave}")
        if any("/config/" in x or x.endswith(".exe") for x in nombres):
            errores.append("OBS trae cosas de mas (config o exe)")
        if any(any(n in x for n in NO_EN_OBS) for x in nombres):
            errores.append("OBS trae restos del sync viejo (.exe/.vbs/embedded)")
    if errores:
        print("VERIFICACION FALLIDA:")
        for e in errores:
            print("  -", e)
        return 1
    print("Verificacion OK: estructura + version adentro correctas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())