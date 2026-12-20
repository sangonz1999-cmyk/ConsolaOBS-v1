"""Orden configurable de los grupos y oculturas que SIGUEN buscándose.

Pedido: «los sin sección aparezcan primero y el resto sea solo para buscar;
que se pueda ocultar los pads sin sección o los con sección, pero a pesar
de estar ocultos aparezcan en el buscador la sección».

Lógica pura, sin Tkinter.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs.nucleo import secciones as S  # noqa: E402


def _mundo():
    cfg = {
        "0": {"nombre": "risa1", "archivo": "a.mp3"},
        "1": {"nombre": "miedo1", "archivo": "a.mp3"},
        "2": {"nombre": "suelta", "archivo": "a.mp3"},
        "3": {"nombre": "vacio"},
    }
    secs = []
    risas = S.agregar(secs, "Risas", "#00e676")
    miedo = S.agregar(secs, "Miedo", "#ff3b30")
    S.asignar_seccion(cfg, 0, risas["id"])
    S.asignar_seccion(cfg, 1, miedo["id"])
    S.alternar_favorito(cfg, 0)
    return cfg, secs, risas["id"], miedo["id"]


def _ids(grupos):
    return [g["id"] for g in grupos]


# ------------------------------------------------------------------ orden
def test_orden_por_defecto_y_normalizar_basura():
    assert S.normalizar_orden(None) == S.ORDEN_DEFAULT
    assert S.normalizar_orden(["libre"]) == (S.ID_LIBRE, S.ID_FAVORITOS,
                                             S.CLAVE_ORDEN_SECCIONES)
    assert S.normalizar_orden(["fav", "fav", "zzz"]) == S.ORDEN_DEFAULT
    assert S.orden_es((S.ID_LIBRE, S.ID_FAVORITOS, S.CLAVE_ORDEN_SECCIONES),
                      S.ORDEN_SIN_SECCION_PRIMERO)


def test_sin_seccion_primero_cambia_el_orden_de_grupos():
    cfg, secs, risas, miedo = _mundo()
    assert _ids(S.construir_grupos(4, cfg, secs)) == [
        S.ID_FAVORITOS, S.ID_LIBRE, risas, miedo]
    grupos = S.construir_grupos(4, cfg, secs,
                                orden=S.ORDEN_SIN_SECCION_PRIMERO)
    assert _ids(grupos) == [S.ID_LIBRE, S.ID_FAVORITOS, risas, miedo]
    assert [g["indices"] for g in grupos] == [[2, 3], [0], [0], [1]]


def test_orden_se_aplica_tambien_al_buscar():
    cfg, secs, risas, miedo = _mundo()
    grupos = S.construir_grupos(4, cfg, secs, consulta="",
                                orden=(S.CLAVE_ORDEN_SECCIONES, S.ID_LIBRE,
                                       S.ID_FAVORITOS))
    assert _ids(grupos)[0] == risas


# -------------------------------------------------- ocultar / seguir buscando
def test_ocultar_todas_las_secciones_deja_solo_sin_seccion_y_favoritos():
    cfg, secs, _risas, _miedo = _mundo()
    grupos = S.construir_grupos(4, cfg, secs,
                                ocultas={S.ID_CON_SECCION})
    assert _ids(grupos) == [S.ID_FAVORITOS, S.ID_LIBRE]


def test_una_seccion_oculta_con_el_atajo_se_encuentra_por_su_nombre():
    cfg, secs, risas, miedo = _mundo()
    sin_buscar = S.construir_grupos(4, cfg, secs, ocultas={S.ID_CON_SECCION})
    assert miedo not in _ids(sin_buscar)
    buscando = S.construir_grupos(4, cfg, secs, ocultas={S.ID_CON_SECCION},
                                  consulta="MIEDO")
    assert miedo in _ids(buscando)
    assert [g["indices"] for g in buscando if g["id"] == miedo] == [[1]]


def test_sin_seccion_oculto_tambien_aparece_al_buscar():
    cfg, secs, _risas, _miedo = _mundo()
    assert S.ID_LIBRE not in _ids(
        S.construir_grupos(4, cfg, secs, ocultas={S.ID_LIBRE}))
    grupos = S.construir_grupos(4, cfg, secs, ocultas={S.ID_LIBRE},
                                consulta="suelta")
    assert S.ID_LIBRE in _ids(grupos)
    assert [g["indices"] for g in grupos if g["id"] == S.ID_LIBRE] == [[2]]


def test_modo_solo_sin_seccion_es_solo_una_ocultura_no_borra_secciones():
    cfg, secs, _risas, _miedo = _mundo()
    ocultas = {S.ID_FAVORITOS, S.ID_CON_SECCION}
    grupos = S.construir_grupos(4, cfg, secs, ocultas=ocultas,
                                orden=S.ORDEN_SIN_SECCION_PRIMERO)
    assert _ids(grupos) == [S.ID_LIBRE]
    assert [g["indices"] for g in grupos] == [[2, 3]]
    assert len(secs) == 2 and cfg["0"]["seccion"] == secs[0]["id"]


# ---------------------------------------------------------- preferencias
def test_orden_y_oculturas_viajan_en_las_preferencias():
    cfg, secs, risas, _miedo = _mundo()
    datos = S.preferencias_a_config(
        secs, False, {S.ID_CON_SECCION, risas}, S.ORDEN_SIN_SECCION_PRIMERO)
    preferencias = S.leer_preferencias(datos)
    assert preferencias[2] == {S.ID_CON_SECCION, risas}
    assert S.leer_orden(datos) == S.ORDEN_SIN_SECCION_PRIMERO
    assert S.leer_orden(None) == S.ORDEN_DEFAULT


def test_contar_con_seccion_cuenta_solo_los_que_tienen_seccion():
    cfg, secs, _risas, _miedo = _mundo()
    assert S.contar_con_seccion(4, cfg, secs) == 2
    assert S.contar_por_grupo(4, cfg, secs)[S.ID_LIBRE] == 1
