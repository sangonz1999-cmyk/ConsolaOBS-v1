import os
import tkinter as tk

from tkinter import messagebox, ttk
from tkinter import font as tkfont

from consola_obs import compat
from consola_obs.compat import HAY_PILLOW, Image, ImageOps, ImageTk
from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import plataforma as P
from consola_obs import rutas as R
from consola_obs import configuracion as mod_configuracion
from consola_obs import red as mod_red
from consola_obs import utilidades as mod_utilidades
from consola_obs.nucleo import secciones as mod_secciones
from consola_obs.obs import cliente as mod_obs_cliente
from consola_obs.obs import eventos as mod_obs_eventos
from consola_obs.audio import reproduccion as mod_audio_reproduccion
from consola_obs.audio import musica as mod_audio_musica
from consola_obs.audio import rutas_obs as mod_rutas_obs
from consola_obs.ui import agregar_fuente as mod_audio_fuentes
from consola_obs.ui import dibujo as mod_ui_dibujo
from consola_obs.ui import medidores as mod_ui_medidores
from consola_obs.ui import tarjeta_fuente as mod_ui_tarjeta
from consola_obs.ui import soundboard as mod_ui_soundboard
from consola_obs.ui import ventana as mod_ui_ventana
from consola_obs.ui import cabecera as mod_ui_cabecera
from consola_obs.ui import pintura as mod_ui_pintura
from consola_obs.ui import ajustes_audio as mod_ui_ajustes_audio
from consola_obs.compat import HAY_PILLOW


"""
CONSOLA OBS
============
Panel de control para OBS Studio vía OBS WebSocket (v5), con estética de
mixer y botonera de sonidos real: medidores de nivel tipo LED, botones
circulares iluminados, pads de soundboard tipo launchpad, tamaño de
íconos ajustable y paneles que se pueden reacomodar (arriba/abajo,
izquierda/derecha) a gusto del usuario.

Requisitos:
    pip install obsws-python
    pip install pillow      (opcional, mejora las miniaturas del soundboard)

Para convertirlo en ejecutable (Windows):
    pip install pyinstaller
    pyinstaller --onefile --windowed --name ConsolaOBS consola_obs.py

El .exe queda en la carpeta "dist".
"""


def _marca_build():
    """Fecha/hora del propio ejecutable (o de main.py si corre desde
    código): identifica el build en el título, para saber siempre qué
    se está probando."""
    try:
        import sys as _sys
        import os as _os
        import datetime as _dt
        if getattr(_sys, "frozen", False):
            ruta = _os.path.abspath(_sys.executable)
        else:
            ruta = _os.path.join(R.CARPETA_SCRIPT, "main.py")
        return _dt.datetime.fromtimestamp(_os.path.getmtime(ruta)).strftime("%d/%m %H:%M")
    except Exception:
        return ""


def main():

    # Registro de errores a archivo (config/consola.log): lo primero,
    # para que cualquier fallo del arranque deje rastro.
    from consola_obs import registro as mod_registro
    mod_registro.configurar()

    P._escribir_readme_assets(
        os.path.join(R.CARPETA_ICONOS, "LEEME.txt"),
        "ICONOS DE LA INTERFAZ\n"
        "======================\n"
        "Poné acá:\n"
        "  - app_icon.ico   -> ícono de la ventana/barra de tareas (Windows).\n"
        "  - app_icon.png   -> ícono de la ventana en Mac/Linux.\n"
        "  - logo_cabecera.png -> reemplaza el ícono dibujado de la cabecera.\n"
        "Ninguno es obligatorio: si faltan, el programa usa sus íconos\n"
        "dibujados por defecto y funciona exactamente igual.\n"
    )
    P._escribir_readme_assets(
        os.path.join(R.CARPETA_FONDOS, "LEEME.txt"),
        "FONDOS DE LA INTERFAZ\n"
        "======================\n"
        "Carpeta reservada para futuras imágenes de fondo (por ejemplo,\n"
        "texturas o wallpapers propios). No es necesaria para que el\n"
        "programa funcione: por defecto se usan degradados dibujados por\n"
        "código.\n"
    )
    P._escribir_readme_assets(
        os.path.join(R.CARPETA_FUENTES_TIPOGRAFIA, "LEEME.txt"),
        "TIPOGRAFÍA DE LA INTERFAZ\n"
        "==========================\n"
        "Poné acá cualquier archivo .ttf u .otf para personalizar la\n"
        "tipografía del programa. Por defecto se usa una tipografía moderna\n"
        "del sistema (Segoe UI / Helvetica Neue / Ubuntu, etc.), igual que\n"
        "cualquier programa de audio profesional; si querés que TODO el\n"
        "texto use la tuya en vez de la del sistema, se tiene en cuenta\n"
        "como alternativa. Si hay más de un archivo, se usa el primero (por\n"
        "orden alfabético) que el sistema operativo logre registrar; si no\n"
        "hay ninguno o falla el registro, el programa vuelve solo a elegir\n"
        "la mejor fuente instalada, sin romperse.\n"
    )


    P._registrar_fuentes_personalizadas()



    mod_configuracion.sembrar_config_por_defecto()
    mod_configuracion.cargar_config_soundboard()
    E.config_previa = mod_configuracion.cargar_config_conexion()
    # La playlist actual arranca vacía en cada inicio: lo que sonaba
    # ayer no se reanuda solo (ni suena nada "por defecto").
    try:
        _cfg_mus = mod_configuracion.cargar_config_musica()
        if _cfg_mus.get("playlist"):
            _cfg_mus["playlist"] = []
            mod_configuracion.guardar_config_musica(_cfg_mus)
    except Exception:
        pass
    E.config_interfaz_previa = mod_configuracion.cargar_config_interfaz()

    E.tamano_icono_actual = E.config_interfaz_previa.get("tamano_icono", C.TAMANO_ICONO_POR_DEFECTO)
    if E.tamano_icono_actual not in C.TAMANOS_ICONO:
        E.tamano_icono_actual = C.TAMANO_ICONO_POR_DEFECTO

    E.alto_tarjeta_actual = E.config_interfaz_previa.get("alto_tarjeta", C.ALTO_TARJETA_POR_DEFECTO)
    if E.alto_tarjeta_actual not in C.ALTOS_TARJETA:
        E.alto_tarjeta_actual = C.ALTO_TARJETA_POR_DEFECTO

    E.tema_interfaz = E.config_interfaz_previa.get("tema_interfaz", "Profesional")
    if E.tema_interfaz not in E.TEMAS_INTERFAZ:
        E.tema_interfaz = "Profesional"

    E.orientacion_paneles = E.config_interfaz_previa.get("orientacion_paneles", "vertical")
    if E.orientacion_paneles not in ("vertical", "horizontal"):
        E.orientacion_paneles = "vertical"

    E.orden_paneles = E.config_interfaz_previa.get("orden_paneles", ["fuentes", "soundboard"])
    if not isinstance(E.orden_paneles, list) or set(E.orden_paneles) != {"fuentes", "soundboard"}:
        E.orden_paneles = ["fuentes", "soundboard"]

    E._principales_guardadas = E.config_interfaz_previa.get("fuentes_principales", [])
    if isinstance(E._principales_guardadas, list):
        E.fuentes_principales = set(E._principales_guardadas)

    E._colores_guardados = E.config_interfaz_previa.get("colores_fuentes", {})
    if isinstance(E._colores_guardados, dict):
        E.colores_fuentes = dict(E._colores_guardados)

    E._kinds_sin_audio = set(
        n for n in (E.config_interfaz_previa.get("kinds_sin_audio", []) or []) if isinstance(n, str))
    E._kinds_con_audio = set(
        n for n in (E.config_interfaz_previa.get("kinds_con_audio", []) or []) if isinstance(n, str))

    E._orden_guardado = E.config_interfaz_previa.get("orden_fuentes", [])
    if isinstance(E._orden_guardado, list):
        E.orden_fuentes = [n for n in E._orden_guardado if isinstance(n, str)]

    _validos = ("filtros", "favoritos", "colores", "activas", "escena", "alfabetico")
    _crit = E.config_interfaz_previa.get("orden_fuentes_criterios", None)
    if isinstance(_crit, list):
        E.orden_fuentes_criterios = [c for c in _crit if c in _validos]
    else:
        # Migración del formato anterior (un solo modo string).
        _viejo = E.config_interfaz_previa.get("orden_fuentes_modo", "manual")
        E.orden_fuentes_criterios = [_viejo] if _viejo in _validos else []
    E.mostrar_ocultas = E.config_interfaz_previa.get("mostrar_ocultas", True)
    if not isinstance(E.mostrar_ocultas, bool):
        E.mostrar_ocultas = True
    E.mostrar_inactivas = E.config_interfaz_previa.get("mostrar_inactivas", True)
    if not isinstance(E.mostrar_inactivas, bool):
        E.mostrar_inactivas = True
    _ocultas_guardadas = E.config_interfaz_previa.get("fuentes_ocultas", [])
    if isinstance(_ocultas_guardadas, list):
        E.fuentes_ocultas = set(n for n in _ocultas_guardadas if isinstance(n, str))
    else:
        E.fuentes_ocultas = set()
    _permitidas = E.config_interfaz_previa.get("escenas_permitidas", [])
    if isinstance(_permitidas, dict):
        E.escenas_permitidas = {
            str(col): set(n for n in val if isinstance(n, str))
            for col, val in _permitidas.items() if isinstance(val, list)}
        E._permitidas_legacy = []
    elif isinstance(_permitidas, list):
        # Formato viejo (sin colección): se migra solo al conectar.
        E.escenas_permitidas = {}
        E._permitidas_legacy = [n for n in _permitidas if isinstance(n, str)]
    else:
        E.escenas_permitidas = {}
        E._permitidas_legacy = []
    _previo_guardado = E.config_interfaz_previa.get("fuentes_ocultas_previo", {})
    if isinstance(_previo_guardado, dict):
        E._estado_previo_oculta = {
            k: {"muted": bool(v.get("muted", False)),
                "monitor": str(v.get("monitor") or "OBS_MONITORING_TYPE_NONE")}
            for k, v in _previo_guardado.items()
            if isinstance(k, str) and isinstance(v, dict)
        }
    else:
        E._estado_previo_oculta = {}

    E.secciones_sb, E.lineas_secciones_sb, E.secciones_ocultas_sb = \
        mod_secciones.leer_preferencias(E.config_interfaz_previa)
    E.orden_grupos_sb = mod_secciones.leer_orden(E.config_interfaz_previa)

    E.num_pads_soundboard = E.config_interfaz_previa.get("num_pads_soundboard", C.NUM_BOTONES_SOUNDBOARD_INICIAL)
    if not isinstance(E.num_pads_soundboard, int) or E.num_pads_soundboard < 1:
        E.num_pads_soundboard = C.NUM_BOTONES_SOUNDBOARD_INICIAL
    if E.config_soundboard:
        E.indices_guardados = [int(k) for k in E.config_soundboard.keys() if k.isdigit()]
        if E.indices_guardados:
            E.num_pads_soundboard = max(E.num_pads_soundboard, max(E.indices_guardados) + 1)

    E.ventana = tk.Tk()
    mod_registro.instalar_en_ventana(E.ventana)
    # Puente seguro hilo -> ventana y servicio de pedidos a OBS (ver
    # consola_obs/nucleo): la ventana nunca espera a la red.
    from consola_obs.nucleo import hilo_ui as mod_hilo_ui
    from consola_obs.nucleo import servicio_obs as mod_servicio_obs
    mod_hilo_ui.instalar(E.ventana.after)
    mod_servicio_obs.servicio.iniciar()
    from consola_obs.ui import suscripciones as mod_suscripciones
    mod_suscripciones.registrar()
    _marca = _marca_build()
    E.ventana.title("Consola OBS — Panel de Audio Profesional"
                    + (f" · build {_marca}" if _marca else ""))

    # Ahora que el proceso es consciente del DPI (ver el bloque del
    # principio del archivo), Tk nos entrega la pantalla a resolución
    # nativa: si no le avisamos, dibujaría todo del tamaño que tendría a 96
    # ppp y la interfaz se vería diminuta en un monitor escalado. Este
    # 'tk scaling' le dice cuántos píxeles reales vale un punto tipográfico,
    # así los textos salen del tamaño correcto Y nítidos (rasterizados a la
    # resolución de verdad), en vez de chicos o agrandados por el sistema.
    try:
        E._ppp_pantalla = E.ventana.winfo_fpixels("1i")
        if E._ppp_pantalla > 0:
            E.ventana.tk.call("tk", "scaling", max(1.0, min(2.5, E._ppp_pantalla / 72.0)))
    except Exception:
        pass

    E._familias_disponibles = set(tkfont.families())
    # Para el look "consola de audio profesional" se priorizan las fuentes
    # modernas del sistema (Segoe UI, etc.): son las que usan los programas
    # de audio de verdad y las que mejor se ven en tamaños chicos. Las
    # tipografías propias (.ttf/.otf puestas en assets/fuentes) siguen
    # registrándose y funcionando igual que antes, sólo que ahora quedan
    # como alternativas de respaldo después de las del sistema. La
    # funcionalidad (conexión, audio, configuración) no cambia en nada.
    E._PREFERENCIAS_FUENTE_UI = [
        "Segoe UI", "Helvetica Neue", "SF Pro Display", "Ubuntu",
        "Noto Sans", "Roboto", "Arial", "Helvetica",
    ] + E._NOMBRES_FUENTES_PERSONALIZADAS
    E._PREFERENCIAS_FUENTE_TITULO = [
        "Segoe UI Semibold", "Segoe UI", "Helvetica Neue Medium",
        "Helvetica Neue", "Ubuntu Medium", "Noto Sans Medium", "Arial",
    ] + E._NOMBRES_FUENTES_PERSONALIZADAS
    E.FUENTE_UI = next((f for f in E._PREFERENCIAS_FUENTE_UI if f in E._familias_disponibles), "TkDefaultFont")
    E.FUENTE_TITULO = next((f for f in E._PREFERENCIAS_FUENTE_TITULO if f in E._familias_disponibles), E.FUENTE_UI)
    E.FUENTE_ICONOS = next((f for f in ("Segoe UI Symbol", "Noto Sans Symbols 2", "Arial Unicode MS", E.FUENTE_UI) if f in E._familias_disponibles), E.FUENTE_UI)
    E.FUENTE_EMOJI = next((f for f in ("Segoe UI Emoji", "Noto Color Emoji", "Noto Emoji", E.FUENTE_UI) if f in E._familias_disponibles), E.FUENTE_UI)
    # Si el usuario ya había elegido una tipografía en el menú de
    # ajustes, se aplica por encima de la detección automática. Sin
    # elección guardada se usa "Tipografia de obs" (Open Sans, la de
    # OBS) si está disponible.
    _fuente_guardada = E.config_interfaz_previa.get("fuente_ui", "")
    if not _fuente_guardada and mod_ui_ventana._resolver_familia_tipografia("Tipografia de obs"):
        _fuente_guardada = "Tipografia de obs"
    mod_ui_ventana.aplicar_fuente_elegida(_fuente_guardada, guardar=False)
    # Salida de audio local (parlantes de la PC) en paralelo a OBS.
    E.escuchar_en_pc = E.config_interfaz_previa.get("escuchar_en_pc", True)
    if not isinstance(E.escuchar_en_pc, bool):
        E.escuchar_en_pc = str(E.escuchar_en_pc).lower() in ("1", "true", "sí", "si")
    # Música de fondo también por los parlantes de la PC (siempre sale
    # por el stream de OBS). Apagada de fábrica.
    E.musica_en_parlantes = E.config_interfaz_previa.get("musica_en_parlantes", False)
    if not isinstance(E.musica_en_parlantes, bool):
        E.musica_en_parlantes = str(E.musica_en_parlantes).lower() in ("1", "true", "sí", "si")
    # Volumen general de los parlantes de la PC (0 a -60 dB).
    try:
        E.volumen_pc_db = max(-60.0, min(0.0, float(
            E.config_interfaz_previa.get("volumen_pc_db", 0.0))))
        # Un volumen guardado en silencio total (-60) casi siempre es un
        # resto de un arrastre viejo, no una decisión: la app arrancaba
        # muda por los parlantes sin que se supiera por qué.
        if E.volumen_pc_db <= E.UMBRAL_SILENCIO:
            E.volumen_pc_db = 0.0
    except Exception:
        E.volumen_pc_db = 0.0
    # Nivelación de efectos (todos los pads al mismo volumen).
    E.nivelar_efectos = E.config_interfaz_previa.get("nivelar_efectos", True)
    if not isinstance(E.nivelar_efectos, bool):
        E.nivelar_efectos = str(E.nivelar_efectos).lower() in ("1", "true", "sí", "si")

    try:
        E._ico = os.path.join(R.CARPETA_ICONOS, "app_icon.ico")
        E._png = os.path.join(R.CARPETA_ICONOS, "app_icon.png")
        if os.path.exists(E._ico):
            E.ventana.iconbitmap(E._ico)
        elif os.path.exists(E._png) and HAY_PILLOW:
            _foto_icono_ventana = ImageTk.PhotoImage(Image.open(E._png))
            E.ventana.iconphoto(True, _foto_icono_ventana)
    except Exception:
        pass

    E._estilo_scrollbar = ttk.Style()
    try:
        E._estilo_scrollbar.theme_use("clam")                                                         
    except Exception:
        pass
    for E._orientacion in ("Vertical", "Horizontal"):
        E._estilo_scrollbar.configure(
            f"Discreta.{E._orientacion}.TScrollbar",
            background="#2a303c", troughcolor="#10161f", bordercolor="#10161f",
            arrowcolor="#2a303c", relief="flat", arrowsize=10,
        )
        E._estilo_scrollbar.map(
            f"Discreta.{E._orientacion}.TScrollbar",
            background=[("active", "#2f3746")]
        )
        # Sin botones de flecha: en este estilo se veían como cuadraditos
        # sueltos en los extremos de la barra. Queda sólo la pista y la
        # barra que se arrastra (como en OBS).
        _eje = "Vertical" if E._orientacion == "Vertical" else "Horizontal"
        E._estilo_scrollbar.layout(
            f"Discreta.{E._orientacion}.TScrollbar",
            [(f"{_eje}.Scrollbar.trough", {
                "sticky": "ns" if _eje == "Vertical" else "ew",
                "children": [(f"{_eje}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})],
            })])

    E._estilo_scrollbar.configure(
        "Discreta.TCombobox",
        fieldbackground="#171c25", background="#171c25", foreground="white",
        arrowcolor="#566070", bordercolor="#2a303c", lightcolor="#171c25",
        darkcolor="#171c25", relief="flat", padding=4,
    )
    E._estilo_scrollbar.map(
        "Discreta.TCombobox",
        fieldbackground=[("readonly", "#171c25")],
        foreground=[("readonly", "white")],
        bordercolor=[("focus", "#566070")],
    )
    E.ventana.option_add("*TCombobox*Listbox.background", "#13161e")
    E.ventana.option_add("*TCombobox*Listbox.foreground", "white")
    E.ventana.option_add("*TCombobox*Listbox.selectBackground", "#566070")
    E.ventana.option_add("*TCombobox*Listbox.font", (E.FUENTE_UI, 9))

    E.ventana.geometry(E.config_interfaz_previa.get("geometria_ventana", "1300x760"))
    E.ventana.minsize(900, 520)
    E.ventana.configure(bg="#10141b")
    E.ventana.resizable(True, True)                                           

    E.ventana.update_idletasks()

    # Cambia, una sola vez, el pincel con el que Windows borra el fondo de
    # la ventana (ver _fijar_color_fondo_nativo más arriba en el archivo)
    # para que coincida con este mismo color: así, hasta el propio borrado
    # que hace Windows por su cuenta al agrandar la ventana ya sale del
    # color correcto, sin flash claro de por medio. No hace nada en Mac/
    # Linux (ver la versión de la función para esos sistemas).
    P._fijar_color_fondo_nativo("#10141b")

    # ------------------------------------------------------------------
    # VELO DE REDIMENSIONADO
    # ------------------------------------------------------------------
    # Antes, para tapar el reacomodo de los paneles al cambiar el tamaño
    # de la ventana, se hacía invisible la VENTANA ENTERA con
    # ventana.attributes("-alpha", 0.0)/1.0. El problema es que esto
    # depende de que el gestor de ventanas del sistema operativo soporte
    # bien la transparencia en tiempo real MIENTRAS la ventana se está
    # redimensionando activamente (dos cosas pasando a la vez: cambio de
    # tamaño + cambio de opacidad), y en varios sistemas eso es
    # justamente lo que producía el corte/glitch visual: el compositor no
    # llega a dibujar un cuadro completo y consistente.
    #
    # El siguiente reemplazo fue un Frame opaco liso (un simple rectángulo
    # del color de fondo) tapando toda la ventana durante el arrastre. Eso
    # evitaba ver los paneles a medio armar, pero el propio rectángulo liso
    # apareciendo y desapareciendo en cada racha de arrastre SE VEÍA, a su
    # vez, como un parpadeo: la interfaz "desaparecía" (tapada) y volvía a
    # "aparecer" de golpe al soltar.
    #
    # La versión actual, en cambio, no tapa con un color liso: le saca una
    # "foto" (con Pillow) a cómo se ve la ventana apenas termina cada
    # reconstrucción, y esa foto es lo que se muestra en el velo la
    # PRÓXIMA vez que arranca un arrastre, escalada en vivo al tamaño que
    # va teniendo la ventana en cada evento. Para el ojo, es la propia
    # interfaz "estirándose" con la ventana (igual que la vista previa de
    # redimensionado nativa de Windows/macOS), aunque en realidad esté
    # congelada y sea sólo una imagen; los widgets de verdad no se tocan
    # hasta que el usuario suelta y la ventana se queda quieta, momento en
    # que se reconstruye todo de una sola vez y se destapa la foto. Si
    # Pillow o su captura de pantalla (ImageGrab) no están disponibles
    # —por ejemplo, en algunas instalaciones de Linux—, se cae de nuevo al
    # rectángulo liso de antes: sigue sin verse nada a medio construir,
    # sólo que sin el efecto de foto en vivo.
    E.velo_redimension = tk.Label(E.ventana, bg="#10141b", bd=0, highlightthickness=0)

    E._captura_ventana = {"imagen_pil": None}   # última foto buena de la interfaz completa
    E._foto_velo = {"tk": None}                   # referencia viva de la imagen actualmente mostrada en el velo


    E.ventana.bind("<Configure>", mod_ui_ventana._al_redimensionar_ventana)


    E.ventana.protocol("WM_DELETE_WINDOW", mod_ui_ventana.al_cerrar)



    C.ALTO_CABECERA = 80
    C.COLOR_CABECERA_ARRIBA = E.color_cabecera_arriba()
    C.COLOR_CABECERA_ABAJO = E.color_cabecera_abajo()

    # La cabecera es un único Canvas: el fondo (degradado, resplandor,
    # línea de acento) y el logo son imágenes hechas con Pillow, y el
    # título va encima como texto del canvas (ver ui/pintura.py). Antes
    # eran etiquetas con fondo liso, que no permitían degradados.
    E.cabecera_fondo = tk.Canvas(E.ventana, height=C.ALTO_CABECERA, bg=C.COLOR_CABECERA_ARRIBA, highlightthickness=0)
    E.cabecera_fondo.pack(fill="x")
    E.cabecera = E.cabecera_fondo
    E._imagen_logo_cabecera = {"foto": None}
    E._trabajo_redibujado_cabecera = {"id": None}
    E._id_fondo_cabecera = E.cabecera_fondo.create_image(0, 0, anchor="nw")
    E._id_logo_cabecera = E.cabecera_fondo.create_image(12, 8, anchor="nw")
    E.marco_icono_cabecera = None
    E.marco_titulos_cabecera = None
    E._ruta_logo_cabecera = os.path.join(R.CARPETA_ICONOS, "logo_cabecera.png")

    E.titulo = mod_ui_pintura.texto_con_sombra(
        E.cabecera_fondo, 84, 31, "CONSOLA OBS", (E.FUENTE_TITULO, 19, "bold"))
    E.subtitulo = mod_ui_pintura.TextoEnCanvas(E.cabecera_fondo, E.cabecera_fondo.create_text(
        85, 56, text="Panel de control de audio para OBS Studio", fill="#8fa0bd",
        font=(E.FUENTE_UI, 9), anchor="w"))
    mod_ui_cabecera.repintar_logo_cabecera()

    E.marco_engranaje = tk.Canvas(E.cabecera_fondo, width=46, height=46, bg=C.COLOR_CABECERA_ARRIBA,
                                  highlightthickness=0, cursor="hand2")
    E._id_engranaje = E.cabecera_fondo.create_window(0, 17, window=E.marco_engranaje, anchor="nw")
    E._imagen_engranaje = {"foto": None}
    E._cache_engranajes = {}
    E._estado_engranaje = {"hover": False, "abierto": False}
    E.marco_engranaje.bind("<Button-1>", lambda e: mod_ui_cabecera._alternar_menu_ajustes(e))
    E.marco_engranaje.bind("<Enter>", mod_ui_cabecera._hover_engranaje_dentro)
    E.marco_engranaje.bind("<Leave>", mod_ui_cabecera._hover_engranaje_fuera)
    E.boton_engranaje = E.marco_engranaje

    # Chip de conexión: pastilla con LED (ver pintura.ChipEstado). El
    # código de conexión le sigue hablando como a una etiqueta (E.estado)
    # y a un marco (E.estado_chip).
    E.estado_chip = mod_ui_pintura.ChipEstado(E.cabecera_fondo)
    E._id_chip_estado = E.cabecera_fondo.create_window(0, 20, window=E.estado_chip, anchor="nw")
    E.estado = mod_ui_pintura.ProxyEstado(E.estado_chip)
    E.estado.config(text="● DESCONECTADO", fg="#ff5d6c")
    E.cabecera_fondo.bind("<Configure>", mod_ui_cabecera._redibujar_cabecera)

    # El cartel de estado es un botón: con un clic reconecta usando el
    # host/puerto/contraseña de la última conexión exitosa (ver
    # cliente._reconectar_con_lo_guardado). Estando conectado no hace
    # nada, porque cortar la conexión sigue siendo el botón explícito de
    # Ajustes.
    E.estado_chip.bind("<Button-1>", lambda e: mod_obs_cliente._reconectar_con_lo_guardado())



    # ------------------------------------------------------------------
    # MENÚ DESPLEGABLE DE AJUSTES
    # ------------------------------------------------------------------
    # Antes todo esto era una BARRA fija cruzando la ventana: host, puerto,
    # contraseña, botones y selectores siempre a la vista, robando alto útil
    # a los faders y a los pads. Ahora es un panel que cuelga del botón de
    # engranaje, organizado en secciones (Conexión / Apariencia) en vertical
    # -como el menú de ajustes de cualquier programa moderno-, y que se
    # cierra solo al hacer clic en cualquier otro lado, al apretar Escape o
    # al mover la ventana.
    C.ANCHO_MENU_AJUSTES = 340
    C.COLOR_MENU_FONDO = "#121722"
    C.COLOR_MENU_BORDE = "#202735"
    C.COLOR_MENU_CAMPO = "#10141c"
    C.COLOR_MENU_TITULO = "#6f7d99"
    C.COLOR_MENU_TEXTO = "#c3cee5"

    # ------------------------------------------------------------------
    # VENTANA DE AJUSTES (por pestañas: lista a la izquierda, panel a la
    # derecha). Reemplaza al menú desplegable del engranaje, que ya no
    # entraba en pantalla. Ventana normal con marco: se cierra con la X,
    # Escape o el engranaje (ya no se cierra al tocar afuera).
    # ------------------------------------------------------------------
    E.ventana_ajustes = tk.Toplevel(E.ventana, bg=C.COLOR_MENU_FONDO)
    E.ventana_ajustes.title("Ajustes")
    E.ventana_ajustes.geometry("700x560")
    E.ventana_ajustes.minsize(620, 440)
    E.ventana_ajustes.withdraw()
    E.ventana_ajustes.protocol("WM_DELETE_WINDOW", mod_ui_cabecera._cerrar_menu_ajustes)
    try:
        E.ventana_ajustes.transient(E.ventana)
    except Exception:
        pass

    E.marco_ajustes = tk.Frame(E.ventana_ajustes, bg=C.COLOR_MENU_FONDO)
    E.marco_ajustes.pack(fill="both", expand=True, padx=10, pady=10)

    E.lista_pestanas_ajustes = tk.Listbox(
        E.marco_ajustes, bg="#0e1219", fg=C.COLOR_MENU_TEXTO,
        selectbackground="#232b39", selectforeground="white",
        relief="flat", highlightthickness=1, highlightbackground="#202735",
        font=(E.FUENTE_UI, 10), exportselection=False, width=18,
    )
    for _nombre_pestana in mod_ui_cabecera.PESTANAS_AJUSTES:
        E.lista_pestanas_ajustes.insert("end", _nombre_pestana)
    E.lista_pestanas_ajustes.pack(side="left", fill="y", padx=(0, 10))

    def _al_elegir_pestana(event=None):
        try:
            sel = E.lista_pestanas_ajustes.curselection()
            if sel:
                mod_ui_cabecera.mostrar_pestana_ajustes(
                    mod_ui_cabecera.PESTANAS_AJUSTES[sel[0]])
        except Exception:
            pass
    E.lista_pestanas_ajustes.bind("<<ListboxSelect>>", _al_elegir_pestana)

    E.contenedor_pestanas = tk.Frame(E.marco_ajustes, bg=C.COLOR_MENU_FONDO)
    E.contenedor_pestanas.pack(side="left", fill="both", expand=True)

    E.pestanas_ajustes = {}
    for _nombre_pestana in mod_ui_cabecera.PESTANAS_AJUSTES:
        _marco = tk.Frame(E.contenedor_pestanas, bg=C.COLOR_MENU_FONDO)
        E.pestanas_ajustes[_nombre_pestana] = _marco
    E._pestana_ajustes_actual = "Conexión"

    # Compatibilidad: los helpers de menú (_fila_menu, _entrada_menu…)
    # usan E.barra por defecto; apunta a Conexión (la pestaña general).
    E.barra = E.pestanas_ajustes["Conexión"]


    def _refrescar_hint_base_obs():
        # Hint inline: si el OBS es remoto y la base no sirve, avisa CLARO.
        # Si no hay base para OBS remoto O base inválida para la plataforma: advertencia ROJA.
        try:
            etiqueta = E._etiqueta_base_obs
        except Exception:
            return
        try:
            motivo = mod_rutas_obs.motivo_base_obs()
        except Exception:
            motivo = None
        try:
            dudosa = bool(getattr(E, "_base_obs_dudosa", False) and E.conectado)
        except Exception:
            dudosa = False
        try:
            remoto = mod_rutas_obs.obs_en_otra_pc()
        except Exception:
            remoto = False
        try:
            # Detectar si es error de plataforma (base puesta pero no sirve para el OBS remoto)
            es_error_plataforma = motivo and motivo != "está vacía" and (
                "linux" in motivo.lower() or "mac" in motivo.lower() or "windows" in motivo.lower()
            )
            if motivo == "está vacía":
                if remoto:
                    # OBS remoto SIN base: AVISO FUERTE ROJO
                    etiqueta.config(
                        text="⚠ OBS EN OTRA PC SIN CARPETA OBS: los sonidos NO van a sonar. "
                             "Sincronizá una vez (se detecta sola) o escribí la ruta de "
                             "assets de esa PC (ej: /home/user/ConsolaOBS/assets).",
                        fg="#ff5d6c",
                    )
                else:
                    etiqueta.config(
                        text="Si el OBS está en otra PC, sincronizá una vez "
                             "(se completa sola) o poné acá la ruta de "
                             "assets de esa PC (se guarda sola).",
                        fg="#8fa0bd",
                    )
            elif es_error_plataforma:
                # Base puesta pero NO sirve para la plataforma del OBS: ROJO FUERTE
                etiqueta.config(
                    text=f"⚠ Carpeta OBS {motivo}: los sonidos NO van a sonar. "
                         "Corregila acá arriba (ej: /home/.../assets para Linux, D:\\... para Windows).",
                    fg="#ff5d6c",
                )
            elif motivo:
                etiqueta.config(
                    text=f"Carpeta OBS {motivo}: el stream queda mudo. "
                         "Corregila acá arriba (se guarda sola).",
                    fg="#ffb84d",
                )
            elif dudosa:
                etiqueta.config(
                    text="La Carpeta OBS puesta no produce audio en ese OBS "
                         "(el archivo no aparece allá). Revisala.",
                    fg="#ffb84d",
                )
            else:
                etiqueta.config(
                    text="Ruta de assets\\ en la PC del OBS (solo si el OBS está en otra PC). Se detecta sola al sincronizar; si no, se escribe a mano y se guarda sola.",
                    fg="#8fa0bd",
                )
        except Exception:
            pass
    E.refrescar_hint_base_obs = _refrescar_hint_base_obs

    E.entrada_host = mod_ui_cabecera._entrada_menu(mod_ui_cabecera._fila_menu("Host"))
    E.entrada_host.insert(0, E.config_previa.get("host", "localhost"))

    E.entrada_puerto = mod_ui_cabecera._entrada_menu(mod_ui_cabecera._fila_menu("Puerto"))
    E.entrada_puerto.insert(0, E.config_previa.get("puerto", "4455"))

    E.entrada_password = mod_ui_cabecera._entrada_menu(mod_ui_cabecera._fila_menu("Contraseña"), show="•")
    E.entrada_password.insert(0, E.config_previa.get("password", ""))
    mod_ui_cabecera._ayuda_menu(
        E.barra, "Datos del WebSocket de OBS (en OBS: Herramientas → WebSocket). "
                 "Si el OBS está en esta misma PC, dejá localhost y 4455.")

    # Carpeta assets del lado del OBS (Fase 2 música): solo importa si
    # el OBS está en OTRA pc. No se puede explorar el disco remoto,
    # así que se escribe/pega a mano UNA vez y queda guardada (ej:
    # D:\ConsolaOBS\assets). En la misma PC se ignora.
    _fila_base_obs = mod_ui_cabecera._fila_menu("Carpeta OBS")
    E.entrada_base_obs = mod_ui_cabecera._entrada_menu(_fila_base_obs)
    E.entrada_base_obs.insert(0, E.config_interfaz_previa.get("carpeta_base_obs", ""))

    def _probar_ruta():
        """Comprueba la ruta escrita contra lo que OBS está usando de
        verdad y deja las 3 rutas en config/diagnostico_rutas.txt."""
        try:
            texto = (E.entrada_base_obs.get() or "").strip()
        except Exception:
            texto = ""
        try:
            ok, mensaje = mod_rutas_obs.probar_ruta_base(texto)
        except Exception as e:
            ok, mensaje = False, f"No se pudo probar: {e}"
        try:
            E._etiqueta_base_obs.config(
                text=mensaje, fg="#2fd693" if ok else "#ff5d6c")
        except Exception:
            pass
        try:
            mod_red.log_conexion("BASE_OBS", f"prueba de ruta: {mensaje}")
        except Exception:
            pass

    tk.Button(
        _fila_base_obs, text="PROBAR RUTA", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=3, font=(E.FUENTE_UI, 8, "bold"),
        cursor="hand2", command=_probar_ruta,
    ).pack(side="left", padx=(6, 0))
    # Guardado en vivo: antes solo se guardaba al conectar, así que si
    # se escribía con la sesión ya conectada el texto quedaba de
    # adorno y el remoto recibía rutas rotas en silencio.
    def _guardar_base_obs_sola(*_args):
        # Vacío no se guarda: pisaría una base buena con nada (así se
        # "rompía solo" al reconectar con el campo vacío).
        try:
            texto = (E.entrada_base_obs.get() or "").strip()
        except Exception:
            return
        if not texto:
            return
        try:
            mod_configuracion.guardar_config_interfaz({"carpeta_base_obs": texto})
        except Exception:
            pass
        try:
            _refrescar_hint_base_obs()
        except Exception:
            pass
    E.entrada_base_obs.bind("<FocusOut>", _guardar_base_obs_sola)
    E.entrada_base_obs.bind("<Return>", _guardar_base_obs_sola)
    E._etiqueta_base_obs = tk.Label(
        E.barra,
        text="Ruta de assets\\ en la PC del OBS (solo si el OBS está en otra PC). Se detecta sola al sincronizar; si no, se escribe a mano y se guarda sola.",
        bg=C.COLOR_MENU_FONDO, fg="#8fa0bd", font=(E.FUENTE_UI, 8),
        wraplength=300, justify="left",
    )
    E._etiqueta_base_obs.pack(fill="x", padx=16, pady=(0, 2))

    # IP LAN automática: para que otra PC se conecte A ESTA, tiene que
    # poner ESTA ip como Host. Se detecta sola, sin tener que hacer
    # ipconfig a mano. No cambia la conexión actual: solo informa.
    try:
        _ip_auto = mod_red.obtener_ip_local()
    except Exception:
        _ip_auto = ""
    E._etiqueta_ip_local = tk.Label(
        E.barra,
        text=(f"IP de esta PC: {_ip_auto}  (la otra PC pone esto en Host)" if _ip_auto
              else "IP de esta PC: no detectada (revisá tu WiFi/red)"),
        bg=C.COLOR_MENU_FONDO, fg="#8fa0bd", font=(E.FUENTE_UI, 8),
        wraplength=300, justify="left",
    )
    E._etiqueta_ip_local.pack(fill="x", padx=16, pady=(6, 0))

    E._fila_red = tk.Frame(E.barra, bg=C.COLOR_MENU_FONDO)
    E._fila_red.pack(fill="x", padx=16, pady=(6, 0))
    E.boton_ip_local = tk.Button(
        E._fila_red, text="📋 COPIAR MI IP", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=mod_obs_cliente.copiar_ip_local
    )
    E.boton_ip_local.pack(side="left", fill="x", expand=True, padx=(0, 4))
    E.boton_firewall = tk.Button(
        E._fila_red, text="🛡 FIREWALL", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=mod_obs_cliente.abrir_firewall_ahora
    )
    E.boton_firewall.pack(side="left", fill="x", expand=True, padx=(4, 0))

    E._fila_acciones = tk.Frame(E.barra, bg=C.COLOR_MENU_FONDO)
    E._fila_acciones.pack(fill="x", padx=16, pady=(12, 4))

    E.boton_conectar = tk.Button(
        E._fila_acciones, text="CONECTAR", bg=E.color_acento(), fg="#0c111b",
        activebackground=E.color_acento_claro(), activeforeground="#0c111b",
        relief="flat", bd=0, pady=7, font=(E.FUENTE_UI, 9, "bold"), cursor="hand2",
        command=mod_obs_cliente.conectar_obs
    )
    E.boton_conectar.pack(side="left", fill="x", expand=True)

    E.boton_actualizar = tk.Button(
        E.barra, text="ACTUALIZAR FUENTES", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=7, font=(E.FUENTE_UI, 9, "bold"), cursor="hand2",
        command=mod_ui_tarjeta.actualizar
    )
    E.boton_actualizar.pack(fill="x", padx=16, pady=(6, 2))

    # Fase 3 del plan: crear una fuente de audio nueva sin ir a OBS.
    E.boton_agregar_fuente = tk.Button(
        E.barra, text="+  AGREGAR FUENTE", bg="#151a23", fg=C.COLOR_MENU_TEXTO,
        activebackground="#232b39", activeforeground="white",
        relief="flat", bd=0, pady=7, font=(E.FUENTE_UI, 9, "bold"), cursor="hand2",
        command=mod_audio_fuentes.abrir_selector_nueva_fuente
    )
    E.boton_agregar_fuente.pack(fill="x", padx=16, pady=(4, 2))
    mod_ui_cabecera._ayuda_menu(
        E.barra, "CONECTAR une o corta con OBS. ACTUALIZAR relee las fuentes. "
                 "AGREGAR crea una fuente de audio nueva sin ir a OBS.")

    E._marco_apariencia = E.pestanas_ajustes["Apariencia"]
    E.variable_tamano_icono = tk.StringVar(value=E.tamano_icono_actual)
    E.selector_tamano_icono = ttk.Combobox(
        mod_ui_cabecera._fila_menu("Íconos", padre=E._marco_apariencia),
        textvariable=E.variable_tamano_icono,
        values=list(C.TAMANOS_ICONO.keys()),
        state="readonly",
        style="Discreta.TCombobox"
    )
    E.selector_tamano_icono.pack(side="left", fill="x", expand=True)
    E.selector_tamano_icono.bind(
        "<<ComboboxSelected>>",
        lambda e: mod_ui_ventana.cambiar_tamano_icono(E.variable_tamano_icono.get())
    )

    E.variable_alto_tarjeta = tk.StringVar(value=E.alto_tarjeta_actual)
    E.selector_alto_tarjeta = ttk.Combobox(
        mod_ui_cabecera._fila_menu("Alto", padre=E._marco_apariencia),
        textvariable=E.variable_alto_tarjeta,
        values=list(C.ALTOS_TARJETA.keys()),
        state="readonly",
        style="Discreta.TCombobox"
    )
    E.selector_alto_tarjeta.pack(side="left", fill="x", expand=True)
    E.selector_alto_tarjeta.bind(
        "<<ComboboxSelected>>",
        lambda e: mod_ui_ventana.cambiar_alto_tarjeta(E.variable_alto_tarjeta.get())
    )

    E.variable_diseno = tk.StringVar(value=mod_ui_ventana._nombre_diseno_actual())
    E.selector_diseno = ttk.Combobox(
        mod_ui_cabecera._fila_menu("Diseño", padre=E._marco_apariencia),
        textvariable=E.variable_diseno,
        values=list(E.DISENOS.keys()),
        state="readonly",
        style="Discreta.TCombobox"
    )
    E.selector_diseno.pack(side="left", fill="x", expand=True)
    E.selector_diseno.bind(
        "<<ComboboxSelected>>",
        lambda e: mod_ui_ventana.cambiar_diseno(E.variable_diseno.get())
    )

    E.variable_fuente = tk.StringVar(
        value=E.fuente_elegida or mod_ui_ventana.FUENTE_PREDETERMINADA)
    E.selector_fuente = ttk.Combobox(
        mod_ui_cabecera._fila_menu("Tipografía", padre=E._marco_apariencia),
        textvariable=E.variable_fuente,
        values=mod_ui_ventana._fuentes_tipografia_disponibles(),
        state="readonly",
        style="Discreta.TCombobox"
    )
    E.selector_fuente.pack(side="left", fill="x", expand=True)
    E.selector_fuente.bind(
        "<<ComboboxSelected>>",
        lambda e: mod_ui_ventana.cambiar_fuente(E.variable_fuente.get())
    )

    E.variable_tema = tk.StringVar(value=E.tema_interfaz)
    E.selector_tema = ttk.Combobox(
        mod_ui_cabecera._fila_menu("Interfaz", padre=E._marco_apariencia),
        textvariable=E.variable_tema,
        values=list(E.TEMAS_INTERFAZ),
        state="readonly",
        style="Discreta.TCombobox"
    )
    E.selector_tema.pack(side="left", fill="x", expand=True)
    E.selector_tema.bind(
        "<<ComboboxSelected>>",
        lambda e: mod_ui_ventana.cambiar_tema_interfaz(E.variable_tema.get())
    )
    mod_ui_cabecera._ayuda_menu(
        E._marco_apariencia, "Tamaño y estilo de la interfaz. Todo se aplica en el acto.")

    E._marco_audio = E.pestanas_ajustes["Audio"]
    # Pestaña Audio moderna (interruptores + barras de volumen sobre los
    # medidores). Si algo falla acá, el resto de Ajustes se arma igual.
    try:
        mod_ui_ajustes_audio.construir(E._marco_audio)
    except Exception as e:
        print(f"No se pudo armar la pestaña Audio: {e}")

    # Sincronización bidireccional de assets con la otra PC (módulo
    # aislado consola_obs/sync: no toca la lógica actual). Si algo
    # falla acá, el resto se arma igual.
    try:
        from consola_obs.sync import ui as mod_sync_ui
        mod_sync_ui.construir_seccion_sync(E.pestanas_ajustes["Sincronización"])
    except Exception as e:
        print(f"Sync: no se pudo armar la sección de sincronización: {e}")

    # Actualización automática desde GitHub (módulo aislado
    # consola_obs/update). Igual criterio: nunca frena el arranque.
    try:
        from consola_obs.update import ui as mod_update_ui
        mod_update_ui.construir_seccion_actualizacion(E.pestanas_ajustes["Actualización"])
    except Exception as e:
        print(f"Update: no se pudo armar la sección de actualización: {e}")

    mod_ui_cabecera.mostrar_pestana_ajustes("Conexión")


    E.ventana.bind("<Escape>", mod_ui_cabecera._cerrar_menu_ajustes, add="+")
    E.ventana_ajustes.bind("<Escape>", mod_ui_cabecera._cerrar_menu_ajustes)


    E.ventana.bind("<B1-Motion>", mod_ui_ventana._mover_divisor, add="+")
    E.ventana.bind("<ButtonRelease-1>", mod_ui_ventana._soltar_divisor, add="+")
    E.ventana.bind("<ButtonRelease-1>", mod_ui_ventana._soltar_boton_termina_resize, add="+")


    mod_ui_ventana.construir_cuerpo()
    # Vigilancia de escena (autocura la detección si los eventos no llegan).
    mod_ui_tarjeta._programar_vigilancia_escena()
    # Los audios nuevos de la carpeta Sondidos_pad se convierten en pads
    # solos al arrancar (los que ya tienen pad no se tocan).
    mod_ui_soundboard.detectar_sonidos_carpeta(avisar=False)
    mod_ui_medidores.actualizar_vu_meters_ui()
    mod_obs_eventos._programar_refresco_ganancia()
    mod_audio_reproduccion._programar_refresco_reproduccion()
    # Conexión automática con lo guardado (en segundo plano): si OBS
    # todavía no está abierto, queda reintentando solo.
    E.ventana.after(600, mod_obs_cliente._reconectar_con_lo_guardado)
    # Servidor de sync para la otra PC (hilo daemon; si FastAPI no
    # está, avisa y sigue sin servidor).
    try:
        from consola_obs.sync import ui as mod_sync_ui
        mod_sync_ui.iniciar_servidor()
    except Exception as e:
        print(f"Sync: no se pudo iniciar el servidor: {e}")
    # Memoria de la última PC: se verifica sola que siga en línea y, si
    # faltaba, se completa la Carpeta OBS (solo lectura, en segundo plano).
    try:
        from consola_obs.sync import ui as mod_sync_ui_arranque
        mod_sync_ui_arranque.iniciar_verificacion_ultima_pc()
    except Exception as e:
        print(f"Sync: no se pudo verificar la última PC: {e}")
    # Latido al panel de la PC del OBS: le avisa cada pocos segundos si el
    # OBS-WebSocket de esta Consola está conectado y cómo están los archivos.
    try:
        from consola_obs.sync import latido as mod_latido
        from consola_obs import red as mod_red_latido
        mod_latido.iniciar(log=lambda m: mod_red_latido.log_conexion("SYNC", m))
    except Exception as e:
        print(f"Sync: no se pudo iniciar el latido: {e}")
    # Chequeo automático de actualización en GitHub (hilo daemon, con
    # demora para no competir con el arranque).
    try:
        from consola_obs.update import ui as mod_update_ui
        mod_update_ui.verificar_al_arranque()
    except Exception as e:
        print(f"Update: no se pudo programar el chequeo: {e}")
    E.ventana.after(500, mod_ui_soundboard._refrescar_barra_progreso)
    if not P._ES_WINDOWS:
        # Foto inicial de la interfaz recién armada (sólo hace falta en el
        # respaldo de Mac/Linux; en Windows el congelado nativo no usa
        # ninguna foto), para que si el usuario redimensiona la ventana
        # como primer gesto el velo ya tenga una imagen real para mostrar,
        # en vez de arrancar en blanco la primera vez.
        E.ventana.after(200, mod_ui_ventana._capturar_snapshot_ventana)

    if not HAY_PILLOW:
        E.ventana.after(500, lambda: messagebox.showwarning(
            "Falta instalar Pillow",
            "No se encontró (ni se pudo instalar automáticamente) el paquete "
            "'Pillow', necesario para que las imágenes de los pads funcionen "
            "bien.\n\nSin Pillow, los archivos JPG no se pueden mostrar y "
            "ninguna imagen se va a achicar al tamaño del pad.\n\n"
            "Instalalo manualmente abriendo una terminal y ejecutando:\n"
            "pip install Pillow\n\nDespués volvé a abrir el programa."
        ))
    E.ventana.mainloop()
