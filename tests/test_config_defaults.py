"""Config por defecto que viaja con el programa (consola_obs/config_defaults.py)."""
import json

from consola_obs import config_defaults as D
from consola_obs import configuracion as K
from consola_obs import rutas as R

PADS = {
    "0": {"nombre": "Aww", "archivo": "assets/Sondidos_pad/Aww.mp3", "color": "#00e676"},
    "5": {"nombre": "DAA", "archivo": r"D:\Otra\ConsolaOBS\assets\Sondidos_pad\DAA.mp3",
          "imagen": "/home/pc/ConsolaOBS/assets/Imagenes_pad/DAA.jpg", "color": "#ff3b30"},
}
INTERFAZ = {
    "colores_fuentes": {"Musica": "#2f6fed"}, "orden_fuentes": ["Musica", "Mic"],
    "tema_interfaz": "oscuro", "num_pads_soundboard": 33,
    # de cada PC: NO deben viajar
    "geometria_ventana": "1920x1040+0+0", "volumen_pc_db": -6, "escuchar_en_pc": True,
    "carpeta_base_obs": "/home/pc/ConsolaOBS/assets", "fuentes_ocultas": ["X"],
}


def _json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos), encoding="utf-8")


def _leer(ruta):
    return json.loads(ruta.read_text(encoding="utf-8"))


def test_exportar_deja_pads_portables_y_solo_lo_no_local_de_la_interfaz(tmp_path):
    _json(tmp_path / "config" / "config_soundboard.json", PADS)
    _json(tmp_path / "config" / "config_interfaz.json", INTERFAZ)
    hechos = D.exportar(str(tmp_path / "config"), str(tmp_path / "defaults"))
    assert hechos == ["config_soundboard.json", "config_interfaz.json"]
    pads = _leer(tmp_path / "defaults" / "config_soundboard.json")
    assert pads["0"]["color"] == "#00e676" and pads["5"]["color"] == "#ff3b30"
    assert pads["5"]["archivo"] == "assets/Sondidos_pad/DAA.mp3"
    assert pads["5"]["imagen"] == "assets/Imagenes_pad/DAA.jpg"
    interfaz = _leer(tmp_path / "defaults" / "config_interfaz.json")
    assert set(interfaz) == {"colores_fuentes", "orden_fuentes", "tema_interfaz", "num_pads_soundboard"}


def test_exportar_sin_origen_no_toca_el_default_anterior(tmp_path):
    _json(tmp_path / "defaults" / "config_soundboard.json", PADS)
    assert D.exportar(str(tmp_path / "config"), str(tmp_path / "defaults")) == []
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config_soundboard.json").write_text("{roto", encoding="utf-8")
    assert D.exportar(str(tmp_path / "config"), str(tmp_path / "defaults")) == []
    assert _leer(tmp_path / "defaults" / "config_soundboard.json") == PADS


def test_sembrar_crea_lo_que_falta(tmp_path):
    _json(tmp_path / "defaults" / "config_soundboard.json", PADS)
    _json(tmp_path / "defaults" / "config_interfaz.json", INTERFAZ)
    sembrados = D.sembrar(str(tmp_path / "defaults"), str(tmp_path / "config"))
    assert sembrados == ["config_soundboard.json", "config_interfaz.json"]
    assert _leer(tmp_path / "config" / "config_soundboard.json") == PADS
    # aunque el default traiga de más, a config/ sólo pasan las claves no locales
    assert "geometria_ventana" not in _leer(tmp_path / "config" / "config_interfaz.json")


def test_sembrar_nunca_pisa_la_config_de_la_pc(tmp_path):
    _json(tmp_path / "defaults" / "config_soundboard.json", PADS)
    propia = {"0": {"nombre": "Mio", "color": "#ffffff"}}
    _json(tmp_path / "config" / "config_soundboard.json", propia)
    assert D.sembrar(str(tmp_path / "defaults"), str(tmp_path / "config")) == []
    assert _leer(tmp_path / "config" / "config_soundboard.json") == propia
    # una config vacía a propósito ({}) tampoco se vuelve a llenar
    _json(tmp_path / "config" / "config_soundboard.json", {})
    assert D.sembrar(str(tmp_path / "defaults"), str(tmp_path / "config")) == []


def test_sembrar_sin_defaults_o_con_defaults_rotos_no_falla(tmp_path):
    assert D.sembrar(str(tmp_path / "defaults"), str(tmp_path / "config")) == []
    (tmp_path / "defaults").mkdir()
    (tmp_path / "defaults" / "config_soundboard.json").write_text("no es json", encoding="utf-8")
    assert D.sembrar(str(tmp_path / "defaults"), str(tmp_path / "config")) == []
    assert not (tmp_path / "config" / "config_soundboard.json").exists()


def test_arranque_siembra_y_luego_carga_los_pads(tmp_path, monkeypatch):
    _json(tmp_path / "defaults" / "config_soundboard.json", PADS)
    monkeypatch.setattr(R, "CARPETA_DEFAULTS", str(tmp_path / "defaults"))
    monkeypatch.setattr(R, "CARPETA_CONFIG", str(tmp_path / "config"))
    monkeypatch.setattr(R, "ARCHIVO_SOUNDBOARD", str(tmp_path / "config" / "config_soundboard.json"))
    assert K.sembrar_config_por_defecto() == ["config_soundboard.json"]
    K.cargar_config_soundboard()
    assert K.E.config_soundboard["0"]["color"] == "#00e676"
    assert K.E.config_soundboard["5"]["color"] == "#ff3b30"
    assert K.sembrar_config_por_defecto() == []   # segunda vez: ya existe
