"""Configuración POR DEFECTO que viaja con el programa.

El orden de los pads, sus colores y el orden/colores de las fuentes se
guardan en config/ y son de cada PC (el updater no toca config/). Para
que una instalación nueva no arranque en blanco:

  - exportar(): copia la config actual de esta PC a defaults/ (lo hace
    solo armar_release.py al armar la Release, o a mano con
    guardar_defaults.py).
  - sembrar(): al arrancar, si en esta PC todavía NO existe un archivo
    de config, lo crea desde defaults/. Nunca pisa uno existente.

Sólo stdlib y sin estado de la app: lo usan también los scripts de
release.
"""
import json
import os

ARCHIVO_PADS = "config_soundboard.json"
ARCHIVO_INTERFAZ = "config_interfaz.json"

# De config_interfaz.json sólo viaja lo que NO depende de la PC: orden y
# colores de fuentes, tema y distribución. Quedan afuera la posición de la
# ventana, los volúmenes, la carpeta de OBS, la salida de audio, etc.
CLAVES_INTERFAZ = (
    "colores_fuentes", "orden_fuentes", "orden_fuentes_criterios",
    "fuentes_principales", "tema_interfaz", "num_pads_soundboard",
    "tamano_icono", "alto_tarjeta", "orden_paneles", "orientacion_paneles",
    # Panel de Efectos: secciones/favoritos, orden de grupos y el agrupado
    # por color.
    "secciones_sb", "lineas_secciones_sb", "secciones_ocultas_sb",
    "orden_grupos_sb", "agrupar_pads_por_color",
)

_CAMPOS_RUTA_PAD = ("archivo", "imagen", "nivel_archivo")


def _leer(ruta):
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else None
    except Exception:
        return None


def _escribir(ruta, datos):
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
        return True
    except Exception as e:
        print(f"No se pudo escribir {os.path.basename(ruta)}: {e}")
        return False


def _ruta_portable(ruta):
    """Una ruta absoluta de otra PC que pasa por una carpeta 'assets' se
    guarda como 'assets/...' (relativa al programa); lo demás queda igual."""
    if not isinstance(ruta, str) or not ruta:
        return ruta
    partes = ruta.replace("\\", "/").split("/")
    es_absoluta = ruta.startswith(("/", "\\")) or (len(ruta) > 1 and ruta[1] == ":")
    if not es_absoluta:
        return ruta.replace("\\", "/")
    indices = [i for i, p in enumerate(partes) if p.lower() == "assets"]
    if indices:
        return "/".join(["assets"] + partes[indices[-1] + 1:])
    return ruta


def _pads_portables(pads):
    salida = {}
    for clave, valor in pads.items():
        if isinstance(valor, dict):
            valor = dict(valor)
            for campo in _CAMPOS_RUTA_PAD:
                if valor.get(campo):
                    valor[campo] = _ruta_portable(valor[campo])
        salida[str(clave)] = valor
    return salida


def exportar(carpeta_config, carpeta_defaults):
    """config/ -> defaults/. Devuelve los nombres de archivo exportados.
    Si falta o está ilegible el origen, no toca el default anterior."""
    exportados = []
    pads = _leer(os.path.join(carpeta_config, ARCHIVO_PADS))
    if pads:
        if _escribir(os.path.join(carpeta_defaults, ARCHIVO_PADS), _pads_portables(pads)):
            exportados.append(ARCHIVO_PADS)
    interfaz = _leer(os.path.join(carpeta_config, ARCHIVO_INTERFAZ))
    if interfaz:
        filtrado = {k: v for k, v in interfaz.items() if k in CLAVES_INTERFAZ}
        if filtrado and _escribir(os.path.join(carpeta_defaults, ARCHIVO_INTERFAZ), filtrado):
            exportados.append(ARCHIVO_INTERFAZ)
    return exportados


def sembrar(carpeta_defaults, carpeta_config):
    """defaults/ -> config/, sólo para los archivos que todavía no existen
    en esta PC. Devuelve los nombres sembrados."""
    sembrados = []
    for nombre, claves in ((ARCHIVO_PADS, None), (ARCHIVO_INTERFAZ, CLAVES_INTERFAZ)):
        destino = os.path.join(carpeta_config, nombre)
        if os.path.exists(destino):
            continue
        datos = _leer(os.path.join(carpeta_defaults, nombre))
        if not datos:
            continue
        if claves is not None:
            datos = {k: v for k, v in datos.items() if k in claves}
            if not datos:
                continue
        if _escribir(destino, datos):
            sembrados.append(nombre)
    return sembrados
