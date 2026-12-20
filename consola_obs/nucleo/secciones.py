"""Secciones, favoritos y buscador del panel de Efectos de sonido.

Lógica pura, sin Tkinter: decide QUÉ pads se muestran y en qué grupos. La
interfaz (ui/soundboard.py) sólo dibuja lo que esto devuelve, así que todo
se prueba sin ventana.

Dónde vive cada dato:
  - Cada pad guarda en su propio diccionario de config_soundboard.json:
        "seccion":  id de la sección a la que pertenece (o ausente)
        "favorito": True si está marcado como favorito (o ausente)
    Así viajan solos con el pad cuando se arrastra, se inserta o se elimina
    otro (esas operaciones mueven el diccionario entero).
  - Las secciones en sí (id, nombre, color, orden), si se ven las líneas y
    cuáles están ocultas viven en config_interfaz.json, igual que las
    preferencias de Fuentes.

Un pad sin sonido (vacío) nunca tiene sección ni favorito.
"""
import re
import unicodedata

# Grupos "especiales" (no son secciones del usuario).
ID_FAVORITOS = "fav"
ID_LIBRE = "libre"
ID_CON_SECCION = "con_seccion"       # atajo para ocultar TODAS las secciones
NOMBRE_FAVORITOS = "Favoritos"
NOMBRE_LIBRE = "Sin sección"
NOMBRE_CON_SECCION = "Con sección"
COLOR_FAVORITOS = "#ffd600"
COLOR_LIBRE = "#7f8aa3"
COLOR_SECCION_DEFECTO = "#2979ff"

# Orden de los grupos. "secciones" significa "todas las secciones del
# usuario, en su orden". Se guarda en config_interfaz.json.
CLAVE_ORDEN_SECCIONES = "secciones"
# El orden que quiere el usuario: Favoritos → Sin sección → Con sección.
ORDEN_DEFAULT = (ID_FAVORITOS, ID_LIBRE, CLAVE_ORDEN_SECCIONES)
ORDEN_SIN_SECCION_PRIMERO = (ID_LIBRE, ID_FAVORITOS, CLAVE_ORDEN_SECCIONES)
ORDENES_PREDEFINIDOS = (
    ORDEN_DEFAULT,
    (ID_FAVORITOS, CLAVE_ORDEN_SECCIONES, ID_LIBRE),
    ORDEN_SIN_SECCION_PRIMERO,
    (ID_LIBRE, CLAVE_ORDEN_SECCIONES, ID_FAVORITOS),
    (CLAVE_ORDEN_SECCIONES, ID_LIBRE, ID_FAVORITOS),
)

MAX_NOMBRE = 40
MAX_SECCIONES = 50

CLAVE_SECCION = "seccion"
CLAVE_FAVORITO = "favorito"


# ------------------------------------------------------------------
# Texto
# ------------------------------------------------------------------
def normalizar(texto):
    """Minúsculas, sin tildes y con espacios colapsados: 'Incómodo ' ->
    'incomodo'. Es lo que se compara en el buscador."""
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().casefold()


def _limpiar_nombre(nombre):
    s = re.sub(r"\s+", " ", str(nombre or "")).strip()
    return s[:MAX_NOMBRE]


def coincide(consulta, *textos):
    """¿La consulta (ya escrita por el usuario) aparece en alguno de los
    textos? Cada palabra de la consulta debe estar en algún texto, en
    cualquier orden. Consulta vacía = coincide todo."""
    palabras = normalizar(consulta).split(" ")
    palabras = [p for p in palabras if p]
    if not palabras:
        return True
    pajar = " ".join(normalizar(t) for t in textos if t)
    return all(p in pajar for p in palabras)


# ------------------------------------------------------------------
# Secciones (lista de {"id", "nombre", "color"})
# ------------------------------------------------------------------
def limpiar_secciones(crudo):
    """Valida lo leído del JSON: descarta basura, ids repetidos y nombres
    vacíos. Nunca lanza."""
    salida, vistos = [], set()
    if not isinstance(crudo, list):
        return salida
    for s in crudo:
        if not isinstance(s, dict):
            continue
        sid = s.get("id")
        nombre = _limpiar_nombre(s.get("nombre"))
        if not isinstance(sid, str) or not sid or sid in vistos or not nombre:
            continue
        if sid in (ID_FAVORITOS, ID_LIBRE):
            continue
        color = s.get("color")
        if not (isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)):
            color = COLOR_SECCION_DEFECTO
        vistos.add(sid)
        salida.append({"id": sid, "nombre": nombre, "color": color})
        if len(salida) >= MAX_SECCIONES:
            break
    return salida


def _id_nuevo(secciones):
    usados = {s["id"] for s in secciones}
    n = 1
    while f"s{n}" in usados:
        n += 1
    return f"s{n}"


def buscar_seccion(secciones, sid):
    for s in secciones:
        if s["id"] == sid:
            return s
    return None


def agregar(secciones, nombre, color=None):
    """Agrega una sección al final. Devuelve la sección nueva, o None si
    el nombre está vacío o ya hay demasiadas."""
    nombre = _limpiar_nombre(nombre)
    if not nombre or len(secciones) >= MAX_SECCIONES:
        return None
    nueva = {"id": _id_nuevo(secciones), "nombre": nombre,
             "color": color or COLOR_SECCION_DEFECTO}
    secciones.append(nueva)
    return nueva


def renombrar(secciones, sid, nombre):
    s = buscar_seccion(secciones, sid)
    nombre = _limpiar_nombre(nombre)
    if s is None or not nombre:
        return False
    s["nombre"] = nombre
    return True


def recolorear(secciones, sid, color):
    s = buscar_seccion(secciones, sid)
    if s is None or not color:
        return False
    s["color"] = color
    return True


def mover(secciones, sid, delta):
    """Sube (delta=-1) o baja (delta=+1) una sección. False si no se pudo."""
    for i, s in enumerate(secciones):
        if s["id"] == sid:
            j = i + delta
            if 0 <= j < len(secciones):
                secciones[i], secciones[j] = secciones[j], secciones[i]
                return True
            return False
    return False


def eliminar(secciones, config_sb, sid):
    """Quita la sección y deja SUS PADS SIN SECCIÓN (los sonidos no se
    borran nunca). Devuelve cuántos pads quedaron sin sección."""
    antes = len(secciones)
    secciones[:] = [s for s in secciones if s["id"] != sid]
    if len(secciones) == antes:
        return 0
    liberados = 0
    for datos in config_sb.values():
        if isinstance(datos, dict) and datos.get(CLAVE_SECCION) == sid:
            datos.pop(CLAVE_SECCION, None)
            liberados += 1
    return liberados


# ------------------------------------------------------------------
# Pads
# ------------------------------------------------------------------
def _tiene_sonido(datos):
    return isinstance(datos, dict) and bool(datos.get("archivo"))


def es_favorito(datos):
    return _tiene_sonido(datos) and datos.get(CLAVE_FAVORITO) is True


def seccion_de_pad(config_sb, indice, secciones):
    """Id de la sección VÁLIDA del pad, o None (sin sección, vacío, o la
    sección ya no existe)."""
    datos = config_sb.get(str(indice))
    if not _tiene_sonido(datos):
        return None
    sid = datos.get(CLAVE_SECCION)
    if sid and buscar_seccion(secciones, sid) is not None:
        return sid
    return None


def alternar_favorito(config_sb, indice):
    """Marca/desmarca el favorito. Devuelve el estado nuevo, o None si el
    pad no tiene sonido (no se puede)."""
    datos = config_sb.get(str(indice))
    if not _tiene_sonido(datos):
        return None
    if datos.get(CLAVE_FAVORITO) is True:
        datos.pop(CLAVE_FAVORITO, None)
        return False
    datos[CLAVE_FAVORITO] = True
    return True


def asignar_seccion(config_sb, indice, sid):
    """Pone al pad en la sección sid (None = sin sección). False si el pad
    no tiene sonido."""
    datos = config_sb.get(str(indice))
    if not _tiene_sonido(datos):
        return False
    if sid:
        datos[CLAVE_SECCION] = sid
    else:
        datos.pop(CLAVE_SECCION, None)
    return True


def intercambiar_secciones(config_sb, a, b):
    """Se llama DESPUÉS de intercambiar los diccionarios de dos pads al
    arrastrar uno sobre otro. Sin esto, soltar un pad sobre uno de otra
    sección no se vería (cada uno conservaría su sección). Con esto, cada
    pad toma la sección del lugar al que va: el arrastre se ve como un
    intercambio real. Un lugar vacío cuenta como 'sin sección'."""
    da, db = config_sb.get(str(a)), config_sb.get(str(b))
    sa = da.get(CLAVE_SECCION) if isinstance(da, dict) else None
    sb = db.get(CLAVE_SECCION) if isinstance(db, dict) else None
    # Los dicts ya están intercambiados: da es el pad que ahora está en
    # el lugar a (venía de b, así que trae la sección de b: sa). Cada pad
    # debe llevar la sección del lugar al que fue, o sea la que tenía el
    # pad que ocupaba ese lugar: da toma la de db y viceversa.
    for datos, sid in ((da, sb), (db, sa)):
        if isinstance(datos, dict) and datos.get("archivo"):
            if sid:
                datos[CLAVE_SECCION] = sid
            else:
                datos.pop(CLAVE_SECCION, None)


# ------------------------------------------------------------------
# Orden de los grupos
# ------------------------------------------------------------------
def normalizar_orden(crudo):
    """Una permutación válida de (fav, secciones, libre). Acepta basura del
    JSON y lista incompleta: completa con el orden por defecto."""
    validos = {ID_FAVORITOS, CLAVE_ORDEN_SECCIONES, ID_LIBRE}
    if isinstance(crudo, (list, tuple)):
        dados = [x for x in crudo if x in validos]
    else:
        dados = []
    vistos, salida = set(), []
    for x in dados + list(ORDEN_DEFAULT):
        if x not in vistos:
            vistos.add(x)
            salida.append(x)
    return tuple(salida[:3])


def orden_es(crudo, deseado):
    return normalizar_orden(crudo) == tuple(deseado)


# ------------------------------------------------------------------
# Armado de grupos
# ------------------------------------------------------------------
def construir_grupos(num_pads, config_sb, secciones, ocultas=(), consulta="", orden=None):
    """Decide qué se dibuja y en qué orden. Devuelve una lista de grupos:
        {"id", "nombre", "color", "indices": [...], "copia": bool,
         "encabezado": bool}
    - Orden: por defecto Favoritos (copias), Sin sección y después las
      secciones ("con sección"); se puede cambiar con `orden` (ver
      ORDENES_PREDEFINIDOS). "Sin sección primero" es
      ORDEN_SIN_SECCION_PRIMERO.
    - Dentro de cada grupo los pads van por índice.
    - Los grupos ocultos no salen... salvo al buscar: ahí se ignoran TODAS
      las oculturas de secciones (incluido el atajo ID_CON_SECCION) y la de
      Sin sección, para poder encontrar cualquier sonido por su nombre o
      por el nombre de su sección. Los Favoritos ocultos siguen ocultos
      para no ver todo duplicado.
    - ID_CON_SECCION en `ocultas` es un atajo para ocultar todas las
      secciones a la vez (el modo "el resto se busca").
    - Con búsqueda sólo salen pads con sonido cuyo nombre coincide o cuya
      sección coincide por nombre; los grupos sin resultados se omiten.
    - Sin secciones y sin favoritos el resultado es un único grupo con
      todos los pads, y sin encabezado: igual que antes de existir esto.
    """
    ocultas = set(ocultas or ())
    orden = normalizar_orden(orden)
    buscando = bool(normalizar(consulta))
    por_seccion = {s["id"]: [] for s in secciones}
    libres, favoritos = [], []

    for i in range(num_pads):
        datos = config_sb.get(str(i))
        sid = seccion_de_pad(config_sb, i, secciones)
        en_resto = True
        en_fav = es_favorito(datos)
        if buscando:
            if not _tiene_sonido(datos):
                continue
            sec = buscar_seccion(secciones, sid) if sid else None
            # "Sin sección" sólo es un nombre buscable si ese grupo tiene
            # encabezado, o sea, si hay otras secciones.
            nombre_sec = sec["nombre"] if sec else (NOMBRE_LIBRE if secciones else "")
            en_resto = coincide(consulta, datos.get("nombre"), nombre_sec)
            # Favoritos funciona como una sección más: buscar "favoritos"
            # trae todo ese grupo; buscar un nombre trae sólo los que coinciden.
            en_fav = en_fav and (en_resto or coincide(consulta, NOMBRE_FAVORITOS))
            if not en_resto and not en_fav:
                continue
        if en_fav:
            favoritos.append(i)
        if en_resto:
            if sid:
                por_seccion[sid].append(i)
            else:
                libres.append(i)

    grupos = []
    if favoritos and ID_FAVORITOS not in ocultas:
        grupos.append({"id": ID_FAVORITOS, "nombre": NOMBRE_FAVORITOS,
                       "color": COLOR_FAVORITOS, "indices": favoritos,
                       "copia": True, "encabezado": True})
    for s in secciones:
        if (s["id"] in ocultas or ID_CON_SECCION in ocultas) and not buscando:
            continue
        idx = por_seccion[s["id"]]
        if buscando and not idx:
            continue
        grupos.append({"id": s["id"], "nombre": s["nombre"], "color": s["color"],
                       "indices": idx, "copia": False, "encabezado": True})
    if libres and not (ID_LIBRE in ocultas and not buscando):
        grupos.append({"id": ID_LIBRE, "nombre": NOMBRE_LIBRE,
                       "color": COLOR_LIBRE, "indices": libres,
                       "copia": False, "encabezado": True})

    # Aplicar el orden elegido (Favoritos / secciones / Sin sección).
    grupos.sort(key=lambda g: orden.index(
        CLAVE_ORDEN_SECCIONES if g["id"] not in (ID_FAVORITOS, ID_LIBRE) else g["id"]))

    # Un único grupo "Sin sección" y nada más: es el panel de siempre.
    if len(grupos) == 1 and grupos[0]["id"] == ID_LIBRE:
        grupos[0]["encabezado"] = False
    return grupos


def contar_por_grupo(num_pads, config_sb, secciones):
    """{id: cantidad} de pads con sonido en cada grupo, para los menús."""
    cuenta = {ID_FAVORITOS: 0, ID_LIBRE: 0}
    cuenta.update({s["id"]: 0 for s in secciones})
    for i in range(num_pads):
        datos = config_sb.get(str(i))
        if not _tiene_sonido(datos):
            continue
        if es_favorito(datos):
            cuenta[ID_FAVORITOS] += 1
        sid = seccion_de_pad(config_sb, i, secciones)
        cuenta[sid or ID_LIBRE] += 1
    return cuenta


def contar_con_seccion(num_pads, config_sb, secciones):
    """Total de pads con sonido que tienen una sección válida (para el
    menú del atajo «ocultar todos los con sección»)."""
    return sum(1 for i in range(num_pads)
               if seccion_de_pad(config_sb, i, secciones))


# ------------------------------------------------------------------
# Preferencias (config_interfaz.json)
# ------------------------------------------------------------------
def leer_preferencias(cfg):
    """(secciones, mostrar_lineas, ocultas) desde el dict de config_interfaz."""
    cfg = cfg if isinstance(cfg, dict) else {}
    secciones = limpiar_secciones(cfg.get("secciones_sb"))
    lineas = cfg.get("lineas_secciones_sb", True)
    if not isinstance(lineas, bool):
        lineas = True
    crudo = cfg.get("secciones_ocultas_sb", [])
    validos = {s["id"] for s in secciones} | {ID_FAVORITOS, ID_LIBRE, ID_CON_SECCION}
    ocultas = {x for x in crudo if isinstance(x, str) and x in validos} \
        if isinstance(crudo, list) else set()
    return secciones, lineas, ocultas


def leer_orden(cfg):
    """Orden de los grupos desde config_interfaz.json (siempre válido)."""
    cfg = cfg if isinstance(cfg, dict) else {}
    return normalizar_orden(cfg.get("orden_grupos_sb"))


def preferencias_a_config(secciones, lineas, ocultas, orden=None):
    datos = {
        "secciones_sb": [dict(s) for s in secciones],
        "lineas_secciones_sb": bool(lineas),
        "secciones_ocultas_sb": sorted(ocultas),
    }
    if orden is not None:
        datos["orden_grupos_sb"] = list(normalizar_orden(orden))
    return datos
