"""Pads agrupados automáticamente por color (consola_obs/ui/soundboard.py)."""
import tkinter as tk

import pytest

from consola_obs import estado as E
from consola_obs.ui import soundboard as SB

VERDE, ROJO, AMARILLO = "#00e676", "#ff3b30", "#ffd600"


def _pad(color=None, sonido=True):
    d = {"nombre": "p", "archivo": "assets/Sondidos_pad/p.mp3" if sonido else None}
    if color:
        d["color"] = color
    return d


@pytest.fixture
def pads(monkeypatch):
    """Config de ejemplo: verde 0-2, rojo 3-4, amarillo 5, vacío 6 y un
    pad con sonido pero sin color en el 7."""
    cfg = {"0": _pad(VERDE), "1": _pad(VERDE), "2": _pad(VERDE),
           "3": _pad(ROJO), "4": _pad(ROJO), "5": _pad(AMARILLO),
           "7": _pad()}
    monkeypatch.setattr(E, "config_soundboard", cfg, raising=False)
    monkeypatch.setattr(E, "num_pads_soundboard", 8, raising=False)
    monkeypatch.setattr(E, "config_interfaz_previa", {}, raising=False)
    return cfg


def test_grupos_en_orden_de_aparicion_y_sin_color_al_final(pads):
    grupos = SB._grupos_de_pads()
    assert [(c, ix) for c, ix in grupos] == [
        (VERDE, [0, 1, 2]), (ROJO, [3, 4]), (AMARILLO, [5]), (None, [7, 6])]


def test_cada_grupo_empieza_en_fila_nueva_con_separador(pads):
    posiciones, separadores = SB._posiciones_pads(2)
    # verde: 3 pads en 2 columnas -> filas 0 y 1
    assert [posiciones[i] for i in (0, 1, 2)] == [(0, 0), (0, 1), (1, 0)]
    # separador en la fila 2, rojo arranca en la 3 (aunque verde dejó un hueco)
    assert separadores[0] == (2, ROJO)
    assert [posiciones[i] for i in (3, 4)] == [(3, 0), (3, 1)]
    assert separadores[1] == (4, AMARILLO) and posiciones[5] == (5, 0)
    assert separadores[2] == (6, None)
    assert posiciones[7] == (7, 0) and posiciones[6] == (7, 1)   # con sonido antes que el vacío
    # ningún pad comparte celda
    assert len(set(posiciones.values())) == len(posiciones) == 8


def test_color_en_mayusculas_es_el_mismo_grupo(pads):
    pads["1"]["color"] = VERDE.upper()
    assert SB._grupos_de_pads()[0][1] == [0, 1, 2]


def test_con_el_agrupado_apagado_es_la_grilla_de_siempre(pads, monkeypatch):
    monkeypatch.setattr(E, "config_interfaz_previa", {"agrupar_pads_por_color": False})
    posiciones, separadores = SB._posiciones_pads(3)
    assert separadores == []
    assert all(posiciones[i] == (i // 3, i % 3) for i in range(8))


def test_los_pads_solo_se_intercambian_dentro_del_mismo_color(pads, monkeypatch):
    assert SB._mismo_grupo_pad(0, 2) is True
    assert SB._mismo_grupo_pad(0, 3) is False
    assert SB._mismo_grupo_pad(7, 6) is True        # sin color con vacío
    monkeypatch.setattr(E, "config_interfaz_previa", {"agrupar_pads_por_color": False})
    assert SB._mismo_grupo_pad(0, 3) is True


def test_soltar_sobre_otro_color_no_intercambia(pads, monkeypatch):
    llamadas = []
    monkeypatch.setattr(SB, "_reordenar_pad", lambda a, b: llamadas.append((a, b)))
    monkeypatch.setattr(SB, "_limpiar_resaltado_pads", lambda: None)
    monkeypatch.setattr(E, "_arrastre_pad", {"indice": 0, "arrastrando": True,
                                             "destino_resaltado": None}, raising=False)
    ev = type("Ev", (), {"x_root": 0, "y_root": 0})()
    monkeypatch.setattr(SB, "_pad_bajo_puntero", lambda x, y: 3)
    SB._soltar_arrastre_pad(0, ev)
    assert llamadas == []
    monkeypatch.setattr(E, "_arrastre_pad", {"indice": 0, "arrastrando": True,
                                             "destino_resaltado": None}, raising=False)
    monkeypatch.setattr(SB, "_pad_bajo_puntero", lambda x, y: 2)
    SB._soltar_arrastre_pad(0, ev)
    assert llamadas == [(0, 2)]


def test_la_grilla_real_respeta_las_posiciones(pads, monkeypatch):
    try:
        raiz = tk.Tk()
    except tk.TclError:
        pytest.skip("no hay pantalla disponible para Tk")
    try:
        raiz.geometry("1000x700+0+0")
        monkeypatch.setattr(E, "ventana", raiz, raising=False)
        monkeypatch.setattr(E, "FUENTE_UI", "TkDefaultFont", raising=False)
        monkeypatch.setattr(E, "columnas_soundboard", 4, raising=False)
        canvas = tk.Canvas(raiz, width=960, height=640)
        canvas.pack(fill="both", expand=True)
        panel = tk.Frame(canvas)
        monkeypatch.setattr(E, "canvas_sb", canvas, raising=False)
        monkeypatch.setattr(E, "panel_soundboard", panel, raising=False)
        monkeypatch.setattr(E, "_ventana_panel_sb_id",
                            canvas.create_window((0, 0), window=panel, anchor="nw", width=960),
                            raising=False)
        from consola_obs.ui import ventana as V
        monkeypatch.setattr(V, "actualizar_scroll_soundboard", lambda *a, **k: None)
        raiz.update()
        SB.construir_soundboard()
        raiz.update()
        pos, seps = SB._posiciones_pads(4)
        for i, (fila, col) in pos.items():
            info = E._celdas_pads[i].grid_info()
            assert (int(info["row"]), int(info["column"])) == (fila, col)
        assert len(E._separadores_pads) == len(seps) == 3
        assert {int(s.grid_info()["row"]) for s in E._separadores_pads} == {f for f, _c in seps}
    finally:
        raiz.destroy()


def test_boton_ordenar_por_color_deja_juntos_los_del_mismo_color(pads, monkeypatch):
    cfg = E.config_soundboard
    cfg.clear()
    cfg.update({
        "0": {"nombre": "r0", "archivo": "a.mp3", "color": ROJO},
        "1": {"nombre": "v0", "archivo": "a.mp3", "color": VERDE},
        "2": {"nombre": "r1", "archivo": "a.mp3", "color": ROJO,
              "seccion": "s1", "favorito": True},
        "3": {"nombre": "v1", "archivo": "a.mp3", "color": VERDE},
        "4": {"nombre": "a0", "archivo": "a.mp3", "color": AMARILLO},
        "5": {"nombre": "sin", "archivo": "a.mp3"},
        "6": {"nombre": "vacio", "archivo": None},
        "7": {"nombre": "vacio2", "archivo": None},
    })
    monkeypatch.setattr(E, "secciones_sb", [], raising=False)
    guardados, reconstrucciones = [], []
    monkeypatch.setattr(SB.mod_configuracion, "guardar_config_soundboard",
                        lambda: guardados.append(1))
    monkeypatch.setattr(SB, "construir_soundboard", lambda: reconstrucciones.append(1))

    assert SB.ordenar_pads_por_color() is True
    assert [cfg[str(i)]["nombre"] for i in range(8)] == [
        "r0", "r1", "v0", "v1", "a0", "sin", "vacio", "vacio2"]
    # El pad movido conserva su sección y su favorito.
    assert cfg["1"]["nombre"] == "r1"
    assert cfg["1"]["seccion"] == "s1" and cfg["1"]["favorito"] is True
    assert guardados and reconstrucciones
    # Ya ordenado: no vuelve a guardar ni a redibujar.
    assert SB.ordenar_pads_por_color() is False
    assert len(guardados) == 1


def test_boton_ordenar_funciona_aun_con_las_franjas_apagadas(pads, monkeypatch):
    cfg = E.config_soundboard
    cfg.clear()
    cfg.update({
        "0": {"nombre": "v0", "archivo": "a.mp3", "color": VERDE},
        "1": {"nombre": "r0", "archivo": "a.mp3", "color": ROJO},
        "2": {"nombre": "v1", "archivo": "a.mp3", "color": VERDE},
    })
    monkeypatch.setattr(E, "num_pads_soundboard", 3, raising=False)
    monkeypatch.setattr(E, "secciones_sb", [], raising=False)
    E.config_interfaz_previa["agrupar_pads_por_color"] = False
    monkeypatch.setattr(SB.mod_configuracion, "guardar_config_soundboard", lambda: None)
    monkeypatch.setattr(SB, "construir_soundboard", lambda: None)
    assert SB._agrupar_por_color_activo() is False
    assert SB.ordenar_pads_por_color() is True
    assert [cfg[str(i)]["nombre"] for i in range(3)] == ["v0", "v1", "r0"]


def test_menu_toggle_lineas_color_guarda_y_cambia_la_grilla(pads, monkeypatch):
    guardados, reconstrucciones = [], []
    monkeypatch.setattr(SB.mod_configuracion, "guardar_config_interfaz",
                        lambda d: guardados.append(d))
    monkeypatch.setattr(SB, "construir_soundboard", lambda: reconstrucciones.append(1))

    assert SB._agrupar_por_color_activo() is True
    SB._alternar_lineas_color()
    assert SB._agrupar_por_color_activo() is False
    assert guardados == [{"agrupar_pads_por_color": False}]
    assert len(reconstrucciones) == 1
    assert SB._posiciones_pads(2)[1] == []          # grilla plana, sin franjas

    SB._alternar_lineas_color()
    assert SB._agrupar_por_color_activo() is True
    assert guardados[-1] == {"agrupar_pads_por_color": True}
    assert len(SB._posiciones_pads(2)[1]) == 3      # vuelven las franjas


def test_toggle_lineas_color_quita_las_franjas_en_la_grilla_real(pads, monkeypatch):
    from consola_obs.ui import dibujo as D
    for cache in (D._cache_placas_modernas, D._cache_reflejos_cristal,
                  D._cache_iconos_play, E._cache_placas, E.miniaturas_cargadas):
        cache.clear()
    try:
        raiz = tk.Tk()
    except tk.TclError:
        pytest.skip("no hay pantalla disponible para Tk")
    try:
        raiz.geometry("1000x700+0+0")
        monkeypatch.setattr(E, "ventana", raiz, raising=False)
        monkeypatch.setattr(E, "FUENTE_UI", "TkDefaultFont", raising=False)
        monkeypatch.setattr(E, "columnas_soundboard", 4, raising=False)
        monkeypatch.setattr(SB.mod_configuracion, "guardar_config_interfaz", lambda d: None)
        canvas = tk.Canvas(raiz, width=960, height=640)
        canvas.pack(fill="both", expand=True)
        panel = tk.Frame(canvas)
        monkeypatch.setattr(E, "canvas_sb", canvas, raising=False)
        monkeypatch.setattr(E, "panel_soundboard", panel, raising=False)
        monkeypatch.setattr(E, "_ventana_panel_sb_id",
                            canvas.create_window((0, 0), window=panel, anchor="nw", width=960),
                            raising=False)
        from consola_obs.ui import ventana as V
        monkeypatch.setattr(V, "actualizar_scroll_soundboard", lambda *a, **k: None)
        raiz.update()
        SB.construir_soundboard()
        raiz.update()
        assert len(E._separadores_pads) == 3

        SB._alternar_lineas_color()
        raiz.update()
        assert E._separadores_pads == []
        for i in range(E.num_pads_soundboard):
            info = E._celdas_pads[i].grid_info()
            assert (int(info["row"]), int(info["column"])) == (i // 4, i % 4)
    finally:
        raiz.destroy()
