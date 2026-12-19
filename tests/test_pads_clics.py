"""Clics sobre los pads: qué hace cada clic según el estado del sonido.

Casos que se vieron en uso real:
  1) varios clics seguidos sobre el mismo pad "se marean" (arranque + fundido a
     la vez) y los siguientes clics no hacen nada;
  2) se espera a que el sonido termine, se vuelve a tocar el mismo pad y en vez
     de sonar baja el volumen (se lo tomaba por un 2.º clic de "fundido");
  3) un fundido que falla dejaba el pad bloqueado hasta 8 s.

Sin OBS ni ventana: el reloj, los hilos y OBS son falsos.
Correr con:  python -m pytest -q tests
"""
import os
import sys
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import obsws_python as obs  # noqa: E402

from consola_obs import estado as E  # noqa: E402
from consola_obs import constantes as C  # noqa: E402
from consola_obs.audio import reproduccion as R  # noqa: E402

PAD = 3
OTRO_PAD = 5
RUTA = "/musica/efecto.mp3"
DETENIDO = "OBS_MEDIA_STATE_ENDED"


class Reloj:
    def __init__(self, t=1000.0):
        self.t = t

    def time(self):
        return self.t

    def sleep(self, seg):
        self.t += seg


@pytest.fixture
def reloj(monkeypatch):
    r = Reloj()
    monkeypatch.setattr(R, "time", SimpleNamespace(time=r.time, sleep=r.sleep))
    return r


@pytest.fixture
def mundo(monkeypatch, reloj):
    """Sesión limpia + acciones registradas (arranques y fundidos)."""
    viejo = dict(E._sesion_reproduccion)
    E._sesion_reproduccion.clear()
    E._sesion_reproduccion.update({"indice": None, "token": 0, "inicio": 0.0,
                                   "deteniendo": False, "duracion": None})
    E.config_soundboard = {str(PAD): {"archivo": RUTA}, str(OTRO_PAD): {"archivo": RUTA}}
    acciones = []

    def iniciar(indice):
        acciones.append(("iniciar", indice))
        s = E._sesion_reproduccion
        s["token"] += 1
        s["indice"] = indice
        s["inicio"] = reloj.t
        s["deteniendo"] = False
        s.pop("deteniendo_desde", None)
        s["ultimo_estado_obs"] = None
    monkeypatch.setattr(R, "_iniciar_reproduccion", iniciar)

    class HiloFalso:
        def __init__(self, target=None, args=(), daemon=None, **kw):
            self.target, self.args = target, args

        def start(self):
            acciones.append(("fundido", self.args[0]))
    monkeypatch.setattr(R.threading, "Thread", HiloFalso)
    yield acciones
    E._sesion_reproduccion.clear()
    E._sesion_reproduccion.update(viejo)


def _sonando(reloj, duracion=5.0, hace=0.0, estado_obs=None):
    """Deja el pad PAD 'sonando desde hace X segundos'."""
    s = E._sesion_reproduccion
    s.update({"indice": PAD, "token": 7, "inicio": reloj.t - hace, "duracion": duracion,
              "deteniendo": False, "ultimo_estado_obs": estado_obs})
    s.pop("deteniendo_desde", None)


# ---------------------------------------------------------------- lo que ya andaba
class TestComportamientoQueNoCambia:
    def test_pad_inactivo_arranca(self, mundo):
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]

    def test_pad_vacio_no_hace_nada(self, mundo):
        E.config_soundboard[str(PAD)] = {}
        R.reproducir_sonido(PAD)
        assert mundo == []

    def test_otro_pad_arranca_aunque_este_sonando_uno(self, mundo, reloj):
        _sonando(reloj, hace=1.0)
        R.reproducir_sonido(OTRO_PAD)
        assert mundo == [("iniciar", OTRO_PAD)]

    def test_segundo_clic_con_el_sonido_en_marcha_hace_fundido(self, mundo, reloj):
        _sonando(reloj, duracion=5.0, hace=1.0)
        R.reproducir_sonido(PAD)
        assert mundo == [("fundido", PAD)]
        assert E._sesion_reproduccion["deteniendo"] is True

    def test_clics_durante_el_fundido_se_ignoran(self, mundo, reloj):
        _sonando(reloj, duracion=5.0, hace=1.0)
        R.reproducir_sonido(PAD)
        reloj.sleep(0.5)
        R.reproducir_sonido(PAD)
        R.reproducir_sonido(PAD)
        assert mundo == [("fundido", PAD)]          # un solo fundido, nada más

    def test_si_obs_dice_que_termino_el_clic_vuelve_a_sonar(self, mundo, reloj):
        _sonando(reloj, duracion=5.0, hace=1.0, estado_obs=DETENIDO)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]

    def test_fundido_colgado_mas_de_8s_se_descarta(self, mundo, reloj):
        _sonando(reloj, duracion=30.0, hace=10.0)
        E._sesion_reproduccion["deteniendo"] = True
        E._sesion_reproduccion["deteniendo_desde"] = reloj.t - (R._TOPE_DETENIENDO_SEG + 1)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]


# ---------------------------------------------------------------- los bugs
class TestVariosClicsSeguidos:
    def test_segundo_clic_apenas_arranca_no_dispara_un_fundido(self, mundo, reloj):
        """Arranque + fundido casi al mismo tiempo = el 'mareo'."""
        R.reproducir_sonido(PAD)                  # arranca
        reloj.sleep(0.15)
        R.reproducir_sonido(PAD)                  # rebote del dedo
        assert mundo == [("iniciar", PAD)]
        assert E._sesion_reproduccion["deteniendo"] is False

    def test_ráfaga_de_clics_no_apila_nada(self, mundo, reloj):
        R.reproducir_sonido(PAD)
        for _ in range(6):
            reloj.sleep(0.05)
            R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]

    def test_pasado_el_tiempo_de_espera_el_clic_sí_hace_fundido(self, mundo, reloj):
        E._sesion_reproduccion["duracion"] = 5.0
        R.reproducir_sonido(PAD)
        E._sesion_reproduccion["duracion"] = 5.0
        reloj.sleep(R.ANTIREBOTE_FUNDIDO_SEG + 0.05)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD), ("fundido", PAD)]

    def test_efecto_corto_se_puede_repetir_rapido(self, mundo, reloj):
        """El tiempo de espera NO frena a un efecto que ya terminó: un 'ding' de
        0,2 s se puede tocar tantas veces como se quiera."""
        R.reproducir_sonido(PAD)
        E._sesion_reproduccion["duracion"] = 0.2
        reloj.sleep(0.2 + R.MARGEN_FIN_POR_RELOJ_SEG + 0.01)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD), ("iniciar", PAD)]


class TestVolverATocarDespuesDeQueTermino:
    def test_terminó_por_reloj_aunque_obs_no_lo_haya_dicho(self, mundo, reloj):
        """OBS puede informar 'sin estado' (fuente vaciada, escena no permitida,
        evento perdido): el pad quedaba 'activo' y el clic bajaba el volumen de un
        sonido que ya no existía."""
        _sonando(reloj, duracion=4.0, hace=4.0 + R.MARGEN_FIN_POR_RELOJ_SEG + 0.5,
                 estado_obs="OBS_MEDIA_STATE_NONE")
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]

    def test_sin_estado_de_obs_todavia(self, mundo, reloj):
        _sonando(reloj, duracion=2.0, hace=10.0, estado_obs=None)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]

    def test_si_todavia_suena_sigue_siendo_fundido(self, mundo, reloj):
        _sonando(reloj, duracion=4.0, hace=3.0, estado_obs="OBS_MEDIA_STATE_PLAYING")
        R.reproducir_sonido(PAD)
        assert mundo == [("fundido", PAD)]

    def test_duracion_desconocida_se_comporta_como_antes(self, mundo, reloj):
        _sonando(reloj, duracion=None, hace=60.0, estado_obs="OBS_MEDIA_STATE_PLAYING")
        R.reproducir_sonido(PAD)
        assert mundo == [("fundido", PAD)]

    def test_justo_en_el_final_arranca_de_nuevo(self, mundo, reloj):
        _sonando(reloj, duracion=4.0, hace=4.0 + R.MARGEN_FIN_POR_RELOJ_SEG + 0.01)
        R.reproducir_sonido(PAD)
        assert mundo == [("iniciar", PAD)]


class TestDecision:
    """La decisión pura (sin hilos ni OBS)."""

    def base(self, **kw):
        s = {"indice": PAD, "inicio": 100.0, "duracion": 5.0, "deteniendo": False,
             "ultimo_estado_obs": None}
        s.update(kw)
        return s

    def test_tabla(self):
        d = R.decidir_clic_pad
        assert d({"indice": None}, PAD, 100.0) == "iniciar"
        assert d(self.base(indice=OTRO_PAD), PAD, 101.0) == "iniciar"
        assert d(self.base(), PAD, 100.1) == "ignorar"
        assert d(self.base(), PAD, 101.0) == "fundido"
        assert d(self.base(), PAD, 110.0) == "iniciar"
        assert d(self.base(deteniendo=True, deteniendo_desde=101.0), PAD, 102.0) == "ignorar"
        assert d(self.base(deteniendo=True, deteniendo_desde=101.0), PAD, 120.0) == "iniciar"
        assert d(self.base(ultimo_estado_obs=DETENIDO), PAD, 100.05) == "iniciar"


# ---------------------------------------------------------------- sin mezclar
@pytest.fixture
def obs_falso(monkeypatch, reloj):
    real = mock.create_autospec(obs.ReqClient, instance=True)
    E.cliente_obs = real
    E.conectado = True
    E.escuchar_en_pc = False
    E.nivelar_efectos = False
    monkeypatch.setattr(R.mod_nivelacion, "ganancia_db_para", lambda r: 0.0)
    monkeypatch.setattr(R.mod_configuracion, "guardar_config_soundboard", lambda: None)
    monkeypatch.setattr(R, "_asegurar_filtro_nivel", lambda db: None)
    monkeypatch.setattr(R.mod_rutas_obs, "ruta_para_enviar", lambda n, r: (r, False))
    monkeypatch.setattr(R.mod_rutas_obs, "reintentar_si_no_arranca", lambda *a, **k: None)
    monkeypatch.setattr(R, "_db_total_pad", lambda i, n: 0.0)
    from consola_obs.obs import cliente as mod_obs_cliente
    monkeypatch.setattr(mod_obs_cliente, "programa_actual_permitido", lambda: True)
    monkeypatch.setattr(mod_obs_cliente, "asegurar_interna_en_escena_actual",
                        lambda *a, **k: None)
    yield real
    E.conectado = False
    E.cliente_obs = None


class TestArranqueNoPisaUnFundidoPedido:
    def _sesion(self, deteniendo):
        E._sesion_reproduccion.update({"indice": PAD, "token": 9, "deteniendo": deteniendo})

    def test_control_sin_fundido_dispara_el_sonido(self, mundo, obs_falso):
        self._sesion(False)
        R._cargar_y_disparar(PAD, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART", 9)
        obs_falso.trigger_media_input_action.assert_called_once()

    def test_si_ya_se_pidio_parar_no_se_dispara_ni_se_toca_el_volumen(self, mundo, obs_falso):
        """Antes: el arranque seguía y se pisaba con el fundido (volumen que
        salta, sonido que empieza mientras se apaga)."""
        self._sesion(True)
        R._cargar_y_disparar(PAD, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART", 9)
        obs_falso.trigger_media_input_action.assert_not_called()
        obs_falso.set_input_volume.assert_not_called()
        obs_falso.set_input_settings.assert_not_called()


# ---------------------------------------------------------------- red de seguridad
class TestFundidoQueFalla:
    def test_si_el_fundido_revienta_el_pad_se_apaga_y_no_queda_bloqueado(
            self, mundo, reloj, monkeypatch):
        emitidos = []
        monkeypatch.setattr(R.avisos, "emitir", lambda *a: emitidos.append(a))
        monkeypatch.setattr(R, "_en_ui", lambda f: f())

        def revienta(*a, **k):
            raise RuntimeError("OBS se cayó a mitad del fundido")
        monkeypatch.setattr(R, "_fundido_y_detener_cuerpo", revienta)
        E._sesion_reproduccion.update({"indice": PAD, "token": 4, "deteniendo": True})
        R._fundido_y_detener(PAD, 4)                 # no propaga
        assert ("pad_terminado", PAD, 4) in emitidos
        assert R._fade_obs["listo"].is_set()
        assert R._fade_obs["activo"] is False

    def test_el_motivo_queda_en_el_registro(self, mundo, monkeypatch, capsys):
        monkeypatch.setattr(R.avisos, "emitir", lambda *a: None)
        monkeypatch.setattr(R, "_en_ui", lambda f: f())
        monkeypatch.setattr(R, "_fundido_y_detener_cuerpo",
                            lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
        R._fundido_y_detener(PAD, 1)
        salida = capsys.readouterr().out
        assert "ValueError" in salida and "boom" in salida
