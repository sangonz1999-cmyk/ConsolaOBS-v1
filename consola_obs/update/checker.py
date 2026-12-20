"""Comprobador + descargador de actualizaciones (Fases 2 y 3).

Consulta la API pública de GitHub (sin cuenta ni key), compara la
versión instalada (version.py) con el último tag y, si hay una más
nueva, descarga el asset a %TEMP% (nunca sobre la instalación: si la
descarga falla, lo actual sigue intacto).

Dos assets posibles en cada release:
  - ConsolaOBS-Programa.zip : SOLO el programa (liviano, sin assets/).
    Es el que se usa por defecto si la release lo trae: el updater no
    borra nunca assets/ ni config/, así que actualizar así no pierde nada.
  - ConsolaOBS-Consola.zip  : completo (~1.5 GB, incluye assets/).
    Se usa si no hay "Programa" o si el usuario lo pide a propósito.

Sólo stdlib (urllib): funciona en el .exe sin dependencias nuevas.
Ninguna función lanza hacia la UI: devuelven (dato, error).
"""
import errno
import json
import os
import shutil
import urllib.error
import urllib.request

from consola_obs.update import version as mod_version

REPO = "sangonz1999-cmyk/ConsolaOBS-v1"
URL_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
NOMBRE_ASSET_CONSOLA = "ConsolaOBS-Consola.zip"     # completo (con assets)
# Nombre nuevo (claro) + compat con releases viejas que usaban "Programa".
NOMBRE_ASSET_UPDATE = "ConsolaOBS-Actualizacion.zip"   # solo programa (lo usa el updater)
NOMBRE_ASSET_PROGRAMA = "ConsolaOBS-Programa.zip"      # compat (nombre anterior)
TIMEOUT_API_SEG = 15
CHUNK = 1024 * 256
# Espacio libre necesario = ZIP + lo descomprimido en temporal + margen.
FACTOR_ESPACIO = 2.3


class ErrorUpdate(Exception):
    pass


def formatear_tamano(n):
    """1572864000 -> '1.46 GB'. Nunca lanza."""
    try:
        n = float(n or 0)
        for unidad in ("B", "KB", "MB", "GB"):
            if n < 1024 or unidad == "GB":
                return f"{n:.0f} {unidad}" if unidad == "B" else f"{n:.2f} {unidad}"
            n /= 1024
    except Exception:
        pass
    return "?"


def _tupla(ver):
    """'v1.1.3' -> (1, 1, 3). Acepta con/sin 'v' y distinto largo."""
    try:
        partes = str(ver or "").strip().lstrip("vV").split(".")
        return tuple(int(p) for p in partes if p != "")
    except Exception:
        return ()


def comparar(instalada, remota):
    """-1 si remota es más nueva, 0 si iguales, 1 si instalada es más
    nueva. Pura y testeable. Nunca lanza."""
    try:
        a, b = _tupla(instalada), _tupla(remota)
        if not a or not b:
            return 0
        n = max(len(a), len(b))
        a += (0,) * (n - len(a))
        b += (0,) * (n - len(b))
        if b > a:
            return -1
        if b < a:
            return 1
        return 0
    except Exception:
        return 0


def _asset(datos, nombre):
    """(url, tamano) del asset con ese nombre, o ('', 0)."""
    for asset in (datos or {}).get("assets") or []:
        try:
            if str(asset.get("name") or "") == nombre:
                return (str(asset.get("browser_download_url") or ""),
                        int(asset.get("size") or 0))
        except Exception:
            continue
    return "", 0


def _parse_release(datos):
    """Extrae del JSON de /releases/latest:
       version, tag, notas,
       zip_url / tamano / completo -> el que se baja POR DEFECTO
         (Programa si existe, si no el completo),
       zip_completo_url / tamano_completo -> el completo (puede ser '').
    Pura y testeable. Lanza ErrorUpdate si falta algo."""
    try:
        tag = str((datos or {}).get("tag_name") or "")
        version = tag.lstrip("vV")
        if not _tupla(version):
            raise ErrorUpdate(f"Tag inválido en GitHub: {tag!r}")
        url_prog, tam_prog = _asset(datos, NOMBRE_ASSET_UPDATE)
        if not url_prog:
            url_prog, tam_prog = _asset(datos, NOMBRE_ASSET_PROGRAMA)  # compat
        url_full, tam_full = _asset(datos, NOMBRE_ASSET_CONSOLA)
        if not url_prog and not url_full:
            raise ErrorUpdate(
                f"La release {tag} no trae {NOMBRE_ASSET_UPDATE} ni {NOMBRE_ASSET_CONSOLA}.")
        if url_prog:
            zip_url, tamano, completo = url_prog, tam_prog, False
        else:
            zip_url, tamano, completo = url_full, tam_full, True
        return {"version": version, "tag": tag,
                "zip_url": zip_url, "tamano": tamano, "completo": completo,
                "zip_completo_url": url_full, "tamano_completo": tam_full,
                "notas": str((datos or {}).get("body") or "")}
    except ErrorUpdate:
        raise
    except Exception as e:
        raise ErrorUpdate(f"Respuesta inesperada de GitHub: {e}")


def ultima_release(timeout=TIMEOUT_API_SEG):
    """(info|None, error|None): info como la de _parse_release."""
    try:
        req = urllib.request.Request(URL_LATEST, headers={"User-Agent": "ConsolaOBS-updater"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
        return _parse_release(datos), None
    except ErrorUpdate as e:
        return None, str(e)
    except urllib.error.HTTPError as e:
        if getattr(e, "code", None) == 404:
            return None, "Todavía no hay releases publicadas en GitHub."
        return None, f"GitHub respondió HTTP {getattr(e, 'code', '?')}."
    except Exception:
        return None, ("Sin conexión con GitHub (revisá Internet). "
                      "El programa sigue funcionando igual.")


def hay_actualizacion():
    """(info|None, error|None): info sólo si la release es más nueva
    que la instalada."""
    info, error = ultima_release()
    if error or not info:
        return None, error
    try:
        if comparar(mod_version.VERSION, info["version"]) == -1:
            return info, None
        return None, None  # iguales (o instalada más nueva: dev)
    except Exception as e:
        return None, str(e)


def carpeta_descarga():
    """%TEMP%\\ConsolaOBS\\update (se crea sola)."""
    try:
        import tempfile
        ruta = os.path.join(tempfile.gettempdir(), "ConsolaOBS", "update")
        os.makedirs(ruta, exist_ok=True)
        return ruta
    except Exception:
        return os.path.abspath(".")


def espacio_libre_ok(tamano, carpeta=None):
    """(ok, mensaje). Antes de bajar: hace falta ZIP + descomprimido.
    Si no se puede medir, deja pasar (ok=True). Nunca lanza."""
    try:
        if not tamano or tamano <= 0:
            return True, ""
        carpeta = carpeta or carpeta_descarga()
        libre = shutil.disk_usage(carpeta).free
        necesario = int(tamano * FACTOR_ESPACIO)
        if libre < necesario:
            return False, (
                f"Falta espacio en disco: la actualización pesa {formatear_tamano(tamano)} "
                f"y hace falta tener libres unos {formatear_tamano(necesario)} en "
                f"{carpeta} (hay {formatear_tamano(libre)}). Liberá espacio, o usá la "
                f"actualización 'solo programa' si la release la trae.")
        return True, ""
    except Exception:
        return True, ""


def descargar(url, destino, progreso=None, timeout=60, tamano_esperado=0):
    """Baja la URL a 'destino' (.part + replace atómico). progreso =
    f(bajados, total). tamano_esperado (el 'size' que informa la API de
    GitHub) permite detectar descargas cortadas. Devuelve
    (ruta|None, error|None)."""
    tmp = destino + ".part"
    try:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        req = urllib.request.Request(url, headers={"User-Agent": "ConsolaOBS-updater"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except Exception:
                total = 0
            if not total:
                total = int(tamano_esperado or 0)
            bajados = 0
            with open(tmp, "wb") as f:
                while True:
                    bloque = resp.read(CHUNK)
                    if not bloque:
                        break
                    f.write(bloque)
                    bajados += len(bloque)
                    try:
                        if progreso:
                            progreso(bajados, total)
                    except Exception:
                        pass
        esperado = int(tamano_esperado or 0) or total
        if esperado and bajados != esperado:
            raise IOError(f"descarga incompleta: {formatear_tamano(bajados)} de "
                          f"{formatear_tamano(esperado)}")
        os.replace(tmp, destino)
        return destino, None
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        if isinstance(e, OSError) and getattr(e, "errno", None) == errno.ENOSPC:
            motivo = "se quedó sin espacio en disco"
        elif isinstance(e, urllib.error.HTTPError):
            motivo = f"GitHub respondió HTTP {e.code}"
        elif isinstance(e, (urllib.error.URLError, TimeoutError)) or "timed out" in str(e).lower():
            motivo = "se cortó la conexión o tardó demasiado"
        else:
            motivo = str(e)
        return None, f"No se pudo descargar: {motivo}. Tu instalación no se tocó."
