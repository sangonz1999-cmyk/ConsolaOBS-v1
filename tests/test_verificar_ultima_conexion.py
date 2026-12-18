"""Al abrir el programa se verifica la última PC y se completa la Carpeta OBS
solo si falta (sin pisar la que ya está)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from consola_obs import estado as E
from consola_obs import red as mod_red
from consola_obs.audio import rutas_obs
from consola_obs.sync import motor

CFG = {"ip_remota": "192.168.100.8", "puerto": 4456, "api_key": "k"}


class ClienteFalso:
    ping_falla = None      # excepción a lanzar, o None
    root = "/home/pc/Downloads/ConsolaOBS/assets"
    pings = 0

    def __init__(self, ip, puerto, key, timeout=15):
        self.ip = ip

    def ping(self):
        type(self).pings += 1
        if type(self).ping_falla:
            raise type(self).ping_falla
        return True

    def info(self):
        return {"root": type(self).root}


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    ClienteFalso.ping_falla, ClienteFalso.pings = None, 0
    monkeypatch.setattr(motor, "Cliente", ClienteFalso)
    monkeypatch.setattr(motor.cfg_sync, "obtener_api_key", lambda c=None: "k")
    monkeypatch.setattr(mod_red, "obtener_todas_ips_locales", lambda: ["192.168.100.5"])
    monkeypatch.setattr(E, "conectado", True)
    estado = {"base": ""}
    monkeypatch.setattr(rutas_obs, "base_obs", lambda: estado["base"])

    def adoptar(ctx, log=None):
        estado["base"] = ctx["raiz_remota"]
        return True
    monkeypatch.setattr(motor, "adoptar_base_de_ctx", adoptar)
    return estado


def correr(**kw):
    return motor.verificar_ultima_conexion(config=CFG, dormir=lambda s: None, **kw)


def test_sin_ip_guardada_no_hace_nada():
    r = motor.verificar_ultima_conexion(config={"ip_remota": ""}, dormir=lambda s: None)
    assert r["estado"] == "sin_config" and ClienteFalso.pings == 0


def test_ip_propia_se_ignora(monkeypatch):
    monkeypatch.setattr(mod_red, "obtener_todas_ips_locales", lambda: ["192.168.100.8"])
    assert correr()["estado"] == "sin_config"


def test_en_linea_y_completa_la_carpeta_si_falta(entorno):
    r = correr()
    assert r["estado"] == "en_linea"
    assert r["base"] == "/home/pc/Downloads/ConsolaOBS/assets"


def test_no_pisa_una_carpeta_ya_cargada(entorno):
    entorno["base"] = "/otra/ruta/assets"
    r = correr()
    assert r["estado"] == "en_linea" and r["base"] == "/otra/ruta/assets"


def test_sin_respuesta_reintenta_y_se_rinde():
    ClienteFalso.ping_falla = motor.ErrorSync("timeout")
    r = correr()
    assert r["estado"] == "sin_respuesta"
    assert ClienteFalso.pings == len(motor.ESPERAS_ARRANQUE_SEG)


def test_clave_rechazada_corta_sin_reintentar():
    ClienteFalso.ping_falla = motor.ErrorSync("HTTP 401 en GET /ping: x")
    r = correr()
    assert r["estado"] == "clave_invalida" and ClienteFalso.pings == 1


def test_espera_a_que_conecte_el_obs_para_adoptar(monkeypatch, entorno):
    monkeypatch.setattr(E, "conectado", False)
    esperas = []
    r = motor.verificar_ultima_conexion(config=CFG, dormir=esperas.append)
    assert r["estado"] == "en_linea" and r["base"] == ""
    assert len(esperas) == len(motor.ESPERAS_ARRANQUE_SEG)   # siguió esperando


def test_avisa_a_la_ui_en_cada_intento():
    ClienteFalso.ping_falla = motor.ErrorSync("timeout")
    vistos = []
    correr(al_estado=vistos.append)
    assert len(vistos) == len(motor.ESPERAS_ARRANQUE_SEG)
    assert all(v["estado"] == "sin_respuesta" for v in vistos)
