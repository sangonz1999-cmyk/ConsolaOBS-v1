import math
import os
import time
import tkinter as tk

from tkinter import filedialog, messagebox, simpledialog
from tkinter import font as tkfont

from consola_obs.compat import HAY_PILLOW, Image, ImageDraw, ImageOps, ImageTk
from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import rutas as R
from consola_obs import configuracion as mod_configuracion
from consola_obs import utilidades as mod_utilidades
from consola_obs.audio import reproduccion as mod_audio_reproduccion
from consola_obs.ui import dibujo as mod_ui_dibujo
from consola_obs.ui import pintura as mod_ui_pintura
from consola_obs.ui import medidores as mod_ui_medidores
from consola_obs.ui import menu_moderno as mod_menu_moderno
from consola_obs.ui import ventana as mod_ui_ventana


def asignar_sonido(indice):
    ruta = filedialog.askopenfilename(
        title="Elegí un archivo de audio",
        filetypes=[
            ("Archivos de audio", "*.mp3 *.wav *.ogg *.flac *.m4a"),
            ("Todos los archivos", "*.*")
        ]
    )
    if not ruta:
        return

    datos_previos = E.config_soundboard.get(str(indice), {})

    nombre_boton = simpledialog.askstring(
        "Nombre del sonido",
        "¿Cómo querés llamar a este sonido?",
        initialvalue=datos_previos.get("nombre", os.path.splitext(os.path.basename(ruta))[0])
    )
    if not nombre_boton:
        return

    E.config_soundboard[str(indice)] = {
        "nombre": nombre_boton,
        "archivo": ruta,
        "imagen": datos_previos.get("imagen"),
        "color": datos_previos.get("color"),
    }

    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def _formatear_db_pad(db):
    if db <= E.UMBRAL_SILENCIO:
        return "SILENCIO"
    return f"{db:.1f} dB"


def _db_a_pct_pad(db):
    if db is None:
        return 100.0
    if db <= -60.0:
        return 0.0
    linear = 10.0 ** (db / 20.0)
    pct = linear * 100.0
    return max(0.0, min(200.0, pct))


def _pct_a_db_pad(pct):
    if pct <= 0:
        return -60.0
    linear = pct / 100.0
    if linear < 0.001:
        return -60.0
    db = 20.0 * math.log10(linear)
    return max(-60.0, min(6.0, db))


def _bloque_volumen_pad(indice, marco):
    """Volumen propio del pad: barra horizontal estilo OBS dentro del
    menu de clic derecho. Se oye en el acto si el pad esta sonando; se
    guarda al soltar."""
    fondo = mod_menu_moderno.COLOR_FONDO
    volumen = mod_audio_reproduccion._volumen_pad(indice)
    pct_inicial = 100.0 if volumen is None else _db_a_pct_pad(volumen)

    _inicializando = {"v": True}

    def _al_cambiar_volumen(pct):
        if _inicializando["v"]:
            return
        import time
        if time.monotonic() - _tiempo_apertura_menu < 1.0:
            return
        db = _pct_a_db_pad(pct)
        mod_audio_reproduccion.establecer_volumen_pad(indice, db, guardar=False)

    control = mod_ui_medidores.construir_control_volumen_pad(
        marco, _al_cambiar_volumen, pct_inicial, ancho=190, bg=fondo,
        max_pct=200)
    # Desactivar el guard despues de que el control este creado
    marco.after(100, lambda: _inicializando.__setitem__("v", False))
    control.pack(pady=(2, 0))
    control.bind("<ButtonRelease-1>",
                 lambda e: mod_audio_reproduccion.guardar_volumen_pad())


_tiempo_apertura_menu = 0.0


def _abrir_menu_contextual_pad(indice, event):
    global _tiempo_apertura_menu
    import time
    _tiempo_apertura_menu = time.monotonic()
    """Menú de clic derecho de un pad: agrupa acá todo lo que antes eran
    botones sueltos (sonido, imagen, renombrar, color de etiqueta,
    vaciar) más la barra de volumen del pad. Es el MISMO menú que usan
    las fuentes (ver menu_moderno)."""
    datos = E.config_soundboard.get(str(indice)) or {}
    tiene_sonido = bool(datos.get("archivo"))
    color_actual = datos.get("color")

    def _construir(m):
        m.item("menu/menu_pad_sonido.svg",
               "Cambiar sonido…" if tiene_sonido else "Asignar sonido…",
               "🔊  Cambiar sonido…" if tiene_sonido else "🔊  Asignar sonido…",
               lambda: asignar_sonido(indice))
        if tiene_sonido:
            m.item("menu/menu_pad_imagen.svg", "Asignar imagen…",
                   "🖼  Asignar imagen…", lambda: asignar_imagen(indice))
            m.item("menu/menu_renombrar.svg", "Renombrar…", "✏  Renombrar…",
                   lambda: _iniciar_renombrar_pad(indice))
            m.separador()
            m.bloque(lambda marco: _bloque_volumen_pad(indice, marco))
        m.separador()
        m.flyout_colores("menu/menu_etiqueta.svg", "Color de etiqueta",
                         "🏷  Color de etiqueta", E.PALETA_ETIQUETAS,
                         color_actual,
                         lambda color: _asignar_color_pad(indice, color))
        m.separador()
        if tiene_sonido:
            m.item("menu/menu_eliminar.svg", "Vaciar pad", "🗑  Vaciar pad",
                   lambda: _quitar_pad(indice))
        m.item("menu/menu_eliminar.svg", "Eliminar pad", "🗑  Eliminar pad",
               lambda: _eliminar_pad(indice))
        m.separador()
        m.item("menu/menu_limpiar.svg", "Vaciar pads vacíos", "🧹  Vaciar pads vacíos",
                _vaciar_pads_vacios)
    mod_menu_moderno.abrir(event, _construir)


def _iniciar_renombrar_pad(indice):
    datos = E.config_soundboard.get(str(indice))
    if not datos or not datos.get("archivo"):
        return
    nuevo_nombre = simpledialog.askstring(
        "Renombrar sonido", "Nuevo nombre para este botón:", initialvalue=datos.get("nombre", "")
    )
    if nuevo_nombre is None:
        return
    nuevo_nombre = nuevo_nombre.strip()
    if not nuevo_nombre:
        return
    datos["nombre"] = nuevo_nombre
    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def _quitar_pad(indice):
    if not messagebox.askyesno("Quitar sonido", "¿Quitar el sonido asignado a este botón?"):
        return
    color = (E.config_soundboard.get(str(indice)) or {}).get("color")
    if color:
        E.config_soundboard[str(indice)] = {"nombre": None, "archivo": None, "imagen": None, "color": color}
    else:
        E.config_soundboard.pop(str(indice), None)
    for clave in [c for c in E.miniaturas_cargadas if c[0] == indice]:
        E.miniaturas_cargadas.pop(clave, None)
    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def _vaciar_pads_vacios():
    """Elimina todos los pads que no tienen sonido asignado."""
    vacios = [i for i in range(E.num_pads_soundboard)
              if not (E.config_soundboard.get(str(i)) or {}).get("archivo")]
    if not vacios:
        messagebox.showinfo("Vaciar pads vacíos", "No hay pads vacíos para eliminar.")
        return
    if not messagebox.askyesno(
        "Vaciar pads vacíos",
        "Se eliminarán %d pad(s) vacío(s). ¿Continuar?" % len(vacios)
    ):
        return
    if E._sesion_reproduccion.get("indice") is not None:
        mod_audio_reproduccion.detener_sonido(E._sesion_reproduccion["indice"])
    for indice in sorted(vacios, reverse=True):
        total = E.num_pads_soundboard
        if indice >= total:
            continue
        for i in range(indice, total - 1):
            siguiente = E.config_soundboard.pop(str(i + 1), None)
            if siguiente is None:
                E.config_soundboard.pop(str(i), None)
            else:
                E.config_soundboard[str(i)] = siguiente
        E.config_soundboard.pop(str(total - 1), None)
        E.num_pads_soundboard -= 1
        for clave in [c for c in E.miniaturas_cargadas if c[0] >= indice]:
            E.miniaturas_cargadas.pop(clave, None)
    mod_configuracion.guardar_config_soundboard()
    mod_configuracion.guardar_config_interfaz({"num_pads_soundboard": E.num_pads_soundboard})
    construir_soundboard()


def _eliminar_pad(indice):
    """A diferencia de 'Vaciar pad' (que sólo borra el sonido y deja el
    botón vacío en su lugar), esto saca el pad de la grilla por
    completo: corre todos los que están después una posición hacia
    atrás para cerrar el hueco -justo al revés de cómo
    _insertar_pad_al_principio los corre hacia adelante- y encoge la
    grilla en uno. Es 100% local: los pads no son objetos de OBS (todos
    comparten la única fuente Soundboard_Efectos), así que no hay nada
    que avisarle a OBS acá."""
    if not messagebox.askyesno(
        "Eliminar pad",
        "¿Eliminar este botón del soundboard? Los pads siguientes se corren un lugar para "
        "ocupar el hueco."
    ):
        return

    total = E.num_pads_soundboard
    if indice >= total:
        return

    # Si el pad que se está borrando es el que está sonando ahora mismo
    # (o cualquier otro, ya que a todos los que están después se les va
    # a correr el índice), se corta la reproducción antes de tocar
    # nada: si no, la sesión de reproducción queda apuntando a un
    # índice que después de correr pasa a ser otro pad distinto.
    if E._sesion_reproduccion.get("indice") is not None:
        mod_audio_reproduccion.detener_sonido(E._sesion_reproduccion["indice"])

    for i in range(indice, total - 1):
        siguiente = E.config_soundboard.pop(str(i + 1), None)
        if siguiente is None:
            E.config_soundboard.pop(str(i), None)
        else:
            E.config_soundboard[str(i)] = siguiente
    E.config_soundboard.pop(str(total - 1), None)
    E.num_pads_soundboard -= 1

    # Los índices de todo lo que estaba después del que se borró
    # cambiaron de lugar, así que las miniaturas cacheadas para esas
    # posiciones ya no corresponden al pad que muestran ahora: se
    # invalidan y se vuelven a generar solas al reconstruir la grilla.
    for clave in [c for c in E.miniaturas_cargadas if c[0] >= indice]:
        E.miniaturas_cargadas.pop(clave, None)

    mod_configuracion.guardar_config_soundboard()
    mod_configuracion.guardar_config_interfaz({"num_pads_soundboard": E.num_pads_soundboard})
    construir_soundboard()


def _pad_bajo_puntero(x_root, y_root):
    try:
        widget = E.ventana.winfo_containing(x_root, y_root)
    except Exception:
        return None
    while widget is not None:
        indice = getattr(widget, "indice_pad", None)
        if indice is not None:
            return indice
        widget = widget.master
    return None


def _borde_normal_pad(indice):
    # La celda siempre es invisible (mismo color que el panel): el color
    # de la etiqueta ya no se pinta acá afuera, sino en el marco de la
    # propia placa de vidrio (ver "color_marco" en _imagen_placa), así
    # no queda un cuadrado de color suelto alrededor del pad.
    return E.color_fondo_panel(), 2


def _restablecer_borde_pad(indice):
    celda = E._celdas_pads.get(indice)
    if not celda:
        return
    color, grosor = _borde_normal_pad(indice)
    celda.config(highlightbackground=color, highlightthickness=grosor)


def _resaltar_destino_pad(indice_nuevo):
    anterior = E._arrastre_pad["destino_resaltado"]
    if anterior == indice_nuevo:
        return
    if anterior is not None:
        _restablecer_borde_pad(anterior)
    if indice_nuevo is not None:
        celda = E._celdas_pads.get(indice_nuevo)
        if celda:
            celda.config(highlightbackground=C.MOD_ACENTO if E.es_moderna() else "#2fd693",
                         highlightthickness=3)
    E._arrastre_pad["destino_resaltado"] = indice_nuevo


def _limpiar_resaltado_pads():
    anterior = E._arrastre_pad["destino_resaltado"]
    if anterior is not None:
        _restablecer_borde_pad(anterior)
    E._arrastre_pad["destino_resaltado"] = None


def _iniciar_arrastre_pad(indice, event):
    E._arrastre_pad["indice"] = indice
    E._arrastre_pad["arrastrando"] = False
    E._arrastre_pad["x_inicio"] = event.x_root
    E._arrastre_pad["y_inicio"] = event.y_root


def _mover_arrastre_pad(indice, event):
    datos = E._arrastre_pad
    if datos["indice"] != indice:
        return
    if not datos["arrastrando"]:
        dx = abs(event.x_root - datos["x_inicio"])
        dy = abs(event.y_root - datos["y_inicio"])
        if dx < C.UMBRAL_ARRASTRE_PX and dy < C.UMBRAL_ARRASTRE_PX:
            return
        datos["arrastrando"] = True
    _resaltar_destino_pad(_pad_bajo_puntero(event.x_root, event.y_root))


def _soltar_arrastre_pad(indice, event):
    datos = E._arrastre_pad
    if datos["indice"] != indice:
        return
    fue_arrastre = datos["arrastrando"]
    datos["indice"] = None
    datos["arrastrando"] = False
    _limpiar_resaltado_pads()
    if not fue_arrastre:
        mod_audio_reproduccion.reproducir_sonido(indice)
        return
    destino = _pad_bajo_puntero(event.x_root, event.y_root)
    if destino is None or destino == indice:
        return
    _reordenar_pad(indice, destino)


def _reordenar_pad(indice_origen, indice_destino):
    """Intercambia el contenido de dos pads (arrastrar y soltar un pad
    sobre otro para acomodarlos donde el usuario quiera): a diferencia
    del orden de las fuentes, acá se hace un intercambio simple porque
    los pads ocupan siempre una grilla de posiciones fijas."""
    if indice_origen == indice_destino:
        return
    clave_o, clave_d = str(indice_origen), str(indice_destino)
    datos_o = E.config_soundboard.get(clave_o)
    datos_d = E.config_soundboard.get(clave_d)

    if datos_d is not None:
        E.config_soundboard[clave_o] = datos_d
    else:
        E.config_soundboard.pop(clave_o, None)
    if datos_o is not None:
        E.config_soundboard[clave_d] = datos_o
    else:
        E.config_soundboard.pop(clave_d, None)

    for indice in (indice_origen, indice_destino):
        for clave in [c for c in E.miniaturas_cargadas if c[0] == indice]:
            E.miniaturas_cargadas.pop(clave, None)

    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def _asignar_color_pad(indice, color):
    datos = E.config_soundboard.setdefault(str(indice), {})
    datos.setdefault("nombre", None)
    datos.setdefault("archivo", None)
    datos.setdefault("imagen", None)
    if color is None:
        datos.pop("color", None)
    else:
        datos["color"] = color
    if not datos.get("archivo") and not datos.get("imagen") and not datos.get("color"):
        E.config_soundboard.pop(str(indice), None)
    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def asignar_imagen(indice):
    if not E.config_soundboard.get(str(indice), {}).get("archivo"):
        messagebox.showwarning(
            "Asigná un sonido primero",
            "Elegí un archivo de audio para este botón antes de ponerle una imagen."
        )
        return

    ruta_imagen = filedialog.askopenfilename(
        title="Elegí una imagen para este sonido",
        filetypes=[
            ("Imágenes", "*.png *.jpg *.jpeg *.gif *.bmp"),
            ("Todos los archivos", "*.*")
        ]
    )
    if not ruta_imagen:
        return

    E.config_soundboard[str(indice)]["imagen"] = ruta_imagen
    for clave in [c for c in E.miniaturas_cargadas if c[0] == indice]:
        E.miniaturas_cargadas.pop(clave, None)

    mod_configuracion.guardar_config_soundboard()
    construir_soundboard()


def _partir_palabra_larga(palabra, fuente, ancho_max):
    """Corta a la fuerza una palabra que ni sola entra en el ancho
    (nombres sin espacios, como 'sali-de-ahi-maravilla...'): Tk hace lo
    mismo al dibujar, así la medición coincide con lo que se ve."""
    partes, actual = [], ""
    for caracter in palabra:
        if fuente.measure(actual + caracter) <= ancho_max:
            actual += caracter
        else:
            if actual:
                partes.append(actual)
            actual = caracter.lstrip()
    if actual:
        partes.append(actual)
    return partes or [palabra]


def _envolver_nombre_pad(texto, fuente, ancho_max):
    """Parte el nombre en líneas que entran en ancho_max píxeles,
    cortando por palabra completa (igual criterio que las tarjetas).
    Las continuaciones de una palabra larga se pegan SIN espacio, tal
    cual las dibuja Tk."""
    palabras = texto.split()
    if not palabras:
        return [texto]
    piezas = []
    for indice_palabra, palabra in enumerate(palabras):
        if fuente.measure(palabra) <= ancho_max:
            piezas.append((palabra, indice_palabra > 0))
        else:
            partes = _partir_palabra_larga(palabra, fuente, ancho_max)
            for i, parte in enumerate(partes):
                piezas.append((parte, indice_palabra > 0 and i == 0))
    lineas = []
    actual = ""
    for parte, con_espacio in piezas:
        if actual:
            candidato = actual + (" " if con_espacio else "") + parte
        else:
            candidato = parte
        if fuente.measure(candidato) <= ancho_max:
            actual = candidato
        else:
            lineas.append(actual)
            actual = parte
    lineas.append(actual)
    return lineas


RENGLONES_NOMBRE_PAD = 2
TAM_MIN_NOMBRE_PAD = 6


def _ajustar_nombre_pad(texto, familia, tam_max, ancho_max):
    """Achica la letra hasta que el nombre entre en RENGLONES_NOMBRE_PAD
    renglones; si ni al mínimo entra, lo recorta con …. Devuelve
    (tamaño, texto_a_mostrar). Así todas las etiquetas miden lo mismo
    y las celdas de la grilla quedan alineadas y del mismo tamaño."""
    tam = max(TAM_MIN_NOMBRE_PAD, int(tam_max))
    while tam > TAM_MIN_NOMBRE_PAD:
        fuente = tkfont.Font(family=familia, size=tam, weight="bold")
        if len(_envolver_nombre_pad(texto, fuente, ancho_max)) <= RENGLONES_NOMBRE_PAD:
            return tam, texto
        tam -= 1
    fuente = tkfont.Font(family=familia, size=TAM_MIN_NOMBRE_PAD, weight="bold")
    if len(_envolver_nombre_pad(texto, fuente, ancho_max)) <= RENGLONES_NOMBRE_PAD:
        return TAM_MIN_NOMBRE_PAD, texto
    recortado = texto
    while recortado and len(_envolver_nombre_pad(recortado + "…", fuente, ancho_max)) > RENGLONES_NOMBRE_PAD:
        recortado = recortado[:-1].rstrip()
    return TAM_MIN_NOMBRE_PAD, (recortado.rstrip() + "…") if recortado else "…"


def _geometria_cara_placa(ancho, alto):
    """Calcula la caja (x0, y0, x1, y1) y el radio de esquina de la CARA
    de un pad de 'ancho' x 'alto', con las mismas proporciones que usa
    _imagen_placa para dibujar marco/foso/cara. Se usa para que la
    miniatura del sonido encaje exactamente en ese hueco, en vez de
    quedar como un cuadrado más chico y descentrado."""
    ancho, alto = max(1, int(ancho)), max(1, int(alto))
    lado = min(ancho, alto)
    margen = max(1, round(lado * 0.035))
    grosor_marco = max(1, round(lado * 0.018))
    grosor_foso = max(1, round(lado * 0.009))
    radio = max(2, round(lado * 0.235))

    x0e, y0e = margen, margen
    x1e, y1e = ancho - 1 - margen, alto - 1 - margen
    x0f, y0f = x0e + grosor_marco, y0e + grosor_marco
    x1f, y1f = x1e - grosor_marco, y1e - grosor_marco
    x0c, y0c = x0f + grosor_foso, y0f + grosor_foso
    x1c, y1c = x1f - grosor_foso, y1f - grosor_foso

    radio_foso = max(2, radio - grosor_marco)
    radio_cara = max(2, radio_foso - grosor_foso)
    return (x0c, y0c, x1c, y1c), radio_cara


def _geometria_cara_moderna(ancho, alto):
    """Caja (x0, y0, x1, y1) y radio de la cara de un pad del tema
    Moderna: el interior del borde de _placa_moderna_tk. Las fórmulas
    son las mismas que usa esa placa (margen de 1 px, grosor de borde y
    radio proporcionales al lado), así que la imagen calza justo."""
    ancho, alto = max(24, int(ancho)), max(24, int(alto))
    lado = min(ancho, alto)
    radio_placa = max(3, round(lado * 0.07))
    grosor = max(2, round(lado * 0.016))
    x0 = y0 = 1 + grosor
    x1, y1 = ancho - 1 - grosor, alto - 1 - grosor
    return (x0, y0, x1, y1), max(1, radio_placa - grosor)


def _redimensionar_para_entrar(imagen, ancho_obj, alto_obj, radio=None):
    """Estira la imagen para que ocupe EXACTAMENTE el tamaño del pad
    (mismo ancho y alto que el recuadro), sin dejar bordes vacíos y sin
    recortar ninguna parte: se ve completa, de punta a punta. Si la
    imagen original no es cuadrada va a verse levemente estirada, pero
    eso es preferible a que le sobre marco vacío o que se le corte un
    pedazo.

    El remuestreo ahora es LANCZOS y no NEAREST. NEAREST copia el pixel
    más cercano y listo: cuando la imagen original es más chica que el
    pad (o no es un múltiplo exacto), eso se ve literalmente como
    bloques cuadrados y bordes en escalera -el "pixelado" de antes-.
    LANCZOS promedia el vecindario de cada pixel, así que las diagonales
    y las curvas de la imagen quedan suaves a cualquier tamaño de pad."""
    ancho_obj = max(1, round(ancho_obj))
    alto_obj = max(1, round(alto_obj))
    if radio is None:
        radio = max(2, round(min(ancho_obj, alto_obj) * 0.12))

    ancho_intermedio = ancho_obj * 4
    alto_intermedio = alto_obj * 4
    if imagen.width > ancho_intermedio or imagen.height > alto_intermedio:
        imagen.thumbnail((ancho_intermedio, alto_intermedio), Image.LANCZOS)

    imagen = imagen.resize((ancho_obj, alto_obj), Image.LANCZOS).convert("RGBA")

    # Las esquinas se redondean con una máscara suavizada (dibujada al
    # cuádruple y reducida) para que la miniatura acompañe la curva de
    # la cara del pad en vez de quedar como un recuadro pegado encima.
    mascara = Image.new("L", (ancho_obj * 4, alto_obj * 4), 0)
    ImageDraw.Draw(mascara).rounded_rectangle(
        [0, 0, ancho_obj * 4 - 1, alto_obj * 4 - 1], radius=max(1, radio) * 4, fill=255
    )
    imagen.putalpha(mascara.resize((ancho_obj, alto_obj), Image.LANCZOS))
    return imagen


def _obtener_imagen_decodificada(ruta_imagen):
    """Devuelve la imagen ya abierta y decodificada por Pillow (con
    exif_transpose y conversión de modo aplicados), cacheada por ruta
    de archivo. Esta es la parte cara (leer el archivo del disco y
    decodificarlo) y sólo se hace una vez por archivo, sin importar
    cuántas veces se pida después con distintos tamaños de pad."""
    if ruta_imagen in E._imagenes_decodificadas_cache:
        return E._imagenes_decodificadas_cache[ruta_imagen]

    imagen = Image.open(ruta_imagen)
    imagen = ImageOps.exif_transpose(imagen)
    if imagen.mode not in ("RGB", "RGBA"):
        imagen = imagen.convert("RGBA")

    # Si el archivo original es enorme (foto de celular, captura 4K),
    # la reducimos una sola vez acá a un tamaño "de sobra" para
    # cualquier pad, así las decodificaciones y resizes posteriores
    # trabajan siempre sobre una imagen chica en vez de la original.
    TAMANO_MAXIMO_CACHE = (900, 900)
    if imagen.width > TAMANO_MAXIMO_CACHE[0] or imagen.height > TAMANO_MAXIMO_CACHE[1]:
        imagen.thumbnail(TAMANO_MAXIMO_CACHE, Image.BOX)

    E._imagenes_decodificadas_cache[ruta_imagen] = imagen
    return imagen


def cargar_miniatura(indice, ruta_imagen, tamano, radio=None):
    """Carga (con caché) la imagen del pad ``indice`` ya redimensionada
    para entrar completa dentro de ``tamano`` = (ancho, alto), sin
    recortarla. Funciona con imágenes de cualquier tamaño de origen: las
    grandes (fotos de celular, capturas 4K, etc.) se abren igual y se
    reducen acá mismo antes de mostrarlas.

    La apertura y decodificación del archivo (lo caro) está separada
    en _obtener_imagen_decodificada y cacheada por ruta; acá sólo se
    cachea, por (indice, ruta, tamano), el PhotoImage final ya al tamaño
    del pad, que es una operación barata de repetir. La ruta va en la
    clave a propósito: si los pads se corren de lugar (detectar mete
    nuevos al principio), el índice solo mostraría la imagen vieja."""
    clave_cache = (indice, ruta_imagen, tamano, radio)
    if clave_cache in E.miniaturas_cargadas:
        return E.miniaturas_cargadas[clave_cache]

    ancho_obj, alto_obj = tamano

    try:
        if HAY_PILLOW:
            imagen = _obtener_imagen_decodificada(ruta_imagen)
            imagen = _redimensionar_para_entrar(imagen, ancho_obj, alto_obj, radio)
            foto = ImageTk.PhotoImage(imagen)
        else:
            foto = tk.PhotoImage(file=ruta_imagen)

        E.miniaturas_cargadas[clave_cache] = foto
        return foto
    except Exception as e:
        print(f"No se pudo cargar la imagen del botón {indice}: {e}")
        return None



def _refrescar_iluminacion_pad(indice):
    """Vuelve a pintar UN pad puntual con su estado actual (llama a la
    función que construir_soundboard() dejó guardada en
    _refrescos_pads). No hace nada si ese pad no está construido en
    este momento (por ejemplo, si se acaba de borrar)."""
    refrescar = E._refrescos_pads.get(indice)
    if refrescar is not None:
        refrescar()


def _fijar_pad_activo(indice):
    """Único lugar que cambia _sesion_reproduccion['indice']: además de
    guardar cuál es el pad "activo" (el que se apaga con fundido si se
    lo vuelve a tocar), prende o apaga el brillo del pad que
    corresponda en la interfaz. SIEMPRE hay que llamarla desde el hilo
    principal -si el aviso viene de un hilo de fondo, primero hay que
    pasarlo por ventana.after(0, ...)."""
    anterior = E._sesion_reproduccion.get("indice")
    # Sesión asentada (pad nuevo activo o todo apagado): se levanta el
    # bloqueo anti-spam del segundo clic (ver reproducir_sonido).
    E._sesion_reproduccion["deteniendo"] = False
    if anterior == indice:
        return
    _limpiar_overlay_progreso()
    E._sesion_reproduccion["indice"] = indice
    if anterior is not None:
        _refrescar_iluminacion_pad(anterior)
    if indice is not None:
        _refrescar_iluminacion_pad(indice)


def _apagar_pad_si_token_vigente(indice, token):
    """Apaga el pad SOLO si el token que lo prendió sigue siendo el
    vigente -si mientras tanto arrancó otra reproducción (el mismo pad
    reiniciado, o cualquier otro), no tocamos nada: esa reproducción
    nueva es la que manda ahora."""
    if E._sesion_reproduccion.get("token") == token:
        _fijar_pad_activo(None)


def _limpiar_overlay_progreso():
    """Borra la barra de progreso del pad (si hay) donde sea que esté."""
    ov = E._overlay_progreso
    E._overlay_progreso = None
    if not ov:
        return
    try:
        cv = ov.get("canvas")
        if cv is not None and cv.winfo_exists():
            for iid in ov.get("ids", ()):
                cv.delete(iid)
    except Exception:
        pass


FUENTE_TIEMPO_PAD = 7


def _texto_restante(segundos):
    segundos = max(0, int(round(segundos)))
    return f"{segundos // 60}:{segundos % 60:02d}"


def _imagen_barra_progreso(ancho_total, alto, radio, color_rgb, progreso, ancho_pastilla=0, alto_pastilla=0):
    """Capa RGBA del tamaño de la cara del pad mientras suena:
    - una franja oscura abajo con la barra de avance del color de la
      etiqueta (antes era un velo semitransparente que tapaba toda la
      imagen y se veía sucio);
    - una pastilla oscura arriba a la derecha, detrás del tiempo que
      falta (el texto lo pone Tk encima, nítido).
    Se dibuja al cuádruple y se reduce para que los bordes queden lisos.
    None sin Pillow."""
    try:
        if not HAY_PILLOW:
            return None
        S = 4
        W = max(1, int(round(ancho_total)))
        H = max(1, int(round(alto)))
        img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # Sombra suave en la parte de abajo para que la barra se lea sobre
        # cualquier imagen.
        alto_sombra = int(H * 0.38) * S
        for k in range(alto_sombra):
            a = int(150 * (k / max(1, alto_sombra)) ** 1.6)
            y = H * S - alto_sombra + k
            d.line([(0, y), (W * S, y)], fill=(8, 10, 14, a))
        # Pista + avance.
        margen = 4 * S
        grosor = max(4, round(H * 0.07)) * S
        y1 = H * S - margen
        y0 = y1 - grosor
        d.rounded_rectangle([margen, y0, W * S - margen, y1], radius=grosor // 2,
                            fill=(0, 0, 0, 170))
        avance = margen + (W * S - 2 * margen) * max(0.0, min(1.0, progreso))
        if avance - margen >= grosor:
            d.rounded_rectangle([margen, y0, avance, y1], radius=grosor // 2,
                                fill=tuple(color_rgb) + (255,))
        # Pastilla del tiempo.
        if ancho_pastilla and alto_pastilla:
            x1 = W * S - 3 * S
            x0 = x1 - ancho_pastilla * S
            y0p = 3 * S
            d.rounded_rectangle([x0, y0p, x1, y0p + alto_pastilla * S],
                                radius=alto_pastilla * S // 2, fill=(8, 10, 14, 200))
        # Las esquinas de abajo acompañan la curva de la cara.
        mascara = Image.new("L", img.size, 0)
        ImageDraw.Draw(mascara).rounded_rectangle(
            [0, 0, W * S - 1, H * S - 1], radius=max(1, int(radio)) * S, fill=255)
        alfa = Image.composite(img.getchannel("A"), Image.new("L", img.size, 0), mascara)
        img.putalpha(alfa)
        return ImageTk.PhotoImage(img.resize((W, H), Image.LANCZOS))
    except Exception:
        return None


def _medidas_pastilla(texto):
    fuente = tkfont.Font(family=E.FUENTE_UI, size=FUENTE_TIEMPO_PAD, weight="bold")
    return fuente.measure(texto) + 10, fuente.metrics("linespace") + 2


def _crear_overlay_progreso(cv, x0, y0, x1, y1, radio, color, prog, restante=None):
    """Crea la barra (y el tiempo que falta) sobre la cara del pad.
    Devuelve (ids, foto_or_None, texto)."""
    try:
        texto = _texto_restante(restante) if restante is not None else ""
        if HAY_PILLOW:
            try:
                rgb = mod_ui_dibujo._hex_a_rgb(color)
            except Exception:
                return ((), None, texto)
            ancho_p, alto_p = _medidas_pastilla(texto) if texto else (0, 0)
            foto = _imagen_barra_progreso(x1 - x0, y1 - y0, radio, rgb, prog, ancho_p, alto_p)
            if foto is None:
                return ((), None, texto)
            ids = [cv.create_image(x0, y0, anchor="nw", image=foto)]
            if texto:
                ids.append(cv.create_text(
                    x1 - 3 - ancho_p / 2, y0 + 3 + alto_p / 2, text=texto, fill="#f2f5fa",
                    font=(E.FUENTE_UI, FUENTE_TIEMPO_PAD, "bold")))
            return (tuple(ids), foto, texto)
        xx = x0 + (x1 - x0) * max(0.0, min(1.0, prog))
        return ((cv.create_rectangle(
            x0, y1 - 6, xx, y1, fill=color, outline=""),), None, texto)
    except Exception:
        return ((), None, "")


def _mover_overlay_progreso(ov, cv, x0, y0, x1, y1, radio, color, prog, ancho_ahora, restante=None):
    """Avanza la barra (regenera la imagen sólo si avanzó ≥2 px, cambió
    el color o cambió el segundo del tiempo que falta)."""
    try:
        ids = ov.get("ids", ())
        texto = _texto_restante(restante) if restante is not None else ""
        if HAY_PILLOW:
            if (abs(ancho_ahora - ov.get("ancho", -99)) >= 2 or ov.get("color") != color
                    or ov.get("texto") != texto):
                try:
                    rgb = mod_ui_dibujo._hex_a_rgb(color)
                except Exception:
                    return
                ancho_p, alto_p = _medidas_pastilla(texto) if texto else (0, 0)
                foto = _imagen_barra_progreso(x1 - x0, y1 - y0, radio, rgb, prog, ancho_p, alto_p)
                if foto is None:
                    return
                cv.itemconfig(ids[0], image=foto)
                if len(ids) > 1:
                    cv.itemconfig(ids[1], text=texto)
                    cv.coords(ids[1], x1 - 3 - ancho_p / 2, y0 + 3 + alto_p / 2)
                ov["foto"] = foto
                ov["ancho"] = ancho_ahora
                ov["color"] = color
                ov["texto"] = texto
        elif ids:
            xx = x0 + (x1 - x0) * max(0.0, min(1.0, prog))
            cv.coords(ids[0], x0, y1 - 6, xx, y1)
            cv.itemconfig(ids[0], fill=color)
    except Exception:
        E._overlay_progreso = None


def _refrescar_barra_progreso():
    """Loop cada ~40 ms: pinta sobre la cara del pad que suena una barra
    semitransparente del color de su etiqueta, barriendo de izquierda a
    derecha al ritmo real del audio (inicio + duración de la sesión).
    Vale en Profesional y Moderna (ambas usan pad_canvas + caja_cara).
    Sin duración conocida no se muestra nada."""
    try:
        ses = E._sesion_reproduccion
        indice = ses.get("indice")
        duracion = ses.get("duracion") or 0
        if indice is None or duracion <= 0:
            _limpiar_overlay_progreso()
        else:
            progreso = (time.time() - (ses.get("inicio") or 0)) / duracion
            if progreso >= 1.0:
                _limpiar_overlay_progreso()
            else:
                info = (E._canvas_pads or {}).get(indice)
                datos_pad = E.config_soundboard.get(str(indice)) or {}
                if info is None:
                    _limpiar_overlay_progreso()
                else:
                    cv, (x0, y0, x1, y1), radio = info
                    try:
                        viva = cv.winfo_exists()
                    except Exception:
                        viva = False
                    if not viva:
                        _limpiar_overlay_progreso()
                    else:
                        color = datos_pad.get("color") or E.color_acento()
                        ancho_ahora = (x1 - x0) * progreso
                        restante = max(0.0, duracion * (1.0 - progreso))
                        ov = E._overlay_progreso
                        if ov is None or ov.get("indice") != indice:
                            _limpiar_overlay_progreso()
                            ids, foto, texto = _crear_overlay_progreso(
                                cv, x0, y0, x1, y1, radio, color, progreso, restante)
                            if ids:
                                E._overlay_progreso = {
                                    "indice": indice, "ids": ids, "canvas": cv,
                                    "ancho": ancho_ahora, "color": color,
                                    "foto": foto, "texto": texto,
                                }
                        else:
                            _mover_overlay_progreso(
                                ov, cv, x0, y0, x1, y1, radio, color, progreso, ancho_ahora,
                                restante)
            # Red de contención para la luz: sin OBS nadie informa el fin
            # (hilo local muerto, escucha cambiada a mitad, OBS caído).
            # Pasada la duración + margen, se apaga si sigue vigente.
            if not E.conectado:
                try:
                    if (time.time() - (ses.get("inicio") or 0)) > duracion + 0.5:
                        _apagar_pad_si_token_vigente(indice, ses.get("token"))
                except Exception:
                    pass
    except Exception:
        pass
    try:
        E.ventana.after(40, _refrescar_barra_progreso)
    except Exception:
        pass



def _columnas_disponibles():
    ancho_disponible = E.canvas_sb.winfo_width()
    # Huella real por columna: pad_ancho + padx 6 de cada lado (ver los
    # .grid(..., padx=6) de _reubicar_pads/construir_soundboard). Antes se
    # usaba +20, 8px de más por columna, y el piso caía una columna antes
    # de tiempo dejando un hueco de ~1 pad a la derecha.
    celda = mod_utilidades.medida_actual()["pad_ancho"] + 12
    if ancho_disponible <= 1 or celda <= 0:
        return E.columnas_soundboard
    # Regla 25%: la última columna puede quedar tapada hasta un cuarto
    # de pad; si se tapa más, baja a la fila de abajo.
    return max(1, int((ancho_disponible + 0.25 * celda) // celda))


def _al_redimensionar_soundboard(event=None):
    """Reacomoda la grilla en vivo durante el arrastre (throttle corto
    de 15ms): sólo reubica celdas ya existentes, no destruye ni crea
    nada (ver _reubicar_pads)."""
    # El panel vive dentro del canvas con anchor="nw" sin ancho propio:
    # si no se le copia el ancho del canvas, el panel queda más angosto
    # que la vista y todo (grilla + botones DETECTAR/AGREGAR con fill=x)
    # se ve recortado a la izquierda con un hueco vacío a la derecha.
    # Mismo criterio que los canvas de filtros/propiedades/fuentes.
    try:
        if event is not None and getattr(event, "width", 0) > 1:
            E.canvas_sb.itemconfig(E._ventana_panel_sb_id, width=event.width)
    except Exception:
        pass
    mod_ui_ventana.entrar_modo_super()
    if E._trabajo_redimension_soundboard["id"] is not None:
        E.ventana.after_cancel(E._trabajo_redimension_soundboard["id"])
    E._trabajo_redimension_soundboard["id"] = E.ventana.after(15, _aplicar_redimension_soundboard)


def _aplicar_redimension_soundboard():
    E._trabajo_redimension_soundboard["id"] = None
    _reubicar_pads()


def _reubicar_pads():
    """Reacomoda las celdas ya existentes según las columnas que entran
    ahora, SIN destruir ni recrear nada (como el soundboard de Nico:
    pads de tamaño fijo que solo cambian de fila/columna). Es barato y
    no parpadea, así que se puede llamar en vivo durante un arrastre."""
    columnas = max(1, _columnas_disponibles())
    E.columnas_soundboard = columnas
    # Si la cantidad de columnas no cambió, las posiciones son las
    # mismas: no hay nada que mover.
    if E._ultimas_columnas_pads.get("valor") == columnas:
        mod_ui_ventana.actualizar_scroll_soundboard()
        return
    E._ultimas_columnas_pads["valor"] = columnas
    for i in range(E.num_pads_soundboard):
        celda = E._celdas_pads.get(i)
        if celda is None:
            continue
        try:
            if not celda.winfo_exists():
                continue
        except Exception:
            continue
        celda.grid_forget()
        celda.grid(row=i // columnas, column=i % columnas, padx=6, pady=6)
    _repartir_columnas_grilla(columnas)
    mod_ui_ventana.actualizar_scroll_soundboard()


def _repartir_columnas_grilla(columnas):
    """Reparte el sobrante horizontal entre las columnas (weight=1) con
    las celdas centradas en su columna: los pads siguen con tamaño fijo
    de catálogo, pero los huecos crecen parejos y la grilla usa todo el
    ancho en vez de amontonarse a la izquierda con el resto a la
    derecha. Se resetean las columnas sobrantes de un layout anterior
    con más columnas para que no absorban espacio vacías."""
    marco = getattr(E, "_marco_grid_sb", None)
    try:
        if marco is None or not marco.winfo_exists():
            return
    except Exception:
        return
    # Resetea también las columnas de un layout anterior con más
    # columnas: una columna vacía con weight=1 absorbería espacio y
    # descentraría todo.
    previas = getattr(E, "_columnas_grilla_configuradas", 0) or 0
    for c in range(max(previas, columnas)):
        try:
            marco.grid_columnconfigure(c, weight=1 if c < columnas else 0)
        except Exception:
            pass
    E._columnas_grilla_configuradas = columnas


def construir_soundboard():
    for widget in E.panel_soundboard.winfo_children():
        widget.destroy()
    E._marco_grid_sb = None
    # Ancho del panel = ancho del canvas desde el primer cuadro (ver
    # _al_redimensionar_soundboard): si no, el primer pintado sale con
    # el panel angosto hasta el primer resize.
    try:
        E.canvas_sb.itemconfig(E._ventana_panel_sb_id, width=E.canvas_sb.winfo_width())
    except Exception:
        pass

    columnas = max(1, E.columnas_soundboard)
    medida = mod_utilidades.medida_actual()

    # Tamaño FIJO de catálogo (como los pads de Nico): la celda no se
    # estira según el espacio disponible; lo único que cambia con el
    # ancho del panel es la cantidad de columnas (ver _reubicar_pads).
    ancho_celda = medida["pad_ancho"]

    ancho_imagen_pad_base = ancho_celda - 12
    # Sin fila de botones ■/↻ (clic en el pad reproduce y clic de nuevo
    # detiene con fundido): el pie es sólo la etiqueta de nombre.
    pie_celda = 48
    alto_celda = ancho_imagen_pad_base + pie_celda

    marco_grid = tk.Frame(E.panel_soundboard, bg=E.color_fondo_panel())
    marco_grid.pack(fill="x")
    E._marco_grid_sb = marco_grid
    E._columnas_grilla_configuradas = 0
    _repartir_columnas_grilla(columnas)

    E._celdas_pads.clear()
    E._canvas_pads.clear()
    E._refrescos_pads.clear()

    for i in range(E.num_pads_soundboard):
        fila = i // columnas
        col = i % columnas

        datos = E.config_soundboard.get(str(i))
        tiene_sonido = bool(datos and datos.get("archivo"))

        color_etiqueta_pad = datos.get("color") if datos else None
        # La celda ya no es una "tarjeta" gris: es transparente contra el
        # panel, así lo único que se ve es la placa de vidrio del pad.
        # El color de la etiqueta YA NO se pinta acá afuera (eso se veía
        # como un cuadrado suelto rodeando la placa): ahora se aplica
        # directamente sobre el marco metálico de la propia placa, más
        # abajo, vía "color_marco".
        celda = tk.Frame(
            marco_grid, bg=E.color_fondo_panel(), width=ancho_celda, height=alto_celda,
            highlightbackground=E.color_fondo_panel(), highlightthickness=2
        )
        celda.grid(row=fila, column=col, padx=6, pady=6)
        celda.grid_propagate(False)
        celda.indice_pad = i
        E._celdas_pads[i] = celda
        # Clic izquierdo sostenido y arrastrado = mover el pad de lugar
        # (soltarlo sobre otro pad los intercambia); clic simple sin
        # arrastre = reproducir. Clic derecho = menú con el resto de las
        # acciones.
        celda.bind("<ButtonPress-1>", lambda e, idx=i: _iniciar_arrastre_pad(idx, e))
        celda.bind("<B1-Motion>", lambda e, idx=i: _mover_arrastre_pad(idx, e))
        celda.bind("<ButtonRelease-1>", lambda e, idx=i: _soltar_arrastre_pad(idx, e))
        celda.bind("<Button-3>", lambda e, idx=i: _abrir_menu_contextual_pad(idx, e))

        ancho_imagen_pad = ancho_celda - 12
        alto_pad_principal = ancho_imagen_pad
        pad_canvas = tk.Canvas(
            celda, width=ancho_imagen_pad, height=alto_pad_principal,
            bg=E.color_fondo_panel(), highlightthickness=0, cursor="hand2"
        )
        pad_canvas.pack(pady=(8, 4))

        # Color de acento del pad: el que eligió el usuario si puso uno,
        # el verde de la consola si tiene sonido, y nada (gris de fábrica)
        # si está vacío.
        acento_pad = color_etiqueta_pad or ((C.MOD_ACENTO if E.es_moderna() else "#2fd693") if tiene_sonido else None)

        pad_esta_sonando = E._sesion_reproduccion.get("indice") == i
        _hacer_placa = (mod_ui_dibujo._placa_moderna_tk if E.es_moderna()
                        else mod_ui_dibujo._placa_tk)
        placa_normal = _hacer_placa(ancho_imagen_pad, alto_pad_principal, acento_pad, tiene_sonido,
                                    color_marco=color_etiqueta_pad, reproduciendo=pad_esta_sonando)
        if placa_normal is not None:
            pad_canvas.imagen_placa = placa_normal
            id_placa = pad_canvas.create_image(0, 0, anchor="nw", image=placa_normal)

            def _pintar_placa(canvas=pad_canvas, id_img=id_placa, w=ancho_imagen_pad,
                              h=alto_pad_principal, acento=acento_pad, enc=tiene_sonido,
                              hover=False, presionado=False, reproduciendo=False,
                              color_marco=color_etiqueta_pad, hacer=_hacer_placa):
                foto = hacer(w, h, acento, enc, hover, presionado, color_marco=color_marco,
                             reproduciendo=reproduciendo)
                if foto is not None:
                    canvas.imagen_placa = foto
                    canvas.itemconfig(id_img, image=foto)
        else:
            # Respaldo sin Pillow: se sigue usando el dibujo viejo de Tk.
            mod_ui_dibujo._dibujar_boton_vidrio(
                pad_canvas, 1, 1, ancho_imagen_pad - 1, alto_pad_principal - 1,
                ("#146b58" if tiene_sonido else "#181d27"), grosor=3
            )
            _pintar_placa = None

        # Estado del mouse sobre este pad puntual, para poder
        # combinarlo con "reproduciendo" (que puede cambiar en
        # cualquier momento, sin que el mouse se haya movido) cada vez
        # que se repinta la placa.
        _estado_mouse_pad = {"hover": False, "presionado": False}

        def _refrescar_pad(hover=None, presionado=None, f=_pintar_placa, idx=i, estado=_estado_mouse_pad):
            if f is None:
                return
            if hover is not None:
                estado["hover"] = hover
            if presionado is not None:
                estado["presionado"] = presionado
            f(hover=estado["hover"], presionado=estado["presionado"],
              reproduciendo=(E._sesion_reproduccion.get("indice") == idx))

        E._refrescos_pads[i] = _refrescar_pad

        if _pintar_placa is not None:
            pad_canvas.bind("<Enter>", lambda e, r=_refrescar_pad: r(hover=True))
            pad_canvas.bind("<Leave>", lambda e, r=_refrescar_pad: r(hover=False))

        ruta_imagen = datos.get("imagen") if datos else None
        # La imagen ocupa la cara del pad. En Moderna la cara es el
        # interior del borde (plano); en Profesional la caja de la placa
        # de vidrio.
        if E.es_moderna():
            # La imagen llena EXACTO el interior del borde de la placa
            # (misma caja y misma curva): ni un hueco alrededor ni
            # esquinas más redondeadas que el marco.
            caja_cara_img, radio_cara_img = _geometria_cara_moderna(
                ancho_imagen_pad, alto_pad_principal)
        else:
            # La imagen ocupa EXACTAMENTE la cara del pad (misma caja y mismo
            # radio de esquina que dibuja _imagen_placa), así llega de punta a
            # punta hasta el borde del foso sin quedar descentrada ni con las
            # esquinas cortadas en un radio distinto al del pad.
            caja_cara_img, radio_cara_img = _geometria_cara_placa(ancho_imagen_pad, alto_pad_principal)
        ancho_cara_img = max(1, round(caja_cara_img[2] - caja_cara_img[0]))
        alto_cara_img = max(1, round(caja_cara_img[3] - caja_cara_img[1]))
        E._canvas_pads[i] = (pad_canvas, tuple(caja_cara_img), radio_cara_img)
        miniatura = (
            cargar_miniatura(i, ruta_imagen, (ancho_cara_img, alto_cara_img), radio_cara_img)
            if ruta_imagen else None
        )

        if miniatura is not None:
            pad_canvas.create_image(caja_cara_img[0], caja_cara_img[1], anchor="nw", image=miniatura)
        else:
            # Antes se dibujaba el glifo de fuente "▶": la mayoría de las
            # tipografías no lo centran dentro de su propio cuadro de
            # letra (le sobra aire de un lado), así que a simple vista se
            # veía corrido. Acá el triángulo se arma a mano con un
            # polígono cuya caja envolvente sí queda perfectamente
            # centrada en el pad, sin depender de cómo cada fuente
            # decida dibujar el carácter.
            cx = ancho_imagen_pad / 2
            cy = alto_pad_principal / 2
            lado_pad = min(ancho_imagen_pad, alto_pad_principal)
            medio_alto_tri = lado_pad * 0.17
            medio_ancho_tri = medio_alto_tri * 0.85
            pad_canvas.create_polygon(
                cx - medio_ancho_tri, cy - medio_alto_tri,
                cx - medio_ancho_tri, cy + medio_alto_tri,
                cx + medio_ancho_tri, cy,
                fill=("#eaf4ff" if tiene_sonido else "#55637d"), outline=""
            )

        def _al_presionar(e, idx=i, r=_refrescar_pad):
            r(presionado=True)
            _iniciar_arrastre_pad(idx, e)

        def _al_soltar(e, idx=i, r=_refrescar_pad):
            r(presionado=False, hover=True)
            _soltar_arrastre_pad(idx, e)

        pad_canvas.bind("<ButtonPress-1>", _al_presionar)
        pad_canvas.bind("<B1-Motion>", lambda e, idx=i: _mover_arrastre_pad(idx, e))
        pad_canvas.bind("<ButtonRelease-1>", _al_soltar)
        pad_canvas.bind("<Button-3>", lambda e, idx=i: _abrir_menu_contextual_pad(idx, e))

        # La etiqueta mide SIEMPRE lo mismo (alto fijo de 2 renglones,
        # texto centrado): así todas las celdas quedan del mismo tamaño
        # y alineadas entre sí, tengan el nombre corto o largo.
        if tiene_sonido:
            # Cortes sólo en espacios, "-", "_" o "." y letra que baja
            # (siempre al mismo tamaño: antes llegaba a 6 y Tk partía palabras
            # por la mitad: "gato-rien / do").
            tam_nombre_pad, nombre_mostrado = mod_utilidades.nombre_que_entra(
                datos["nombre"], E.FUENTE_UI, medida["fuente_pad_texto"], ancho_celda - 16,
                max_renglones=RENGLONES_NOMBRE_PAD, achique_max=0, tam_minimo=7)
        else:
            tam_nombre_pad, nombre_mostrado = medida["fuente_pad_texto"], "Vacío"
        etiqueta_nombre_pad = tk.Label(
            celda,
            text=nombre_mostrado,
            bg=E.color_fondo_panel(),
            fg="white" if tiene_sonido else "#79859f",
            font=(E.FUENTE_UI, tam_nombre_pad, "bold"),
            justify="center",
            # Arriba (no centrado en los 2 renglones): los nombres de una
            # línea quedan pegados a su pad en vez de flotar más abajo.
            anchor="n",
            height=RENGLONES_NOMBRE_PAD,
        )
        etiqueta_nombre_pad.pack(pady=(0, 4))
        etiqueta_nombre_pad.bind("<ButtonPress-1>", lambda e, idx=i: _iniciar_arrastre_pad(idx, e))
        etiqueta_nombre_pad.bind("<B1-Motion>", lambda e, idx=i: _mover_arrastre_pad(idx, e))
        etiqueta_nombre_pad.bind("<ButtonRelease-1>", lambda e, idx=i: _soltar_arrastre_pad(idx, e))
        etiqueta_nombre_pad.bind("<Button-3>", lambda e, idx=i: _abrir_menu_contextual_pad(idx, e))

    # ------------------------------------------------------------------
    # BOTONES DEL PIE: "Detectar sonidos" (crea un pad por cada audio
    # nuevo de la carpeta Sondidos_pad) y "Agregar pad". Antes eran un
    # link chico y una barra gigante de 76 px; ahora van en una misma
    # fila, del mismo alto y con el mismo estilo.
    # ------------------------------------------------------------------
    marco_botones = tk.Frame(E.panel_soundboard, bg=E.color_fondo_panel())
    marco_botones.pack(fill="x", padx=10, pady=(4, 10))
    marco_botones.columnconfigure(0, weight=1, uniform="pie")
    marco_botones.columnconfigure(1, weight=1, uniform="pie")
    mod_ui_pintura.BotonPintado(
        marco_botones, "DETECTAR SONIDOS", lambda: detectar_sonidos_carpeta(avisar=True)
    ).grid(row=0, column=0, sticky="ew", padx=(0, 5))
    mod_ui_pintura.BotonPintado(
        marco_botones, "AGREGAR PAD", agregar_pad_soundboard, primario=True
    ).grid(row=0, column=1, sticky="ew", padx=(5, 0))


def agregar_pad_soundboard():
    """Suma un pad vacío más al soundboard (botón '+'), y lo deja
    guardado para que la próxima vez que se abra el programa ya
    aparezca la misma cantidad."""
    E.num_pads_soundboard += 1
    mod_configuracion.guardar_config_interfaz({"num_pads_soundboard": E.num_pads_soundboard})
    construir_soundboard()


EXTENSIONES_AUDIO = (".mp3", ".wav", ".ogg", ".flac", ".m4a")
EXTENSIONES_IMAGEN = (".png", ".jpg", ".jpeg", ".gif", ".bmp")


def _normalizar_ruta(ruta):
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(ruta)))
    except Exception:
        return ruta


def _imagen_gemela(nombre_base):
    """Busca en la carpeta de imágenes un archivo con el mismo nombre
    base que el sonido (aplausos-1.mp3 -> aplausos-1.jpg). Devuelve la
    ruta o None si no hay ninguna."""
    try:
        for extension in EXTENSIONES_IMAGEN:
            candidata = os.path.join(R.CARPETA_IMAGENES_PAD, nombre_base + extension)
            if os.path.isfile(candidata):
                return candidata
    except Exception:
        pass
    return None


def _pad_ocupado(indice):
    """Un pad cuenta como ocupado si tiene un archivo de sonido asignado
    (los vacíos, los quitados o los que sólo tienen color no cuentan)."""
    datos = E.config_soundboard.get(str(indice))
    return bool(isinstance(datos, dict) and datos.get("archivo"))


def _insertar_pad_al_principio(datos_nuevos):
    """Mete el pad nuevo en la posición 0 corriendo los existentes una
    posición a la derecha, hasta el primer hueco vacío. Si no hay ningún
    hueco (todos ocupados), primero se agrega un pad nuevo al final y
    recién ahí se corre. Nunca se pierde ningún pad existente."""
    hueco = None
    for i in range(E.num_pads_soundboard):
        if not _pad_ocupado(i):
            hueco = i
            break
    if hueco is None:
        hueco = E.num_pads_soundboard
        E.num_pads_soundboard += 1
    for i in range(hueco, 0, -1):
        anterior = E.config_soundboard.pop(str(i - 1), None)
        if anterior is None:
            E.config_soundboard.pop(str(i), None)
        else:
            E.config_soundboard[str(i)] = anterior
    E.config_soundboard["0"] = datos_nuevos
    # Todo lo que estaba desde la posición 0 cambió de índice: las
    # miniaturas cacheadas por índice ya no corresponden y hay que
    # tirarlas (se regeneran solas al reconstruir, barato porque lo
    # decodificado sigue cacheado por ruta).
    E.miniaturas_cargadas.clear()


def detectar_sonidos_carpeta(avisar=True):
    """Detecta el contenido de las carpetas: crea un pad por cada audio
    de Sondidos_pad que todavía no tenga pad (con su imagen gemela si
    existe) y, además, les completa la imagen a los pads que ya tienen
    sonido pero todavía no tienen imagen asignada. Los sonidos nuevos
    tienen prioridad: entran primeros (posición 0) y los que ya estaban
    se corren una posición a la derecha; sólo si no hay ningún hueco
    se agregan pads nuevos al final. Nunca borra pads existentes."""
    try:
        archivos = sorted(os.listdir(R.CARPETA_SONIDOS_PAD))
    except Exception:
        archivos = []
    existentes = set()
    for datos in E.config_soundboard.values():
        if isinstance(datos, dict) and datos.get("archivo"):
            existentes.add(_normalizar_ruta(datos["archivo"]))
    pendientes = []
    for archivo in archivos:
        if not archivo.lower().endswith(EXTENSIONES_AUDIO):
            continue
        ruta = os.path.join(R.CARPETA_SONIDOS_PAD, archivo)
        if _normalizar_ruta(ruta) in existentes:
            continue
        nombre_base = os.path.splitext(archivo)[0]
        pendientes.append({
            "nombre": nombre_base,
            "archivo": ruta,
            "imagen": _imagen_gemela(nombre_base),
            "color": None,
        })
        existentes.add(_normalizar_ruta(ruta))
    # Se insertan en orden inverso para que el primero de la lista quede
    # primero en la fila (cada inserción entra en la posición 0).
    for datos_nuevos in reversed(pendientes):
        _insertar_pad_al_principio(datos_nuevos)
    nuevos = len(pendientes)
    # Completar imágenes faltantes en pads que ya existían: se busca la
    # gemela por el nombre del ARCHIVO de sonido (no por el nombre del
    # pad, que el usuario puede haber renombrado).
    imagenes = 0
    for clave, datos in E.config_soundboard.items():
        if not isinstance(datos, dict) or not datos.get("archivo") or datos.get("imagen"):
            continue
        gemela = _imagen_gemela(os.path.splitext(os.path.basename(datos["archivo"]))[0])
        if gemela:
            datos["imagen"] = gemela
            try:
                indice_int = int(clave)
            except (TypeError, ValueError):
                indice_int = None
            for mini in [c for c in E.miniaturas_cargadas if c[0] == indice_int]:
                E.miniaturas_cargadas.pop(mini, None)
            imagenes += 1
    if nuevos or imagenes:
        mod_configuracion.guardar_config_soundboard()
        mod_configuracion.guardar_config_interfaz({"num_pads_soundboard": E.num_pads_soundboard})
        construir_soundboard()
    if avisar:
        partes = []
        if nuevos:
            partes.append(f"{nuevos} pad(s) nuevo(s) al principio")
        if imagenes:
            partes.append(f"{imagenes} imagen(es) asignada(s)")
        if partes:
            messagebox.showinfo("Carpetas detectadas", "Desde las carpetas: " + ", ".join(partes) + ".")
        else:
            messagebox.showinfo(
                "Carpetas detectadas",
                "No hay sonidos ni imágenes nuevas en las carpetas."
            )
    return nuevos
