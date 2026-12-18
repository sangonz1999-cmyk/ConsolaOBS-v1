"""La Carpeta OBS tiene que detectarse al VINCULAR (no solo al sincronizar)
y, si faltara, volver a pedirse en segundo plano a la otra PC."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from consola_obs.audio import rutas_obs
from consola_obs.sync import motor


def test_adopta_la_raiz_del_ctx(monkeypatch):
    llamadas = []

    def falso_adoptar(raiz, archivos_remotos=None, ruta_real_obs=None):
        llamadas.append((raiz, archivos_remotos))
        return True
    monkeypatch.setattr(rutas_obs, "adoptar_base_desde_sync", falso_adoptar)
    logs = []
    ctx = {"raiz_remota": "/home/pc/Downloads/ConsolaOBS/assets",
           "archivos_remotos": ["Sondidos_pad/a.mp3"]}
    assert motor.adoptar_base_de_ctx(ctx, log=logs.append) is True
    assert llamadas == [("/home/pc/Downloads/ConsolaOBS/assets", ["Sondidos_pad/a.mp3"])]
    assert any("detectada sola" in l for l in logs)


def test_sin_root_avisa_en_el_log(monkeypatch):
    monkeypatch.setattr(rutas_obs, "adoptar_base_desde_sync",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debe llamarse")))
    logs = []
    assert motor.adoptar_base_de_ctx({"raiz_remota": ""}, log=logs.append) is False
    assert any("no informó" in l for l in logs)


def test_rechazo_avisa_si_no_hay_base(monkeypatch):
    monkeypatch.setattr(rutas_obs, "adoptar_base_desde_sync", lambda *a, **k: False)
    monkeypatch.setattr(rutas_obs, "base_obs", lambda: "")
    logs = []
    assert motor.adoptar_base_de_ctx({"raiz_remota": "/x/assets"}, log=logs.append) is False
    assert any("NO se adoptó" in l for l in logs)


def test_segundo_plano_no_se_repite_antes_de_30s(monkeypatch):
    import threading
    monkeypatch.setitem(motor._ultimo_intento_base, "t", 0.0)
    monkeypatch.setitem(motor._ultimo_intento_base, "corriendo", False)
    lanzados = []

    class HiloFalso:
        def __init__(self, target=None, daemon=None):
            lanzados.append(target)

        def start(self):
            pass
    monkeypatch.setattr(threading, "Thread", HiloFalso)
    assert motor.adoptar_base_en_segundo_plano() is True
    motor._ultimo_intento_base["corriendo"] = False  # simula que el hilo terminó
    assert motor.adoptar_base_en_segundo_plano() is False  # dentro de los 30 s
    assert len(lanzados) == 1


def test_segundo_plano_pregunta_info_y_adopta(monkeypatch):
    monkeypatch.setitem(motor._ultimo_intento_base, "t", 0.0)
    monkeypatch.setitem(motor._ultimo_intento_base, "corriendo", False)
    visto = {}

    class ClienteFalso:
        def __init__(self, ip, puerto, key, timeout=15):
            visto["ip"], visto["timeout"] = ip, timeout

        def info(self):
            return {"root": "/home/pc/assets", "archivos": 3}
    monkeypatch.setattr(motor, "Cliente", ClienteFalso)
    monkeypatch.setattr(motor, "adoptar_base_de_ctx",
                        lambda ctx, log=None: visto.setdefault("ctx", ctx))
    import threading as _t
    monkeypatch.setattr(_t, "Thread",
                        lambda target=None, daemon=None: type("H", (), {"start": lambda self: target()})())
    cfg = {"ip_remota": "192.168.100.8", "puerto": 4456, "api_key": "k"}
    monkeypatch.setattr(motor.cfg_sync, "obtener_api_key", lambda c=None: "k")
    assert motor.adoptar_base_en_segundo_plano(config=cfg) is True
    assert visto["ip"] == "192.168.100.8" and visto["timeout"] == 3
    assert visto["ctx"]["raiz_remota"] == "/home/pc/assets"
