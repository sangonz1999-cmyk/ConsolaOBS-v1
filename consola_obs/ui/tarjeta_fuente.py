import math
import threading
import tkinter as tk

from tkinter import messagebox, simpledialog
from tkinter import font as tkfont

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import configuracion as mod_configuracion
from consola_obs import utilidades as mod_utilidades
from consola_obs.obs import cliente as mod_obs_cliente
from consola_obs.obs import eventos as mod_obs_eventos
from consola_obs.nucleo import servicio_obs as mod_servicio
from consola_obs.nucleo import modelo as mod_modelo
from consola_obs.ui import filtros as mod_audio_filtros
from consola_obs.ui import propiedades as mod_audio_propiedades
from consola_obs.ui import dibujo as mod_ui_dibujo
from consola_obs.ui import medidores as mod_ui_medidores
from consola_obs.ui import menu_moderno
from consola_obs.ui import ventana as mod_ui_ventana


class _FaderOBS:
    """Fader vertical estilo OBS (tema Moderna): pista oscura, relleno
    azul y perilla circular blanca. Misma interfaz mínima que el
    tk.Scale que reemplaza (get/set/pack/bind), para que el resto del
    programa no cambie."""
    ANCHO = 30
    PILDORA_ANCHO = 14
    PILDORA_ALTO = 28
    # Recorrido más largo que la barra de nivel (como en OBS).
    FADER_EXTRA_PX = 40
    # La pista deja arriba y abajo justo la mitad de la pastilla: la
    # pastilla llega hasta los extremos sin cortarse.
    # Pista negra (no gris) y marcas perpendiculares grises.
    COLOR_PISTA = "#0a0a0a"
    COLOR_MARCA_FADER = "#565c6c"
    COLOR_LLENO_FADER = "#4365cb"
    MARCAS_FADER_DB = (0, -10, -20, -30, -40, -50)

    def __init__(self, parent, alto, bg, al_cambiar):
        self.alto = max(60, int(alto) + self.FADER_EXTRA_PX + self.PILDORA_ALTO)
        self.al_cambiar = al_cambiar
        self._db = -60.0
        # La pastilla viaja contenida entre los extremos de la pista:
        # toca los bordes sin sobrepasarlos.
        self._margen = self.PILDORA_ALTO
        self.canvas = tk.Canvas(parent, width=self.ANCHO, height=self.alto,
                                bg=bg, highlightthickness=0, cursor="hand2")
        cx = self.ANCHO / 2
        self._cx = cx
        m = self._margen
        # La pista va de mitad de pastilla a mitad de pastilla (el viaje
        # es más corto: la pastilla queda contenida).
        pb = self.PILDORA_ALTO // 2
        foto_pista = mod_ui_dibujo._imagen_pista_fader(
            self.alto - pb * 2, self.COLOR_PISTA, self.COLOR_LLENO_FADER)
        if foto_pista is not None:
            self.canvas.imagen_pista = foto_pista
            self.canvas.create_image(cx - 4, pb, anchor="nw", image=foto_pista)
            self.id_fill_cap = None
        else:
            # Sin Pillow: pista y puntas con primitivas de canvas.
            self.canvas.create_rectangle(cx - 2, pb, cx + 2, self.alto - pb,
                                         fill=self.COLOR_PISTA, outline="")
            self.canvas.create_oval(cx - 2, pb - 2, cx + 2, pb + 2,
                                    fill=self.COLOR_PISTA, outline="")
            self.canvas.create_oval(cx - 2, self.alto - pb - 2, cx + 2, self.alto - pb + 2,
                                    fill=self.COLOR_PISTA, outline="")
            self.canvas.create_oval(cx - 2, self.alto - pb - 2, cx + 2, self.alto - pb + 2,
                                    fill=self.COLOR_LLENO_FADER, outline="")
            self.id_fill_cap = self.canvas.create_oval(
                cx - 2, self.alto - pb - 2, cx + 2, self.alto - pb + 2,
                fill=self.COLOR_LLENO_FADER, outline="")
        self.id_fill = self.canvas.create_rectangle(
            cx - 2, self.alto - pb, cx + 2, self.alto - pb,
            fill=self.COLOR_LLENO_FADER, outline="")
        # Marcas sobre el largo total de la pista (el 0 arriba del todo),
        # independientes del recorrido de la pastilla.
        _span_pista = self.alto - self.PILDORA_ALTO
        for _db_marca in self.MARCAS_FADER_DB:
            _y = self.PILDORA_ALTO // 2 + (-_db_marca / 60.0) * _span_pista
            for _lado in (-1, 1):
                self.canvas.create_line(
                    cx + _lado * 3, _y, cx + _lado * 7, _y,
                    fill=self.COLOR_MARCA_FADER, width=2)
        foto = mod_ui_dibujo._imagen_pildora_blanca(self.PILDORA_ANCHO, self.PILDORA_ALTO)
        if foto is not None:
            self.canvas.imagen_perilla = foto
            self.id_handle = self.canvas.create_image(cx, self.alto - m, image=foto)
            self._handle_es_foto = True
        else:
            # Sin Pillow: un óvalo en caja alargada ya es una pastilla
            # (con los bordes de siempre, pero la forma correcta).
            self.id_handle = self.canvas.create_oval(
                cx - self.PILDORA_ANCHO / 2, self.alto - m - self.PILDORA_ALTO / 2,
                cx + self.PILDORA_ANCHO / 2, self.alto - m + self.PILDORA_ALTO / 2,
                fill="#f2f5fa", outline="#9aa4b2")
            self._handle_es_foto = False
        self.canvas.bind("<ButtonPress-1>", self._al_arrastrar)
        self.canvas.bind("<B1-Motion>", self._al_arrastrar)

    def _recorrido(self):
        return max(1, self.alto - 2 * self._margen)

    def _y_de_db(self, db):
        db = max(-60.0, min(0.0, db))
        return self._margen + (-db / 60.0) * self._recorrido()

    def _db_de_y(self, y):
        t = (max(self._margen, min(self.alto - self._margen, y)) - self._margen) / self._recorrido()
        return round(max(-60.0, min(0.0, -t * 60.0)) * 2) / 2

    def set(self, db):
        try:
            self._db = max(-60.0, min(0.0, float(db)))
        except Exception:
            self._db = -60.0
        self._repintar()

    def get(self):
        return self._db

    def pack(self, *args, **kwargs):
        return self.canvas.pack(*args, **kwargs)

    def bind(self, *args, **kwargs):
        return self.canvas.bind(*args, **kwargs)

    def _repintar(self):
        y = self._y_de_db(self._db)
        pw, ph = self.PILDORA_ANCHO, self.PILDORA_ALTO
        m = self._margen
        # El relleno arranca en el borde superior de la pastilla: a 0 dB
        # llega hasta arriba del todo sin que la pastilla se pase.
        arriba = max(m - ph // 2, y - ph // 2)
        self.canvas.coords(self.id_fill, self._cx - 2, arriba, self._cx + 2, self.alto - self.PILDORA_ALTO // 2)
        if self.id_fill_cap is not None:
            self.canvas.coords(self.id_fill_cap, self._cx - 2, arriba - 2, self._cx + 2, arriba + 2)
        if self._handle_es_foto:
            self.canvas.coords(self.id_handle, self._cx, y)
        else:
            self.canvas.coords(self.id_handle, self._cx - pw / 2, y - ph / 2, self._cx + pw / 2, y + ph / 2)

    def _al_arrastrar(self, event):
        self.set(self._db_de_y(event.y))
        try:
            self.al_cambiar(self._db)
        except Exception:
            pass


def _ancho_preferido_fuente():
    """Ancho 'de catálogo' (mínimo) de una tarjeta de fuente, según el
    tamaño de ícono elegido (Chico/Mediano/Grande) y el factor de escala
    de ventana actual, SIN estirar todavía para llenar la fila."""
    return mod_utilidades.medida_actual()["fuente_ancho"]


def _ancho_contenedor_fuente():
    """Ancho real (con su padding) que ocupa una tarjeta de fuente en la
    grilla: tarjeta + sombra (18) + padx de grilla (6+6). Es el paso de
    columna que usa _reubicar_fuentes, así el cálculo de columnas
    coincide con lo que se ve y la tarjeta que no entra baja de fila
    en vez de quedar tapada."""
    return _ancho_preferido_fuente() + 30                  


def _columnas_disponibles_fuentes():
    """Cuántas tarjetas de fuente entran por fila: piso estricto, sin
    tolerancia más que 2px. Apenas una tarjeta quedaría tapada (aunque
    sea un píxel más allá de esos 2px), baja a la fila de abajo. Así
    ninguna fuente queda nunca a medio ver ni se oculta: siempre se
    ve entera, en su fila."""
    ancho_disponible = E.canvas.winfo_width()
    celda = _ancho_contenedor_fuente()
    if ancho_disponible <= 1 or celda <= 0:
        return E.columnas_fuentes
    return max(1, int((ancho_disponible + 2) // celda))


def _ancho_celda_fuentes():
    """Ancho de cada tarjeta de fuente: SIEMPRE el tamaño 'de catálogo'
    para el tamaño de ícono elegido (Chico/Mediano/Grande) y el factor
    de escala de ventana actual (ver _ancho_preferido_fuente). Las
    tarjetas ya NO se estiran ni se achican para llenar el ancho
    disponible del panel -antes sí lo hacían, lo que hacía que cada
    fuente pareciera "redimensionarse sola" al mover el borde de la
    ventana-. Lo único que cambia con el ancho disponible es CUÁNTAS
    tarjetas entran por fila (ver _columnas_disponibles_fuentes): si
    deja de entrar una columna entera, esa tarjeta pasa a la fila de
    abajo tal cual estaba, sin cambiar de tamaño."""
    return _ancho_preferido_fuente()


def _tiene_tarjeta_viva(nombre):
    try:
        w = (E.fuentes or {}).get(nombre)
        if not w:
            return False
        sombra = w.get("tarjeta_sombra")
        if sombra is None:
            return False
        return bool(sombra.winfo_exists())
    except Exception:
        return False


def _filas_con_corte(nombres, columnas, corte):
    """Puro y testeable: reparte 'nombres' en filas con una fila de
    DIVISOR entre el grupo de arriba (los primeros 'corte') y el resto.
    Devuelve ([(nombre, fila, col)], fila_divisor_o_None). Si el corte
    no parte en dos grupos no vacíos, no hay divisor."""
    try:
        columnas = max(1, int(columnas))
    except Exception:
        columnas = 1
    try:
        corte = max(0, int(corte))
    except Exception:
        corte = 0
    try:
        nombres = list(nombres or [])
    except Exception:
        return [], None
    if corte <= 0 or corte >= len(nombres):
        return ([(n, i // columnas, i % columnas) for i, n in enumerate(nombres)],
                None)
    filas_arriba = (corte + columnas - 1) // columnas
    pos = [(n, i // columnas, i % columnas) for i, n in enumerate(nombres[:corte])]
    pos += [(n, (i // columnas) + filas_arriba + 1, i % columnas)
            for i, n in enumerate(nombres[corte:])]
    return pos, filas_arriba


ETIQUETA_DIVISOR = {
    "filtros": "↑ CON FILTROS",
    "favoritos": "↑ FAVORITOS",
    "colores": "↑ CON COLORES",
    "activas": "↑ ACTIVAS",
    "escena": "↑ ESCENA ACTUAL",
}


def _contexto_orden():
    """Auxiliares del orden en un dict, para no calcular dos veces lo
    mismo entre _clave (ordenar) y _grupo_primero (cortar)."""
    try:
        criterios = _criterios_orden_activos()
    except Exception:
        criterios = []
    try:
        _orden_esc = list(getattr(E, "orden_escena_actual", None) or [])
    except Exception:
        _orden_esc = []
    try:
        favs = set(E.fuentes_principales or set())
    except Exception:
        favs = set()
    try:
        con_color = set((E.colores_fuentes or {}).keys())
    except Exception:
        con_color = set()
    try:
        con_filtros = set(getattr(E, "filtros_activos", None) or set())
    except Exception:
        con_filtros = set()
    return {"criterios": criterios,
            "pos_escena": {n: i for i, n in enumerate(_orden_esc)},
            "favs": favs, "con_color": con_color, "con_filtros": con_filtros}


def _grupo_primero(nombre, ctx):
    """Nivel del PRIMER criterio activo para 'nombre' (0 = grupo de
    arriba). None si no hay criterio o el primero no agrupa (el
    alfabético ordena todo parejo: ahí no hay divisor)."""
    try:
        criterios = ctx.get("criterios") or []
        if not criterios:
            return None
        c0 = criterios[0]
        if c0 == "filtros":
            return 0 if nombre in ctx.get("con_filtros", set()) else 1
        if c0 == "favoritos":
            return 0 if nombre in ctx.get("favs", set()) else 1
        if c0 == "colores":
            # Mismo niveles que _clave: con color y activa arriba.
            if nombre in ctx.get("con_color", set()) and _fuente_activa(nombre):
                return 0
            if not _fuente_activa(nombre):
                return 2
            return 1
        if c0 == "activas":
            return 0 if _fuente_activa(nombre) else 1
        if c0 == "escena":
            return 0 if nombre in ctx.get("pos_escena", {}) else 1
        return None
    except Exception:
        return None


def _corte_grupo(orden):
    """Dónde va la línea (0 = sin divisor). Si la escena está prendida,
    la línea es SIEMPRE la suya: tras la ÚLTIMA fuente al aire (debajo
    no hay ninguna al aire), sin importar los demás criterios, que sólo
    ordenan. Si no, corta tras el grupo de arriba del primer criterio.
    Las ocultas van siempre al fondo y NO cuentan para el corte: si no,
    al ocultar una fuente de arriba la oculta quedaba última pero seguía
    contando como 'en escena', el corte llegaba al final y el divisor
    desaparecía. Nunca lanza."""
    try:
        ctx = _contexto_orden()
        criterios = ctx.get("criterios") or []
        lista = list(orden or [])
        if not criterios or not lista:
            return 0
        try:
            ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        except Exception:
            ocultas = set()
        # Sólo las visibles deciden el corte; las ocultas quedan debajo
        # del divisor (van al fondo por orden_visible_fuentes).
        visibles = [n for n in lista if n not in ocultas]
        if not visibles:
            return 0
        if "escena" in criterios:
            ultimo = -1
            for i, nombre in enumerate(visibles):
                if nombre in ctx.get("pos_escena", {}):
                    ultimo = i
            corte = ultimo + 1
        else:
            if _grupo_primero(visibles[0], ctx) != 0:
                return 0
            corte = 0
            for nombre in visibles:
                if _grupo_primero(nombre, ctx) == 0:
                    corte += 1
                else:
                    break
        if corte <= 0 or corte >= len(lista):
            return 0
        return corte
    except Exception:
        return 0


def _posiciones_grilla(orden, columnas):
    """([(nombre, fila, col)], fila_divisor_o_None) DENSAS: salta los
    nombres sin tarjeta viva para no dejar huecos (antes el índice venía
    del enumerate y un nombre sin tarjeta consumía celda vacía). El corte
    se calcula sobre las presentes (ver _corte_grupo + _filas_con_corte).
    Nunca lanza."""
    try:
        presentes = [n for n in (orden or []) if _tiene_tarjeta_viva(n)]
    except Exception:
        try:
            presentes = list(orden or [])
        except Exception:
            return [], None
    try:
        return _filas_con_corte(presentes, columnas, _corte_grupo(presentes))
    except Exception:
        try:
            columnas = max(1, int(columnas))
        except Exception:
            columnas = 1
        return ([(n, i // columnas, i % columnas) for i, n in enumerate(presentes)],
                None)


def _fila_col_fuente(nombre):
    """Posición (fila, columna) de una fuente dentro de la grilla, según
    el orden VISIBLE (manual + criterio) y la cantidad de columnas que
    entran en el ancho actual. Las tarjetas se acomodan en varias filas,
    en vez de una sola fila larga con scroll horizontal, para que entren
    todas en pantalla."""
    if nombre not in E.orden_fuentes:
        E.orden_fuentes.append(nombre)
    try:
        _pos, _div = _posiciones_grilla(orden_visible_fuentes(), E.columnas_fuentes)
        for _n, _f, _c in _pos:
            if _n == nombre:
                return _f, _c
        raise ValueError(nombre)
    except Exception:
        pass
    try:
        idx = E.orden_fuentes.index(nombre)
    except Exception:
        idx = 0
    columnas = max(1, E.columnas_fuentes)
    return idx // columnas, idx % columnas


CRITERIOS_ORDEN_FUENTES = (
    ("filtros", "Con filtros primero"),
    ("favoritos", "Favoritos primero"),
    ("colores", "Con colores primero"),
    ("activas", "Activas primero"),
    ("escena", "Escena actual primero"),
    ("alfabetico", "Alfabético"),
)
# Prioridad = el orden de la tupla (el alfabético cierra como desempate).


def _criterios_orden_activos():
    """Claves activas en orden de prioridad (no de clickeo)."""
    try:
        lista = set(getattr(E, "orden_fuentes_criterios", None) or [])
    except Exception:
        return []
    return [c for c, _t in CRITERIOS_ORDEN_FUENTES if c in lista]


def _es_oculta(nombre):
    """True si la fuente está oculta (Fase 3). Nunca lanza."""
    try:
        return nombre in (getattr(E, "fuentes_ocultas", None) or set())
    except Exception:
        return False


def _fuente_activa(nombre):
    """Activa = prendida Y en escena: el espejo del gris de la tarjeta
    (atenuado = muted o fuera de escena). Se calcula en fresco para que
    el toggle de mute reordene ya, sin esperar al repintado. Sin
    widgets o sin dato: activa (no se castiga lo desconocido).
    Una fuente oculta (Fase 3) nunca cuenta como activa, aunque alguien
    la desmutee a mano desde OBS: sigue al fondo hasta desocultarla."""
    try:
        if _es_oculta(nombre):
            return False
        widgets = E.fuentes.get(nombre)
        if not widgets:
            return True
        try:
            if bool(widgets.get("muted", False)):
                return False
        except Exception:
            pass
        # Espejo del gris (ver _actualizar_estado_gris): la principal
        # fuera de escena NO es activa, aunque tenga el borde.
        try:
            if not E.escena_actual_obtenida:
                return True
        except Exception:
            return True
        try:
            return nombre in (E.escena_actual_nombres or set())
        except Exception:
            return True
    except Exception:
        return True


def _nombre_mostrado_fuente(nombre):
    try:
        widgets = E.fuentes.get(nombre) or {}
        return str(widgets.get("nombre_visible") or nombre)
    except Exception:
        return str(nombre)


def _partir_ocultas(base, ocultas):
    """Parte 'base' en (visibles, ocultas_en_orden), conservando el
    orden manual en ambas. Pura y testeable sin Tk ni globales."""
    try:
        set_ocultas = set(ocultas or set())
    except Exception:
        set_ocultas = set()
    try:
        lista = list(base or [])
    except Exception:
        return [], []
    visibles = [n for n in lista if n not in set_ocultas]
    ocult_lista = [n for n in lista if n in set_ocultas]
    return visibles, ocult_lista


def orden_visible_fuentes():
    """Orden manual + criterio + ocultas: la lista a dibujar. Estable
    (los empates conservan el orden manual del drag & drop). Las
    ocultas (Fase 3) van siempre al fondo sin importar el criterio, o
    se excluyen si el toggle está apagado. Nunca lanza."""
    try:
        base = [n for n in (E.orden_fuentes or [])]
    except Exception:
        base = []
    try:
        ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
    except Exception:
        ocultas = set()
    visibles, ocult_lista = _partir_ocultas(base, ocultas)
    ctx = _contexto_orden()
    criterios = ctx.get("criterios") or []
    if criterios:
        favs = ctx.get("favs", set())
        con_color = ctx.get("con_color", set())
        con_filtros = ctx.get("con_filtros", set())
        pos_escena = ctx.get("pos_escena", {})

        def _clave(n):
            clave = []
            if "filtros" in criterios:
                clave.append(0 if n in con_filtros else 1)
            if "favoritos" in criterios:
                clave.append(0 if n in favs else 1)
            if "colores" in criterios:
                # El gris (muteada o fuera de escena) NO cuenta como
                # color: va en un nivel propio, debajo hasta de las de
                # color por defecto sin mutear.
                if n in con_color and _fuente_activa(n):
                    clave.append(0)
                elif not _fuente_activa(n):
                    clave.append(2)
                else:
                    clave.append(1)
            if "activas" in criterios:
                clave.append(0 if _fuente_activa(n) else 1)
            if "escena" in criterios:
                # Orden del OBS (posición en escena; resto al fondo,
                # estable = manual). Tupla de 2 para comparar parejo.
                # OJO: la escena NO domina el orden (eso lo deciden todos
                # los criterios juntos); sólo pone la línea divisoria.
                if n in pos_escena:
                    clave.append((0, pos_escena[n]))
                else:
                    clave.append((1, 0))
            if "alfabetico" in criterios:
                clave.append(_nombre_mostrado_fuente(n).lower())
            return tuple(clave)

        try:
            visibles = sorted(visibles, key=_clave)
        except Exception:
            pass
    if not getattr(E, "mostrar_inactivas", True):
        # Sólo se sacan las que están en gris por ser de OTRA escena (no
        # están en la que está al aire). Las muteadas NO cuentan; las
        # ocultas tienen su propio interruptor (más abajo).
        visibles = [n for n in visibles if not _es_inactiva(n)]
    try:
        mostrar = bool(getattr(E, "mostrar_ocultas", True))
    except Exception:
        mostrar = True
    if mostrar:
        visibles = visibles + [n for n in ocult_lista]
    return visibles


def _es_inactiva(nombre):
    """True si la fuente no está en la escena que está al aire (se ve en
    gris por eso). Estar muteada NO la hace inactiva, y las ocultas no
    cuentan (tienen su propio estado). Una fuente sin tarjeta todavía no
    se considera inactiva."""
    try:
        widgets = E.fuentes.get(nombre)
        if not widgets or widgets.get("oculta"):
            return False
        return not bool(widgets.get("en_escena", True))
    except Exception:
        return False


def _guardar_orden_fuentes():
    try:
        try:
            previo = dict(getattr(E, "_estado_previo_oculta", None) or {})
        except Exception:
            previo = {}
        # Sólo se persiste lo serializable (bool + str por fuente).
        previo_limpio = {}
        try:
            for k, v in previo.items():
                if not isinstance(k, str) or not isinstance(v, dict):
                    continue
                previo_limpio[k] = {
                    "muted": bool(v.get("muted", False)),
                    "monitor": str(v.get("monitor") or "OBS_MONITORING_TYPE_NONE"),
                }
        except Exception:
            previo_limpio = {}
        mod_configuracion.guardar_config_interfaz({
            "orden_fuentes_criterios": list(getattr(E, "orden_fuentes_criterios", []) or []),
            "mostrar_ocultas": bool(getattr(E, "mostrar_ocultas", True)),
            "mostrar_inactivas": bool(getattr(E, "mostrar_inactivas", True)),
            "fuentes_ocultas": sorted(getattr(E, "fuentes_ocultas", set()) or set()),
            "fuentes_ocultas_previo": previo_limpio,
        })
    except Exception:
        pass


def alternar_criterio_orden_fuentes(clave):
    """Prende/apaga un criterio (checkbox): combinables entre sí."""
    try:
        validos = [c for c, _t in CRITERIOS_ORDEN_FUENTES]
        if clave not in validos:
            return
        actual = list(getattr(E, "orden_fuentes_criterios", None) or [])
        if clave in actual:
            actual = [c for c in actual if c != clave]
        else:
            actual.append(clave)
        E.orden_fuentes_criterios = actual
        _guardar_orden_fuentes()
        _reubicar_fuentes()
    except Exception:
        pass


def limpiar_criterios_orden_fuentes():
    """Vuelve al orden manual (drag & drop puro)."""
    try:
        E.orden_fuentes_criterios = []
        _guardar_orden_fuentes()
        _reubicar_fuentes()
    except Exception:
        pass


def _alternar_mostrar_inactivas():
    try:
        E.mostrar_inactivas = not bool(getattr(E, "mostrar_inactivas", True))
        _guardar_orden_fuentes()
        _reubicar_fuentes()
    except Exception:
        pass


def _alternar_mostrar_ocultas():
    try:
        E.mostrar_ocultas = not bool(getattr(E, "mostrar_ocultas", True))
        _guardar_orden_fuentes()
        _reubicar_fuentes()
    except Exception:
        pass


def _es_fuente_interna(nombre):
    """Fuentes propias del programa: no se pueden ocultar (igual que no
    se pueden eliminar ni quitar de escena)."""
    return nombre in (C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FUENTE_MUSICA)


def ocultar_fuente(nombre):
    """Oculta una fuente (Fase 3): la mutea + le apaga el monitoreo en
    OBS, guarda cómo estaba para restaurar al desocultar, la manda al
    fondo (ver orden_visible_fuentes) y la pinta casi negra si el
    toggle de mostrar está prendido. Nunca lanza."""
    try:
        if nombre not in E.fuentes:
            return
        if _es_fuente_interna(nombre):
            try:
                messagebox.showinfo(
                    "No se puede ocultar",
                    "Esa es una fuente interna del programa y tiene que "
                    "quedar visible.",
                )
            except Exception:
                pass
            return
        try:
            ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        except Exception:
            ocultas = set()
        if nombre in ocultas:
            return
        widgets = E.fuentes.get(nombre) or {}
        previo = {
            "muted": bool(widgets.get("muted", False)),
            "monitor": str(widgets.get("tipo_monitor") or "OBS_MONITORING_TYPE_NONE"),
        }
        try:
            if not isinstance(getattr(E, "_estado_previo_oculta", None), dict):
                E._estado_previo_oculta = {}
            E._estado_previo_oculta[nombre] = previo
        except Exception:
            pass
        ocultas.add(nombre)
        E.fuentes_ocultas = ocultas
        _guardar_orden_fuentes()
        # Optimista en UI: mute + monitor off ya, sin esperar a OBS.
        try:
            widgets["muted"] = True
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["mute"], texto_nuevo="🔇",
                color_nuevo=mod_ui_dibujo._color_mute(True))
        except Exception:
            pass
        try:
            widgets["tipo_monitor"] = "OBS_MONITORING_TYPE_NONE"
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["monitor"], color_nuevo=(
                    mod_ui_dibujo._cuadrado_monitor("OBS_MONITORING_TYPE_NONE")
                    if E.es_moderna()
                    else C.COLORES_MONITOREO.get("OBS_MONITORING_TYPE_NONE", "#2a303c")))
        except Exception:
            pass
        try:
            _actualizar_estado_gris(nombre)
        except Exception:
            pass
        _reubicar_fuentes()
        _reubicar_si_hay_criterio()
        try:
            if E.conectado:
                threading.Thread(
                    target=_aplicar_ocultar_en_obs, args=(nombre,),
                    daemon=True).start()
        except Exception:
            pass
    except Exception:
        pass


def _aplicar_ocultar_en_obs(nombre):
    """Mute + monitor OFF reales en OBS (hilo daemon)."""
    mod_modelo.mezclador.actualizar(
        nombre, origen="local", avisar=False,
        muted=True, tipo_monitor="OBS_MONITORING_TYPE_NONE")
    try:
        E.cliente_obs.set_input_mute(nombre, True)
    except Exception as e:
        print(f"No se pudo mutear '{nombre}' al ocultar: {e}")
    try:
        E.cliente_obs.set_input_audio_monitor_type(
            nombre, "OBS_MONITORING_TYPE_NONE")
    except Exception as e:
        print(f"No se pudo apagar el monitoreo de '{nombre}' al ocultar: {e}")


def _reforzar_oculta_en_obs(nombre):
    """Refuerzo: si una fuente OCULTA aparece desmuteada o monitoreada
    (alguien la tocó a mano desde OBS o desde sus propios botones), se
    la devuelve a mute + monitor OFF. Vale desde cualquier hilo; si ya
    está como debe, no hace nada. Converge sola: el eco del evento ya
    vuelve con el estado correcto, así que no hay bucle."""
    try:
        if not E.conectado or not _es_oculta(nombre):
            return
        widgets = E.fuentes.get(nombre)
        if not widgets:
            return
        if bool(widgets.get("muted", False)) and str(
                widgets.get("tipo_monitor") or "") == "OBS_MONITORING_TYPE_NONE":
            return
        try:
            widgets["muted"] = True
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["mute"], texto_nuevo="🔇",
                color_nuevo=mod_ui_dibujo._color_mute(True))
        except Exception:
            pass
        try:
            widgets["tipo_monitor"] = "OBS_MONITORING_TYPE_NONE"
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["monitor"], color_nuevo=(
                    mod_ui_dibujo._cuadrado_monitor("OBS_MONITORING_TYPE_NONE")
                    if E.es_moderna()
                    else C.COLORES_MONITOREO.get("OBS_MONITORING_TYPE_NONE", "#2a303c")))
        except Exception:
            pass
        try:
            _actualizar_estado_gris(nombre)
        except Exception:
            pass
        threading.Thread(target=_aplicar_ocultar_en_obs, args=(nombre,),
                         daemon=True).start()
    except Exception:
        pass


def mostrar_fuente(nombre):
    """Desoculta una fuente (Fase 3): la saca del fondo y le restaura el
    mute/monitoreo que tenía antes de ocultarla (si se sabe; si no, la
    deja como está para no adivinar). Nunca lanza."""
    try:
        try:
            ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        except Exception:
            ocultas = set()
        if nombre not in ocultas:
            return
        ocultas.discard(nombre)
        E.fuentes_ocultas = ocultas
        try:
            previo = dict((getattr(E, "_estado_previo_oculta", None) or {}).get(nombre) or {})
        except Exception:
            previo = {}
        try:
            if isinstance(getattr(E, "_estado_previo_oculta", None), dict):
                E._estado_previo_oculta.pop(nombre, None)
        except Exception:
            pass
        _guardar_orden_fuentes()
        try:
            if nombre in E.fuentes:
                _actualizar_estado_gris(nombre)
        except Exception:
            pass
        _reubicar_fuentes()
        _reubicar_si_hay_criterio()
        if previo:
            try:
                if E.conectado:
                    threading.Thread(
                        target=_aplicar_mostrar_en_obs,
                        args=(nombre, bool(previo.get("muted", False)),
                              str(previo.get("monitor") or "OBS_MONITORING_TYPE_NONE")),
                        daemon=True).start()
            except Exception:
                pass
    except Exception:
        pass


def _aplicar_mostrar_en_obs(nombre, muted_previo, monitor_previo):
    """Restaura mute/monitor previos en OBS (hilo daemon)."""
    try:
        E.cliente_obs.set_input_mute(nombre, muted_previo)
    except Exception as e:
        print(f"No se pudo restaurar el mute de '{nombre}' al mostrar: {e}")
    try:
        if monitor_previo not in E.TIPOS_MONITOREO:
            monitor_previo = "OBS_MONITORING_TYPE_NONE"
        E.cliente_obs.set_input_audio_monitor_type(nombre, monitor_previo)
    except Exception as e:
        print(f"No se pudo restaurar el monitoreo de '{nombre}' al mostrar: {e}")
    try:
        E.ventana.after(0, lambda: _sincronizar_tras_mostrar(nombre))
    except Exception:
        pass


def _sincronizar_tras_mostrar(nombre):
    """Refresca la tarjeta tras restaurar en OBS (hilo UI)."""
    try:
        widgets = E.fuentes.get(nombre)
        if not widgets:
            return
        try:
            respuesta_mute = E.cliente_obs.get_input_mute(nombre)
            muted = mod_obs_eventos._valor(respuesta_mute, "input_muted", "inputMuted")
            if muted is None:
                muted = widgets.get("muted", False)
        except Exception:
            muted = widgets.get("muted", False)
        try:
            respuesta_mon = E.cliente_obs.get_input_audio_monitor_type(nombre)
            tipo = mod_obs_eventos._valor(respuesta_mon, "monitor_type", "monitorType")
            if not tipo:
                tipo = widgets.get("tipo_monitor", "OBS_MONITORING_TYPE_NONE")
        except Exception:
            tipo = widgets.get("tipo_monitor", "OBS_MONITORING_TYPE_NONE")
        widgets["muted"] = bool(muted)
        widgets["tipo_monitor"] = tipo
        try:
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["mute"],
                texto_nuevo=("🔇" if muted else "🔊"),
                color_nuevo=mod_ui_dibujo._color_mute(bool(muted)))
            mod_ui_dibujo._actualizar_boton_circular(
                widgets["monitor"], color_nuevo=(
                    mod_ui_dibujo._cuadrado_monitor(tipo) if E.es_moderna()
                    else C.COLORES_MONITOREO.get(tipo, "#2a303c")))
        except Exception:
            pass
        _actualizar_estado_gris(nombre)
        _reubicar_si_hay_criterio()
    except Exception:
        pass


def alternar_oculta_fuente(nombre):
    """Toggle del menú contextual: oculta si está visible, muestra si
    está oculta."""
    try:
        if _es_oculta(nombre):
            mostrar_fuente(nombre)
        else:
            ocultar_fuente(nombre)
    except Exception:
        pass


def _reubicar_si_hay_criterio():
    """Reubica si hay ALGÚN criterio de orden prendido (el orden y el
    divisor dependen de mute, escena, colores, filtros, nombres...).
    Para llamar tras cualquier cambio que pueda reagrupar. Como el
    reacomodo sale barato si la clave no cambió, llamar de más no
    cuesta. Siempre por after(0): vale desde cualquier hilo."""
    try:
        # También hay que reubicar si las inactivas están ocultas: una
        # fuente que se mutea o sale de escena desaparece (o vuelve).
        if not _criterios_orden_activos() and getattr(E, "mostrar_inactivas", True):
            return
        try:
            E.ventana.after(0, _reubicar_fuentes)
        except Exception:
            _reubicar_fuentes()
    except Exception:
        pass


def _programar_vigilancia_escena():
    """Loop de 5 s (una sola llamada barata): si cambió la escena al
    aire, dispara el refresco completo de membresía. Red de seguridad
    por si los eventos de OBS no llegan (enlace caído, versión rara):
    la detección se autocura sola. Se arranca una sola vez."""
    try:
        if getattr(E, "_vigilancia_escena_en_marcha", False):
            return
        E._vigilancia_escena_en_marcha = True
        E.ventana.after(5000, _vigilancia_escena_tick)
    except Exception:
        pass


def _vigilancia_escena_tick():
    try:
        E.ventana.after(5000, _vigilancia_escena_tick)
    except Exception:
        return
    try:
        if not E.conectado:
            return
        # La consulta va en el hilo del servicio (antes bloqueaba la
        # ventana cada 5 s); si la anterior no terminó, no se apila otra.
        mod_servicio.servicio.una_a_la_vez(
            "vigilancia_escena", _consultar_escena_al_aire)
    except Exception:
        pass


def _consultar_escena_al_aire():
    """Hilo del servicio: si cambió la escena al aire, refresca qué
    fuentes están en escena."""
    if not E.conectado:
        return
    respuesta = E.cliente_obs.get_current_program_scene()
    nombre = mod_obs_eventos._valor(
        respuesta, "current_program_scene_name", "currentProgramSceneName",
        "scene_name", "sceneName")
    ultima = getattr(E, "_ultima_escena_vista", None)
    if not nombre or nombre == ultima:
        return
    E._ultima_escena_vista = nombre
    mod_obs_cliente._refrescar_membresia_escena()


def _refrescar_titulo_escena():
    """Muestra la escena al aire (y la colección) en el título del panel
    (diagnóstico visible: de un vistazo se ve qué escena y qué colección
    sigue la consola)."""
    try:
        etiqueta = getattr(E, "titulo_fuentes", None)
        if etiqueta is None:
            return
        try:
            escena = str(getattr(E, "escena_actual_nombre", "") or "")
        except Exception:
            escena = ""
        try:
            coleccion = str(getattr(E, "coleccion_actual", "") or "")
        except Exception:
            coleccion = ""
        base = "FUENTES DE AUDIO"
        if escena:
            base += f"   ·   🎬 {escena}"
        if coleccion:
            base += f"   ·   📁 {coleccion}"
        etiqueta.config(text=base)
    except Exception:
        pass


def _items_menu_orden_fuentes():
    """(checks, toggle) del menú de orden, testeable sin Tk: checks es
    [(texto, marcada, accion)], toggle es (texto, marcada, accion)."""
    try:
        activos = set(_criterios_orden_activos())
    except Exception:
        activos = set()
    checks = []
    for clave, texto in CRITERIOS_ORDEN_FUENTES:
        checks.append((texto, clave in activos,
                       lambda c=clave: alternar_criterio_orden_fuentes(c)))
    try:
        mostrar = bool(getattr(E, "mostrar_ocultas", True))
    except Exception:
        mostrar = True
    toggle = ("Fuentes ocultas", mostrar, _alternar_mostrar_ocultas)
    toggle_inactivas = ("Fuentes de otras escenas (en gris)",
                        bool(getattr(E, "mostrar_inactivas", True)), _alternar_mostrar_inactivas)
    return checks, toggle, toggle_inactivas


def _icono_check_menu(marcada):
    """Foto del casillero tildado/vacío a 16px (o None sin Pillow)."""
    try:
        return mod_ui_dibujo._imagen_svg_menu(
            "menu/menu_check_on.svg" if marcada else "menu/menu_check_off.svg", 16)
    except Exception:
        return None


def _abrir_menu_orden_fuentes(event=None):
    """Menú del icono de menú de FUENTES DE AUDIO: criterios de orden y qué
    fuentes mostrar, con casilleros propios (cae a texto plano si faltan
    los iconos)."""
    if event is None:
        return
    try:
        checks, toggle, toggle_inactivas = _items_menu_orden_fuentes()
    except Exception:
        return

    def _construir(m):
        def _check(texto, marcada, accion):
            m.item("menu/menu_check_on.svg" if marcada else "menu/menu_check_off.svg",
                   texto, texto, accion)

        m.titulo("Ordenar por")
        m.nota("Se aplican de arriba hacia abajo.")
        for texto, marcada, accion in checks:
            _check(texto, marcada, accion)
        m.item(None, "Volver al orden manual", "Volver al orden manual",
               limpiar_criterios_orden_fuentes)
        m.separador()
        m.titulo("Mostrar")
        _check(toggle_inactivas[0], toggle_inactivas[1], toggle_inactivas[2])
        _check(toggle[0], toggle[1], toggle[2])

    menu_moderno.abrir(event, _construir, amplio=True)


def _reajustar_fuente_nombre_tarjeta(nombre, ancho_disponible):
    """Recalcula el tamaño de letra del nombre de 'nombre' para el nuevo
    ancho disponible (se llama cuando la tarjeta cambia de tamaño), con
    la misma lógica de achicar-antes-que-cortar que usa crear_fader_fuente.
    La cabecera mantiene su alto fijo (ver _titulo_en_caja_fija): los
    títulos largos se achican y, si hace falta, se recortan con '…',
    para que ninguna tarjeta se desaliñe del resto."""
    widgets = E.fuentes.get(nombre)
    if not widgets:
        return
    nombre_visible = widgets.get("nombre_visible", nombre)
    tam_max = widgets.get("fuente_tam_max", mod_utilidades.medida_actual()["fuente_nombre"])
    tam_min = widgets.get("fuente_tam_min", max(7, tam_max - 5))
    alto_cabecera_base = widgets.get("alto_cabecera_base", 26)
    ancho_texto = max(70, ancho_disponible)

    tam, texto_mostrado = _nombre_para_cabecera(nombre_visible, tam_max, ancho_texto)

    cabecera_canal = widgets["cabecera"]
    fuente_nueva = (E.FUENTE_TITULO, tam, "bold")
    cabecera_canal.itemconfig(widgets["id_texto_nombre"], font=fuente_nueva, width=0, text=texto_mostrado)
    cabecera_canal.itemconfig(widgets["id_texto_sombra"], font=fuente_nueva, width=0, text=texto_mostrado)

    alto_cabecera = alto_cabecera_base
    if int(cabecera_canal.cget("height")) != int(alto_cabecera):
        cabecera_canal.config(height=alto_cabecera)
        redibujar = widgets.get("redibujar_cabecera")
        if redibujar:
            redibujar()


# Último origen de reacomodo logueado (throttle del diagnóstico).
_ultimo_log_reubica_fuentes = {"quien": None, "t": 0.0}


def _obtener_separador_filtros():
    """Tira divisoria '↑ CON FILTROS' (línea de acento + etiqueta): se
    crea una sola vez como hija del panel y se re-grilla en cada
    reacomodo. None si no se pudo."""
    try:
        sep = getattr(E, "separador_filtros", None)
        if sep is not None:
            try:
                if sep.winfo_exists():
                    return sep
            except Exception:
                pass
        sep = tk.Frame(E.panel_fuentes, bg=E.color_fondo_panel())
        etiqueta = tk.Label(
            sep, text="↑ GRUPO", bg=E.color_fondo_panel(), fg="#6b7385",
            font=(E.FUENTE_UI, 7, "bold"), bd=0, highlightthickness=0)
        etiqueta.pack(side="left", padx=(6, 8))
        # Gris oscuro a propósito: el divisor marca sin gritar (nada de
        # acento brillante).
        linea = tk.Frame(sep, bg="#2a303c", height=2)
        linea.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=8)
        sep.etiqueta_divisor = etiqueta
        sep.linea_divisor = linea
        E.separador_filtros = sep
        return sep
    except Exception:
        return None


def _acomodar_divisor_grupo(fila_divisor, columnas, texto="↑ GRUPO"):
    """Muestra el divisor en su fila (a todo el ancho, con la etiqueta
    del grupo de arriba) o lo esconde si no parte nada. Nunca lanza."""
    try:
        sep = getattr(E, "separador_filtros", None)
        try:
            existe = sep is not None and bool(sep.winfo_exists())
        except Exception:
            existe = False
        if fila_divisor is None:
            if existe:
                try:
                    sep.grid_forget()
                except Exception:
                    pass
            return
        if not existe:
            sep = _obtener_separador_filtros()
            if sep is None:
                return
        try:
            sep.config(bg=E.color_fondo_panel())
            sep.etiqueta_divisor.config(bg=E.color_fondo_panel(), text=texto)
            sep.linea_divisor.config(bg="#2a303c")
        except Exception:
            pass
        try:
            sep.grid(row=int(fila_divisor), column=0,
                     columnspan=max(1, int(columnas)),
                     sticky="ew", padx=6, pady=2)
        except Exception:
            pass
    except Exception:
        pass


def _actualizar_filtros_activos_fuente(nombre):
    """Recalcula si 'nombre' tiene filtros prendidos (hilo daemon, desde
    eventos de filtros) y reubica si cambió algo con el criterio activo."""
    try:
        tiene = bool(mod_obs_cliente._tiene_filtros_activos(nombre))
    except Exception:
        return
    try:
        if not isinstance(getattr(E, "filtros_activos", None), set):
            E.filtros_activos = set()
        antes = nombre in E.filtros_activos
    except Exception:
        return
    if tiene == antes:
        return
    try:
        if tiene:
            E.filtros_activos.add(nombre)
        else:
            E.filtros_activos.discard(nombre)
    except Exception:
        pass
    _reubicar_si_hay_criterio()


def _reubicar_fuentes(forzar=False):
    """Reacomoda (sin recrear) las tarjetas de fuente ya existentes según
    la cantidad de columnas actual. No recrear evita perder el estado
    del fader mientras el usuario lo está arrastrando.

    El ancho de cada tarjeta (ver _ancho_celda_fuentes) es siempre el
    tamaño 'de catálogo': ya no se estira ni se achica según el espacio
    disponible. Lo que SÍ puede cambiar con el ancho del panel es la
    cantidad de columnas (ver _columnas_disponibles_fuentes); cuando
    eso pasa, esta función reposiciona las tarjetas en su nueva fila/
    columna, pero ninguna tarjeta cambia de tamaño por eso."""
    try:
        # Diagnóstico (throttleado): quién dispara cada reacomodo, para
        # cazar reubicaciones en vivo a mitad de un gesto de resize.
        import time as _t
        import traceback as _tb
        _pila = _tb.extract_stack(limit=3)
        _quien = _pila[-2].name if len(_pila) >= 2 else "?"
        _ahora = _t.monotonic()
        _ult = _ultimo_log_reubica_fuentes
        if _quien != _ult.get("quien") or (_ahora - _ult.get("t", 0.0)) > 3.0:
            _ult["quien"] = _quien
            _ult["t"] = _ahora
            mod_ui_ventana._log_fuentes(f"reubica desde {_quien}")
    except Exception:
        pass
    # Las columnas se recalculan acá mismo (barato: una lectura de
    # ancho + una división), no sólo en el camino rápido de 15 ms:
    # todos los asentados (soltada, vigilante, salida del modo super,
    # divisor, maximizar) llaman a _reubicar_fuentes, y sin esto lo
    # hacían con el valor viejo y la grilla nunca se expandía (el
    # soundboard sí lo recalcula en _reubicar_pads, por eso sólo los
    # faders quedaban con el hueco vacío en pantalla completa).
    try:
        nuevas_columnas = _columnas_disponibles_fuentes()
        if nuevas_columnas != E.columnas_fuentes:
            E.columnas_fuentes = nuevas_columnas
    except Exception:
        pass
    columnas = max(1, E.columnas_fuentes)
    ancho_celda = _ancho_celda_fuentes()
    ancho_sin_cambios = (not forzar) and (E._ultimo_ancho_celda_fuentes["valor"] == ancho_celda)
    E._ultimo_ancho_celda_fuentes["valor"] = ancho_celda
    # La clave incluye el orden VISIBLE (manual + criterio + ocultas)
    # y el corte del divisor: cambiar el criterio o el grupo de arriba
    # reordena aunque la lista manual no cambie.
    orden = orden_visible_fuentes()
    try:
        _presentes_clave = [n for n in (orden or []) if _tiene_tarjeta_viva(n)]
    except Exception:
        _presentes_clave = list(orden or [])
    corte = _corte_grupo(_presentes_clave)
    try:
        _criterios_clave = _criterios_orden_activos()
        _manda = "escena" if "escena" in _criterios_clave else (
            _criterios_clave[0] if _criterios_clave else "")
        texto_divisor = ETIQUETA_DIVISOR.get(_manda, "↑ GRUPO")
    except Exception:
        texto_divisor = "↑ GRUPO"
    clave_grilla = (columnas, ancho_celda, corte, texto_divisor, tuple(orden))
    # Si no cambió ni la cantidad de columnas ni el ancho, las posiciones
    # son idénticas: no hay nada que mover.
    if (not forzar) and E._ultima_grilla_fuentes.get("clave") == clave_grilla:
        mod_ui_ventana.actualizar_scroll()
        return
    E._ultima_grilla_fuentes["clave"] = clave_grilla
    try:
        en_grilla = set(orden or [])
    except Exception:
        en_grilla = set()
    # Las excluidas por el toggle (mostrar ocultas OFF) se sacan de la
    # grilla: si no, quedaban a la vista en su posición vieja porque
    # este reacomodo sólo grilla lo visible y nunca desgrillaba nada.
    try:
        for otro in list(E.fuentes.keys()):
            if otro not in en_grilla:
                try:
                    E.fuentes[otro]["tarjeta_sombra"].grid_forget()
                except Exception:
                    pass
    except Exception:
        pass
    # Posiciones DENSAS: los nombres sin tarjeta no consumen celda (si
    # no, quedaban huecos vacíos en la grilla). Con corte hay una fila
    # de divisor entre el grupo de arriba y el resto.
    posiciones, fila_divisor = _posiciones_grilla(orden, columnas)
    _acomodar_divisor_grupo(fila_divisor, columnas, texto_divisor)
    for nombre, fila, col in posiciones:
        try:
            if not E.fuentes[nombre]["tarjeta_sombra"].winfo_exists():
                continue
        except Exception:
            continue
        tarjeta_sombra = E.fuentes[nombre]["tarjeta_sombra"]
        contenedor = E.fuentes[nombre]["contenedor"]
        if not ancho_sin_cambios:
            tarjeta_sombra.config(width=ancho_celda + 18)
            tarjeta_sombra.delete("sombra_difusa")
            mod_ui_dibujo._dibujar_sombra_difusa(
                tarjeta_sombra, 6, 6, ancho_celda + 4, contenedor.winfo_reqheight() + 4,
                radio=10, capas=3, color_fondo_panel="#131825"
            )
            contenedor.config(width=ancho_celda)
            _reajustar_fuente_nombre_tarjeta(nombre, ancho_celda - 24)
        # Reposicionar en la grilla es barato (no crea nada nuevo), así
        # que se hace siempre, haya cambiado el ancho o no: es lo que
        # de verdad mueve una tarjeta a otra fila/columna. Las tarjetas
        # siempre se ven enteras: la que no entra baja de fila (ver
        # _columnas_disponibles_fuentes), nunca se oculta.
        tarjeta_sombra.grid(row=fila, column=col, padx=6, pady=6, sticky="n")
    mod_ui_ventana.actualizar_scroll()


def _al_redimensionar_fuentes(event=None):
    """Si cambió el TAMAÑO (resize real): se OCULTA la grilla y el
    reacomodo se difiere entero al asentado. Oculto no hay nada que se
    pueda pintar roto (inmune a cadencia de eventos, fotos y escalas).
    Sin cambio de tamaño (scrollbars, contenido): reacomodo barato
    inmediato como antes, sin ocultar."""
    mod_ui_ventana.entrar_modo_super()
    try:
        tam = None
        if event is not None and getattr(event, "width", 0) > 1:
            tam = (event.width, event.height)
    except Exception:
        tam = None
    try:
        cambio = tam is not None and E._ultimo_tamano_canvas_fuentes.get("valor") != tam
    except Exception:
        cambio = False
    if cambio:
        # El drag del DIVISOR no se toca: tiene su propio sistema (foto
        # en pads) y funcionaba perfecto. Solo el resize de borde de
        # ventana congela y difiere.
        try:
            en_divisor = bool(getattr(getattr(E, "cuerpo", None), "_arrastrando_sash", False))
        except Exception:
            en_divisor = False
        if not en_divisor:
            try:
                E._ultimo_tamano_canvas_fuentes["valor"] = tam
            except Exception:
                pass
            mod_ui_ventana._congelar_gesto_resize()
            mod_ui_ventana._tapar_fuentes_con_foto()
            mod_ui_ventana._programar_asentado_fuentes()
            return
    if E._trabajo_redimension_fuentes["id"] is not None:
        E.ventana.after_cancel(E._trabajo_redimension_fuentes["id"])
    E._trabajo_redimension_fuentes["id"] = E.ventana.after(15, _aplicar_redimension_fuentes)


def _aplicar_redimension_fuentes():
    E._trabajo_redimension_fuentes["id"] = None
    nuevas_columnas = _columnas_disponibles_fuentes()
    if nuevas_columnas != E.columnas_fuentes:
        E.columnas_fuentes = nuevas_columnas
    # Se reacomoda siempre, no sólo cuando cambia la cantidad de
    # columnas: aunque siga entrando la misma cantidad por fila, el
    # ancho de cada tarjeta se recalcula según el espacio disponible
    # ahora mismo (ver _reubicar_fuentes), así ninguna tarjeta queda
    # sobresaliendo del borde visible del panel cuando éste se achica o
    # agranda un poco. _reubicar_fuentes ya evita el trabajo de más si
    # el ancho no cambió de verdad.
    _reubicar_fuentes()


def _envolver_texto_por_ancho(texto, fuente, ancho_max):
    """Parte 'texto' en líneas que entran en 'ancho_max' píxeles con
    'fuente', cortando por palabra completa (nunca a mitad de palabra)."""
    palabras = texto.split()
    if not palabras:
        return [texto]
    lineas = []
    actual = palabras[0]
    for palabra in palabras[1:]:
        candidato = f"{actual} {palabra}"
        if fuente.measure(candidato) <= ancho_max:
            actual = candidato
        else:
            lineas.append(actual)
            actual = palabra
    lineas.append(actual)
    return lineas


def _color_db(inactiva, silencio):
    """Color del texto de dB: tenue si la tarjeta está inactiva."""
    if E.es_moderna():
        if inactiva:
            return "#4f596b"
        return C.MOD_APAGADO if silencio else C.MOD_TEXTO
    return "#828da6" if silencio else "#2fd693"


def _colores_tarjeta_moderna(color_etiqueta, apagada=False):
    """(cabecera, cuerpo, línea, texto) de una tarjeta del tema Moderna.
    El cuerpo es siempre neutro y oscuro; el color de la etiqueta sólo
    tiñe un poco la cabecera y marca la línea de acento (antes pintaba la
    tarjeta entera y quedaba chillón)."""
    # Activa: un poco más clara y con contraste; así se distingue a
    # simple vista de las apagadas.
    base_cabecera = "#2a3240"
    if color_etiqueta:
        tinte = mod_ui_dibujo._desaturar_color(color_etiqueta)
        cabecera = mod_ui_dibujo._mezclar_hex(base_cabecera, tinte, 0.26)
    else:
        cabecera = base_cabecera
    cuerpo, linea, texto = "#212835", C.MOD_FONDO, C.MOD_TEXTO
    if apagada:
        # Inactiva: casi se funde con el fondo, sin tinte de color y con
        # el texto muy tenue.
        cabecera = mod_ui_dibujo._mezclar_hex(base_cabecera, C.MOD_FONDO, 0.78)
        cuerpo = mod_ui_dibujo._mezclar_hex(cuerpo, C.MOD_FONDO, 0.72)
        linea = cuerpo
        texto = "#5a6477"
    return cabecera, cuerpo, linea, texto


def _nombre_para_cabecera(nombre_visible, tam_max, ancho_texto):
    """Tamaño y texto del nombre en la cabecera de la tarjeta: hasta 2
    renglones, cortando sólo en espacios, "_", "-" o "."; la letra baja
    como mucho 2 puntos y, si igual no entra, termina en "…". Antes se
    achicaba hasta 5 puntos (ilegible) y Tk cortaba palabras por la
    mitad. Devuelve (tamaño, texto con los saltos ya puestos)."""
    return mod_utilidades.nombre_que_entra(
        nombre_visible, E.FUENTE_TITULO, tam_max, max(50, ancho_texto - 4),
        max_renglones=2, achique_max=2, tam_minimo=8)


def _ajustar_texto_tarjeta(texto, familia, tam_max, ancho_max, tam_min=8, max_lineas=2, peso="bold"):
    """Decide con qué tamaño de letra y si hace falta envolver el nombre
    de una fuente para que entre en el ancho disponible. Devuelve
    (tamaño, ancho_de_envoltura, cantidad_de_renglones).

    Para cada tamaño (de grande a chico) primero se prueba una sola
    línea y, si no entra, se prueba envolviendo por palabra: apenas
    alguna de las dos formas entra, se usa ESE tamaño, así un nombre de
    dos palabras puede quedar tan grande como uno de una sola palabra
    que sí entra entero. Sólo se achica la letra cuando ni envolviendo
    entra en 'max_lineas' renglones; si ni al tamaño mínimo alcanza
    (nombres larguísimos), se devuelve igual la cantidad real de
    renglones que hacen falta, para que quien llama pueda agrandar el
    alto disponible en vez de recortar el texto."""
    tam_max = max(tam_min, int(tam_max))
    for tam in range(tam_max, tam_min - 1, -1):
        fuente = tkfont.Font(family=familia, size=tam, weight=peso)
        if fuente.measure(texto) <= ancho_max:
            return tam, 0, 1
        lineas = _envolver_texto_por_ancho(texto, fuente, ancho_max)
        if len(lineas) <= max_lineas and all(fuente.measure(l) <= ancho_max for l in lineas):
            return tam, ancho_max, len(lineas)
    fuente_min = tkfont.Font(family=familia, size=tam_min, weight=peso)
    lineas_min = _envolver_texto_por_ancho(texto, fuente_min, ancho_max)
    return tam_min, ancho_max, max(1, len(lineas_min))


def _ajustar_titulo_largo(nombre_visible, tam_actual, ancho_texto):
    """Segunda pasada para títulos que necesitan 3 renglones o más:
    se reintenta con más aire a los costados (para que no toque los
    bordes) permitiendo hasta 4 renglones y letra más chica (mínimo 6).
    Devuelve (tamaño, ancho_de_envoltura, cantidad_de_renglones).

    El texto ya queda centrado verticalmente solo: la cabecera crece
    según el alto real y el texto está anclado al centro del canvas
    (ver _redibujar_gradiente_cabecera_fuente)."""
    ancho_respirado = max(50, ancho_texto - 16)
    tam, wrap, lineas = _ajustar_texto_tarjeta(
        nombre_visible, E.FUENTE_TITULO, max(6, int(tam_actual)),
        ancho_respirado, 6, 3, "bold")
    if lineas <= 3:
        return tam, wrap, lineas
    return _ajustar_texto_tarjeta(
        nombre_visible, E.FUENTE_TITULO, max(6, int(tam_actual)),
        ancho_respirado, 6, 4, "bold")


def _recortar_a_dos_lineas(texto, fuente, ancho_max):
    """Recorta 'texto' a 2 renglones como máximo (con '…' al final si
    se cortó algo), midiendo con 'fuente' para no superar 'ancho_max'.
    Es el último recurso para que un título largo entre en la cabecera
    de alto fijo sin agrandarla y desalinear el resto de la tarjeta."""
    palabras = texto.split()
    if not palabras:
        return texto
    # Renglón 1: todas las palabras que entren.
    linea1 = palabras[0]
    i = 1
    while i < len(palabras) and fuente.measure(linea1 + " " + palabras[i]) <= ancho_max:
        linea1 += " " + palabras[i]
        i += 1
    if fuente.measure(linea1) > ancho_max:
        # Una sola palabra más ancha que la caja: se corta por letra.
        while linea1 and fuente.measure(linea1 + "…") > ancho_max:
            linea1 = linea1[:-1]
        return (linea1 + "…") if linea1 else "…"
    if i >= len(palabras):
        return linea1
    # Renglón 2: lo que entre + "…".
    linea2 = palabras[i]
    i += 1
    while i < len(palabras) and fuente.measure(linea2 + " " + palabras[i] + "…") <= ancho_max:
        linea2 += " " + palabras[i]
        i += 1
    while linea2 and fuente.measure(linea2 + "…") > ancho_max:
        linea2 = linea2.rsplit(" ", 1)[0] if " " in linea2 else linea2[:-1]
    return linea1 + "\n" + (linea2 + "…" if linea2 else "…")


def _titulo_en_caja_fija(nombre_visible, tam_actual, ancho_texto):
    """Título que entra SIEMPRE en la cabecera de alto fijo (2 renglones
    como máximo): primero achica la letra (ver _ajustar_titulo_largo);
    si ni así entra, reintenta con todo el ancho útil (sin el aire
    extra de adentro) bajando hasta 5; sólo si tampoco entra recorta
    con '…' (ver _recortar_a_dos_lineas).
    Devuelve (tamaño, ancho_de_envoltura, texto_mostrado)."""
    tam, wrap, lineas = _ajustar_titulo_largo(nombre_visible, tam_actual, ancho_texto)
    if lineas <= 2:
        return tam, wrap, nombre_visible
    ancho_util = max(50, ancho_texto - 4)
    tam2, wrap2, lineas2 = _ajustar_texto_tarjeta(
        nombre_visible, E.FUENTE_TITULO, min(tam, 7), ancho_util, 5, 2, "bold")
    fuente2 = tkfont.Font(family=E.FUENTE_TITULO, size=tam2, weight="bold")
    envueltas = _envolver_texto_por_ancho(nombre_visible, fuente2, ancho_util)
    if lineas2 <= 2 and len(envueltas) <= 2 and all(
            fuente2.measure(l) <= ancho_util for l in envueltas):
        return tam2, wrap2 or ancho_util, nombre_visible
    return tam2, wrap2 or ancho_util, _recortar_a_dos_lineas(nombre_visible, fuente2, ancho_util)


def crear_fader_fuente(nombre, vol_db, muted, tipo_monitor, nombre_visible=None):

    if nombre_visible is None:
        nombre_visible = nombre

    tipo_monitor = mod_obs_eventos._tipo_monitor_normalizado(tipo_monitor)

    medida_icono = mod_utilidades.medida_actual()
    alto_canal = medida_icono["fuente_alto_canal"]
    ancho_barra_vu = medida_icono["fuente_ancho_vu"]
    if E.es_moderna():
        # Medidor de dos canales con divisora (ver medidores.py).
        ancho_barra_vu = mod_ui_medidores.ANCHO_BARRA_MODERNA_TOTAL
    ancho_contenedor = _ancho_celda_fuentes()
    alto_contenedor = medida_icono["fuente_alto"]

    color_etiqueta = E.colores_fuentes.get(nombre)
    if E.es_moderna():
        color_cabecera_base, color_cuerpo, color_meta, _ = _colores_tarjeta_moderna(color_etiqueta)
    else:
        color_cabecera_base = color_etiqueta or "#2d394b"
        color_cuerpo = mod_ui_dibujo._oscurecer_color_pct(color_etiqueta, 0.42) if color_etiqueta else "#13161e"
        color_meta = mod_ui_dibujo._oscurecer_color_pct(color_etiqueta, 0.30) if color_etiqueta else "#141a26"

    es_principal_inicial = nombre in E.fuentes_principales
    color_borde_principal = C.MOD_ACENTO if E.es_moderna() else C.COLOR_BORDE_PRINCIPAL
    color_borde = color_borde_principal if es_principal_inicial else "#0e1219"
    grosor_borde = 3 if es_principal_inicial else 2

    tarjeta_sombra = tk.Canvas(
        E.panel_fuentes, bg=E.color_fondo_panel(),
        width=ancho_contenedor + 18, height=alto_contenedor + 18,
        highlightthickness=0
    )
    # OJO: no se grilla acá a propósito. La tarjeta se muestra al final
    # de esta función, ya con todo su contenido construido y pintado,
    # para que el primer cuadro que se ve sea la versión cargada y
    # nunca la tarjeta vacía.
    tarjeta_sombra.grid_propagate(False)

    mod_ui_dibujo._dibujar_sombra_difusa(
        tarjeta_sombra, 6, 6, ancho_contenedor + 4, alto_contenedor + 4,
        radio=10, capas=3, color_fondo_panel="#131825"
    )

    contenedor = tk.Frame(
        tarjeta_sombra,
        bg=color_cuerpo,
        width=ancho_contenedor,
        height=alto_contenedor,
        highlightbackground=color_borde,
        highlightthickness=grosor_borde
    )
    contenedor.pack_propagate(False)
    tarjeta_sombra.create_window(6, 6, anchor="nw", window=contenedor)

    ancho_texto = max(70, ancho_contenedor - 24)
    fuente_nombre_tam_max = medida_icono["fuente_nombre"]
    fuente_nombre_tam_min = max(7, fuente_nombre_tam_max - 5)

    # El nombre se achica automáticamente sólo cuando hace falta: primero
    # se intenta en una sola línea, después envolviendo por palabra (sin
    # cortar a mitad de palabra), y recién si ni así entra se lo achica
    # (ver _ajustar_texto_tarjeta).
    fuente_nombre_tam, texto_mostrado = _nombre_para_cabecera(
        nombre_visible, fuente_nombre_tam_max, ancho_texto)

    # La cabecera mide SIEMPRE lo mismo (lugar para 2 renglones al
    # tamaño máximo): el título se adapta a la caja —achicándose y, si
    # ni así entra en 2 renglones, recortándose con '…' (ver
    # _titulo_en_caja_fija)—, nunca al revés. Así todas las tarjetas
    # quedan alineadas sin importar cuán largo sea cada nombre.
    _fuente_medicion = tkfont.Font(family=E.FUENTE_TITULO, size=fuente_nombre_tam_max, weight="bold")
    alto_cabecera_base = max(26, _fuente_medicion.metrics("linespace") * 2 + 16)
    alto_cabecera = alto_cabecera_base
    cabecera_canal = tk.Canvas(contenedor, height=alto_cabecera, highlightthickness=0, bg=color_cabecera_base, cursor="fleur")
    cabecera_canal.pack(fill="x")
    cabecera_canal.pack_propagate(False)
    cabecera_canal.datos_color_actual = color_cabecera_base

    id_texto_sombra = cabecera_canal.create_text(
        0, 0, text=texto_mostrado, fill=mod_ui_dibujo._oscurecer_color(color_cabecera_base, 70),
        font=(E.FUENTE_TITULO, fuente_nombre_tam, "bold"),
        width=0, justify="center", tags=("texto_sombra",),
        # La sombra corrida 1 px hacía ver el nombre borroso sobre la
        # cabecera clara: queda oculta (se conserva el ítem porque otras
        # partes le cambian el color).
        state="hidden"
    )
    id_texto_nombre = cabecera_canal.create_text(
        0, 0, text=texto_mostrado, fill="white",
        font=(E.FUENTE_TITULO, fuente_nombre_tam, "bold"),
        width=0, justify="center", tags=("texto_nombre",)
    )

    def _redibujar_gradiente_cabecera_fuente(event=None, cv=cabecera_canal, id_sombra=id_texto_sombra, id_nombre=id_texto_nombre):
        ancho_cab = cv.winfo_width()
        alto_cab = cv.winfo_height()
        if ancho_cab < 2 or alto_cab < 2:
            return
        color_base = cv.datos_color_actual
        cx, cy = ancho_cab / 2, alto_cab / 2
        cv.coords(id_sombra, cx + 1, cy + 2)
        cv.coords(id_nombre, cx, cy + 1)
        if E.es_moderna():
            # Cabecera lisa en Moderna (sin degradado): sólo se centra el texto.
            return
        if E._modo_super.get("activo"):
            # En modo super el texto se recentra pero las bandas no se
            # tocan: se repintan todas juntas al salir del modo.
            return
        # Las bandas del degradado sólo se redibujan si el tamaño cambió
        # de verdad (tolerancia 6px): durante un redimensionado llegan
        # decenas de <Configure> por segundo y recrear las 14 bandas en
        # cada uno es lo que producía los cortes.
        ultimo = getattr(cv, "datos_ultimo_gradiente", None)
        if (ultimo is not None and ultimo[0] == color_base
                and abs(ancho_cab - ultimo[1]) < 6 and abs(alto_cab - ultimo[2]) < 6):
            return
        cv.datos_ultimo_gradiente = (color_base, ancho_cab, alto_cab)
        cv.delete("degradado_cabecera")
        color_claro = mod_ui_dibujo._aclarar_color(color_base, 40)
        color_oscuro = mod_ui_dibujo._oscurecer_color(color_base, 15)
        ids = mod_ui_dibujo._gradiente_vertical(cv, 0, 0, ancho_cab, alto_cab, color_claro, color_oscuro, pasos=min(14, max(2, alto_cab)))
        for iid in ids:
            cv.itemconfig(iid, tags=("degradado_cabecera",))
        cv.tag_lower("degradado_cabecera")

    cabecera_canal.bind("<Configure>", _redibujar_gradiente_cabecera_fuente)
    # Clic izquierdo: selecciona la fuente (indicador visual) y permite
    # arrastrar la tarjeta. Doble clic: abre Propiedades (estilo OBS).
    # Clic derecho: menú contextual.
    def _press_fuente(e, n=nombre):
        seleccionar_fuente(n)
        _iniciar_arrastre_fuente(n, e)

    cabecera_canal.bind("<Double-Button-1>", lambda e, n=nombre: (seleccionar_fuente(n), mod_audio_propiedades.abrir_propiedades(n)))
    cabecera_canal.bind("<ButtonPress-1>", _press_fuente)
    cabecera_canal.bind("<B1-Motion>", lambda e: _mover_arrastre_fuente(nombre, e))
    cabecera_canal.bind("<ButtonRelease-1>", lambda e: _soltar_arrastre_fuente(nombre, e))
    cabecera_canal.bind("<Button-3>", lambda e: _abrir_menu_contextual_fuente(nombre, e))

    # División entre el título y el resto: en Moderna es una línea fina
    # de acento siempre visible; en Profesional, la tira meta de siempre.
    fila_meta = tk.Frame(
        contenedor,
        bg=(E.color_acento() if E.es_moderna() else color_meta),
        height=(2 if E.es_moderna() else 8))
    fila_meta.pack(fill="x")
    fila_meta.pack_propagate(False)
    fila_meta.bind("<Button-3>", lambda e: _abrir_menu_contextual_fuente(nombre, e))

    # El chasis entero también reconoce el clic derecho, para no
    # obligar a apuntarle justo a la cabecera o la tira fina.
    contenedor.nombre_fuente = nombre
    contenedor.bind("<Button-3>", lambda e: _abrir_menu_contextual_fuente(nombre, e))

    col_db_activo = C.MOD_TEXTO if E.es_moderna() else "#2fd693"
    col_db_silencio = C.MOD_APAGADO if E.es_moderna() else "#828da6"
    etiqueta_db = tk.Label(
        contenedor,
        text="SILENCIO" if vol_db <= E.UMBRAL_SILENCIO else f"{vol_db:.1f} dB",
        bg=color_cuerpo,
        fg=col_db_silencio if vol_db <= E.UMBRAL_SILENCIO else col_db_activo,
        font=(E.FUENTE_UI, 10)
    )
    etiqueta_db.pack(pady=(3, 1))

    # Insignia de "oculta" (ojo tachado, arriba a la derecha junto a
    # los dB): se muestra SÓLO si la fuente está oculta (ver
    # _actualizar_estado_gris). No se posiciona acá a propósito: eso
    # lo decide el estado, así al crear la tarjeta ya nace correcta.
    foto_oculta = mod_ui_dibujo._imagen_svg_menu("menu/menu_mostrar.svg", 18)
    if foto_oculta is not None:
        insignia_oculta = tk.Label(contenedor, image=foto_oculta, bg=color_cuerpo,
                                   bd=0, highlightthickness=0)
        insignia_oculta.imagen = foto_oculta
    else:
        # Sin Pillow/pymupdf: marca textual chica.
        insignia_oculta = tk.Label(contenedor, text="🚫", bg=color_cuerpo, fg="#8a93a8",
                                   font=(E.FUENTE_UI, 11), bd=0, highlightthickness=0)

    fila_vertical = tk.Frame(contenedor, bg=color_cuerpo)
    fila_vertical.pack(pady=1)

    # Margen vertical para que las etiquetas "0" y "-60" (arriba y abajo
    # del todo) tengan lugar completo para dibujarse: antes el canvas
    # medía exactamente 'alto_canal' y el texto se centraba justo en el
    # borde (y=0 e y=alto_canal), así que la mitad de esos números
    # quedaba recortada por el borde del canvas. Se calcula con las
    # métricas reales de la fuente (no un número fijo) para que
    # funcione bien sea cual sea el tamaño de letra o la plataforma.
    _fuente_marcas_db = tkfont.Font(family=E.FUENTE_UI, size=6)
    margen_marcas_db = math.ceil(_fuente_marcas_db.metrics("linespace") / 2) + 1

    # En Moderna el medidor mide lo mismo que la barra de volumen (que
    # es más larga que el alto del canal); en Profesional coinciden.
    alto_medidor = alto_canal + (_FaderOBS.FADER_EXTRA_PX if E.es_moderna() else 0)

    tam_marcas_db = 6
    if E.es_moderna():
        # Números dB más grandes: se mide el ancho real que necesitan y
        # se agranda el canvas para que no se corten; si no entran en
        # la tarjeta se vuelve al tamaño chico.
        tam_marcas_db = 7
        _f_marcas = tkfont.Font(family=E.FUENTE_UI, size=tam_marcas_db)
        # Sin signo menos (como OBS): así los números entran a 7 pt
        # también en las tarjetas chicas (antes bajaban a 6 y no se leían).
        ancho_marcas = max(_f_marcas.measure(str(abs(m))) for m in mod_ui_medidores.MARCAS_DB_OBS) + 9
        if ancho_barra_vu + ancho_marcas + 4 + _FaderOBS.ANCHO > ancho_contenedor - 6:
            tam_marcas_db = 6
            _f_marcas = tkfont.Font(family=E.FUENTE_UI, size=tam_marcas_db)
            ancho_marcas = max(_f_marcas.measure(str(abs(m))) for m in mod_ui_medidores.MARCAS_DB_OBS) + 9
        margen_marcas_db = math.ceil(_f_marcas.metrics("linespace") / 2) + 1
        # Desplazamiento superior del medidor: lugar para la etiqueta
        # "0" más 7px para que la barra arranque a la misma altura que
        # la pista del fader (ver el pack con pady calculado abajo).
        off_nivel = margen_marcas_db + 7
        vu_canvas = tk.Canvas(
            fila_vertical, width=ancho_barra_vu + ancho_marcas,
            height=alto_medidor + off_nivel + margen_marcas_db,
            bg=color_cuerpo, highlightthickness=0
        )
        vu_canvas.pack(side="left", anchor="n")
        vu_obs = mod_ui_medidores._dibujar_barra_obs(
            vu_canvas, ancho_barra_vu, alto_medidor, bg=color_cuerpo, offset_y=off_nivel)
        vu_segmentos = []
        marcas_db = mod_ui_medidores.MARCAS_DB_OBS
        color_marcas = C.MOD_MARCA_DB
    else:
        vu_canvas = tk.Canvas(
            fila_vertical, width=ancho_barra_vu + 16, height=alto_canal + margen_marcas_db * 2,
            bg="#0e1219", highlightthickness=0
        )
        vu_canvas.pack(side="left", anchor="n")
        vu_obs = None
        vu_segmentos = mod_ui_medidores._dibujar_segmentos_led(vu_canvas, ancho_barra_vu, alto_canal, offset_y=margen_marcas_db)
        marcas_db = E.MARCAS_DB
        color_marcas = "#79859f"
        off_nivel = margen_marcas_db

    for marca in marcas_db:
        y = mod_ui_medidores._y_para_db(marca, alto_medidor) + off_nivel
        if E.es_moderna():
            # Marcas perpendiculares pegadas a la barra, con el dB al lado.
            vu_canvas.create_line(
                ancho_barra_vu, y, ancho_barra_vu + 4, y,
                fill=C.MOD_MARCA_DB, width=1)
        vu_canvas.create_text(
            ancho_barra_vu + (6 if E.es_moderna() else 3), y,
            text=str(abs(marca)) if E.es_moderna() else str(marca),
            fill=color_marcas, font=(E.FUENTE_UI, tam_marcas_db if E.es_moderna() else 6),
            anchor="w"
        )

    def cambiar_volumen(valor):
        if not E.conectado:
            return
        try:
            db = float(valor)
            # En oculta la fila de dB muestra el ojo, no el texto: el
            # fader se sigue aplicando, sólo no se reescribe la etiqueta.
            oculta_ahora = bool(E.fuentes.get(nombre, {}).get("oculta", False))
            # El pedido a OBS va al servicio con hilo propio (ver
            # nucleo/servicio_obs.py): la ventana no espera la red, y
            # mientras se arrastra sólo se manda el último valor.
            db_obs = -100.0 if db <= E.UMBRAL_SILENCIO else db
            _encolar_volumen(nombre, db_obs)
            if db <= E.UMBRAL_SILENCIO:
                if not oculta_ahora:
                    etiqueta_db.config(text="SILENCIO", fg=col_db_silencio)
            else:
                if not oculta_ahora:
                    etiqueta_db.config(text=f"{db:.1f} dB", fg=col_db_activo)
            if nombre == C.NOMBRE_FUENTE_EFECTOS:
                # El fader movido a mano es el nivel base al que vuelve
                # cada fundido (import lazy: audio importa UI).
                try:
                    from consola_obs.audio import reproduccion as mod_audio_reproduccion
                    mod_audio_reproduccion.nota_volumen_usuario(db)
                except Exception:
                    pass
            elif nombre == C.NOMBRE_FUENTE_MUSICA:
                # El audio local de la música (si está activo) sigue al
                # fader en vivo (import lazy: audio importa UI).
                try:
                    from consola_obs.audio import musica as mod_audio_musica
                    mod_audio_musica.nota_volumen_musica()
                except Exception:
                    pass
        except Exception as e:
            print(f"Error cambiando volumen de {nombre}: {e}")

    if E.es_moderna():
        escala = _FaderOBS(fila_vertical, alto_canal, color_cuerpo, cambiar_volumen)
    else:
        escala = tk.Scale(
            fila_vertical,
            from_=0,
            to=-60,
            resolution=0.5,
            orient="vertical",
            length=alto_canal,
            width=14,
            sliderlength=20,
            showvalue=False,
            bg="#181d27",
            fg="white",
            troughcolor="#141a26",
            highlightthickness=0,
            activebackground="#4fe3ae"
        )
        escala.config(command=cambiar_volumen)
    escala.set(vol_db)
    # En Moderna el canvas arranca a la altura que deja la pista del
    # fader alineada con la barra de nivel (ver off_nivel).
    if E.es_moderna():
        escala.pack(side="left", padx=(4, 0), pady=(max(0, off_nivel - 14), 0), anchor="n")
    else:
        escala.pack(side="left", padx=(4, 0), pady=(margen_marcas_db, 0), anchor="n")

    escala.bind("<ButtonPress-1>", lambda e: E.fuentes[nombre].__setitem__("arrastrando", True))
    escala.bind("<ButtonRelease-1>", lambda e: E.fuentes[nombre].__setitem__("arrastrando", False))


    fila_iconos = tk.Frame(contenedor, bg=color_cuerpo)
    fila_iconos.pack(pady=(3, 4))

    if E.es_moderna():
        boton_mute = mod_ui_dibujo._crear_icono_plano(
            fila_iconos,
            "🔇" if muted else "🔊",
            medida_icono["fuente_boton"] + 1,
            mod_ui_dibujo._color_mute(muted),
            lambda: cambiar_mute(nombre)
        )
        boton_mute.pack(side="left", padx=6)

        boton_monitor = mod_ui_dibujo._crear_icono_plano(
            fila_iconos,
            "🎧",
            medida_icono["fuente_boton"] + 4,
            mod_ui_dibujo._cuadrado_monitor(tipo_monitor),
            lambda: cambiar_monitor(nombre),
            cuadrado=True
        )
        boton_monitor.pack(side="left", padx=6)
    else:
        boton_mute = mod_ui_dibujo._crear_boton_circular(
            fila_iconos,
            "🔇" if muted else "🔊",
            medida_icono["diametro_boton"],
            medida_icono["fuente_boton"],
            "#ff5567" if muted else "#2a303c",
            lambda: cambiar_mute(nombre)
        )
        boton_mute.pack(side="left", padx=6)

        boton_monitor = mod_ui_dibujo._crear_boton_circular(
            fila_iconos,
            "🎧",
            medida_icono["diametro_boton"],
            medida_icono["fuente_boton"],
            C.COLORES_MONITOREO.get(tipo_monitor, "#2a303c"),
            lambda: cambiar_monitor(nombre)
        )
        boton_monitor.pack(side="left", padx=6)

    def _abrir_menu_monitor(evento, n=nombre):
        _menu_monitor(n, evento)
        return "break"

    boton_monitor.bind("<Button-3>", _abrir_menu_monitor)

    E.fuentes[nombre] = {
        "contenedor": contenedor,
        "tarjeta_sombra": tarjeta_sombra,
        "cabecera": cabecera_canal,
        "id_texto_nombre": id_texto_nombre,
        "id_texto_sombra": id_texto_sombra,
        "redibujar_cabecera": _redibujar_gradiente_cabecera_fuente,
        "fila_meta": fila_meta,
        "fila_vertical": fila_vertical,
        "fila_iconos": fila_iconos,
        "fader": escala,
        "db": etiqueta_db,
        "insignia_oculta": insignia_oculta,
        "mute": boton_mute,
        "monitor": boton_monitor,
        "vu_canvas": vu_canvas,
        "vu_segmentos": vu_segmentos,
        "vu_obs": vu_obs,
        "vu_alto": alto_medidor,
        "vu_visual_db": -60.0,                                                              
        "muted": muted,
        "tipo_monitor": tipo_monitor,
        "nombre_visible": nombre_visible,
        "fuente_tam_max": fuente_nombre_tam_max,
        "fuente_tam_min": fuente_nombre_tam_min,
        "alto_cabecera_base": alto_cabecera_base,
        "arrastrando": False,
        "en_escena": True,
    }
    mod_modelo.mezclador.actualizar(
        nombre, origen="carga", avisar=False,
        volumen_db=vol_db, muted=muted, tipo_monitor=tipo_monitor)

    _actualizar_estado_gris(nombre)

    # Ajuste final anti-recorte: la tarjeta mide un alto fijo de
    # catálogo, pero según las métricas de fuente de cada PC el
    # contenido puede pasarse unos píxeles (y lo primero que se corta
    # son los iconos, lo último en apilarse). Si el contenido supera
    # el alto fijo, la tarjeta crece lo justo para entrar entera: como
    # la cabecera es de alto fijo, TODAS crecen lo mismo en esa PC y
    # siguen alineadas entre sí.
    try:
        contenedor.update_idletasks()
        contenido = (cabecera_canal.winfo_reqheight() + fila_meta.winfo_reqheight()
                     + etiqueta_db.winfo_reqheight() + 7
                     + fila_vertical.winfo_reqheight() + 2
                     + fila_iconos.winfo_reqheight() + 10)
        if contenido > alto_contenedor:
            alto_contenedor = contenido
            contenedor.config(height=alto_contenedor)
            tarjeta_sombra.config(height=alto_contenedor + 18)
            tarjeta_sombra.delete("sombra_difusa")
            mod_ui_dibujo._dibujar_sombra_difusa(
                tarjeta_sombra, 6, 6, ancho_contenedor + 4, alto_contenedor + 4,
                radio=10, capas=3, color_fondo_panel="#131825")
    except Exception:
        pass

    # Recién ahora, con la tarjeta completa, se la ubica en la grilla y
    # se fuerza su pintado: el primer cuadro visible ya es la versión
    # cargada (degradado, nombre centrado, VU, fader y botones), nunca
    # la tarjeta vacía.
    fila, col = _fila_col_fuente(nombre)
    tarjeta_sombra.grid(row=fila, column=col, padx=6, pady=6, sticky="n")
    try:
        tarjeta_sombra.update_idletasks()
        _redibujar_gradiente_cabecera_fuente()
    except Exception:
        pass


def _actualizar_estado_gris(nombre):
    """Pinta la tarjeta de 'nombre' con un tono gris claro -aplicado a
    TODO el chasis, con el mismo mecanismo que una etiqueta de color
    (ver _actualizar_estado_gris más abajo y crear_fader_fuente)- si
    esa fuente NO está en la escena que está al aire ahora mismo (y no
    es una fuente marcada como 'principal', que siempre cuenta como
    activa), o si está muteada. Antes esto sólo oscurecía el cartel de
    arriba, una señal visual pobre; ahora se nota el pad entero, y
    también el medidor VU pasa a tonos de gris (ver
    actualizar_vu_meters_ui). El resto de los controles (fader, mute,
    filtros) siguen funcionando igual: el gris es sólo para que de un
    vistazo se note cuál fuente está realmente sonando en el programa y
    cuál no.
    Fase 3: una fuente oculta manda sobre todo lo anterior y se pinta
    casi negra (barra incluida), marcando que está apagada."""
    widgets = E.fuentes.get(nombre)
    if not widgets:
        return

    es_principal = nombre in E.fuentes_principales
    oculta = _es_oculta(nombre)
    muted = widgets.get("muted", False)
    # OJO: la principal NO cuenta como en escena por serlo (antes sí,
    # cuando se forzaban en todas): ahora sólo vive en las permitidas,
    # así que vale lo que dice OBS. El resaltado de favorita sigue por
    # el borde, no por el color.
    en_escena = (not E.escena_actual_obtenida) or (nombre in E.escena_actual_nombres)
    widgets["en_escena"] = en_escena
    # Borde blanco = está ESTRUCTURALMENTE en la escena (aunque esté
    # apagada/muteada y se vea gris). Las principales conservan su acento.
    try:
        en_orden = nombre in (E.orden_escena_actual or [])
    except Exception:
        en_orden = False

    atenuado = bool(oculta) or muted or not en_escena
    widgets["atenuado"] = atenuado
    widgets["oculta"] = bool(oculta)

    color_etiqueta = E.colores_fuentes.get(nombre)
    if oculta:
        # Casi negro (manda sobre muteada y sobre etiqueta de color).
        color_cabecera = "#14161c"
        color_texto = "#6b7385"
        color_cuerpo = "#0a0b0f"
        color_meta = "#0a0b0f"
    elif atenuado and E.es_moderna():
        # Apagada (fuera de escena o muteada): la misma tarjeta, más
        # hundida y con el texto tenue.
        color_cabecera, color_cuerpo, color_meta, color_texto = _colores_tarjeta_moderna(
            color_etiqueta, apagada=True)
    elif atenuado:
        # Fase 4: gris CALCULADO desde la etiqueta (mismo tono
        # desaturado), no un gris fijo. Sin etiqueta, el fijo.
        base_gris = mod_ui_dibujo._gris_apagado_de(color_etiqueta)
        color_cabecera = base_gris
        color_texto = "#13161e"
        color_cuerpo = mod_ui_dibujo._oscurecer_color_pct(base_gris, 0.42)
        color_meta = mod_ui_dibujo._oscurecer_color_pct(base_gris, 0.30)
    elif E.es_moderna():
        color_cabecera, color_cuerpo, color_meta, color_texto = _colores_tarjeta_moderna(color_etiqueta)
    else:
        color_cabecera = color_etiqueta or "#2d394b"
        color_texto = "white"
        color_cuerpo = mod_ui_dibujo._oscurecer_color_pct(color_etiqueta, 0.42) if color_etiqueta else "#13161e"
        color_meta = mod_ui_dibujo._oscurecer_color_pct(color_etiqueta, 0.30) if color_etiqueta else "#141a26"

    widgets["cabecera"].config(bg=color_cabecera)
    widgets["cabecera"].datos_color_actual = color_cabecera
    widgets["cabecera"].itemconfig(widgets["id_texto_nombre"], fill=color_texto)
    widgets["cabecera"].itemconfig(widgets["id_texto_sombra"], fill=mod_ui_dibujo._oscurecer_color(color_cabecera, 70))
    widgets["redibujar_cabecera"]()
    for hijo in widgets["cabecera"].winfo_children():
        if isinstance(hijo, tk.Canvas):
            hijo.config(bg=color_cabecera)

    if E.es_moderna():
        # Borde fino: azul en las principales, un gris más claro en las
        # que están en la escena al aire y casi invisible en el resto
        # (antes: marco negro de 2 px y blanco de 2 px).
        seleccionada = (getattr(E, "fuente_seleccionada", None) == nombre)
        if es_principal:
            borde, grosor = C.MOD_ACENTO, 2
        elif seleccionada:
            borde, grosor = E.color_acento_claro(), 2
        elif atenuado:
            borde, grosor = "#1f252e", 1
        else:
            borde, grosor = "#4a566c", 1
    else:
        seleccionada = (getattr(E, "fuente_seleccionada", None) == nombre)
        if es_principal:
            borde, grosor = C.COLOR_BORDE_PRINCIPAL, 3
        elif seleccionada:
            borde, grosor = E.color_acento(), 2
        elif en_orden:
            borde, grosor = "#ffffff", 2
        else:
            borde, grosor = "#0e1219", 2
    widgets["contenedor"].config(
        bg=color_cuerpo, highlightbackground=borde, highlightthickness=grosor)
    widgets["db"].config(bg=color_cuerpo)
    widgets["fila_vertical"].config(bg=color_cuerpo)
    widgets["fila_iconos"].config(bg=color_cuerpo)
    # El fader acompaña el color del cuerpo (Tk no tiene fondo
    # transparente): así no queda un recuadro de otro color.
    try:
        fader = widgets.get("fader")
        if isinstance(fader, _FaderOBS):
            fader.canvas.config(bg=color_cuerpo)
        elif fader is not None:
            fader.config(bg=color_cuerpo)
    except Exception:
        pass
    # El medidor también sigue al fondo actual: canvas y divisora se
    # tiñen con el color del cuerpo.
    try:
        dib = widgets.get("vu_obs")
        if dib:
            widgets["vu_canvas"].config(bg=color_cuerpo)
            if dib.get("id_divisora") is not None:
                widgets["vu_canvas"].itemconfig(dib["id_divisora"], fill=color_cuerpo)
            dib["bg"] = color_cuerpo
        elif oculta:
            # Profesional: el canvas LED tiene fondo propio fijo; en
            # oculta se tiñe casi negro con el resto (barra incluida).
            try:
                widgets["vu_canvas"].config(bg=color_cuerpo)
            except Exception:
                pass
    except Exception:
        pass
    for hijo in widgets["fila_iconos"].winfo_children():
        if isinstance(hijo, tk.Canvas):
            hijo.config(bg=color_cuerpo)
        elif getattr(hijo, "es_plano", False):
            hijo.config(bg=color_cuerpo)

    if oculta:
        widgets["fila_meta"].config(bg=color_meta)
    elif E.es_moderna():
        # La línea de acento bajo el nombre: del color de la etiqueta si
        # tiene; apagada si la fuente está apagada.
        acento_linea = E.colores_fuentes.get(nombre) or E.color_acento()
        widgets["fila_meta"].config(
            bg=mod_ui_dibujo._mezclar_hex(acento_linea, color_cuerpo, 0.65) if atenuado else acento_linea)
    else:
        widgets["fila_meta"].config(bg=color_meta)

    # Insignia de oculta: mientras está, los dB se esconden y el ojo
    # va CENTRADO en su fila (antes quedaba superpuesto al texto,
    # ilegible). Al desocultar vuelve el texto del fader.
    try:
        insignia = widgets.get("insignia_oculta")
        if insignia is not None:
            if oculta:
                try:
                    widgets["db"].config(text="")
                except Exception:
                    pass
                try:
                    insignia.config(bg=color_cuerpo)
                except Exception:
                    pass
                insignia.place(in_=widgets["db"], relx=0.5, rely=0.5,
                               anchor="center")
                try:
                    insignia.lift()
                except Exception:
                    pass
            else:
                insignia.place_forget()
                try:
                    vol = float(widgets["fader"].get())
                except Exception:
                    vol = -60.0
                if vol <= E.UMBRAL_SILENCIO:
                    widgets["db"].config(
                        text="SILENCIO",
                        fg=_color_db(atenuado, True))
                else:
                    widgets["db"].config(
                        text=f"{vol:.1f} dB",
                        fg=_color_db(atenuado, False))
    except Exception:
        pass


def _abrir_menu_contextual_panel_fuentes(event):
    """Menú de clic derecho sobre una zona VACÍA del panel de fuentes
    (el fondo, no una tarjeta): es el equivalente al clic derecho en la
    lista de fuentes de OBS. Lo principal es "Agregar fuente", con un
    submenú de los tipos de entrada de AUDIO que esa instancia de OBS
    tiene registrados, con los mismos nombres que usa el menú de OBS.

    Si el clic cayó encima de una tarjeta, no se hace nada acá: esa
    tarjeta ya tiene su propio menú (_abrir_menu_contextual_fuente) y
    Tk manda el evento primero al widget de más adentro."""
    # Import acá adentro y no arriba del archivo a propósito:
    # consola_obs.ui.agregar_fuente importa este mismo módulo (necesita
    # actualizar() para refrescar la consola después de crear), así que
    # importarlo arriba sería una dependencia circular.
    from consola_obs.ui import agregar_fuente as mod_audio_fuentes

    def _construir(m):
        if not E.conectado:
            m.item(None, "Conectate a OBS para agregar fuentes",
                   deshabilitado=True)
            return

        def _llenar_tipos(panel):
            tipos = mod_audio_fuentes.tipos_de_audio_para_menu()
            for nombre_amigable, icono, kind in (tipos or []):
                try:
                    foto = mod_ui_dibujo._imagen_svg(icono, 16)
                except Exception:
                    foto = None
                panel.item(
                    None, nombre_amigable, nombre_amigable,
                    lambda k=kind, n=nombre_amigable: (
                        mod_audio_fuentes.agregar_fuente_de_tipo(k, n)),
                    foto=foto)
            if tipos:
                panel.separador()
            panel.item(None, "⋯  Otros tipos de fuente…",
                       "⋯  Otros tipos de fuente…",
                       mod_audio_fuentes.abrir_selector_nueva_fuente)

        m.flyout("menu/menu_agregar.svg", "Agregar fuente", "➕  Agregar fuente",
                 _llenar_tipos)
        m.separador()
        m.item("menu/menu_actualizar.svg", "Actualizar fuentes",
               "↻  Actualizar fuentes", actualizar)
        m.separador()
        m.item("menu/menu_limpiar.svg", "Quitar Efectos/Música de otras escenas…",
               "🧹  Quitar Efectos/Música de otras escenas…",
               _quitar_internas_de_otras_escenas)
        m.item("menu/menu_permitidas.svg", "Escenas permitidas…",
               "✅  Escenas permitidas…", _abrir_permitidas)

    menu_moderno.abrir(event, _construir)


def _actualizar_indicador_seleccion():
    etiqueta = getattr(E, "etiqueta_fuente_seleccionada", None)
    if etiqueta is None:
        return
    nombre = getattr(E, "fuente_seleccionada", None)
    try:
        if nombre and nombre in E.fuentes:
            visible = E.fuentes[nombre].get("nombre_visible", nombre)
            etiqueta.config(text=f"Seleccionada: {visible}", fg="#d7deea")
        else:
            etiqueta.config(text="Ninguna fuente seleccionada", fg="#7f8aa3")
    except Exception:
        pass


def seleccionar_fuente(nombre):
    """Marca una fuente como seleccionada en la UI (para los botones
    fijos Propiedades/Filtros). No cambia nada en OBS."""
    if nombre is not None and nombre not in E.fuentes:
        return
    anterior = getattr(E, "fuente_seleccionada", None)
    E.fuente_seleccionada = nombre
    for n in (anterior, nombre):
        if n and n in E.fuentes:
            try:
                _actualizar_estado_gris(n)
            except Exception:
                pass
    _actualizar_indicador_seleccion()


def obtener_fuente_seleccionada():
    nombre = getattr(E, "fuente_seleccionada", None)
    if nombre and nombre in E.fuentes:
        return nombre
    return None


def abrir_propiedades_seleccionada():
    nombre = obtener_fuente_seleccionada()
    if not nombre:
        messagebox.showinfo("Sin selección", "Seleccioná una fuente primero.")
        return
    mod_audio_propiedades.abrir_propiedades(nombre)


def abrir_filtros_seleccionada():
    nombre = obtener_fuente_seleccionada()
    if not nombre:
        messagebox.showinfo("Sin selección", "Seleccioná una fuente primero.")
        return
    mod_audio_filtros.abrir_filtros(nombre)


def _abrir_menu_contextual_fuente(nombre, event):
    """Menú de clic derecho de una tarjeta de fuente (estilo OBS, sin emojis)."""
    if nombre not in E.fuentes:
        return
    seleccionar_fuente(nombre)
    es_principal = nombre in E.fuentes_principales

    def _construir(m):
        m.item("menu/menu_renombrar.svg", "Renombrar", "Renombrar",
               lambda: _iniciar_renombrar_fuente(nombre))
        m.item("menu/menu_favorito_on.svg" if es_principal else "menu/menu_favorito_off.svg",
               "Quitar de principales" if es_principal else "Marcar como principal",
               "Quitar de principales" if es_principal else "Marcar como principal",
               lambda: _alternar_principal(nombre))
        if _es_oculta(nombre):
            m.item("menu/menu_mostrar.svg", "Mostrar fuente", "Mostrar fuente",
                   lambda: mostrar_fuente(nombre))
        else:
            m.item("menu/menu_ocultar.svg", "Ocultar fuente", "Ocultar fuente",
                   lambda: ocultar_fuente(nombre))
        m.item("menu/menu_filtros.svg", "Filtros", "Filtros",
               lambda: mod_audio_filtros.abrir_filtros(nombre))
        m.item("menu/menu_propiedades.svg", "Propiedades", "Propiedades",
               lambda: mod_audio_propiedades.abrir_propiedades(nombre))
        m.separador()
        m.flyout_colores("menu/menu_etiqueta.svg", "Color de etiqueta",
                         "Color de etiqueta", E.PALETA_ETIQUETAS,
                         E.colores_fuentes.get(nombre),
                         lambda color: _asignar_color_fuente(nombre, color))
        m.separador()
        m.item("menu/menu_eliminar.svg", "Quitar de todas las escenas",
               "Quitar de todas las escenas",
               lambda: _quitar_fuente_de_escenas(nombre))
        m.item("menu/menu_eliminar.svg", "Eliminar fuente", "Eliminar fuente",
               lambda: _eliminar_fuente(nombre))

    menu_moderno.abrir(event, _construir)


def _fuente_bajo_puntero(x_root, y_root):
    """Devuelve el nombre de la fuente cuya tarjeta está bajo el
    puntero (en coordenadas absolutas de pantalla), o None."""
    try:
        widget = E.ventana.winfo_containing(x_root, y_root)
    except Exception:
        return None
    while widget is not None:
        nombre = getattr(widget, "nombre_fuente", None)
        if nombre is not None:
            return nombre
        widget = widget.master
    return None


def _resaltar_destino_fuente(nombre_nuevo):
    anterior = E._arrastre_fuente["destino_resaltado"]
    if anterior == nombre_nuevo:
        return
    if anterior is not None and anterior in E.fuentes:
        _actualizar_estado_gris(anterior)
    if nombre_nuevo is not None and nombre_nuevo in E.fuentes:
        E.fuentes[nombre_nuevo]["contenedor"].config(
            highlightbackground=C.MOD_ACENTO if E.es_moderna() else "#2fd693",
            highlightthickness=3)
    E._arrastre_fuente["destino_resaltado"] = nombre_nuevo


def _limpiar_resaltado_fuentes():
    anterior = E._arrastre_fuente["destino_resaltado"]
    if anterior is not None and anterior in E.fuentes:
        _actualizar_estado_gris(anterior)
    E._arrastre_fuente["destino_resaltado"] = None


def _iniciar_arrastre_fuente(nombre, event):
    E._arrastre_fuente["nombre"] = nombre
    E._arrastre_fuente["arrastrando"] = False
    E._arrastre_fuente["x_inicio"] = event.x_root
    E._arrastre_fuente["y_inicio"] = event.y_root


def _mover_arrastre_fuente(nombre, event):
    datos = E._arrastre_fuente
    if datos["nombre"] != nombre:
        return
    if not datos["arrastrando"]:
        dx = abs(event.x_root - datos["x_inicio"])
        dy = abs(event.y_root - datos["y_inicio"])
        if dx < C.UMBRAL_ARRASTRE_PX and dy < C.UMBRAL_ARRASTRE_PX:
            return
        datos["arrastrando"] = True
    _resaltar_destino_fuente(_fuente_bajo_puntero(event.x_root, event.y_root))


def _soltar_arrastre_fuente(nombre, event):
    datos = E._arrastre_fuente
    if datos["nombre"] != nombre:
        return
    fue_arrastre = datos["arrastrando"]
    datos["nombre"] = None
    datos["arrastrando"] = False
    _limpiar_resaltado_fuentes()
    if not fue_arrastre:
        return
    destino = _fuente_bajo_puntero(event.x_root, event.y_root)
    if destino is None or destino == nombre:
        return
    _reordenar_fuente(nombre, destino)


def _reordenar_fuente(nombre_origen, nombre_destino):
    """Mueve 'nombre_origen' a la posición de 'nombre_destino' dentro de
    orden_fuentes (arrastrar y soltar para reordenar las tarjetas), y
    reacomoda la grilla y guarda el nuevo orden.

    Antes esto sólo funcionaba bien arrastrando de derecha a izquierda:
    al sacar el origen de la lista para reinsertarlo, si el origen
    estaba ANTES que el destino, todo lo que había entre medio (destino
    incluido) se corría un lugar hacia atrás, así que insertarlo "en la
    posición del destino" lo dejaba apenas un lugar más adelante en vez
    de en el lugar donde se soltó. Moviendo de izquierda a derecha hay
    que insertarlo DESPUÉS de la nueva posición del destino para que
    termine de verdad donde el usuario lo soltó."""
    if nombre_origen not in E.orden_fuentes or nombre_destino not in E.orden_fuentes:
        return
    idx_origen = E.orden_fuentes.index(nombre_origen)
    idx_destino_original = E.orden_fuentes.index(nombre_destino)
    if idx_origen == idx_destino_original:
        return
    moviendo_hacia_adelante = idx_origen < idx_destino_original
    E.orden_fuentes.remove(nombre_origen)
    idx_destino = E.orden_fuentes.index(nombre_destino)
    if moviendo_hacia_adelante:
        idx_destino += 1
    E.orden_fuentes.insert(idx_destino, nombre_origen)
    mod_configuracion.guardar_config_interfaz({"orden_fuentes": list(E.orden_fuentes)})
    _reubicar_fuentes()


def _asignar_color_fuente(nombre, color):
    if color is None:
        E.colores_fuentes.pop(nombre, None)
    else:
        E.colores_fuentes[nombre] = color
    mod_configuracion.guardar_config_interfaz({"colores_fuentes": E.colores_fuentes})
    _actualizar_estado_gris(nombre)
    _reubicar_si_hay_criterio()


def _alternar_principal(nombre):
    """Marca/desmarca una fuente como 'principal' (★): resaltado visual
    (borde) + criterio de orden + se crea/activa en las escenas
    PERMITIDAS (y en ninguna otra)."""
    if nombre in E.fuentes_principales:
        E.fuentes_principales.discard(nombre)
        marcada = False
    else:
        E.fuentes_principales.add(nombre)
        marcada = True
    mod_configuracion.guardar_config_interfaz({"fuentes_principales": sorted(E.fuentes_principales)})
    _actualizar_estado_gris(nombre)
    _reubicar_si_hay_criterio()
    if marcada and E.conectado:
        threading.Thread(
            target=mod_obs_cliente.asegurar_principales_en_permitidas,
            kwargs={"solo_nombre": nombre}, daemon=True
        ).start()


def sincronizar_fuente(nombre, vol_db, muted, tipo_monitor):
    """Actualiza los widgets de una fuente que ya existe, por si el estado
    cambió desde OBS directamente (otro control, otra escena, etc.)."""

    widgets = E.fuentes[nombre]
    mod_modelo.mezclador.actualizar(
        nombre, origen="carga", avisar=False,
        volumen_db=vol_db, muted=muted, tipo_monitor=tipo_monitor)

    widgets["fader"].set(vol_db)
    # En oculta la fila muestra el ojo (ver _actualizar_estado_gris):
    # no se pisa con texto.
    if not widgets.get("oculta"):
        if vol_db <= E.UMBRAL_SILENCIO:
            widgets["db"].config(text="SILENCIO", fg=_color_db(widgets.get("atenuado"), True))
        else:
            widgets["db"].config(text=f"{vol_db:.1f} dB", fg=_color_db(widgets.get("atenuado"), False))

    widgets["muted"] = muted
    mod_ui_dibujo._actualizar_boton_circular(
        widgets["mute"],
        texto_nuevo=("🔇" if muted else "🔊"),
        color_nuevo=mod_ui_dibujo._color_mute(muted)
    )

    widgets["tipo_monitor"] = mod_obs_eventos._tipo_monitor_normalizado(tipo_monitor)
    mod_ui_dibujo._actualizar_boton_circular(
        widgets["monitor"],
        color_nuevo=(mod_ui_dibujo._cuadrado_monitor(widgets["tipo_monitor"]) if E.es_moderna()
                     else C.COLORES_MONITOREO.get(widgets["tipo_monitor"], "#2a303c"))
    )

    _actualizar_estado_gris(nombre)
    _reubicar_si_hay_criterio()
    _reforzar_oculta_en_obs(nombre)



def _encolar_volumen(nombre, db_obs):
    """Manda el volumen a OBS sin frenar la ventana. Clave por fuente:
    si el fader se mueve más rápido de lo que OBS contesta, los valores
    intermedios se descartan y sólo viaja el último."""
    mod_obs_eventos.nota_cambio_local(nombre)
    # El fader ya está donde lo dejó el usuario: el modelo se anota sin
    # avisar (repintarlo lo haría saltar mientras se arrastra).
    mod_modelo.mezclador.actualizar(nombre, origen="local", avisar=False, volumen_db=db_obs)

    def _pedido():
        E.cliente_obs.set_input_volume(nombre, vol_db=db_obs)

    def _fallo(error):
        print(f"Error cambiando volumen de {nombre}: {error}")
        mod_obs_eventos.resincronizar_estado_audio_en_hilo(nombre)

    mod_servicio.servicio.encolar(_pedido, clave=("volumen", nombre), al_fallar=_fallo)


def _pintar_mute(nombre, muted):
    widgets = E.fuentes.get(nombre)
    if not widgets:
        return
    widgets["muted"] = bool(muted)
    mod_ui_dibujo._actualizar_boton_circular(
        widgets["mute"],
        texto_nuevo=("🔇" if muted else "🔊"),
        color_nuevo=mod_ui_dibujo._color_mute(bool(muted))
    )
    _actualizar_estado_gris(nombre)
    _reubicar_si_hay_criterio()


def _pintar_monitor(nombre, tipo):
    widgets = E.fuentes.get(nombre)
    if not widgets:
        return
    widgets["tipo_monitor"] = mod_obs_eventos._tipo_monitor_normalizado(tipo)
    mod_ui_dibujo._actualizar_boton_circular(
        widgets["monitor"], color_nuevo=(
            mod_ui_dibujo._cuadrado_monitor(widgets["tipo_monitor"]) if E.es_moderna()
            else C.COLORES_MONITOREO.get(widgets["tipo_monitor"], "#2a303c")))


def _pintar_volumen(nombre, vol_db, origen):
    """Mueve el fader y la etiqueta a 'vol_db' (cambio que vino de OBS,
    de la resincronización o de la barra de volumen de salida)."""
    widgets = E.fuentes.get(nombre)
    if not widgets or widgets.get("arrastrando"):
        return
    widgets["fader"].set(vol_db)
    if nombre == C.NOMBRE_FUENTE_EFECTOS:
        # Fader movido desde afuera: también es nivel base para fundidos
        # (import lazy: audio importa UI).
        try:
            from consola_obs.audio import reproduccion as mod_audio_reproduccion
            mod_audio_reproduccion.nota_volumen_usuario(vol_db)
        except Exception:
            pass
    elif nombre == C.NOMBRE_FUENTE_MUSICA:
        try:
            from consola_obs.audio import musica as mod_audio_musica
            mod_audio_musica.nota_volumen_musica()
        except Exception:
            pass
    # En oculta la fila muestra el ojo, no el texto.
    if widgets.get("oculta"):
        return
    if vol_db <= E.UMBRAL_SILENCIO:
        widgets["db"].config(text="SILENCIO", fg=_color_db(widgets.get("atenuado"), True))
    else:
        widgets["db"].config(text=f"{vol_db:.1f} dB", fg=_color_db(widgets.get("atenuado"), False))


def al_cambiar_fuente(nombre, cambios, origen):
    """Suscriptor de "fuente_cambiada" (ver nucleo/modelo.py): repinta
    sólo lo que cambió."""
    if nombre not in E.fuentes:
        return
    if "muted" in cambios:
        _pintar_mute(nombre, cambios["muted"])
    if "tipo_monitor" in cambios:
        _pintar_monitor(nombre, cambios["tipo_monitor"])
    if "volumen_db" in cambios and origen != "local":
        _pintar_volumen(nombre, cambios["volumen_db"], origen)
    # Una fuente OCULTA que alguien desmuteó o monitoreó desde OBS vuelve
    # a mute + monitor apagado. Lo local ya lo resuelve ocultar/mostrar.
    if origen != "local" and ("muted" in cambios or "tipo_monitor" in cambios):
        _reforzar_oculta_en_obs(nombre)


def al_renombrar_fuente(nombre_viejo, nombre_nuevo):
    mod_modelo.mezclador.renombrar(nombre_viejo, nombre_nuevo)
    _renombrar_fuente_localmente(nombre_viejo, nombre_nuevo)


def al_cambiar_escena():
    """Suscriptor de "escena_cambiada": gris de las fuentes fuera de
    escena, título del panel y orden por criterio."""
    for nombre in list(E.fuentes.keys()):
        try:
            _actualizar_estado_gris(nombre)
        except Exception:
            pass
    try:
        _refrescar_titulo_escena()
    except Exception:
        pass
    try:
        _reubicar_si_hay_criterio()
    except Exception:
        pass


def al_cambiar_filtros(nombre):
    threading.Thread(target=_actualizar_filtros_activos_fuente,
                     args=(nombre,), daemon=True).start()


def cambiar_mute(nombre):
    """Alterna el mute. El botón cambia AL INSTANTE (optimista) y el
    pedido va en segundo plano con el estado deseado explícito
    (set_input_mute, no toggle: dos clics rápidos no pueden invertirse
    entre sí). Si OBS rechaza el cambio, se relee el estado real."""
    if not E.conectado or nombre not in E.fuentes:
        return
    deseado = not bool(E.fuentes[nombre].get("muted", False))
    mod_obs_eventos.nota_cambio_local(nombre)
    # forzar: la tarjeta se repinta aunque el modelo ya tuviera ese valor.
    mod_modelo.mezclador.actualizar(nombre, origen="local", forzar=True, muted=deseado)

    def _pedido():
        E.cliente_obs.set_input_mute(nombre, deseado)

    def _fallo(error):
        print(f"Error cambiando mute de {nombre}: {error}")
        # La UI puede haber quedado distinta de OBS: se vuelve a leer.
        mod_obs_eventos.resincronizar_estado_audio_en_hilo(nombre)

    mod_servicio.servicio.encolar(_pedido, clave=("mute", nombre), al_fallar=_fallo)


def _fijar_monitor(nombre, tipo):
    """Pone el monitoreo de la fuente en 'tipo' (uno de TIPOS_MONITOREO)
    y actualiza el color del botón. Lo usan el toggle, el menú y vale
    para cualquier estado, incluido el azul. Igual que el mute: el color
    cambia al instante y el pedido va en segundo plano."""
    if not E.conectado or nombre not in E.fuentes:
        return
    mod_obs_eventos.nota_cambio_local(nombre)
    mod_modelo.mezclador.actualizar(nombre, origen="local", forzar=True, tipo_monitor=tipo)

    def _pedido():
        E.cliente_obs.set_input_audio_monitor_type(nombre, tipo)

    def _fallo(error):
        print(f"Error cambiando monitoreo de {nombre}: {error}")
        mod_obs_eventos.resincronizar_estado_audio_en_hilo(nombre)

    mod_servicio.servicio.encolar(_pedido, clave=("monitor", nombre), al_fallar=_fallo)


def cambiar_monitor(nombre):
    """Clic IZQUIERDO del auricular: alterna sólo entre apagado y verde
    (monitoreo + salida). A propósito nunca pasa por el azul (solo
    monitoreo), porque ese estado saca la fuente del stream y llegar a
    él de paso cortaría el audio un instante.

    Se decide con el estado que muestra la tarjeta (antes se le
    preguntaba a OBS en el hilo de la ventana): ese estado se mantiene
    fiel con los eventos y la resincronización periódica."""
    if not E.conectado:
        return
    actual = mod_obs_eventos._tipo_monitor_normalizado(
        E.fuentes.get(nombre, {}).get("tipo_monitor", "OBS_MONITORING_TYPE_NONE"))
    if actual == "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT":
        _fijar_monitor(nombre, "OBS_MONITORING_TYPE_NONE")
    else:
        _fijar_monitor(nombre, "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT")


def _menu_monitor(nombre, event):
    """Clic DERECHO del auricular: menú para elegir entre los tres
    estados (apagado, solo yo/azul, yo + stream/verde)."""
    if nombre not in E.fuentes:
        return

    def _construir(m):
        for tipo in E.TIPOS_MONITOREO:
            m.item(None, C.ETIQUETAS_MONITOREO.get(tipo, tipo), None,
                   lambda t=tipo: _fijar_monitor(nombre, t))

    menu_moderno.abrir(event, _construir)


def _renombrar_fuente_localmente(nombre_viejo, nombre_nuevo):
    """Mueve toda la información interna que está indexada por nombre
    (la tarjeta en pantalla, el color de etiqueta, si está marcada
    como 'principal', su posición en el orden, los niveles de audio
    que se venían graficando) de nombre_viejo a nombre_nuevo, y
    reconstruye la tarjeta desde cero con el nombre nuevo.

    Hace falta reconstruirla entera (no alcanza con cambiarle el
    texto): todos los botones de la tarjeta (mute, monitoreo, filtros,
    el fader, la estrella de 'principal') quedan atados al nombre real
    de la fuente en el momento en que se crean, así que si sólo se
    cambiara el texto visible, esos botones seguirían intentando
    controlar en OBS una fuente que ya no existe con ese nombre.

    Se usa tanto para un renombre hecho DESDE este programa (después
    de que OBS confirma el cambio) como para uno hecho desde OBS
    directamente (a través de on_input_name_changed): es indistinto
    de dónde vino, el resultado final tiene que ser el mismo."""
    if nombre_viejo == nombre_nuevo:
        return

    widgets = E.fuentes.get(nombre_viejo)
    if widgets is None:
        # O ya se migró por el otro camino (renombre local + eco del
        # evento de OBS llegando después), o esta fuente ni está
        # cargada en esta instancia. No hay nada que hacer.
        return

    try:
        vol_db = widgets["fader"].get()
    except Exception:
        vol_db = -60.0
    muted = widgets.get("muted", False)
    tipo_monitor = widgets.get("tipo_monitor", "OBS_MONITORING_TYPE_NONE")

    widgets["tarjeta_sombra"].destroy()
    del E.fuentes[nombre_viejo]

    E.niveles_actuales[nombre_nuevo] = E.niveles_actuales.pop(nombre_viejo, 0.0)
    E.niveles_crudos[nombre_nuevo] = E.niveles_crudos.pop(nombre_viejo, 0.0)
    E.niveles_entrada[nombre_nuevo] = E.niveles_entrada.pop(nombre_viejo, 0.0)
    E.niveles_antes_mute[nombre_nuevo] = E.niveles_antes_mute.pop(nombre_viejo, 0.0)
    E.ultima_actualizacion_nivel[nombre_nuevo] = E.ultima_actualizacion_nivel.pop(nombre_viejo, 0.0)
    if nombre_viejo in E.ultima_vez_saturado:
        E.ultima_vez_saturado[nombre_nuevo] = E.ultima_vez_saturado.pop(nombre_viejo)

    if nombre_viejo in E.colores_fuentes:
        E.colores_fuentes[nombre_nuevo] = E.colores_fuentes.pop(nombre_viejo)
        mod_configuracion.guardar_config_interfaz({"colores_fuentes": E.colores_fuentes})

    if nombre_viejo in E.fuentes_principales:
        E.fuentes_principales.discard(nombre_viejo)
        E.fuentes_principales.add(nombre_nuevo)
        mod_configuracion.guardar_config_interfaz({"fuentes_principales": sorted(E.fuentes_principales)})

    if nombre_viejo in E.orden_fuentes:
        E.orden_fuentes[E.orden_fuentes.index(nombre_viejo)] = nombre_nuevo

    try:
        if nombre_viejo in (getattr(E, "filtros_activos", None) or set()):
            E.filtros_activos.discard(nombre_viejo)
            E.filtros_activos.add(nombre_nuevo)
    except Exception:
        pass

    try:
        ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        if nombre_viejo in ocultas:
            ocultas.discard(nombre_viejo)
            ocultas.add(nombre_nuevo)
            E.fuentes_ocultas = ocultas
    except Exception:
        pass
    try:
        previo_map = getattr(E, "_estado_previo_oculta", None) or {}
        if nombre_viejo in previo_map:
            previo_map[nombre_nuevo] = previo_map.pop(nombre_viejo)
            E._estado_previo_oculta = previo_map
    except Exception:
        pass
    try:
        _guardar_orden_fuentes()
    except Exception:
        pass

    if nombre_viejo in E.escena_actual_nombres:
        E.escena_actual_nombres.discard(nombre_viejo)
        E.escena_actual_nombres.add(nombre_nuevo)

    try:
        if getattr(E, "fuente_seleccionada", None) == nombre_viejo:
            E.fuente_seleccionada = nombre_nuevo
            _actualizar_indicador_seleccion()
    except Exception:
        pass

    crear_fader_fuente(nombre_nuevo, vol_db, muted, tipo_monitor, nombre_visible=nombre_nuevo)
    _al_redimensionar_fuentes()
    _reubicar_fuentes()


def _iniciar_renombrar_fuente(nombre):
    """Doble clic en el nombre de una fuente: pide el nombre nuevo y,
    si es válido, se lo manda a OBS. La tarjeta en pantalla no se
    renombra en este momento -eso lo termina de hacer
    _renombrar_fuente_localmente, disparada por on_input_name_changed
    apenas OBS confirma el cambio- así que si OBS lo rechaza (por
    ejemplo, por nombre repetido) la interfaz nunca llega a mostrar
    algo que no sea cierto."""
    if not E.conectado:
        messagebox.showinfo("Sin conexión", "Conectate a OBS antes de renombrar una fuente.")
        return
    if nombre == C.NOMBRE_FUENTE_EFECTOS:
        messagebox.showinfo(
            "No se puede renombrar",
            "Esta es la fuente interna del soundboard y el programa depende de que se llame así. No se puede renombrar."
        )
        return
    if nombre == C.NOMBRE_FUENTE_MUSICA:
        messagebox.showinfo(
            "No se puede renombrar",
            "Esta es la fuente interna de la música y el programa depende de que se llame así. No se puede renombrar."
        )
        return

    nuevo_nombre = simpledialog.askstring(
        "Renombrar fuente",
        f"Nuevo nombre para \"{nombre}\":",
        initialvalue=nombre
    )
    if nuevo_nombre is None:
        return
    nuevo_nombre = nuevo_nombre.strip()
    if not nuevo_nombre or nuevo_nombre == nombre:
        return
    if nuevo_nombre in E.fuentes:
        messagebox.showerror("Nombre en uso", f"Ya existe una fuente llamada \"{nuevo_nombre}\".")
        return

    threading.Thread(target=_renombrar_fuente_en_hilo, args=(nombre, nuevo_nombre), daemon=True).start()


def _renombrar_fuente_en_hilo(nombre_viejo, nombre_nuevo):
    try:
        E.cliente_obs.set_input_name(nombre_viejo, nombre_nuevo)
    except Exception as e:
        E.ventana.after(0, lambda e=e: messagebox.showerror(
            "Error al renombrar",
            f"No se pudo renombrar la fuente en OBS.\n\n{e}"
        ))


def _eliminar_fuente(nombre):
    """Clic derecho > 'Eliminar fuente…': a diferencia de todo lo demás
    en este menú, esto borra la fuente de OBS de verdad (no sólo la
    tarjeta de la consola), así que primero se avisa bien claro y
    después se chequea si es una fuente 'global' (Mic/Aux, Audio de
    escritorio: las que vienen de Configuración > Audio de OBS, no de
    una escena puntual), porque borrar esas no es lo mismo que borrar
    una fuente común y puede dejar ese canal roto en OBS -así que no se
    permite desde acá-. La tarjeta se termina de sacar sola cuando
    llegue el evento on_input_removed, igual que si se hubiera borrado
    directamente desde OBS."""
    if not E.conectado:
        messagebox.showwarning("Sin conexión", "Conectate a OBS para eliminar una fuente.")
        return
    if nombre == C.NOMBRE_FUENTE_EFECTOS:
        messagebox.showinfo(
            "No se puede eliminar",
            "Esta es la fuente interna del soundboard y el programa depende de que exista. "
            "No se puede eliminar."
        )
        return
    if nombre == C.NOMBRE_FUENTE_MUSICA:
        messagebox.showinfo(
            "No se puede eliminar",
            "Esta es la fuente interna de la música y el programa depende de que exista. "
            "No se puede eliminar."
        )
        return

    # La consulta de si es una fuente global se hace en un hilo (como
    # cualquier otro pedido a OBS) para no trabar la interfaz mientras
    # se espera la respuesta; recién con eso resuelto se sigue con el
    # aviso o la confirmación, ya de vuelta en el hilo principal.
    threading.Thread(target=_chequear_global_y_eliminar_fuente, args=(nombre,), daemon=True).start()


def _chequear_global_y_eliminar_fuente(nombre):
    try:
        globales = mod_obs_cliente._leer_fuentes_globales_obs()
    except Exception:
        globales = set()
    E.ventana.after(0, lambda: _continuar_eliminar_fuente(nombre, nombre in globales))


def _continuar_eliminar_fuente(nombre, es_global):
    if nombre not in E.fuentes:
        # Pudo haber desaparecido mientras se consultaba si era global.
        return

    if es_global:
        messagebox.showinfo(
            "No se puede eliminar",
            f"\"{nombre}\" es un canal de audio global de OBS (Mic/Aux o Audio de escritorio, "
            "de Configuración > Audio), no una fuente común de una escena. Borrarlo desde acá "
            "puede dejar ese canal roto en OBS, así que no está permitido desde la consola: "
            "si hace falta, se cambia desde la propia Configuración > Audio de OBS."
        )
        return

    if not messagebox.askyesno(
        "Eliminar fuente",
        f"Se va a borrar la fuente \"{nombre}\" de OBS por completo -no sólo de la consola-. "
        "Esta acción no se puede deshacer.\n\n¿Confirmar?"
    ):
        return

    threading.Thread(target=_eliminar_fuente_en_hilo, args=(nombre,), daemon=True).start()


def _eliminar_fuente_en_hilo(nombre):
    try:
        E.cliente_obs.remove_input(nombre)
    except Exception as e:
        E.ventana.after(0, lambda e=e: messagebox.showerror(
            "Error al eliminar",
            f"No se pudo eliminar la fuente en OBS.\n\n{e}"
        ))


def _quitar_fuente_de_escenas(nombre):
    """Clic derecho > 'Quitar de todas las escenas…': saca la fuente de
    todas las escenas de OBS pero NO la borra (sigue existiendo como
    input y se puede reagregar desde OBS). La tarjeta queda atenuada
    hasta que vuelva a alguna escena."""
    if not E.conectado:
        messagebox.showwarning("Sin conexión", "Conectate a OBS para modificar las escenas.")
        return
    if nombre == C.NOMBRE_FUENTE_EFECTOS:
        messagebox.showinfo(
            "No se puede quitar",
            "Esta es la fuente interna del soundboard y el programa depende de que esté en escena. "
            "No se puede quitar."
        )
        return
    if nombre == C.NOMBRE_FUENTE_MUSICA:
        messagebox.showinfo(
            "No se puede quitar",
            "Esta es la fuente interna de la música y el programa depende de que esté en escena. "
            "No se puede quitar."
        )
        return
    if nombre not in E.fuentes:
        return
    if nombre in E.fuentes_principales:
        messagebox.showinfo(
            "Es una fuente principal",
            f"\"{nombre}\" está marcada como principal y el programa la mantiene en todas las "
            "escenas. Quitala de principales primero si la querés sacar de escena."
        )
        return
    if not messagebox.askyesno(
        "Quitar de todas las escenas",
        f"Se va a quitar \"{nombre}\" de todas las escenas de OBS.\n"
        "La fuente NO se borra: sigue existiendo y se puede reagregar desde OBS."
        "\n\n¿Confirmar?"
    ):
        return
    threading.Thread(target=_quitar_de_escenas_en_hilo, args=(nombre,), daemon=True).start()


def _quitar_de_escenas_en_hilo(nombre):
    try:
        cuantas = mod_obs_cliente.quitar_fuente_de_todas_las_escenas(nombre)
    except Exception as e:
        E.ventana.after(0, lambda e=e: messagebox.showerror(
            "Error al quitar",
            f"No se pudo quitar la fuente de las escenas.\n\n{e}"
        ))
        return

    def _avisar():
        try:
            actualizar()
        except Exception:
            pass
        if cuantas:
            messagebox.showinfo(
                "Listo",
                f"\"{nombre}\" se quitó de {cuantas} escena(s).")
        else:
            messagebox.showinfo(
                "Sin cambios",
                f"\"{nombre}\" no estaba en ninguna escena.")

    E.ventana.after(0, _avisar)



def _quitar_internas_de_otras_escenas():
    """Limpieza para escenas ya 'contaminadas' por el modo anterior
    (Efectos/Música en todas): los quita de todas SALVO la que está al
    aire. Ideal para escenas de cámaras o capturas que tienen que quedar
    limpias. Los inputs no se borran."""
    if not E.conectado:
        messagebox.showwarning("Sin conexión", "Conectate a OBS para limpiar las escenas.")
        return
    if not messagebox.askyesno(
        "Quitar Efectos/Música de otras escenas",
        "Se van a quitar las fuentes internas (Efectos y Música) de TODAS "
        "las escenas SALVO la que está al aire ahora.\n"
        "Las fuentes NO se borran: siguen existiendo para usarlas donde "
        "corresponda.\n\n¿Confirmar?"
    ):
        return
    threading.Thread(target=_quitar_internas_en_hilo, daemon=True).start()


def _quitar_internas_en_hilo():
    try:
        programa, cuantas = mod_obs_cliente.quitar_internas_de_otras_escenas()
    except Exception as e:
        E.ventana.after(0, lambda e=e: messagebox.showerror(
            "Error al limpiar",
            f"No se pudieron limpiar las escenas.\n\n{e}"
        ))
        return

    def _avisar():
        try:
            actualizar()
        except Exception:
            pass
        if cuantas:
            messagebox.showinfo(
                "Listo",
                f"Efectos/Música quitados de {cuantas} escena(s). "
                f"Siguen en '{programa or 'la escena al aire'}'.")
        else:
            messagebox.showinfo(
                "Sin cambios",
                "Efectos/Música ya estaban sólo en la escena al aire.")

    E.ventana.after(0, _avisar)


def _guardar_permitidas():
    try:
        mapa = getattr(E, "escenas_permitidas", None) or {}
        if not isinstance(mapa, dict):
            mapa = {}
        mod_configuracion.guardar_config_interfaz(
            {"escenas_permitidas": {col: sorted(val) for col, val in mapa.items()}})
    except Exception:
        pass


def _migrar_permitidas_legacy():
    """Pasa el formato viejo (lista plana) a la colección al aire, una
    sola vez. Devuelve True si migró algo. Nunca lanza."""
    try:
        legacy = list(getattr(E, "_permitidas_legacy", None) or [])
        if not legacy:
            return False
        col = str(getattr(E, "coleccion_actual", "") or "")
        if not col:
            return False
        if not isinstance(getattr(E, "escenas_permitidas", None), dict):
            E.escenas_permitidas = {}
        if col in E.escenas_permitidas:
            E._permitidas_legacy = []
            return False
        E.escenas_permitidas[col] = set(legacy)
        E._permitidas_legacy = []
        _guardar_permitidas()
        return True
    except Exception:
        return False


def _abrir_permitidas():
    """Abre el diálogo de escenas permitidas (lista blanca: sólo ahí
    pueden estar Efectos/Música). Lee la lista de OBS en hilo."""
    if not E.conectado:
        messagebox.showwarning("Sin conexión", "Conectate a OBS para ver las escenas.")
        return
    threading.Thread(target=_cargar_permitidas_en_hilo, daemon=True).start()


def _cargar_permitidas_en_hilo():
    try:
        escenas = [mod_obs_eventos._valor(e, "scene_name", "sceneName")
                   for e in mod_obs_cliente._lista_de(
                       E.cliente_obs.get_scene_list(), "scenes")]
        escenas = sorted(s for s in escenas if s)
    except Exception as e:
        E.ventana.after(0, lambda e=e: messagebox.showerror(
            "Error", f"No se pudieron listar las escenas.\n\n{e}"))
        return
    try:
        coleccion = str(getattr(E, "coleccion_actual", "") or "")
    except Exception:
        coleccion = ""
    E.ventana.after(0, lambda: _mostrar_dialogo_permitidas(escenas, coleccion))


def _alternar_permitida(nombre, marcada, coleccion):
    """Tilda/destilda una escena DENTRO de su colección (los tildes son
    por colección porque los nombres se repiten). Al tildar deja todo
    (internas + favoritas) ya armado ahí."""
    try:
        if not coleccion:
            return False
        if not isinstance(getattr(E, "escenas_permitidas", None), dict):
            E.escenas_permitidas = {}
        grupo = E.escenas_permitidas.get(coleccion)
        if not isinstance(grupo, set):
            grupo = set()
            E.escenas_permitidas[coleccion] = grupo
        if marcada:
            grupo.add(nombre)
            tildada = True
        else:
            grupo.discard(nombre)
            tildada = False
        _guardar_permitidas()
    except Exception:
        tildada = False
        return False
    if tildada and E.conectado:
        threading.Thread(
            target=mod_obs_cliente.asegurar_todo_en_escena,
            args=(nombre,), daemon=True
        ).start()
    return tildada


def _mostrar_dialogo_permitidas(escenas, coleccion):
    """Checklist de escenas (lista blanca POR COLECCIÓN): SÓLO en las
    tildadas de ESTA colección pueden estar Efectos/Música. En las demás
    no se crea nada nunca, ni siquiera al aire (ahí el efecto sale sólo
    por parlantes y la música no se inyecta). Lo no tildado está a salvo
    por defecto. Si renombrás una escena, volvé a tildarla."""
    try:
        if not coleccion:
            messagebox.showinfo(
                "Escenas permitidas",
                "Todavía no se leyó la colección activa. Esperá a que "
                "termine de conectar y abrí de nuevo.")
            return
        win = tk.Toplevel(E.ventana)
    except Exception:
        return
    try:
        tildadas = set((getattr(E, "escenas_permitidas", None) or {}).get(coleccion) or set())
    except Exception:
        tildadas = set()
    win.title(f"Escenas permitidas ({coleccion})")
    win.configure(bg=C.COLOR_MENU_FONDO)
    try:
        win.attributes("-topmost", True)
    except Exception:
        pass
    try:
        win._imagenes = []
        foto_titulo = mod_ui_dibujo._imagen_svg_menu("menu/menu_permitidas.svg", 20)
        if foto_titulo is not None:
            win._imagenes.append(foto_titulo)
    except Exception:
        foto_titulo = None
    cabecera = tk.Frame(win, bg=C.COLOR_MENU_FONDO)
    cabecera.pack(fill="x", padx=14, pady=(12, 6))
    if foto_titulo is not None:
        tk.Label(cabecera, image=foto_titulo, bg=C.COLOR_MENU_FONDO,
                 bd=0, highlightthickness=0).pack(side="left", padx=(0, 8))
    tk.Label(
        cabecera,
        text=f"Colección: {coleccion}\nSÓLO en estas escenas pueden estar\nEfectos y Música:",
        bg=C.COLOR_MENU_FONDO, fg=C.COLOR_MENU_TEXTO,
        font=(E.FUENTE_UI, 9), justify="left",
    ).pack(side="left")
    et_resultado = tk.Label(
        win, text="Las escenas con Efectos/Música se tildan solas al conectar. "
                  "Re-detectar sólo AGREGA: nunca destilda lo que tildaste a mano.",
        bg=C.COLOR_MENU_FONDO, fg="#8fa0bd",
        font=(E.FUENTE_UI, 8), wraplength=420, justify="left")
    et_resultado.pack(fill="x", padx=14, pady=(0, 2))
    marco = tk.Frame(win, bg=C.COLOR_MENU_FONDO)
    marco.pack(fill="both", expand=True, padx=14, pady=4)
    try:
        foto_on = mod_ui_dibujo._imagen_svg_menu("menu/menu_check_on.svg", 16)
        foto_off = mod_ui_dibujo._imagen_svg_menu("menu/menu_check_off.svg", 16)
        if foto_on is not None:
            win._imagenes.append(foto_on)
        if foto_off is not None:
            win._imagenes.append(foto_off)
    except Exception:
        foto_on, foto_off = None, None
    con_iconos = foto_on is not None and foto_off is not None
    if not escenas:
        tk.Label(marco, text="(No hay escenas en OBS)",
                 bg=C.COLOR_MENU_FONDO, fg="#8fa0bd",
                 font=(E.FUENTE_UI, 9)).pack(anchor="w")

    def _tildadas_ahora():
        try:
            return set((getattr(E, "escenas_permitidas", None) or {}).get(coleccion) or set())
        except Exception:
            return set()

    def _pintar_fila(etiqueta_icono, nombre):
        try:
            marcada = nombre in _tildadas_ahora()
            if con_iconos:
                etiqueta_icono.config(image=foto_on if marcada else foto_off)
            else:
                etiqueta_icono.config(text="☑ " if marcada else "☐ ")
        except Exception:
            pass

    def _al_click(nombre, etiqueta_icono):
        try:
            _alternar_permitida(nombre, nombre not in _tildadas_ahora(), coleccion)
        except Exception:
            pass
        _pintar_fila(etiqueta_icono, nombre)

    filas = {}
    visibles = []

    def _agregar_fila(escena):
        if escena in visibles:
            return
        try:
            fila = tk.Frame(marco, bg=C.COLOR_MENU_FONDO, cursor="hand2")
            fila.pack(anchor="w", fill="x", pady=1)
            marcada_ini = escena in _tildadas_ahora()
            if con_iconos:
                et_icono = tk.Label(
                    fila, image=foto_on if marcada_ini else foto_off,
                    bg=C.COLOR_MENU_FONDO, bd=0, highlightthickness=0)
            else:
                et_icono = tk.Label(
                    fila, text="☑ " if marcada_ini else "☐ ",
                    bg=C.COLOR_MENU_FONDO, fg="white",
                    font=(E.FUENTE_UI, 10), bd=0, highlightthickness=0)
            et_icono.pack(side="left")
            et_texto = tk.Label(
                fila, text=escena, bg=C.COLOR_MENU_FONDO, fg="white",
                font=(E.FUENTE_UI, 10), anchor="w", bd=0, highlightthickness=0)
            et_texto.pack(side="left", fill="x", expand=True)
            for widget in (fila, et_icono, et_texto):
                widget.bind("<Button-1>",
                            lambda e, n=escena, i=et_icono: _al_click(n, i))
            filas[escena] = et_icono
            visibles.append(escena)
        except Exception:
            pass

    for escena in escenas:
        _agregar_fila(escena)

    def _redetectar():
        """Vuelve a buscar Efectos/Música en OBS (escenas anidadas y
        grupos incluidos) y tilda las nuevas. Nunca destilda nada."""
        try:
            boton_red.config(state="disabled", text="DETECTANDO…")
        except Exception:
            pass

        def _hilo():
            try:
                agregadas, _todas = mod_obs_cliente.adoptar_escenas_detectadas(
                    coleccion=coleccion)
            except Exception:
                agregadas = set()

            def _fin():
                for nombre in sorted(agregadas):
                    _agregar_fila(nombre)
                for nombre, icono in list(filas.items()):
                    _pintar_fila(icono, nombre)
                try:
                    if agregadas:
                        et_resultado.config(
                            text=f"Re-detección: {len(agregadas)} escena(s) nueva(s) "
                                 "tildada(s). Lo que tildaste a mano se conserva.",
                            fg="#2fd693")
                    else:
                        et_resultado.config(
                            text="Re-detección: no había escenas nuevas. "
                                 "Lo que tildaste a mano se conserva.",
                            fg="#8fa0bd")
                except Exception:
                    pass
                try:
                    boton_red.config(state="normal", text="RE-DETECTAR")
                except Exception:
                    pass
            try:
                win.after(0, _fin)
            except Exception:
                pass
        threading.Thread(target=_hilo, daemon=True).start()

    acciones = tk.Frame(win, bg=C.COLOR_MENU_FONDO)
    acciones.pack(fill="x", padx=14, pady=(8, 12))
    boton_red = tk.Button(
        acciones, text="RE-DETECTAR", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=6, font=(E.FUENTE_UI, 9, "bold"),
        cursor="hand2", command=_redetectar,
    )
    boton_red.pack(side="left", fill="x", expand=True, padx=(0, 4))
    tk.Button(
        acciones, text="CERRAR", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=6, font=(E.FUENTE_UI, 9, "bold"),
        cursor="hand2", command=win.destroy,
    ).pack(side="left", fill="x", expand=True, padx=(4, 0))



def _kinds_sin_audio():
    try:
        return set(getattr(E, "_kinds_sin_audio", None) or set())
    except Exception:
        return set()


def _kinds_con_audio():
    try:
        return set(getattr(E, "_kinds_con_audio", None) or set())
    except Exception:
        return set()


# Exclusión de no-audio pedida: Color/imagen/texto no van al panel.
_EXCLUIR_SIN_AUDIO = True


def _recordar_kind(kind, con_audio):
    try:
        if con_audio:
            s = _kinds_con_audio()
            if kind not in s:
                s.add(kind)
                E._kinds_con_audio = s
                mod_configuracion.guardar_config_interfaz({"kinds_con_audio": sorted(s)})
        else:
            s = _kinds_sin_audio()
            if kind not in s:
                s.add(kind)
                E._kinds_sin_audio = s
                mod_configuracion.guardar_config_interfaz({"kinds_sin_audio": sorted(s)})
    except Exception:
        pass


def _es_entrada_sin_audio(entrada, nombre):
    """True si el input no tiene audio (color, imagen, texto...): no va
    al panel, como el mixer de OBS. Una sola prueba por kind (604); lo
    conocido no se vuelve a probar. Nunca lanza."""
    try:
        kind = mod_obs_eventos._valor(entrada, "input_kind", "inputKind")
    except Exception:
        kind = None
    if not kind:
        return False
    if kind in _kinds_sin_audio():
        return True
    try:
        if kind in _kinds_con_audio() or kind in C.KINDS_CON_AUDIO:
            return False
    except Exception:
        pass
    try:
        E.cliente_obs.get_input_volume(nombre)
        _recordar_kind(kind, True)
        return False
    except Exception as e:
        if "604" not in str(e):
            return False
    _recordar_kind(kind, False)
    return True


def actualizar():
    if not E.conectado:
        messagebox.showinfo(
            "Sin conexión",
            "Conectate a OBS antes de actualizar."
        )
        return
    try:
        E._reintentos_vacio = 0
    except Exception:
        pass

    E.boton_actualizar.config(state="disabled", text="ACTUALIZANDO...")

    threading.Thread(target=_actualizar_en_hilo, daemon=True).start()


def _actualizar_en_hilo():
    """Envoltorio: si el cuerpo muere por lo que sea (antes moría en
    silencio y el panel quedaba vacío sin aviso), queda en el log y se
    programa la autocura."""
    try:
        _actualizar_en_hilo_cuerpo()
    except Exception as e:
        import traceback as _tb
        try:
            detalle = "".join(_tb.format_exception(type(e), e, e.__traceback__)).strip()[-2000:]
        except Exception:
            detalle = ""
        try:
            from consola_obs import red as mod_red
            mod_red.log_conexion("FUENTES", f"refresh MUERTO: {type(e).__name__}: {e} {detalle}")
        except Exception:
            pass
        try:
            _programar_reintento_si_vacio()
        except Exception:
            pass


def _actualizar_en_hilo_cuerpo():
    datos_fuentes = []
    error_general = None

    try:
        mod_obs_cliente.preparar_fuente_efectos()
    except Exception as e:
        print(f"No se pudo preparar la fuente de efectos: {e}")

    try:
        mod_obs_cliente.preparar_fuente_musica()
    except Exception as e:
        print(f"No se pudo preparar la fuente de música: {e}")

    try:
        mod_obs_cliente.asegurar_principales_en_permitidas()
    except Exception as e:
        print(f"No se pudieron asegurar las favoritas en permitidas: {e}")

    try:
        # STOP de orden: solo sin sesión activa (con un efecto en curso
        # lo mataría: era parte del bug de "agregar fuente corta todo").
        if not mod_obs_cliente._sesion_efecto_activa():
            E.cliente_obs.trigger_media_input_action(
                C.NOMBRE_FUENTE_EFECTOS, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
            )
    except Exception:
        pass

    try:
        respuesta_lista = E.cliente_obs.get_input_list()
        if respuesta_lista is None:
            # El OBS contestó OK pero sin datos (típico de OBS viejos o
            # de un corte a mitad del pedido): se avisa la causa probable
            # en vez del AttributeError crudo de antes.
            error_general = (
                "El OBS no devolvió la lista de fuentes (respuesta vacía). "
                "Causas típicas: OBS desactualizado en la otra PC (se necesita "
                "OBS 28 o más nuevo, con WebSocket 5.x: mirá Ayuda > Acerca de) "
                "o la red se cortó a mitad del pedido. Probá reconectar."
            )
            entradas = []
        else:
            entradas = respuesta_lista.inputs or []
    except Exception as e:
        error_general = str(e)
        entradas = []

    omitidas_sin_audio = [0]
    for entrada in entradas:
        try:
            nombre = mod_obs_eventos._valor(entrada, "input_name", "inputName")

            if not nombre:
                continue

            # Sin audio no va al panel (como el mixer de OBS): ni tarjeta
            # ni lecturas de volumen/mute/monitoreo (eran los 604s).
            try:
                if _EXCLUIR_SIN_AUDIO and _es_entrada_sin_audio(entrada, nombre):
                    omitidas_sin_audio[0] += 1
                    continue
            except Exception:
                pass

            try:
                respuesta_volumen = E.cliente_obs.get_input_volume(nombre)
                vol_db = mod_obs_eventos._valor(respuesta_volumen, "input_volume_db", "inputVolumeDb")
                if vol_db is None:
                    vol_db = -60.0
            except Exception as e:
                print(f"No se pudo leer el volumen de '{nombre}': {e}")
                vol_db = -60.0

            try:
                respuesta_mute = E.cliente_obs.get_input_mute(nombre)
                muted = mod_obs_eventos._valor(respuesta_mute, "input_muted", "inputMuted")
                if muted is None:
                    muted = False
            except Exception as e:
                print(f"No se pudo leer el mute de '{nombre}': {e}")
                muted = False

            try:
                respuesta_monitor = E.cliente_obs.get_input_audio_monitor_type(nombre)
                tipo_monitor = mod_obs_eventos._valor(respuesta_monitor, "monitor_type", "monitorType")
                if not tipo_monitor:
                    tipo_monitor = "OBS_MONITORING_TYPE_NONE"
                tipo_monitor = mod_obs_eventos._tipo_monitor_normalizado(tipo_monitor)
            except Exception as e:
                print(f"No se pudo leer el monitoreo de '{nombre}': {e}")
                tipo_monitor = "OBS_MONITORING_TYPE_NONE"

            try:
                con_filtros = mod_obs_cliente._tiene_filtros_activos(nombre)
            except Exception:
                con_filtros = False

            datos_fuentes.append({
                "nombre": nombre,
                "vol_db": vol_db,
                "muted": muted,
                "tipo_monitor": tipo_monitor,
                "con_filtros": con_filtros,
            })

        except Exception as e:
            print(f"No se pudo leer una fuente: {e}")
            continue

    nombres_en_escena = set()
    orden_escena = []
    escena_leida_ok = False
    try:
        respuesta_escena = E.cliente_obs.get_current_program_scene()
        escena_actual = mod_obs_eventos._valor(
            respuesta_escena,
            "current_program_scene_name", "currentProgramSceneName",
            "scene_name", "sceneName"
        )
        if escena_actual:
            try:
                E.escena_actual_nombre = escena_actual
            except Exception:
                pass
            try:
                # Igual que _refrescar_membresia_escena: expandir escenas
                # anidadas (Agregar > Escena) y grupos, si no los audios
                # de adentro quedan en gris aunque suenen al aire.
                activos, orden = mod_obs_cliente.expandir_escena_a_fuentes(escena_actual)
                for nm in orden:
                    if nm not in orden_escena:
                        orden_escena.append(nm)
                nombres_en_escena |= activos
            except Exception:
                try:
                    respuesta_items = E.cliente_obs.get_scene_item_list(escena_actual)
                    items = mod_obs_cliente._lista_de(
                        respuesta_items, "scene_items", "sceneItems")
                except Exception:
                    items = []
                for it in items or []:
                    nombre_item = mod_obs_eventos._valor(it, "source_name", "sourceName")
                    habilitado = mod_obs_eventos._valor(it, "scene_item_enabled", "sceneItemEnabled")
                    if not nombre_item:
                        continue
                    if nombre_item not in orden_escena:
                        orden_escena.append(nombre_item)
                    if habilitado:
                        nombres_en_escena.add(nombre_item)
            escena_leida_ok = True
    except Exception as e:
        print(f"No se pudo leer la escena activa: {e}")

    try:
        _lista_col, coleccion = mod_obs_cliente._leer_coleccion_actual()
        if coleccion:
            E.coleccion_actual = coleccion
    except Exception as e:
        print(f"No se pudo leer la colección de escenas: {e}")

    try:
        nombres_en_escena |= mod_obs_cliente._leer_fuentes_globales_obs()
    except Exception as e:
        print(f"No se pudo leer las fuentes de audio globales de OBS: {e}")

    try:
        from consola_obs import red as mod_red
        mod_red.log_conexion("FUENTES", f"refresh: {len(entradas)} entradas, "
                             f"{len(datos_fuentes)} con audio, "
                             f"{omitidas_sin_audio[0]} sin audio"
                             + (f" (error: {error_general})" if error_general else ""))
    except Exception:
        pass

    E.ventana.after(0, lambda: _aplicar_actualizacion(datos_fuentes, error_general, nombres_en_escena, escena_leida_ok, orden_escena))


def _aplicar_actualizacion(datos_fuentes, error, nombres_en_escena=None, escena_leida_ok=False, orden_escena=None):

    E.boton_actualizar.config(state="normal", text="ACTUALIZAR FUENTES")

    # Migración una sola vez del formato viejo de permitidas (lista
    # plana) a la colección al aire (E.coleccion_actual ya se leyó en el
    # hilo). Después de esto los tildes viejos valen para esta colección
    # y las demás arrancan cerradas.
    try:
        if _migrar_permitidas_legacy():
            print("Permitidas migradas a la colección al aire.")
    except Exception:
        pass

    if error is not None:
        messagebox.showerror(
            "Error al actualizar",
            f"No se pudieron obtener las fuentes.\n\n{error}"
        )
        return

    if escena_leida_ok:
        E.escena_actual_nombres = nombres_en_escena or set()
        E.escena_actual_obtenida = True
        try:
            E.orden_escena_actual = list(orden_escena or [])
        except Exception:
            pass
        try:
            _refrescar_titulo_escena()
        except Exception:
            pass

    nombres_activos = [d["nombre"] for d in datos_fuentes]

    try:
        E.filtros_activos = set(
            d["nombre"] for d in datos_fuentes if d.get("con_filtros"))
    except Exception:
        pass

    for nombre_existente in list(E.fuentes.keys()):
        if nombre_existente not in nombres_activos:
            E.fuentes[nombre_existente]["tarjeta_sombra"].destroy()
            del E.fuentes[nombre_existente]
            E.niveles_actuales.pop(nombre_existente, None)
            E.niveles_crudos.pop(nombre_existente, None)
            E.niveles_entrada.pop(nombre_existente, None)
            E.ultima_vez_saturado.pop(nombre_existente, None)
            if nombre_existente in E.orden_fuentes:
                E.orden_fuentes.remove(nombre_existente)
            _limpiar_referencias_fuente_borrada(nombre_existente)

    for datos in datos_fuentes:
        nombre = datos["nombre"]
        try:
            if nombre in E.fuentes:
                sincronizar_fuente(
                    nombre, datos["vol_db"], datos["muted"], datos["tipo_monitor"]
                )
            else:
                if nombre == C.NOMBRE_FUENTE_EFECTOS:
                    nombre_visible = C.ETIQUETA_FUENTE_EFECTOS
                elif nombre == C.NOMBRE_FUENTE_MUSICA:
                    nombre_visible = C.ETIQUETA_FUENTE_MUSICA
                else:
                    nombre_visible = nombre
                crear_fader_fuente(
                    nombre, datos["vol_db"], datos["muted"], datos["tipo_monitor"],
                    nombre_visible=nombre_visible
                )
        except Exception as e:
            print(f"Error creando/actualizando '{nombre}': {e}")

    # Poda de orden: nombres que nunca llegaron a tarjeta (config vieja
    # con fuentes borradas) no pueden quedar en la lista, o dejan
    # huecos aunque el posicionado sea denso en otros caminos.
    _podar_orden_sin_tarjeta()

    _al_redimensionar_fuentes()
    _reubicar_fuentes()
    _programar_reintento_si_vacio()


def _programar_reintento_si_vacio():
    """Si el panel quedó vacío con conexión viva, hasta 2 reintentos a
    los 3 s (cubre lecturas transitorias al conectar). Con tarjeta y sin
    tarjeta: resetea el contador."""
    try:
        if E.fuentes:
            try:
                E._reintentos_vacio = 0
            except Exception:
                pass
            return
        if not E.conectado:
            return
        if int(getattr(E, "_reintentos_vacio", 0) or 0) >= 2:
            return
        E._reintentos_vacio = int(getattr(E, "_reintentos_vacio", 0) or 0) + 1
        try:
            E.ventana.after(3000, _reintentar_si_vacio)
        except Exception:
            try:
                import threading as _th
                _t = _th.Timer(3.0, _reintentar_si_vacio)
                _t.daemon = True
                _t.start()
            except Exception:
                pass
    except Exception:
        pass


def _reintentar_si_vacio():
    try:
        if E.conectado:
            threading.Thread(target=_actualizar_en_hilo, daemon=True).start()
    except Exception:
        pass


def _podar_orden_sin_tarjeta():
    """Saca de E.orden_fuentes los nombres sin tarjeta (y lo guarda si
    podó algo). Nunca lanza."""
    try:
        podados = [n for n in E.orden_fuentes if n not in E.fuentes]
        if podados:
            E.orden_fuentes = [n for n in E.orden_fuentes if n in E.fuentes]
            mod_configuracion.guardar_config_interfaz({"orden_fuentes": list(E.orden_fuentes)})
    except Exception:
        pass
    try:
        ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        fantasmas = [n for n in ocultas if n not in E.fuentes]
        if fantasmas:
            for n in fantasmas:
                ocultas.discard(n)
            E.fuentes_ocultas = ocultas
            try:
                previo_map = dict(getattr(E, "_estado_previo_oculta", None) or {})
                for n in fantasmas:
                    previo_map.pop(n, None)
                E._estado_previo_oculta = previo_map
            except Exception:
                pass
            _guardar_orden_fuentes()
    except Exception:
        pass


def _limpiar_referencias_fuente_borrada(nombre):
    """Cuando una fuente desaparece de OBS -sea porque se la borró
    desde 'Eliminar fuente…' acá mismo, sea porque se la borró
    directamente desde OBS- no alcanza con sacar la tarjeta: antes esto
    dejaba basura colgada (la fuente seguía marcada como 'principal' o
    con color de etiqueta en la config guardada para siempre, y si
    tenía una ventana de Filtros o Propiedades abierta, esa ventana
    quedaba editando una fuente que ya no existe). Se limpia todo acá,
    en un único lugar, para que valga tanto si el borrado se hizo desde
    la consola como desde OBS."""
    try:
        if getattr(E, "fuente_seleccionada", None) == nombre:
            E.fuente_seleccionada = None
            _actualizar_indicador_seleccion()
    except Exception:
        pass
    cambios_interfaz = {}
    if nombre in E.fuentes_principales:
        E.fuentes_principales.discard(nombre)
        cambios_interfaz["fuentes_principales"] = sorted(E.fuentes_principales)
    if nombre in E.colores_fuentes:
        E.colores_fuentes.pop(nombre, None)
        cambios_interfaz["colores_fuentes"] = E.colores_fuentes
    try:
        ocultas = set(getattr(E, "fuentes_ocultas", None) or set())
        if nombre in ocultas:
            ocultas.discard(nombre)
            E.fuentes_ocultas = ocultas
            cambios_interfaz["fuentes_ocultas"] = sorted(ocultas)
    except Exception:
        pass
    try:
        previo_map = getattr(E, "_estado_previo_oculta", None) or {}
        if nombre in previo_map:
            previo_map.pop(nombre, None)
            E._estado_previo_oculta = previo_map
            cambios_interfaz["fuentes_ocultas_previo"] = dict(previo_map)
    except Exception:
        pass
    try:
        if isinstance(getattr(E, "filtros_activos", None), set):
            E.filtros_activos.discard(nombre)
    except Exception:
        pass
    if cambios_interfaz:
        mod_configuracion.guardar_config_interfaz(cambios_interfaz)

    if E._dialogo_filtros_abierto.get("nombre") == nombre:
        ventana_filtros = E._dialogo_filtros_abierto.get("ventana")
        E._dialogo_filtros_abierto["nombre"] = None
        E._dialogo_filtros_abierto["refrescar"] = None
        E._dialogo_filtros_abierto["ventana"] = None
        if ventana_filtros is not None:
            try:
                ventana_filtros.destroy()
            except Exception:
                pass

    if E._dialogo_propiedades_abierto.get("nombre") == nombre:
        ventana_propiedades = E._dialogo_propiedades_abierto.get("ventana")
        E._dialogo_propiedades_abierto["nombre"] = None
        E._dialogo_propiedades_abierto["ventana"] = None
        if ventana_propiedades is not None:
            try:
                ventana_propiedades.destroy()
            except Exception:
                pass
