"""La clave del servidor local debe ser la VIGENTE, no la del arranque.

Bug real: el servidor de la Consola congelaba la clave al arrancar. Si la
clave guardada cambiaba con el programa abierto, VINCULAR decía "ok" acá y el
panel del OBS mostraba "La clave no coincide con la de la Consola".
"""
import os
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from consola_obs.sync import configuracion as cfg
from consola_obs.sync import motor
from consola_obs.sync import servidor


@pytest.fixture
def config_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "ARCHIVO_SYNC_CONFIG", str(tmp_path / "sync_config.json"))
    monkeypatch.delenv(cfg.VAR_ENTORNO_KEY, raising=False)
    monkeypatch.setitem(cfg._cache_clave, "mtime", None)
    monkeypatch.setitem(cfg._cache_clave, "clave", "")
    return tmp_path


# ------------------------------------------------------------ clave_vigente / huella
def test_clave_vigente_toma_el_cambio_sin_reiniciar(config_tmp):
    cfg.guardar({"api_key": "CLAVE_UNO_1234567890"})
    assert cfg.clave_vigente() == "CLAVE_UNO_1234567890"
    cfg.guardar({"api_key": "CLAVE_DOS_ABCDEFGHIJ"})
    os.utime(cfg.ARCHIVO_SYNC_CONFIG, (1, os.path.getmtime(cfg.ARCHIVO_SYNC_CONFIG) + 5))
    assert cfg.clave_vigente() == "CLAVE_DOS_ABCDEFGHIJ"


def test_clave_vigente_no_relee_el_archivo_si_no_cambio(config_tmp, monkeypatch):
    cfg.guardar({"api_key": "CLAVE_UNO_1234567890"})
    assert cfg.clave_vigente()
    llamadas = []
    monkeypatch.setattr(cfg, "obtener_api_key", lambda c=None: llamadas.append(1) or "otra")
    assert cfg.clave_vigente() == "CLAVE_UNO_1234567890"
    assert llamadas == []


def test_clave_vigente_genera_una_si_no_habia(config_tmp):
    k = cfg.clave_vigente()
    assert len(k) >= 16 and cfg.clave_vigente() == k      # estable entre llamadas


def test_el_entorno_manda_sobre_el_archivo(config_tmp, monkeypatch):
    cfg.guardar({"api_key": "DEL_ARCHIVO_1234567"})
    monkeypatch.setenv(cfg.VAR_ENTORNO_KEY, "DEL_ENTORNO")
    assert cfg.clave_vigente() == "DEL_ENTORNO"


def test_huella_muestra_solo_el_final():
    assert cfg.huella("abcdefghij9eWK") == "…9eWK"
    assert cfg.huella("") == "(sin clave)"
    assert "abcdef" not in cfg.huella("abcdefghij9eWK")


# ------------------------------------------------------------ servidor FastAPI real
@pytest.fixture
def cliente():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    def _hacer(api_key, log=None):
        return TestClient(servidor.crear_app(os.getcwd(), api_key, log=log))
    return _hacer


def test_clave_fija_sigue_funcionando(cliente):
    c = cliente("FIJA_1234567890")
    assert c.get("/ping", headers={"X-API-Key": "FIJA_1234567890"}).status_code == 200
    assert c.get("/ping", headers={"X-API-Key": "otra"}).status_code == 401
    assert c.get("/ping").status_code == 401


def test_clave_dinamica_acepta_la_nueva_sin_reiniciar(cliente):
    estado = {"k": "VIEJA_1234567890"}
    c = cliente(lambda: estado["k"])
    assert c.get("/ping", headers={"X-API-Key": "VIEJA_1234567890"}).status_code == 200
    estado["k"] = "NUEVA_ABCDEFGHIJ"            # cambia con el servidor andando
    assert c.get("/ping", headers={"X-API-Key": "NUEVA_ABCDEFGHIJ"}).status_code == 200
    assert c.get("/ping", headers={"X-API-Key": "VIEJA_1234567890"}).status_code == 401


def test_sin_clave_vigente_rechaza_todo(cliente):
    c = cliente(lambda: "")
    assert c.get("/ping", headers={"X-API-Key": ""}).status_code == 401


def test_si_la_funcion_de_clave_explota_rechaza_y_no_cae(cliente):
    def mala():
        raise RuntimeError("config rota")
    c = cliente(mala)
    assert c.get("/ping", headers={"X-API-Key": "x"}).status_code == 401


def test_rechazo_deja_huellas_en_el_registro_y_no_spamea(cliente):
    logs = []
    c = cliente(lambda: "LA_VIGENTE_aaaa", log=logs.append)
    for _ in range(5):
        c.get("/ping", headers={"X-API-Key": "LA_LLEGADA_bbbb"})
    assert len(logs) == 1                                  # throttle de 10 s
    assert "…bbbb" in logs[0] and "…aaaa" in logs[0]
    assert "LA_VIGENTE" not in logs[0] and "LA_LLEGADA" not in logs[0]   # nunca la clave entera


# ------------------------------------------------------------ autoprueba del servidor local
@pytest.mark.parametrize("status,esperado", [(200, "ok"), (401, "clave"), (403, "clave"),
                                             (500, "otro")])
def test_autoprueba_segun_status(status, esperado):
    est, _ = motor.autoprueba_servidor_local(4456, "k", pedir=lambda u, k, t: status)
    assert est == esperado


def test_autoprueba_sin_servidor():
    def no_hay(u, k, t):
        raise urllib.error.URLError("rechazada")
    est, det = motor.autoprueba_servidor_local(4456, "k", pedir=no_hay)
    assert est == "sin_servidor" and "rechazada" in det


def test_autoprueba_pide_ping_local_con_la_clave():
    visto = {}

    def pedir(u, k, t):
        visto.update(u=u, k=k)
        return 200
    motor.autoprueba_servidor_local(4456, "LA_CLAVE", pedir=pedir)
    assert visto == {"u": "http://127.0.0.1:4456/ping", "k": "LA_CLAVE"}
