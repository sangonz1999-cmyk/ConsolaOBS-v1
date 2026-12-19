"""Ventana de Filtros estilo OBS (consola_obs/ui/filtros.py).

Las pruebas de ventana usan un Tk real (en Linux sin pantalla:
xvfb-run -a python -m pytest -q tests) y un OBS falso; si no hay
pantalla disponible se saltean solas."""
import tkinter as tk
from tkinter import ttk

import pytest

from consola_obs import estado as E
from consola_obs.ui import filtros


# ----------------------------------------------------------- puros
def test_formato_y_parseo_de_valores():
    assert filtros._formatear_valor(4.0, 2, ":1") == "4,00:1"
    assert filtros._formatear_valor(-46.5, 2, " dB") == "-46,50 dB"
    assert filtros._parsear_valor("4,00:1", ":1") == 4.0
    assert filtros._parsear_valor("-46,5 dB", " dB") == -46.5
    assert filtros._parsear_valor("12.5", "") == 12.5
    with pytest.raises(ValueError):
        filtros._parsear_valor("abc", " ms")


def test_ajuste_a_paso_y_limites():
    assert filtros._ajustar_a_paso(999, 1, 20, 0.5) == 20
    assert filtros._ajustar_a_paso(-5, 1, 20, 0.5) == 1
    assert filtros._ajustar_a_paso(4.26, 1, 20, 0.5) == 4.5
    assert filtros._ajustar_a_paso(101.4, 1, 500, 1) == 101
    assert filtros._decimales_de_paso(1) == 0
    assert filtros._decimales_de_paso(0.1) == 1
    assert filtros._decimales_de_paso(0.01) == 2


# ----------------------------------------------------------- ventana
class _ObsFalso:
    def __init__(self):
        self.filtros = [
            {"filterName": "Compresor", "filterEnabled": True, "filterKind": "compressor_filter",
             "filterSettings": {"ratio": 4.0, "threshold": -18.0, "attack_time": 6,
                                "release_time": 60, "output_gain": 0.0, "sidechain_source": "none"}},
            {"filterName": "Ganancia", "filterEnabled": False, "filterKind": "gain_filter",
             "filterSettings": {"db": 2.0}},
        ]
        self.llamadas = []

    def get_source_filter_list(self, fuente):
        return {"filters": self.filtros}

    def get_source_filter(self, fuente, filtro):
        d = next(f for f in self.filtros if f["filterName"] == filtro)
        return {"filterName": filtro, "filterKind": d["filterKind"],
                "filterSettings": dict(d["filterSettings"]), "filterEnabled": d["filterEnabled"]}

    def get_source_filter_kind_list(self):
        return {"sourceFilterKinds": ["compressor_filter", "gain_filter", "noise_gate_filter"]}

    def set_source_filter_settings(self, *a):
        self.llamadas.append(("ajustes",) + a)

    def set_source_filter_enabled(self, *a):
        self.llamadas.append(("habilitar",) + a)

    def create_source_filter(self, *a):
        self.llamadas.append(("crear",) + a)

    def set_source_filter_index(self, *a):
        self.llamadas.append(("indice",) + a)

    def remove_source_filter(self, *a):
        self.llamadas.append(("quitar",) + a)


@pytest.fixture
def entorno(monkeypatch):
    try:
        raiz = tk.Tk()
    except tk.TclError:
        pytest.skip("no hay pantalla disponible para Tk")
    ttk.Style(raiz).configure("Discreta.TCombobox", font=("TkDefaultFont", 9))
    obs = _ObsFalso()
    monkeypatch.setattr(E, "ventana", raiz, raising=False)
    monkeypatch.setattr(E, "conectado", True, raising=False)
    monkeypatch.setattr(E, "cliente_obs", obs, raising=False)
    monkeypatch.setattr(E, "fuentes", {"Mic": {}, "Musica": {}}, raising=False)
    monkeypatch.setattr(E, "FUENTE_UI", "TkDefaultFont", raising=False)
    monkeypatch.setattr(filtros.mod_obs_eventos, "_refrescar_ganancia_fuente_en_hilo",
                        lambda *_a, **_k: None)
    yield raiz, obs
    try:
        raiz.destroy()
    except Exception:
        pass


def _bombear(raiz, veces=6):
    for _ in range(veces):
        raiz.update()


def _buscar(widget, predicado):
    hallados = []
    for hijo in widget.winfo_children():
        if predicado(hijo):
            hallados.append(hijo)
        hallados.extend(_buscar(hijo, predicado))
    return hallados


def _abrir(raiz):
    filtros.abrir_filtros("Mic")
    _bombear(raiz)
    return E._dialogo_filtros_abierto["ventana"]


def test_la_ventana_abre_y_programa_el_sondeo(entorno):
    """Regresión: antes del arreglo, armar el editor terminaba en
    AttributeError (Frame.protocol) y nunca se programaba el sondeo
    de cambios hechos desde OBS."""
    raiz, _obs = entorno
    _abrir(raiz)
    from consola_obs.ui.filtros import _SliderOBS
    ventana = E._dialogo_filtros_abierto["ventana"]
    assert len(_buscar(ventana, lambda w: isinstance(w, _SliderOBS))) == 5
    # el estado del sondeo quedó programado en el diccionario de la ventana
    assert E._dialogo_filtros_abierto["refrescar"] is not None


def test_ojo_llama_a_obs(entorno):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    ojos = _buscar(ventana, lambda w: isinstance(w, tk.Label) and hasattr(w, "_img"))
    assert len(ojos) == 2
    ojos[0].event_generate("<Button-1>", x=1, y=1)
    _bombear(raiz)
    assert ("habilitar", "Mic", "Compresor", False) in obs.llamadas


def test_mas_abre_menu_sin_iconos_y_crea_directo(entorno, monkeypatch):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    capturado = {}

    class _Menu:
        def item(self, svg, texto, respaldo=None, comando=None, **_k):
            capturado.setdefault("items", []).append((svg, texto, comando))

    from consola_obs.ui import menu_moderno
    monkeypatch.setattr(menu_moderno, "abrir", lambda ev, construir, **_k: construir(_Menu()))
    botones = _buscar(ventana, lambda w: isinstance(w, tk.Button) and hasattr(w, "_img"))
    botones[0].invoke()   # "+"
    _bombear(raiz)
    textos = [t for _s, t, _c in capturado["items"]]
    assert textos == ["Compresor", "Ganancia", "Puerta anti-ruidos"]
    assert all(s is None for s, _t, _c in capturado["items"])   # sin iconos
    assert not _buscar(ventana, lambda w: isinstance(w, tk.Toplevel))   # sin ventana aparte
    capturado["items"][0][2]()   # elegir "Compresor": ya existe uno
    assert ("crear", "Mic", "Compresor 2", "compressor_filter") in obs.llamadas


def test_subir_y_bajar_usan_el_indice_de_obs(entorno):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    botones = _buscar(ventana, lambda w: isinstance(w, tk.Button) and hasattr(w, "_img"))
    botones[3].invoke()   # bajar el seleccionado (Compresor)
    assert ("indice", "Mic", "Compresor", 1) in obs.llamadas


def test_cambios_de_caja_y_slider_se_aplican_a_obs(entorno):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    from consola_obs.ui.filtros import _CajaNumerica, _SliderOBS
    cajas = _buscar(ventana, lambda w: isinstance(w, _CajaNumerica))
    sliders = _buscar(ventana, lambda w: isinstance(w, _SliderOBS))
    esperado = 4.0 + cajas[0].paso
    cajas[0]._paso(1)    # una flechita arriba = un paso más en Relación
    assert sliders[0].get() == pytest.approx(esperado)
    ajustes = [l for l in obs.llamadas if l[0] == "ajustes"][-1]
    assert ajustes[1:3] == ("Mic", "Compresor")
    assert ajustes[3]["ratio"] == pytest.approx(esperado)
    cajas[1].var.set("-30 dB")
    cajas[1]._confirmar()
    assert [l for l in obs.llamadas if l[0] == "ajustes"][-1][3]["threshold"] == -30.0
    cajas[1].var.set("basura")
    cajas[1]._confirmar()   # texto inválido: no aplica nada nuevo y vuelve al valor
    assert cajas[1].var.get().startswith("-30")


def test_por_defecto_restaura_el_esquema(entorno):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    boton = _buscar(ventana, lambda w: isinstance(w, tk.Button) and w.cget("text") == "Por defecto")[0]
    boton.invoke()
    ajustes = [l for l in obs.llamadas if l[0] == "ajustes"][-1][3]
    esquema = {c["clave"]: c["defecto"] for c in E.ESQUEMA_FILTROS_CONOCIDOS["compressor_filter"]}
    assert ajustes["ratio"] == esquema["ratio"]
    assert ajustes["threshold"] == esquema["threshold"]


def test_el_sondeo_refleja_cambios_hechos_en_obs(entorno):
    raiz, obs = entorno
    ventana = _abrir(raiz)
    from consola_obs.ui.filtros import _SliderOBS
    obs.filtros[0]["filterSettings"]["ratio"] = 8.0   # cambió dentro de OBS
    import time
    for _ in range(40):
        raiz.update()
        time.sleep(0.03)
    slider = _buscar(ventana, lambda w: isinstance(w, _SliderOBS))[0]
    assert slider.get() == pytest.approx(8.0)


# ----------------------------------------------------------- pulido visual (márgenes, fuente, perilla, menú)
def _caja(w):
    return (w.winfo_rootx(), w.winfo_rooty(),
            w.winfo_rootx() + w.winfo_width(), w.winfo_rooty() + w.winfo_height())


def test_margenes_generosos_y_filas_alineadas(entorno):
    raiz, _obs = entorno
    ventana = _abrir(raiz)
    raiz.update()
    vx0, vy0 = ventana.winfo_rootx(), ventana.winfo_rooty()
    vx1, vy1 = vx0 + ventana.winfo_width(), vy0 + ventana.winfo_height()
    minimo = filtros._px(16)
    botones = _buscar(ventana, lambda w: isinstance(w, tk.Button))
    mas = next(b for b in botones if hasattr(b, "_img"))                 # "+"
    cerrar = next(b for b in botones if b.cget("text") == "Cerrar")
    por_defecto = next(b for b in botones if b.cget("text") == "Por defecto")
    # nada pegado a los bordes de la ventana
    assert _caja(mas)[0] - vx0 >= minimo
    assert vx1 - _caja(cerrar)[2] >= minimo
    assert vy1 - _caja(cerrar)[3] >= minimo
    assert vy1 - _caja(mas)[3] >= minimo
    # la botonera de la lista y Por defecto/Cerrar están en la misma fila
    assert abs(_caja(mas)[1] + _caja(mas)[3] - _caja(cerrar)[1] - _caja(cerrar)[3]) <= 2
    assert abs(_caja(por_defecto)[1] - _caja(cerrar)[1]) <= 2
    # botones de la lista chicos como los de OBS
    assert mas.winfo_height() <= filtros._px(30)


def test_filas_de_la_lista_bajas_y_ajustes_alineados_con_la_lista(entorno):
    raiz, _obs = entorno
    ventana = _abrir(raiz)
    raiz.update()
    ojos = _buscar(ventana, lambda w: isinstance(w, tk.Label) and hasattr(w, "_img"))
    fila = ojos[0].master
    assert fila.winfo_height() <= filtros._px(34)          # antes ~44 px
    # el primer ajuste (Relación) no arranca más arriba que la lista
    lista_arriba = fila.master.master.master.winfo_rooty()  # marco de la lista
    sliders = _buscar(ventana, lambda w: isinstance(w, filtros._SliderOBS))
    assert sliders[0].winfo_rooty() >= lista_arriba


def test_la_ventana_usa_la_tipografia_de_obs(monkeypatch):
    monkeypatch.setattr(E, "_familias_disponibles", {"Open Sans", "Segoe UI"}, raising=False)
    monkeypatch.setattr(E, "FUENTE_UI", "Segoe UI", raising=False)
    assert filtros._f(10) == ("Open Sans", 10)
    assert filtros._f(9, "bold") == ("Open Sans", 9, "bold")
    monkeypatch.setattr(E, "_familias_disponibles", {"Segoe UI"}, raising=False)
    assert filtros._f(10)[0] == "Segoe UI"            # sin Open Sans: la de la app


def test_perilla_del_slider_suave_y_con_forma_de_pildora(entorno):
    raiz, _obs = entorno
    pytest.importorskip("PIL")
    ancho, alto, x = 300, 28, 150
    img = filtros._dibujar_slider_pil(ancho, alto, x, 10, 20, 12, 4)
    assert img is not None and img.size == (ancho, alto)
    cy = alto // 2
    assert img.getpixel((x, cy)) == (255, 255, 255, 255)           # centro de la perilla
    assert img.getpixel((x - 9, cy))[:3] == (255, 255, 255)        # extremos de la píldora
    assert img.getpixel((40, cy))[:3] != (255, 255, 255)           # tramo azul, no blanco
    assert img.getpixel((x + 40, cy))[:3] != (255, 255, 255)       # tramo vacío
    assert img.getpixel((x, cy - 10))[3] == 0                      # arriba de la perilla: transparente
    assert img.getpixel((x - 9, cy - 5))[3] < 128                  # esquina redondeada (no rectángulo)
    assert filtros._imagen_slider(ancho, alto, x, 10, 20, 12, 4) is not None


def test_slider_dibuja_con_imagen(entorno):
    raiz, _obs = entorno
    pytest.importorskip("PIL")
    ventana = _abrir(raiz)
    sliders = _buscar(ventana, lambda w: isinstance(w, filtros._SliderOBS))
    assert all(s._foto is not None for s in sliders)
    assert all(s.find_all() and s.type(s.find_all()[0]) == "image" for s in sliders)


def test_posicion_del_menu_junto_al_boton_sin_taparlo():
    from consola_obs.ui.menu_moderno import posicion_junto_a
    ancla = (20, 400, 50, 430)       # botón "+" abajo a la izquierda
    # entra en todos lados: a la derecha del botón, borde de arriba alineado
    assert posicion_junto_a(ancla, 200, 250, 1920, 1080) == (52, 400)
    # no entra hacia abajo (barra de tareas): crece hacia arriba, sin cubrir el botón
    x, y = posicion_junto_a(ancla, 200, 250, 1920, 520)
    assert x == 52 and y == 430 - 250 and y + 250 <= 430
    # no entra a la derecha: se abre a la izquierda
    x, y = posicion_junto_a((1700, 100, 1730, 130), 200, 250, 1800, 1080)
    assert x == 1700 - 200 - 2 and y == 100
    # nunca queda fuera de la pantalla por arriba/izquierda
    assert posicion_junto_a((0, 0, 10, 10), 300, 2000, 400, 300)[1] == 0


def test_menu_compacto_poco_interlineado_y_sin_hueco_de_icono(entorno):
    raiz, _obs = entorno
    from types import SimpleNamespace
    from consola_obs.ui import menu_moderno

    def _construir(m):
        m.item(None, "Compresor", None, lambda: None)
        m.item(None, "Ganancia", None, lambda: None)

    ubic = SimpleNamespace(x_root=300, y_root=200)
    menu_moderno.abrir(ubic, _construir, compacto=True, ancla=(250, 200, 300, 230))
    _bombear(raiz)
    compacto = menu_moderno._estado["menu"]
    filas = _buscar(compacto.popup, lambda w: isinstance(w, tk.Label))
    assert len(filas) == 2
    assert all(not str(f.cget("image")) for f in filas)          # sin icono vacío
    assert all(int(f.cget("pady")) <= 2 for f in filas)
    assert compacto.popup.winfo_x() >= 300                       # a la derecha del botón
    alto_compacto = compacto.popup.winfo_reqheight()
    menu_moderno.cerrar()
    menu_moderno.abrir(ubic, _construir)                         # menú normal: igual que antes
    _bombear(raiz)
    normal = menu_moderno._estado["menu"]
    filas = _buscar(normal.popup, lambda w: isinstance(w, tk.Label))
    assert all(int(f.cget("pady")) == 5 for f in filas)
    assert normal.popup.winfo_reqheight() > alto_compacto
    menu_moderno.cerrar()


def test_ventana_compacta_lista_angosta_y_ojo_corrido(entorno):
    raiz, _obs = entorno
    ventana = _abrir(raiz)
    raiz.update()
    assert ventana.winfo_width() <= filtros._px(800)      # antes ~900: más foco en los controles
    assert ventana.winfo_height() <= filtros._px(430)
    ojos = _buscar(ventana, lambda w: isinstance(w, tk.Label) and hasattr(w, "_img"))
    fila = ojos[0].master
    lista = fila.master.master                              # canvas -> marco de la lista
    assert lista.winfo_width() <= filtros._px(230)         # la lista ya no ocupa media ventana
    assert fila.winfo_height() <= filtros._px(28)          # fila baja (antes ~44 px)
    assert ojos[0].winfo_x() >= filtros._px(12)            # el ojo con aire a la izquierda
    sliders = _buscar(ventana, lambda w: isinstance(w, filtros._SliderOBS))
    assert sliders[0].winfo_width() >= filtros._px(180)    # y los sliders con lugar
