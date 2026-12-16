"""Actualizador separado de ConsolaOBS (Fases 4 y 5 del auto-update).

Lo lanza el programa principal DESPUÉS de descargar el ZIP y ANTES de
cerrarse; corre con el programa ya cerrado, por eso puede reemplazar
sus archivos sin problemas:

  updater --install-dir <carpeta> --zip <nuevo.zip> --pid <pid_prog>
          --esperada <1.1.3> [--restart <ConsolaOBS.exe>]

Pasos: espera que el programa se cierre -> valida el ZIP (sin tocar
nada) -> lo descomprime en temporal -> valida el contenido (tiene que
traer main.py + la versión esperada) -> hace backup de lo que va a
pisar -> copia lo nuevo preservando config/ del usuario -> valida la
instalación (si falla, restaura el backup) -> inicia la nueva versión
-> limpia temporales.

SÓLO stdlib: se compila como updater.exe con PyInstaller (ver
compilar.bat) y también corre con `python updater.py` en la PC de
desarrollo. Nunca toca config/ (contraseña de OBS, ajustes, pads,
música reciente, clave de sync): actualizar no borra nada del usuario.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

# Lo que NUNCA se pisa con el ZIP (datos del usuario). Rutas relativas
# a la carpeta de instalación, en minúsculas y con /.
PRESERVAR = ("config/",)
# Carpetas gigantes que no se backupean (se reponen con el ZIP o con el
# sync/manual; backupear 1 GB en cada update no tiene sentido).
SIN_BACKUP = ("assets/",)

# Archivos ejecutables que requieren reemplazo atómico en Windows
EJECUTABLES = ("ConsolaOBS.exe", "updater.exe")


def _log(linea, log=None):
    texto = f"[{time.strftime('%H:%M:%S')}] {linea}"
    try:
        print(texto, flush=True)
    except Exception:
        pass
    if log:
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(texto + "\n")
        except Exception:
            pass


def _rel_normal(ruta_abs, base_abs):
    return os.path.relpath(ruta_abs, base_abs).replace(os.sep, "/")


def _preservado(rel):
    bajo = rel.lower()
    return any(bajo == p.rstrip("/") or bajo.startswith(p) for p in PRESERVAR)


def _sin_backup(rel):
    bajo = rel.lower()
    return any(bajo == p.rstrip("/") or bajo.startswith(p) for p in SIN_BACKUP)


def _es_ejecutable(rel):
    """True si es uno de los .exe que hay que reemplazar aunque esté en uso."""
    nombre = os.path.basename(rel).lower()
    return nombre in EJECUTABLES


def _esperar_proceso_windows(pid, timeout_seg=30):
    """En Windows, espera a que el proceso termine usando tasklist.
    Más fiable que os.kill(pid, 0) que falla con permisos."""
    if pid <= 0:
        return True
    inicio = time.monotonic()
    while time.monotonic() - inicio < timeout_seg:
        try:
            # tasklist devuelve código 0 si existe, 1 si no
            r = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}"],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            # Si el PID no está en la salida, ya terminó
            if str(pid) not in r.stdout:
                return True
        except Exception:
            # Si tasklist falla, asumimos que terminó
            return True
        time.sleep(0.3)
    # Timeout: verificar una última vez
    try:
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        return str(pid) not in r.stdout
    except Exception:
        return True


def esperar_pid(pid, timeout_seg=90, log=None):
    """Espera a que el proceso pid termine (el programa cerrándose).
    pid 0 = no esperar. Devuelve True si ya no existe."""
    try:
        pid = int(pid or 0)
    except Exception:
        pid = 0
    if pid <= 0:
        return True
    if pid == os.getpid():
        return True

    # En Windows usar tasklist; en Unix os.kill(pid, 0)
    if sys.platform.startswith("win"):
        return _esperar_proceso_windows(pid, timeout_seg)

    inicio = time.monotonic()
    while time.monotonic() - inicio < timeout_seg:
        try:
            os.kill(pid, 0)
        except OSError:
            return True  # ya no existe
        except Exception:
            return True
        time.sleep(0.5)
    try:
        os.kill(pid, 0)
        _log(f"AVISO: el programa (pid {pid}) no se cerró en {timeout_seg}s; sigo igual.", log)
        return False
    except OSError:
        return True


def validar_zip(ruta_zip, log=None):
    """El ZIP tiene que abrir y estar íntegro. No toca nada."""
    try:
        with zipfile.ZipFile(ruta_zip) as z:
            malo = z.testzip()
            if malo:
                return False, f"ZIP corrupto (archivo dañado: {malo})."
            nombres = z.namelist()
        if not nombres:
            return False, "ZIP vacío."
        return True, ""
    except Exception as e:
        return False, f"No se pudo leer el ZIP: {e}"


def validar_contenido(carpeta_suelta, version_esperada, log=None):
    """Lo descomprimido tiene que ser una instalación válida: main.py +
    consola_obs/app.py + versión EXACTA a la esperada (leída del
    version.py nuevo, no del instalado)."""
    main = os.path.join(carpeta_suelta, "main.py")
    app = os.path.join(carpeta_suelta, "consola_obs", "app.py")
    ver_py = os.path.join(carpeta_suelta, "consola_obs", "update", "version.py")
    if not os.path.isfile(main):
        return False, "El ZIP no trae main.py (no es una release válida)."
    if not os.path.isfile(app):
        return False, "El ZIP no trae consola_obs/app.py."
    version_nueva = ""
    try:
        with open(ver_py, "r", encoding="utf-8") as f:
            for linea in f.read().splitlines():
                linea = linea.strip()
                if linea.startswith("VERSION"):
                    version_nueva = linea.split("=", 1)[1].strip().strip("\"'")
                    break
    except Exception:
        pass
    if version_esperada and version_nueva != version_esperada:
        return False, (f"El ZIP trae la versión {version_nueva or '?'} pero se "
                       f"esperaba la {version_esperada}. No se toca nada.")
    return True, version_nueva


def validar_instalacion_final(install_dir, version_esperada, log=None):
    """Valida que la instalación quedó bien: version.py + ConsolaOBS.exe tienen la versión."""
    ver_py = os.path.join(install_dir, "consola_obs", "update", "version.py")
    exe = os.path.join(install_dir, "ConsolaOBS.exe")
    ok = True
    # 1) version.py
    try:
        with open(ver_py, "r", encoding="utf-8") as f:
            for linea in f.read().splitlines():
                if linea.strip().startswith("VERSION"):
                    v = linea.split("=", 1)[1].strip().strip("\"'")
                    if v != version_esperada:
                        _log(f"Validación: version.py dice {v}, se esperaba {version_esperada}", log)
                        ok = False
                    break
    except Exception as e:
        _log(f"Validación: no se pudo leer version.py: {e}", log)
        ok = False
    # 2) ConsolaOBS.exe (metadatos de versión en Windows)
    if sys.platform.startswith("win") and os.path.isfile(exe):
        try:
            import subprocess
            # Usar wmic para leer FileVersion del .exe
            r = subprocess.run(
                ["wmic", "datafile", "where", f"name='{exe.replace(chr(92), chr(92)*2)}'", "get", "FileVersion", "/value"],
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
            for line in r.stdout.splitlines():
                if line.startswith("FileVersion="):
                    v = line.split("=", 1)[1].strip()
                    # wmic puede devolver "1.2.5.0" -> comparar componentes
                    v_norm = ".".join(v.split(".")[:3])
                    exp_norm = ".".join(version_esperada.split(".")[:3])
                    if v_norm != exp_norm:
                        _log(f"Validación: ConsolaOBS.exe FileVersion={v_norm}, se esperaba {exp_norm}", log)
                        ok = False
                    break
        except Exception as e:
            _log(f"Validación: no se pudo leer versión del .exe: {e}", log)
            ok = False
    return ok


def _reemplazar_con_reintento(origen, destino, max_intentos=10, espera=0.5):
    """Intenta copiar origen -> destino. Si falla por archivo en uso,
    renombra el destino (ej: ConsolaOBS.exe -> ConsolaOBS.exe.old)
    y reintenta. Devuelve (ok, accion)."""
    for intento in range(max_intentos):
        try:
            if os.path.isfile(destino):
                # Renombrar el archivo viejo para liberar el nombre
                viejo = destino + ".old"
                try:
                    if os.path.isfile(viejo):
                        os.remove(viejo)
                except Exception:
                    pass
                os.rename(destino, viejo)
            shutil.copy2(origen, destino)
            return True, "reemplazado"
        except PermissionError:
            if intento < max_intentos - 1:
                time.sleep(espera)
                continue
            return False, f"permanece en uso tras {max_intentos} intentos"
        except Exception as e:
            return False, f"error: {e}"
    return False, "max intentos"


def aplicar(carpeta_nueva, install_dir, backup_dir, log=None):
    """Copia lo nuevo sobre la instalación (salvo PRESERVAR), guardando
    antes en backup_dir lo que pisa (salvo SIN_BACKUP). Devuelve
    ([copiados], [preservados], [salteados])."""
    copiados, preservados, salteados = [], [], []
    for dirpath, _dirs, files in os.walk(carpeta_nueva):
        for fn in files:
            origen = os.path.join(dirpath, fn)
            rel = _rel_normal(origen, carpeta_nueva)
            if _preservado(rel):
                preservados.append(rel)
                continue
            destino = os.path.join(install_dir, *rel.split("/"))
            # Si es un ejecutable, usar reemplazo con reintentos
            if _es_ejecutable(rel):
                ok, accion = _reemplazar_con_reintento(origen, destino)
                if ok:
                    copiados.append(rel)
                    _log(f"  {rel}: {accion}", log)
                else:
                    salteados.append(f"{rel} ({accion})")
                    _log(f"  ERROR {rel}: {accion}", log)
                continue
            # Archivos normales
            try:
                if os.path.isfile(destino) and not _sin_backup(rel):
                    bkp = os.path.join(backup_dir, *rel.split("/"))
                    os.makedirs(os.path.dirname(bkp), exist_ok=True)
                    shutil.copy2(destino, bkp)
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                shutil.copy2(origen, destino)
                copiados.append(rel)
            except Exception as e:
                salteados.append(f"{rel} (error: {e})")
    return copiados, preservados, salteados


def restaurar(backup_dir, install_dir, log=None):
    """Vuelve atrás lo copiado con el backup. Nunca lanza."""
    try:
        for dirpath, _dirs, files in os.walk(backup_dir):
            for fn in files:
                origen = os.path.join(dirpath, fn)
                rel = _rel_normal(origen, backup_dir)
                destino = os.path.join(install_dir, *rel.split("/"))
                try:
                    os.makedirs(os.path.dirname(destino), exist_ok=True)
                    shutil.copy2(origen, destino)
                except Exception as e:
                    _log(f"Rollback parcial en {rel}: {e}", log)
    except Exception as e:
        _log(f"Rollback falló: {e}", log)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Actualizador de ConsolaOBS")
    ap.add_argument("--install-dir", required=True)
    ap.add_argument("--zip", required=True)
    ap.add_argument("--pid", default="0")
    ap.add_argument("--esperada", default="")
    ap.add_argument("--restart", default="")
    ap.add_argument("--log", default="")
    args = ap.parse_args(argv)

    install_dir = os.path.abspath(args.install_dir)
    ruta_zip = os.path.abspath(args.zip)
    log = args.log or os.path.join(tempfile.gettempdir(), "ConsolaOBS", "update", "update.log")
    try:
        os.makedirs(os.path.dirname(log), exist_ok=True)
    except Exception:
        pass

    _log(f"Updater: instalación={install_dir} zip={ruta_zip} esperada={args.esperada or '?'}", log)
    if not os.path.isdir(install_dir):
        _log("ERROR: no existe la carpeta de instalación.", log)
        return 1
    if not os.path.isfile(ruta_zip):
        _log("ERROR: no existe el ZIP descargado.", log)
        return 1

    esperar_pid(args.pid, log=log)

    ok, detalle = validar_zip(ruta_zip, log)
    if not ok:
        _log(f"ERROR: {detalle} Tu instalación no se tocó.", log)
        return 1

    tmp_suelto = tempfile.mkdtemp(prefix="consolaobs_update_")
    try:
        with zipfile.ZipFile(ruta_zip) as z:
            z.extractall(tmp_suelto)
        # La release puede venir con una subcarpeta raíz única
        # (ConsolaOBS-v1/...): si lo suelto no tiene main.py pero hay
        # una sola subcarpeta que sí, se usa esa.
        if not os.path.isfile(os.path.join(tmp_suelto, "main.py")):
            try:
                subs = [d for d in os.listdir(tmp_suelto)
                        if os.path.isdir(os.path.join(tmp_suelto, d))]
                if len(subs) == 1 and os.path.isfile(
                        os.path.join(tmp_suelto, subs[0], "main.py")):
                    tmp_suelto = os.path.join(tmp_suelto, subs[0])
            except Exception:
                pass
        ok, detalle = validar_contenido(tmp_suelto, args.esperada, log)
        if not ok:
            _log(f"ERROR: {detalle} Tu instalación no se tocó.", log)
            return 1
        _log(f"Contenido válido (versión {detalle}).", log)

        backup_dir = os.path.join(os.path.dirname(log), f"backup_{detalle or 'prev'}")
        try:
            if os.path.isdir(backup_dir):
                shutil.rmtree(backup_dir, ignore_errors=True)
            os.makedirs(backup_dir, exist_ok=True)
        except Exception:
            pass

        copiados, preservados, salteados = aplicar(tmp_suelto, install_dir, backup_dir, log)
        _log(f"Copiados {len(copiados)} archivos; preservados del usuario: {len(preservados)}; "
             f"salteados: {len(salteados)}.", log)
        for s in salteados[:10]:
            _log(f"  salteado: {s}", log)

        # Validación post-copia: version.py + ConsolaOBS.exe
        ok, version_final = validar_contenido(install_dir, args.esperada or detalle, log)
        if ok:
            ok = validar_instalacion_final(install_dir, args.esperada or detalle, log)
        if not ok:
            _log(f"ERROR post-instalación: versión o .exe no coinciden. Restauro backup.", log)
            restaurar(backup_dir, install_dir, log)
            return 2
        _log("Instalación verificada (version.py + ConsolaOBS.exe).", log)

        if args.restart:
            arranque = os.path.abspath(args.restart)
            if os.path.isfile(arranque):
                try:
                    subprocess.Popen([arranque], cwd=install_dir,
                                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
                    _log(f"Nueva versión iniciada: {arranque}", log)
                except Exception as e:
                    _log(f"No se pudo iniciar la nueva versión ({e}): abrila a mano.", log)
        try:
            os.remove(ruta_zip)
        except Exception:
            pass
        _log("Listo.", log)
        return 0
    finally:
        try:
            shutil.rmtree(tmp_suelto, ignore_errors=True)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())