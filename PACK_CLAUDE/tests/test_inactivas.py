"""Las fuentes 'inactivas' (grises) son las de OTRA escena; estar muteada
no cuenta. Correr con:  py -m pytest tests"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs import estado as E  # noqa: E402
from consola_obs.ui import tarjeta_fuente as tf  # noqa: E402


def _preparar(monkeypatch, mostrar_inactivas):
    monkeypatch.setattr(E, "orden_fuentes", ["muteada", "otra_escena", "activa", "oculta"])
    monkeypatch.setattr(E, "orden_fuentes_criterios", [])
    monkeypatch.setattr(E, "fuentes_ocultas", {"oculta"})
    monkeypatch.setattr(E, "mostrar_ocultas", True)
    monkeypatch.setattr(E, "mostrar_inactivas", mostrar_inactivas)
    monkeypatch.setattr(E, "fuentes", {
        "muteada": {"atenuado": True, "en_escena": True, "muted": True},
        "otra_escena": {"atenuado": True, "en_escena": False},
        "activa": {"atenuado": False, "en_escena": True},
        "oculta": {"atenuado": True, "en_escena": False, "oculta": True},
    })


def test_con_el_interruptor_prendido_se_ven_todas(monkeypatch):
    _preparar(monkeypatch, True)
    assert tf.orden_visible_fuentes() == ["muteada", "otra_escena", "activa", "oculta"]


def test_apagado_solo_se_van_las_de_otra_escena(monkeypatch):
    _preparar(monkeypatch, False)
    # La muteada (en la escena al aire) sigue; la de otra escena se va; la
    # oculta se rige por su propio interruptor.
    assert tf.orden_visible_fuentes() == ["muteada", "activa", "oculta"]


def test_inactiva_solo_si_esta_fuera_de_la_escena(monkeypatch):
    _preparar(monkeypatch, False)
    assert tf._es_inactiva("muteada") is False
    assert tf._es_inactiva("otra_escena") is True
    assert tf._es_inactiva("oculta") is False
    assert tf._es_inactiva("no_existe") is False
