"""Panel de Efectos con secciones, favoritos y buscador, con widgets reales
de Tk (necesita pantalla; en Linux sin pantalla se salta solo. Con
`xvfb-run -a python -m pytest -q tests` corre igual).

Casos: cada sección se dibuja con su línea y su grilla; Favoritos muestra
COPIAS que reproducen el pad correcto y no son destino de arrastre; apagar
las líneas no cambia los pads; la búsqueda filtra; arrastrar entre secciones
intercambia; cambiar el sonido conserva sección y favorito; sin secciones el
panel queda como siempre (un solo grupo, sin líneas).
"""
import os
import sys
import tkinter as tk

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs import estado as E  # noqa: E402
from consola_obs.nucleo import secciones as S  # noqa: E402
from consola_obs.ui import dibujo as D  # noqa: E402
from consola_obs.ui import soundboard as SB  # noqa: E402


def _vaciar_cachas_de_imagenes():
    """Las PhotoImage cacheadas pertenecen a UNA ventana Tk: cada test crea
    la suya, así que se vacían (la app real tiene una sola ventana)."""
    for cache in (D._cache_placas_modernas, D._cache_reflejos_cristal, D._cache_iconos_play,
                  E._cache_placas, E.miniaturas_cargadas):
        cache.clear()


@pytest.fixture
def ui(monkeypatch, tmp_path):
    try:
        raiz = tk.Tk()
    except tk.TclError:
        pytest.skip("sin pantalla para Tk")
    _vaciar_cachas_de_imagenes()
    raiz.geometry("700x900")
    monkeypatch.setattr(E, "ventana", raiz, raising=False)
    monkeypatch.setattr(E, "tema_interfaz", "Moderna")
    monkeypatch.setattr(E, "FUENTE_UI", "TkDefaultFont", raising=False)
    monkeypatch.setattr(E, "FUENTE_TITULO", "TkDefaultFont", raising=False)
    E.canvas_sb = tk.Canvas(raiz, width=680, height=800)
    E.canvas_sb.pack()
    E.panel_soundboard = tk.Frame(E.canvas_sb)
    E._ventana_panel_sb_id = E.canvas_sb.create_window(0, 0, window=E.panel_soundboard, anchor="nw")
    raiz.update()   # el canvas debe estar dibujado: construir_soundboard copia su ancho real
    E.columnas_soundboard = 4
    E._ultimas_columnas_pads["valor"] = None
    monkeypatch.setattr(E, "num_pads_soundboard", 6)
    monkeypatch.setattr(E, "secciones_sb", [])
    monkeypatch.setattr(E, "lineas_secciones_sb", True)
    monkeypatch.setattr(E, "secciones_ocultas_sb", set())
    monkeypatch.setattr(E, "texto_busqueda_sb", "")
    cfg = {str(i): {"nombre": "pad%d" % i, "archivo": str(tmp_path / ("%d.mp3" % i)), "imagen": None}
           for i in range(5)}
    monkeypatch.setattr(E, "config_soundboard", cfg)
    # No tocar el disco ni el audio.
    monkeypatch.setattr(SB.mod_configuracion, "guardar_config_soundboard", lambda: None)
    monkeypatch.setattr(SB.mod_configuracion, "guardar_config_interfaz", lambda d: None)
    monkeypatch.setattr(SB.mod_ui_ventana, "actualizar_scroll_soundboard", lambda *a, **k: None)
    llamadas = []
    monkeypatch.setattr(SB.mod_audio_reproduccion, "reproducir_sonido", lambda i: llamadas.append(i))
    yield raiz, cfg, llamadas
    try:
        raiz.destroy()
    except Exception:
        pass
    _vaciar_cachas_de_imagenes()


def _celdas():
    return [len(c) for _m, c in E._grupos_sb]


def _encabezados():
    """Cantidad de líneas de sección dibujadas (marca de color de ancho 4)."""
    n = 0
    for grupo in E.panel_soundboard.winfo_children():
        for hijo in grupo.winfo_children():
            if isinstance(hijo, tk.Frame) and hijo.winfo_children():
                primero = hijo.winfo_children()[0]
                if isinstance(primero, tk.Frame) and str(primero.cget("width")) == "4":
                    n += 1
    return n


def _armar(cfg):
    a = S.agregar(E.secciones_sb, "Risas", "#00e676")
    b = S.agregar(E.secciones_sb, "Miedo", "#ff3b30")
    S.asignar_seccion(cfg, 0, a["id"])
    S.asignar_seccion(cfg, 1, a["id"])
    S.asignar_seccion(cfg, 2, b["id"])
    S.alternar_favorito(cfg, 2)
    S.alternar_favorito(cfg, 4)
    return a["id"], b["id"]


def test_sin_secciones_es_un_solo_grupo_sin_lineas(ui):
    SB.construir_soundboard()
    assert _celdas() == [6] and _encabezados() == 0     # los 6 pads (5 + 1 vacío)


def test_cada_grupo_tiene_su_grilla_y_su_linea(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    SB.construir_soundboard()
    # Favoritos(2 copias) · Sin sección(pad3,pad4 + vacío = 3) · Risas(2) · Miedo(1)
    assert _celdas() == [2, 3, 2, 1] and _encabezados() == 4


def test_apagar_las_lineas_oculta_las_lineas_pero_no_los_pads(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    E.lineas_secciones_sb = False
    SB.construir_soundboard()
    assert _encabezados() == 0 and _celdas() == [2, 3, 2, 1]


def test_ocultar_una_seccion_saca_sus_pads(ui):
    _raiz, cfg, _ = ui
    a, b = _armar(cfg)
    E.secciones_ocultas_sb = {a}
    SB.construir_soundboard()
    assert _celdas() == [2, 3, 1]


def test_la_copia_de_favoritos_reproduce_el_pad_correcto(ui):
    raiz, cfg, llamadas = ui
    _armar(cfg)
    SB.construir_soundboard()
    for _ in range(3):                                   # que Tk termine de acomodar los widgets
        raiz.update()
    copia = E._grupos_sb[0][1][0]                       # primera copia: pad 2
    cv = [w for w in copia.winfo_children() if isinstance(w, tk.Canvas)][0]
    cv.event_generate("<ButtonPress-1>", x=5, y=5)
    cv.event_generate("<ButtonRelease-1>", x=5, y=5)
    raiz.update()
    assert llamadas == [2]


def test_la_copia_no_es_destino_de_arrastre_ni_pisa_al_original(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    SB.construir_soundboard()
    copia = E._grupos_sb[0][1][0]
    assert not hasattr(copia, "indice_pad")
    assert E._celdas_pads[2] is not copia               # el registro es del original
    assert len(E._refrescos_pads_extra[2]) == 1         # la copia se ilumina aparte


def test_sonando_ilumina_original_y_copia(ui, monkeypatch):
    raiz, cfg, _ = ui
    _armar(cfg)
    SB.construir_soundboard()
    visto = []
    E._refrescos_pads[2] = lambda: visto.append("orig")
    E._refrescos_pads_extra[2] = [lambda: visto.append("copia")]
    SB._refrescar_iluminacion_pad(2)
    assert visto == ["orig", "copia"]


def test_busqueda_filtra_y_limpiar_vuelve_todo(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    SB._aplicar_busqueda("MIEDO")
    assert _celdas() == [1, 1]                           # copia fav pad2 + sección Miedo
    SB._aplicar_busqueda("")
    assert _celdas() == [2, 3, 2, 1]


def test_busqueda_sin_resultados_avisa(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    SB._aplicar_busqueda("zzz")
    textos = [w.cget("text") for w in E.panel_soundboard.winfo_children() if isinstance(w, tk.Label)]
    assert any("Sin resultados" in t for t in textos) and _celdas() == []


def test_arrastrar_a_otra_seccion_intercambia(ui):
    _raiz, cfg, _ = ui
    a, b = _armar(cfg)
    SB._reordenar_pad(0, 2)                              # pad0(Risas) <-> pad2(Miedo)
    assert cfg["0"]["nombre"] == "pad2" and cfg["0"]["seccion"] == a
    assert cfg["2"]["nombre"] == "pad0" and cfg["2"]["seccion"] == b


def test_cambiar_el_sonido_conserva_seccion_y_favorito(ui, monkeypatch, tmp_path):
    _raiz, cfg, _ = ui
    a, b = _armar(cfg)
    monkeypatch.setattr(SB.filedialog, "askopenfilename", lambda **k: str(tmp_path / "nuevo.mp3"))
    monkeypatch.setattr(SB.simpledialog, "askstring", lambda *a_, **k: "Nuevo")
    SB.asignar_sonido(2)
    assert cfg["2"]["nombre"] == "Nuevo" and cfg["2"]["seccion"] == b and cfg["2"]["favorito"] is True


def test_eliminar_seccion_deja_los_pads_en_sin_seccion(ui, monkeypatch):
    _raiz, cfg, _ = ui
    a, b = _armar(cfg)
    monkeypatch.setattr(SB.messagebox, "askyesno", lambda *x, **k: True)
    SB._eliminar_seccion(a)
    assert [s["id"] for s in E.secciones_sb] == [b]
    assert "seccion" not in cfg["0"] and cfg["0"]["archivo"]


def test_nueva_seccion_con_nombre_vacio_no_crea_nada(ui):
    assert SB._nueva_seccion("   ") is None and E.secciones_sb == []


def test_buscador_se_construye_y_conserva_el_texto(ui):
    raiz, _cfg, _ = ui
    E.texto_busqueda_sb = "risa"
    marco = SB.construir_buscador(raiz)
    entradas = []
    def _buscar(w):
        for h in w.winfo_children():
            if isinstance(h, tk.Entry):
                entradas.append(h)
            _buscar(h)
    _buscar(marco)
    assert entradas and entradas[0].get() == "risa"


def test_orden_sin_seccion_primero_en_la_grilla(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    E.orden_grupos_sb = S.ORDEN_SIN_SECCION_PRIMERO
    SB.construir_soundboard()
    assert _celdas() == [3, 2, 2, 1]     # Sin sección, Favoritos, Risas, Miedo


def test_modo_solo_sin_seccion_pero_el_resto_se_busca(ui):
    _raiz, cfg, _ = ui
    _armar(cfg)
    SB._alternar_solo_sin_seccion()
    SB.construir_soundboard()
    assert _celdas() == [3]
    E.texto_busqueda_sb = "miedo"
    SB.construir_soundboard()
    assert _celdas() == [1]              # la sección oculta reaparece al buscar
    SB._alternar_solo_sin_seccion()
    E.texto_busqueda_sb = ""
    SB.construir_soundboard()
    assert _celdas() == [2, 3, 2, 1]


def test_menu_tiene_orden_y_ocultar_con_seccion(ui, monkeypatch):
    class Menu:
        def __init__(self):
            self.items = []

        def item(self, svg, texto, respaldo=None, comando=None, **_k):
            self.items.append(("item", respaldo or texto))

        def separador(self):
            self.items.append(("sep", ""))

        def titulo(self, texto):
            self.items.append(("titulo", texto))

        def nota(self, texto):
            self.items.append(("nota", texto))

        def flyout(self, svg, texto, respaldo=None, llenar=None, **_k):
            self.items.append(("fly", respaldo or texto))
            if llenar:
                sub = Menu()
                llenar(sub)
                self.items.append(("sub", [t for _k2, t in sub.items]))

    capturados = []

    def abrir(_event, construir, **_k):
        m = Menu()
        construir(m)
        capturados.append(m)

    monkeypatch.setattr(SB.mod_menu_moderno, "abrir", abrir)
    SB._abrir_menu_secciones(object())
    textos = [t for _k, t in capturados[0].items]
    # Estructura: dos títulos de sección y sin símbolos sueltos en las filas.
    assert [t for k, t in capturados[0].items if k == "titulo"] == ["Vista", "Grupos visibles"]
    assert not any(simbolo in t for t in textos for simbolo in ("☑", "☐", "↕", "✎", "·"))
    assert any("Orden de los grupos" in t for t in textos)
    assert any("Solo Sin sección" in t for t in textos)
    assert any("Con sección" in t for t in textos)
    sub = [t for k, t in capturados[0].items if k == "sub"][0]
    assert any("Sin sección → Favoritos → Secciones" in x for x in sub)
