"""Autodetección de 'Escenas permitidas'.

Cubre los tres casos del pedido: escena anidada, nombres con
diferencias de mayúsculas/espacios y que la detección NUNCA quite lo
que el usuario tildó a mano. OBS se simula: sin red y sin Tk.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs import estado as E  # noqa: E402
from consola_obs import configuracion as mod_configuracion  # noqa: E402
from consola_obs.obs import cliente  # noqa: E402


class _OBSFalso:
    """ReqClient mínimo: escenas, ítems, grupos y colección actual."""

    def __init__(self, escenas, items, grupos=None):
        self.escenas = escenas
        self.items = items
        self.grupos = grupos or {}

    def get_scene_list(self):
        return {"scenes": [{"sceneName": n} for n in self.escenas]}

    def get_scene_collection_list(self):
        return {"sceneCollections": [{"sceneName": "Prueba"}],
                "currentSceneCollectionName": "Prueba"}

    def get_scene_item_list(self, nombre):
        return {"sceneItems": list(self.items.get(nombre) or [])}

    def get_group_scene_item_list(self, nombre):
        return {"sceneItems": list(self.grupos.get(nombre) or [])}


def _item(nombre, activo=True, tipo="OBS_SOURCE_TYPE_INPUT", grupo=False):
    return {"sourceName": nombre, "sceneItemEnabled": activo,
            "sourceType": tipo, "isGroup": grupo}


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.setattr(E, "conectado", True)
    monkeypatch.setattr(E, "cliente_obs", None, raising=False)
    monkeypatch.setattr(E, "coleccion_actual", "", raising=False)
    monkeypatch.setattr(E, "escenas_permitidas", {}, raising=False)
    monkeypatch.setattr(E, "_permitidas_legacy", [], raising=False)
    # No se escribe la config real desde los tests.
    monkeypatch.setattr(mod_configuracion, "guardar_config_interfaz",
                        lambda *_a, **_k: {})


def test_detecta_escena_anidada():
    obs = _OBSFalso(
        escenas=["Juego", "Interna", "Charla"],
        items={
            "Juego": [_item("Interna", tipo="OBS_SOURCE_TYPE_SCENE")],
            "Interna": [_item("soundboard_efectos")],
            "Charla": [_item("Camara")],
        },
    )
    E.cliente_obs = obs
    detectadas = cliente.detectar_escenas_con_internas()
    # 'Juego' la contiene a través de la escena anidada; 'Interna' directa.
    assert detectadas == {"Juego", "Interna"}
    assert "Charla" not in detectadas


def test_detecta_grupo_y_nombres_con_mayusculas_y_espacios():
    obs = _OBSFalso(
        escenas=["Principal", "GroupTest", "Vieja"],
        items={
            "Principal": [_item("Mezcla", grupo=True)],
            "Vieja": [_item("  SOUND-BOARD EFECTOS ")],
        },
        grupos={"Mezcla": [_item("MUSICA")]},
    )
    E.cliente_obs = obs
    detectadas = cliente.detectar_escenas_con_internas()
    assert "Principal" in detectadas     # 'Musica' dentro del grupo
    assert "Vieja" in detectadas         # misma fuente, otra capitalización
    assert "GroupTest" not in detectadas


def test_adoptar_solo_agrega_y_conserva_lo_manual():
    obs = _OBSFalso(
        escenas=["Auto", "JUEGO"],
        items={"Auto": [_item("Musica")], "JUEGO": [_item("Soundboard_Efectos")]},
    )
    E.cliente_obs = obs
    E.escenas_permitidas = {"Prueba": {"Manual"}}

    agregadas, todas = cliente.adoptar_escenas_detectadas()

    assert agregadas == {"Auto", "JUEGO"}
    assert todas == {"Manual", "Auto", "JUEGO"}
    # No se agregó 'Juego' dos veces por la diferencia de mayúsculas.
    assert len(todas) == 3

    # Una segunda pasada (o una detección vacía) no quita nada.
    obs.items = {}
    agregadas2, todas2 = cliente.adoptar_escenas_detectadas()
    assert agregadas2 == set()
    assert todas2 == todas
    assert "Manual" in E.escenas_permitidas["Prueba"]


def test_sin_conexion_no_toca_nada():
    E.conectado = False
    obs = _OBSFalso(escenas=["Auto"], items={"Auto": [_item("Musica")]})
    E.cliente_obs = obs
    E.escenas_permitidas = {"Prueba": {"Manual"}}
    agregadas, todas = cliente.adoptar_escenas_detectadas()
    assert agregadas == set()
    assert todas == {"Manual"}
