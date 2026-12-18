"""El botón de mute (altavoz) tiene que llegar a OBS.

Causa del bug: el código llamaba a `set_input_muted`, un método que NO existe
en obsws-python (se llama `set_input_mute`). El error se tragaba en el servicio
de pedidos, la tarjeta se "resincronizaba" con OBS (que seguía igual) y el botón
parecía no hacer nada. El auricular (monitoreo) funcionaba porque su método sí
existe.

Estas pruebas usan un OBS falso fabricado a partir del ReqClient REAL
(create_autospec): igual que el verdadero, lanza AttributeError si se le pide un
método que no existe. Correr con:  python -m pytest -q tests
"""
import glob
import os
import re
import sys
from unittest import mock

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import obsws_python as obs  # noqa: E402

from consola_obs import estado as E  # noqa: E402
from consola_obs.obs import cliente as mod_obs_cliente  # noqa: E402
from consola_obs.ui import tarjeta_fuente as TF  # noqa: E402

MIC = "Mic"
MONITOR_VERDE = "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT"
MONITOR_NADA = "OBS_MONITORING_TYPE_NONE"


# ------------------------------------------------------------ auditoría estática
def test_todas_las_llamadas_a_obs_existen_en_el_sdk():
    """Cualquier E.cliente_obs.<metodo>( del programa tiene que existir en el
    ReqClient real (o ser un método propio del envoltorio). Así un nombre
    inventado falla acá y no recién con OBS abierto, en silencio."""
    del_sdk = {n for n in dir(obs.ReqClient) if not n.startswith("_")}
    propios = {n for n in dir(mod_obs_cliente._ClienteOBSSincronizado)
               if not n.startswith("_")}
    validos = del_sdk | propios
    usados = {}
    for ruta in glob.glob(os.path.join(RAIZ, "consola_obs", "**", "*.py"), recursive=True):
        with open(ruta, encoding="utf-8") as f:
            texto = f.read()
        for m in re.finditer(r"cliente_obs\.([A-Za-z_]\w*)\(", texto):
            usados.setdefault(m.group(1), set()).add(os.path.relpath(ruta, RAIZ))
    inexistentes = {k: sorted(v) for k, v in usados.items() if k not in validos}
    assert not inexistentes, "Métodos que OBS (obsws-python) no tiene: %s" % inexistentes
    assert usados, "la auditoría no encontró ninguna llamada: revisar la expresión"


# ------------------------------------------------------------ comportamiento
@pytest.fixture
def mundo(monkeypatch):
    """Una fuente 'Mic' en la UI y un OBS falso (sobre el ReqClient real, pasando
    por el envoltorio real). El servicio de pedidos corre en el mismo hilo."""
    real = mock.create_autospec(obs.ReqClient, instance=True)
    E.cliente_obs = mod_obs_cliente._ClienteOBSSincronizado(real)
    E.conectado = True
    E.fuentes = {MIC: {"muted": False, "tipo_monitor": MONITOR_NADA}}

    eventos = {"modelo": [], "resync": [], "fallos": []}
    monkeypatch.setattr(TF.mod_obs_eventos, "nota_cambio_local", lambda n: None)
    monkeypatch.setattr(TF.mod_obs_eventos, "resincronizar_estado_audio_en_hilo",
                        lambda n=None: eventos["resync"].append(n))
    monkeypatch.setattr(TF.mod_modelo.mezclador, "actualizar",
                        lambda nombre, **kw: eventos["modelo"].append((nombre, kw)))

    def encolar(funcion, clave=None, al_terminar=None, al_fallar=None):
        try:
            r = funcion()
        except Exception as e:
            eventos["fallos"].append(e)
            if al_fallar:
                al_fallar(e)
        else:
            if al_terminar:
                al_terminar(r)
    monkeypatch.setattr(TF.mod_servicio.servicio, "encolar", encolar)
    yield real, eventos
    E.conectado = False
    E.fuentes = {}
    E.cliente_obs = None


class TestBotonMute:
    def test_mutear_llega_a_obs(self, mundo):
        real, eventos = mundo
        TF.cambiar_mute(MIC)
        real.set_input_mute.assert_called_once_with(MIC, True)
        assert eventos["fallos"] == []
        assert eventos["resync"] == []          # nada falló: no hay que "corregir" la UI

    def test_desmutear_llega_a_obs(self, mundo):
        real, eventos = mundo
        E.fuentes[MIC]["muted"] = True
        TF.cambiar_mute(MIC)
        real.set_input_mute.assert_called_once_with(MIC, False)
        assert eventos["fallos"] == []

    def test_la_tarjeta_se_pinta_con_el_estado_deseado(self, mundo):
        _, eventos = mundo
        TF.cambiar_mute(MIC)
        nombre, kw = eventos["modelo"][0]
        assert nombre == MIC and kw["muted"] is True and kw["origen"] == "local"

    def test_si_obs_rechaza_se_vuelve_a_leer_el_estado_real(self, mundo):
        real, eventos = mundo
        real.set_input_mute.side_effect = RuntimeError("OBS no contesta")
        TF.cambiar_mute(MIC)
        assert eventos["resync"] == [MIC]       # comportamiento previo, intacto

    def test_sin_conexion_no_hace_nada(self, mundo):
        real, _ = mundo
        E.conectado = False
        TF.cambiar_mute(MIC)
        real.set_input_mute.assert_not_called()


class TestAuricularNoCambia:
    """Lo que ya funcionaba tiene que seguir igual."""

    def test_activar_monitoreo(self, mundo):
        real, eventos = mundo
        TF.cambiar_monitor(MIC)
        real.set_input_audio_monitor_type.assert_called_once_with(MIC, MONITOR_VERDE)
        assert eventos["fallos"] == []

    def test_apagar_monitoreo(self, mundo):
        real, _ = mundo
        E.fuentes[MIC]["tipo_monitor"] = MONITOR_VERDE
        TF.cambiar_monitor(MIC)
        real.set_input_audio_monitor_type.assert_called_once_with(MIC, MONITOR_NADA)


class TestOcultarYMostrar:
    """Ocultar una fuente la mutea de verdad en OBS; mostrarla restaura el mute
    que tenía. Usaban el mismo nombre inexistente (fallaban sólo con un print)."""

    def test_ocultar_mutea_y_apaga_monitor_en_obs(self, mundo):
        real, _ = mundo
        TF._aplicar_ocultar_en_obs(MIC)
        real.set_input_mute.assert_called_once_with(MIC, True)
        real.set_input_audio_monitor_type.assert_called_once_with(MIC, MONITOR_NADA)

    def test_mostrar_restaura_el_mute_previo(self, mundo, monkeypatch):
        real, _ = mundo
        monkeypatch.setattr(E, "ventana", mock.Mock(), raising=False)
        TF._aplicar_mostrar_en_obs(MIC, False, MONITOR_VERDE)
        real.set_input_mute.assert_called_once_with(MIC, False)
        real.set_input_audio_monitor_type.assert_called_once_with(MIC, MONITOR_VERDE)
