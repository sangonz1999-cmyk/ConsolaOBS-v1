"""Tests para resolución de rutas hacia OBS remoto (consola Windows + OBS Linux/Windows).

Cubren:
- base Windows guardada + OBS Linux => "" (no escribe ruta inválida)
- base Linux + relativa => ruta completa con "/"
- relativas absolutas (/abs.mp3, D:/x.mp3, ../x.mp3) => ""
- base Windows + OBS Windows + relativa con backslash => ruta normalizada con "/"
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from consola_obs import estado as E
from consola_obs import red as mod_red
from consola_obs import configuracion as mod_configuracion


@pytest.fixture(autouse=True)
def mock_estado(monkeypatch):
    """Configura estado para OBS remoto (IP remota)."""
    monkeypatch.setattr(E, "conectado", True)
    monkeypatch.setattr(E, "host_conectado", "192.168.1.100")
    # plataforma_obs no existe en estado hasta que se conecta a OBS;
    # lo añadimos dinámicamente para los tests
    if not hasattr(E, "plataforma_obs"):
        E.plataforma_obs = "linux"
    else:
        monkeypatch.setattr(E, "plataforma_obs", "linux")
    
    def mock_es_localhost(host):
        return host in ("localhost", "127.0.0.1", "::1")
    monkeypatch.setattr(mod_red, "es_localhost", mock_es_localhost)
    
    # Silenciar logs en tests
    monkeypatch.setattr(mod_red, "log_conexion", lambda *a, **k: None)


@pytest.fixture
def reload_rutas():
    """Recarga el módulo para que tome los mocks de config."""
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    return rutas_obs


def test_base_windows_con_obs_linux_devuelve_vacio(reload_rutas, monkeypatch):
    """Base Windows 'D:/...' con OBS Linux -> no escribe nada (devuelve '')."""
    def mock_cargar():
        return {"carpeta_base_obs": "D:/Documentos/ConsolaOBS-v1/assets/"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    resultado = rutas_obs.resolver_para_obs(
        r"D:\Documentos\ConsolaOBS-v1\assets\Sondidos_pad\Correcto.mp3")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"


def test_base_linux_con_relativa_ruta_completa_con_slash(reload_rutas, monkeypatch):
    """Base Linux + relativa -> ruta completa con separador '/'."""
    def mock_cargar():
        return {"carpeta_base_obs": "/home/pc/Downloads/ConsolaOBS/assets"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    resultado = rutas_obs.resolver_para_obs(
        r"D:\Documentos\ConsolaOBS-v1\assets\Sondidos_pad\Correcto.mp3")
    esperado = "/home/pc/Downloads/ConsolaOBS/assets/Sondidos_pad/Correcto.mp3"
    assert resultado == esperado, f"Esperaba {esperado}, obtuvo {repr(resultado)}"


def test_relativa_absoluta_con_slash_inicial_devuelve_vacio(reload_rutas, monkeypatch):
    """Relativa que empieza con '/' -> '' (fuera de assets)."""
    def mock_cargar():
        return {"carpeta_base_obs": "/home/pc/Downloads/ConsolaOBS/assets"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    # Probar _unir_ruta_obs directamente con absoluta
    resultado = rutas_obs._unir_ruta_obs(
        "/home/pc/Downloads/ConsolaOBS/assets", "/abs.mp3")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"


def test_relativa_absoluta_windows_con_letra_unidad_devuelve_vacio(reload_rutas, monkeypatch):
    """Relativa con letra de unidad 'D:/x.mp3' -> ''."""
    def mock_cargar():
        return {"carpeta_base_obs": "/home/pc/Downloads/ConsolaOBS/assets"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    resultado = rutas_obs._unir_ruta_obs(
        "/home/pc/Downloads/ConsolaOBS/assets", "D:/x.mp3")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"


def test_relativa_con_puntos_doble_en_segmento_devuelve_vacio(reload_rutas, monkeypatch):
    """Relativa con '..' en cualquier segmento -> ''."""
    def mock_cargar():
        return {"carpeta_base_obs": "/home/pc/Downloads/ConsolaOBS/assets"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    # '..' al inicio
    resultado = rutas_obs._unir_ruta_obs(
        "/home/pc/Downloads/ConsolaOBS/assets", "../x.mp3")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"
    
    # '..' en medio
    resultado = rutas_obs._unir_ruta_obs(
        "/home/pc/Downloads/ConsolaOBS/assets", "carpeta/../x.mp3")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"
    
    # '..' al final
    resultado = rutas_obs._unir_ruta_obs(
        "/home/pc/Downloads/ConsolaOBS/assets", "carpeta/sub/..")
    assert resultado == "", f"Esperaba '', obtuvo {repr(resultado)}"


def test_base_windows_con_obs_windows_relativa_backslash_normalizada(reload_rutas, monkeypatch):
    """Base Windows + OBS Windows + relativa con backslash -> ruta con '/'."""
    def mock_cargar():
        return {"carpeta_base_obs": r"I:\Mi unidad\ConsolaOBS\assets"}
    monkeypatch.setattr(mod_configuracion, "cargar_config_interfaz", mock_cargar)
    monkeypatch.setattr(E, "plataforma_obs", "windows")
    
    import importlib
    import consola_obs.audio.rutas_obs as rutas_obs
    importlib.reload(rutas_obs)
    
    # Usar ruta LOCAL que relativizar reconozca (bajo R.CARPETA_ASSETS)
    # R.CARPETA_ASSETS = D:\Documentos\ConsolaOBS-v1\assets en el entorno de test
    resultado = rutas_obs.resolver_para_obs(
        r"D:\Documentos\ConsolaOBS-v1\assets\Sondidos_pad\a.mp3")
    # Debe normalizar backslashes a forward slashes en la ruta final
    esperado = "I:/Mi unidad/ConsolaOBS/assets/Sondidos_pad/a.mp3"
    assert resultado == esperado, f"Esperaba {esperado}, obtuvo {repr(resultado)}"