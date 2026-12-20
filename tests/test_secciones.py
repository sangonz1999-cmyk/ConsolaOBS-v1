"""Secciones, favoritos y buscador de Efectos (lógica pura, sin ventana).

Cubre: agrupado y orden, ocultas, búsqueda (nombre de sonido, nombre de
sección, sin tildes ni mayúsculas, Favoritos como sección), intercambio de
sección al arrastrar, eliminar sección (no borra sonidos), validación de lo
leído del JSON y que SIN secciones nada cambia respecto de antes.

Correr con:  python -m pytest -q tests
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs.nucleo import secciones as S  # noqa: E402


def _mundo():
    """6 pads: 0 risa(Risas) 1 incómodo(fav) 2 jumpscare(Miedo, fav) 3 vacío
    con color 4 sin sección 5 inexistente."""
    cfg = {
        "0": {"nombre": "Risa malvada", "archivo": "a.mp3"},
        "1": {"nombre": "Momento incómodo", "archivo": "b.mp3"},
        "2": {"nombre": "Jumpscare", "archivo": "c.mp3"},
        "3": {"nombre": None, "archivo": None, "color": "#fff"},
        "4": {"nombre": "Suelto", "archivo": "d.mp3"},
    }
    secs = []
    risas = S.agregar(secs, "Risas", "#00e676")
    miedo = S.agregar(secs, "Miedo", "#ff3b30")
    S.asignar_seccion(cfg, 0, risas["id"])
    S.asignar_seccion(cfg, 2, miedo["id"])
    S.alternar_favorito(cfg, 1)
    S.alternar_favorito(cfg, 2)
    return cfg, secs, risas["id"], miedo["id"]


def _resumen(grupos):
    return [(g["id"], g["indices"], g["copia"]) for g in grupos]


# ------------------------------------------------------------------ sin cambios
def test_sin_secciones_ni_favoritos_es_el_panel_de_siempre():
    cfg = {"0": {"archivo": "a"}, "2": {"archivo": "b"}}
    g = S.construir_grupos(4, cfg, [])
    assert _resumen(g) == [(S.ID_LIBRE, [0, 1, 2, 3], False)]
    assert g[0]["encabezado"] is False  # ni una línea nueva


def test_pad_con_seccion_inexistente_cae_en_sin_seccion():
    cfg = {"0": {"archivo": "a", "seccion": "fantasma"}}
    assert S.seccion_de_pad(cfg, 0, []) is None
    assert _resumen(S.construir_grupos(1, cfg, [])) == [(S.ID_LIBRE, [0], False)]


# ------------------------------------------------------------------ agrupado
def test_orden_favoritos_sin_seccion_con_seccion():
    cfg, secs, risas, miedo = _mundo()
    g = S.construir_grupos(5, cfg, secs)
    assert _resumen(g) == [
        (S.ID_FAVORITOS, [1, 2], True),   # copias de acceso rápido
        (S.ID_LIBRE, [1, 3, 4], False),   # incluye el vacío (lugar libre)
        (risas, [0], False),
        (miedo, [2], False),              # el favorito sigue en SU sección
    ]
    assert all(x["encabezado"] for x in g)


def test_favorito_aparece_duplicado_pero_no_el_resto():
    cfg, secs, risas, miedo = _mundo()
    por_grupo = {x["id"]: x["indices"] for x in S.construir_grupos(5, cfg, secs)}
    assert 2 in por_grupo[S.ID_FAVORITOS] and 2 in por_grupo[miedo]
    assert 0 not in por_grupo[S.ID_FAVORITOS]


def test_pad_vacio_no_puede_ser_favorito_ni_tener_seccion():
    cfg, secs, risas, _ = _mundo()
    assert S.alternar_favorito(cfg, 3) is None
    assert S.asignar_seccion(cfg, 3, risas) is False
    assert "favorito" not in cfg["3"] and "seccion" not in cfg["3"]


def test_ocultar_seccion_la_saca_y_ocultar_favoritos_quita_las_copias():
    cfg, secs, risas, miedo = _mundo()
    g = S.construir_grupos(5, cfg, secs, ocultas={risas, S.ID_FAVORITOS})
    assert [x["id"] for x in g] == [S.ID_LIBRE, miedo]


def test_seccion_vacia_se_muestra_para_poder_gestionarla():
    cfg, secs, risas, miedo = _mundo()
    nueva = S.agregar(secs, "Taca taca")
    ids = [x["id"] for x in S.construir_grupos(5, cfg, secs)]
    assert nueva["id"] in ids


# ------------------------------------------------------------------ búsqueda
def test_buscar_por_nombre_de_sonido_sin_tilde_ni_mayusculas():
    cfg, secs, *_ = _mundo()
    g = S.construir_grupos(5, cfg, secs, consulta="INCOMODO")
    # el sonido aparece en Favoritos (copia) y en su lugar (Sin sección)
    assert _resumen(g) == [(S.ID_FAVORITOS, [1], True), (S.ID_LIBRE, [1], False)]


def test_buscar_por_nombre_de_seccion_trae_toda_la_seccion():
    cfg, secs, risas, miedo = _mundo()
    g = S.construir_grupos(5, cfg, secs, consulta="miedo")
    assert miedo in [x["id"] for x in g]
    assert [x["indices"] for x in g if x["id"] == miedo] == [[2]]


def test_buscar_favoritos_trae_solo_ese_grupo():
    cfg, secs, *_ = _mundo()
    g = S.construir_grupos(5, cfg, secs, consulta="favoritos")
    assert _resumen(g) == [(S.ID_FAVORITOS, [1, 2], True)]


def test_buscar_ignora_secciones_ocultas_pero_no_los_favoritos_ocultos():
    cfg, secs, risas, miedo = _mundo()
    g = S.construir_grupos(5, cfg, secs, ocultas={risas, S.ID_FAVORITOS}, consulta="risa")
    assert _resumen(g) == [(risas, [0], False)]


def test_buscar_no_incluye_pads_vacios_y_sin_resultados_no_hay_grupos():
    cfg, secs, *_ = _mundo()
    assert S.construir_grupos(5, cfg, secs, consulta="zzzz") == []
    assert all(3 not in x["indices"] for x in S.construir_grupos(5, cfg, secs, consulta="a"))


def test_varias_palabras_en_cualquier_orden():
    assert S.coincide("incomodo momento", "Momento incómodo")
    assert not S.coincide("incomodo risa", "Momento incómodo")
    assert S.coincide("", "lo que sea")


# ------------------------------------------------------------------ arrastre
def test_arrastrar_entre_secciones_intercambia_de_verdad():
    cfg, secs, risas, miedo = _mundo()
    # lo mismo que hace _reordenar_pad: primero intercambia los dicts...
    cfg["0"], cfg["2"] = cfg["2"], cfg["0"]
    S.intercambiar_secciones(cfg, 0, 2)
    # ...y cada pad toma la sección del lugar al que fue
    assert cfg["0"]["nombre"] == "Jumpscare" and cfg["0"]["seccion"] == risas
    assert cfg["2"]["nombre"] == "Risa malvada" and cfg["2"]["seccion"] == miedo


def test_arrastrar_a_un_lugar_vacio_deja_el_pad_sin_seccion():
    cfg, secs, risas, _ = _mundo()
    cfg["3"], cfg["0"] = cfg["0"], cfg.pop("3")  # intercambio con el vacío (0<->3)
    S.intercambiar_secciones(cfg, 0, 3)
    assert cfg["3"]["nombre"] == "Risa malvada" and "seccion" not in cfg["3"]


# ------------------------------------------------------------------ edición
def test_eliminar_seccion_libera_los_pads_y_no_borra_sonidos():
    cfg, secs, risas, miedo = _mundo()
    assert S.eliminar(secs, cfg, miedo) == 1
    assert cfg["2"]["archivo"] == "c.mp3" and "seccion" not in cfg["2"]
    assert cfg["2"]["favorito"] is True        # el favorito no se pierde
    assert S.buscar_seccion(secs, miedo) is None


def test_nombres_vacios_o_repetidos_ids_y_limites():
    secs = []
    assert S.agregar(secs, "   ") is None
    a, b = S.agregar(secs, "A"), S.agregar(secs, "B")
    assert a["id"] != b["id"]
    S.eliminar(secs, {}, a["id"])
    assert S.agregar(secs, "C")["id"] not in (b["id"],)
    assert S.renombrar(secs, b["id"], "  Memes   ") and S.buscar_seccion(secs, b["id"])["nombre"] == "Memes"
    assert not S.renombrar(secs, b["id"], "")
    assert len(S.agregar(secs, "x" * 200)["nombre"]) == S.MAX_NOMBRE


def test_mover_seccion_arriba_y_abajo():
    secs = []
    a, b, c = [S.agregar(secs, n)["id"] for n in "ABC"]
    nombres = lambda: [s["nombre"] for s in secs]  # noqa: E731
    assert S.mover(secs, c, -1) and nombres() == ["A", "C", "B"]
    assert not S.mover(secs, a, -1) and nombres() == ["A", "C", "B"]   # ya es la primera
    assert not S.mover(secs, b, +1) and nombres() == ["A", "C", "B"]   # ya es la última
    assert S.mover(secs, c, +1) and nombres() == ["A", "B", "C"]
    assert not S.mover(secs, "no-existe", +1)


def test_contar_por_grupo():
    cfg, secs, risas, miedo = _mundo()
    c = S.contar_por_grupo(5, cfg, secs)
    assert c == {S.ID_FAVORITOS: 2, S.ID_LIBRE: 2, risas: 1, miedo: 1}


# ------------------------------------------------------------------ persistencia
def test_leer_preferencias_descarta_basura_y_usa_defectos():
    sec, lineas, ocultas = S.leer_preferencias({
        "secciones_sb": [
            {"id": "s1", "nombre": "Ok", "color": "#00ff00"},
            {"id": "s1", "nombre": "repetida"},
            {"id": "fav", "nombre": "reservado"},
            {"id": "s2", "nombre": "  "},
            {"id": "s3", "nombre": "ColorMalo", "color": "rojo"},
            "basura", None, 7,
        ],
        "lineas_secciones_sb": "si",
        "secciones_ocultas_sb": ["s1", "inexistente", 5, "libre"],
    })
    assert [s["id"] for s in sec] == ["s1", "s3"]
    assert sec[1]["color"] == S.COLOR_SECCION_DEFECTO
    assert lineas is True
    assert ocultas == {"s1", "libre"}
    assert S.leer_preferencias(None) == ([], True, set())


def test_preferencias_ida_y_vuelta_por_json():
    secs = []
    S.agregar(secs, "Risas", "#00e676")
    texto = json.dumps(S.preferencias_a_config(secs, False, {"fav", "s1"}))
    sec, lineas, ocultas = S.leer_preferencias(json.loads(texto))
    assert sec == secs and lineas is False and ocultas == {"fav", "s1"}


def test_seccion_y_favorito_sobreviven_a_guardar_y_cargar_soundboard(tmp_path, monkeypatch):
    from consola_obs import configuracion as cfg_mod
    from consola_obs import estado as E
    from consola_obs import rutas as R
    monkeypatch.setattr(R, "ARCHIVO_SOUNDBOARD", str(tmp_path / "sb.json"))
    monkeypatch.setattr(E, "config_soundboard", {
        "0": {"nombre": "x", "archivo": str(tmp_path / "x.mp3"), "seccion": "s1", "favorito": True}})
    cfg_mod.guardar_config_soundboard()
    monkeypatch.setattr(E, "config_soundboard", {})
    cfg_mod.cargar_config_soundboard()
    assert E.config_soundboard["0"]["seccion"] == "s1"
    assert E.config_soundboard["0"]["favorito"] is True
