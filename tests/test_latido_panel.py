"""Latido Consola -> panel (POST /heartbeat) y panel rediseñado.

Sin red real salvo un servidor en loopback: la Consola se simula con funciones
falsas y el tiempo con un reloj falso. Correr con:  py -m pytest tests
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import sync_server_mini as M  # noqa: E402
from consola_obs.sync import latido as L  # noqa: E402


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avanzar(self, seg):
        self.t += seg


@pytest.fixture(autouse=True)
def sin_archivos_reales(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "RUTA_PEER", str(tmp_path / "sync.peer"))
    monkeypatch.setattr(M, "RUTA_KEY", str(tmp_path / "sync.key"))
    monkeypatch.setattr(M, "RUTA_LOG", str(tmp_path / "sync_server.log"))
    monkeypatch.setattr(M, "ip_lan", lambda: "192.168.0.10")


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture
def estado(reloj):
    return M.Estado("/assets", 4456, "CLAVE", reloj=reloj)


def sin_http(*a, **k):
    raise AssertionError("no debía hacer GET /ping con el latido vigente")


def http_falla(exc):
    def _h(ip, puerto, ruta, key, timeout):
        raise exc
    return _h


def http_ok(ip, puerto, ruta, key, timeout):
    return 200, b'{"ok": true}'


def http_401(ip, puerto, ruta, key, timeout):
    return 401, b""


# ------------------------------------------------------------ mini: estado
class TestLatidoEnElPanel:
    def test_un_latido_vincula_y_muestra_obs_conectado(self, estado):
        r = estado.registrar_latido("192.168.0.20", {"obs": True, "obs_host": "127.0.0.1",
                                                      "host": "SONIDO", "port": 4456})
        assert r == {"ok": True, "comprobar": False}
        s = estado.instantanea()
        assert s["vinculo"] == "ok" and s["peer"] == "192.168.0.20"
        assert s["latido"]["fresco"] is True and s["latido"]["consola"] == "SONIDO"
        assert s["obs"] == {"conectado": True, "host": "127.0.0.1"}

    def test_obs_desconectado_se_informa(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": False, "port": 4456})
        s = estado.instantanea()
        assert s["vinculo"] == "ok" and s["obs"]["conectado"] is False

    def test_obs_solo_vale_si_es_true_estricto(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": "true", "port": 4456})
        assert estado.instantanea()["obs"]["conectado"] is False

    def test_recuerda_la_consola_en_sync_peer(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4500})
        assert M.cargar_peer() == ("192.168.0.20", 4500)

    def test_curar_cambio_de_ip(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        estado.registrar_latido("192.168.0.77", {"obs": True, "port": 4456})
        assert estado.instantanea()["peer"] == "192.168.0.77"
        assert M.cargar_peer() == ("192.168.0.77", 4456)

    def test_ipv4_mapeada_se_normaliza(self, estado):
        estado.registrar_latido("::ffff:192.168.0.20", {"port": 4456})
        assert estado.instantanea()["peer"] == "192.168.0.20"

    def test_con_latido_vigente_no_se_hace_ping(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        assert estado.verificar_peer(sin_http) is True
        assert estado.vinculo() == "ok"

    def test_sin_latido_sin_ping_entrante_el_error_no_dice_puerto_cerrado(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        reloj.avanzar(M.HB_VIGENTE_SEG + 1)
        assert estado.verificar_peer(http_falla(ConnectionRefusedError())) is False
        s = estado.instantanea()
        assert s["vinculo"] == "sin_respuesta"
        assert "dejó de avisar" in s["peer_error"] and "rechazó" not in s["peer_error"]
        assert s["latido"]["fresco"] is False and s["obs"]["conectado"] is None

    def test_sin_latido_pero_contesta_el_ping_sigue_en_linea(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        reloj.avanzar(M.HB_VIGENTE_SEG + 1)
        assert estado.verificar_peer(http_ok) is True
        s = estado.instantanea()
        assert s["vinculo"] == "ok" and s["obs"]["conectado"] is None and s["latido"]["visto"]

    def test_clave_rechazada_conserva_su_mensaje(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        reloj.avanzar(M.HB_VIGENTE_SEG + 1)
        estado.verificar_peer(http_401)
        assert "clave no coincide" in estado.instantanea()["peer_error"]

    def test_retoma_el_verde_cuando_vuelve_el_latido(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        reloj.avanzar(M.HB_VIGENTE_SEG + 1)
        estado.verificar_peer(http_falla(ConnectionRefusedError()))
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456})
        s = estado.instantanea()
        assert s["vinculo"] == "ok" and s["obs"]["conectado"] is True

    def test_recordada_sin_latido_sigue_neutra(self, estado):
        M.guardar_peer("192.168.0.20", 4456)
        estado.cargar_peer_guardado()
        assert estado.vinculo() == "guardada"

    def test_datos_hostiles_no_rompen(self, estado):
        for malo in (None, [], "x", {"port": "abc", "host": "a\x00\x1b[31m" + "z" * 500,
                                    "archivos": {"estado": "inventado"}}):
            r = estado.registrar_latido("192.168.0.20", malo)
            assert r["ok"] is True
        s = estado.instantanea()
        assert len(s["latido"]["consola"]) <= 60 and "\x00" not in s["latido"]["consola"]
        assert s["peer_port"] == 4456 and json.dumps(s)


class TestArchivosDelLatido:
    def test_resumen_de_la_consola_llega_al_panel(self, estado):
        estado.registrar_latido("192.168.0.20", {"obs": True, "port": 4456, "archivos": {
            "estado": "diferencias", "subir": 3, "bajar": 190, "borrar": 2,
            "detalle": "3 por copiar a esa PC"}})
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "diferencias"
        assert (a["faltan_aqui"], a["faltan_alla"], a["diferentes"]) == (3, 190, 2)
        assert a["detalle"] == "3 por copiar a esa PC" and a["hace_seg"] == 0

    def test_al_dia(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"port": 4456, "archivos": {"estado": "ok"}})
        reloj.avanzar(30)
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "ok" and a["hace_seg"] == 30

    def test_el_panel_pide_comprobar_y_se_le_avisa_una_vez(self, estado):
        estado.registrar_latido("192.168.0.20", {"port": 4456, "archivos": {"estado": "ok"}})
        assert estado.pedir_comprobacion() == (True, "")
        assert estado.instantanea()["archivos"]["estado"] == "comprobando"
        # el latido que ya venia en camino trae el estado viejo: no hay parpadeo a "al dia"
        r = estado.registrar_latido("192.168.0.20", {"port": 4456, "archivos": {"estado": "ok"}})
        assert r["comprobar"] is True
        assert estado.instantanea()["archivos"]["estado"] == "comprobando"
        r = estado.registrar_latido("192.168.0.20", {"port": 4456,
                                                      "archivos": {"estado": "comprobando"}})
        assert r["comprobar"] is False
        estado.registrar_latido("192.168.0.20", {"port": 4456, "archivos": {"estado": "ok"}})
        assert estado.instantanea()["archivos"]["estado"] == "ok"

    def test_un_comprobando_colgado_no_queda_para_siempre(self, estado, reloj):
        estado.registrar_latido("192.168.0.20", {"port": 4456,
                                                  "archivos": {"estado": "comprobando"}})
        reloj.avanzar(M.HB_COMPROBANDO_MAX_SEG + 1)
        assert estado.instantanea()["archivos"]["estado"] == "pendiente"

    def test_con_latido_el_panel_no_entra_al_puerto_de_la_consola(self, estado):
        estado.registrar_latido("192.168.0.20", {"port": 4456})
        assert estado.toca_comprobar() is False

    def test_sin_latido_la_comprobacion_vieja_sigue_funcionando(self, estado):
        estado.registrar_peer("192.168.0.20", 4456)
        assert estado.verificar_peer(http_ok) is True
        assert estado.toca_comprobar() is True
        assert estado.pedir_comprobacion() == (True, "")

    def test_sin_vincular_no_se_puede_comprobar(self, estado):
        assert estado.pedir_comprobacion() == (False, "Primero vinculá")


# ------------------------------------------------------------ mini: HTTP real
class TestHeartbeatHTTP:
    @pytest.fixture
    def servidor(self, estado):
        httpd = M.Servidor(("127.0.0.1", 0), M.crear_handler(estado))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % httpd.server_address[1]

        def llamar(metodo, ruta, cuerpo=None, clave="CLAVE"):
            h = {"X-API-Key": clave, "Content-Type": "application/json"}
            req = urllib.request.Request(base + ruta, method=metodo, headers=h,
                                         data=cuerpo if cuerpo is not None else None)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        yield llamar
        httpd.shutdown()
        httpd.server_close()

    def test_latido_autenticado(self, servidor, estado):
        cuerpo = json.dumps({"obs": True, "host": "SONIDO", "port": 4456}).encode()
        st, resp = servidor("POST", "/heartbeat", cuerpo)
        assert st == 200 and json.loads(resp) == {"ok": True, "comprobar": False}
        assert estado.instantanea()["obs"]["conectado"] is True

    def test_clave_incorrecta_no_vincula(self, servidor, estado):
        st, _ = servidor("POST", "/heartbeat", b'{"obs": true}', clave="OTRA")
        assert st == 401 and estado.instantanea()["vinculo"] == "no"

    def test_cuerpo_enorme_rechazado(self, servidor, estado):
        st, _ = servidor("POST", "/heartbeat", b"x" * (M.HB_MAX_BYTES + 1))
        assert st == 413 and estado.instantanea()["vinculo"] == "no"

    def test_json_roto_no_tumba_nada(self, servidor):
        st, _ = servidor("POST", "/heartbeat", b"{no es json")
        assert st == 200

    def test_get_heartbeat_no_existe(self, servidor):
        st, _ = servidor("GET", "/heartbeat")
        assert st == 404


# ------------------------------------------------------------ panel (HTML)
class TestPanelRediseñado:
    def test_cartel_grande_de_conexion_y_vincular_chico_abajo(self):
        h = M.PANEL_HTML
        assert "Conectado a OBS" in h and 'id="big"' in h
        # "Vincular" ya no es el boton grande: va en el pie, junto a Reiniciar
        assert h.index('id="chk"') < h.index('id="pair"') < h.index('id="rst"')
        assert 'class="mini" id="pair"' in h and 'class="main"' not in h

    def test_los_textos_de_red_van_con_textcontent(self):
        h = M.PANEL_HTML
        assert "innerHTML" in h          # solo para los puntos fijos de "Sincronizando"
        assert h.count("innerHTML") == 1

    @pytest.mark.skipif(not shutil.which("node"), reason="sin node")
    def test_javascript_valido(self, tmp_path):
        js = M.PANEL_HTML.split("<script>")[1].split("</script>")[0]
        f = tmp_path / "p.js"
        f.write_text("new Function(%s);" % json.dumps(js), encoding="utf-8")
        assert subprocess.run(["node", str(f)], capture_output=True).returncode == 0


# ------------------------------------------------------------ Consola: latido
class ClienteFalso:
    def __init__(self, respuestas):
        self.respuestas, self.enviados = list(respuestas), []

    def latido(self, cuerpo, timeout=4):
        self.enviados.append(cuerpo)
        r = self.respuestas.pop(0) if len(self.respuestas) > 1 else self.respuestas[0]
        if isinstance(r, Exception):
            raise r
        return r


def hacer(cli, obs=(True, "127.0.0.1"), plan=None, reloj=None, logs=None, **kw):
    cfg = {"ip_remota": "192.168.0.10", "puerto": 4456, "api_key": "K",
           "carpeta_local": "/x"}
    return L.Latido(cargar_cfg=lambda: dict(cfg), hacer_cliente=lambda i, p, k: cli,
                    leer_obs=lambda: obs, comprobar=lambda c: plan or {},
                    es_propia=lambda ip: False, reloj=reloj or Reloj(),
                    log=(logs.append if logs is not None else None), **kw)


def esperar_chequeo(lat):
    for _ in range(300):
        if not lat._chequeando:
            return
        threading.Event().wait(0.01)
    raise AssertionError("el chequeo no termino")


class TestLatidoConsola:
    def test_manda_el_estado_de_obs_y_el_puerto(self):
        cli = ClienteFalso([{"ok": True}])
        lat = hacer(cli, obs=(True, "10.0.0.5"))
        assert lat.paso() == "ok"
        c = cli.enviados[0]
        assert c["obs"] is True and c["obs_host"] == "10.0.0.5" and c["port"] == 4456
        assert c["host"] and c["archivos"]["estado"] == "pendiente"

    def test_obs_desconectado(self):
        cli = ClienteFalso([{"ok": True}])
        hacer(cli, obs=(False, "")).paso()
        assert cli.enviados[0]["obs"] is False

    def test_sin_ip_o_ip_propia_no_manda(self):
        cli = ClienteFalso([{"ok": True}])
        lat = hacer(cli)
        lat._cargar_cfg = lambda: {"ip_remota": ""}
        assert lat.paso() == "sin_config" and cli.enviados == []
        lat._cargar_cfg = lambda: {"ip_remota": "192.168.0.10"}
        lat._es_propia = lambda ip: True
        assert lat.paso() == "sin_config" and cli.enviados == []

    def test_estados_de_error_y_log_solo_al_cambiar(self):
        logs = []
        cli = ClienteFalso([motor_error("HTTP 401 en POST /heartbeat: x")])
        lat = hacer(cli, logs=logs)
        assert lat.paso() == "clave_invalida" and lat.paso() == "clave_invalida"
        assert len(logs) == 1 and "VINCULAR" in logs[0]
        cli.respuestas = [motor_error("HTTP 404 en POST /heartbeat: x")]
        assert lat.paso() == "panel_viejo" and "vieja" in logs[-1]
        cli.respuestas = [motor_error("No se pudo hablar con http://x")]
        assert lat.paso() == "sin_respuesta"

    def test_compara_archivos_al_conectar_y_manda_el_resumen(self):
        cli = ClienteFalso([{"ok": True}])
        plan = {"subir": ["a", "b"], "bajar": ["c"], "borrar_local": [], "borrar_remoto": ["d"]}
        lat = hacer(cli, plan=plan)
        lat.paso()
        esperar_chequeo(lat)
        lat.paso()
        a = cli.enviados[-1]["archivos"]
        assert (a["estado"], a["subir"], a["bajar"], a["borrar"]) == ("diferencias", 2, 1, 1)

    def test_al_dia(self):
        cli = ClienteFalso([{"ok": True}])
        lat = hacer(cli, plan={"subir": [], "bajar": [], "borrar_local": [], "borrar_remoto": []})
        lat.paso()
        esperar_chequeo(lat)
        lat.paso()
        assert cli.enviados[-1]["archivos"]["estado"] == "ok"

    def test_error_al_comparar_no_tumba_el_latido(self):
        cli = ClienteFalso([{"ok": True}])
        lat = hacer(cli)
        lat._comprobar = lambda cfg: (_ for _ in ()).throw(RuntimeError("sin red " + "x" * 400))
        assert lat.paso() == "ok"
        esperar_chequeo(lat)
        a = lat.archivos
        assert a["estado"] == "error" and len(a["detalle"]) <= 200

    def test_no_compara_durante_un_sync_y_lo_hace_al_terminar(self):
        cli = ClienteFalso([{"ok": True}])
        llamadas = []
        lat = hacer(cli)
        lat._comprobar = lambda c: llamadas.append(1) or {}
        lat.sync_en_curso(True)
        lat.paso()
        assert llamadas == [] and lat.archivos["estado"] == "pendiente"
        lat.sync_en_curso(False)
        lat.paso()
        esperar_chequeo(lat)
        assert llamadas == [1]

    def test_no_repite_la_comparacion_hasta_el_rechequeo(self):
        reloj = Reloj()
        cli = ClienteFalso([{"ok": True}])
        llamadas = []
        lat = hacer(cli, reloj=reloj)
        lat._comprobar = lambda c: llamadas.append(1) or {}
        lat.paso(); esperar_chequeo(lat)
        lat.paso(); lat.paso()
        assert llamadas == [1]
        reloj.avanzar(L.RECHEQUEO_SEG + 1)
        lat.paso(); esperar_chequeo(lat)
        assert llamadas == [1, 1]

    def test_el_panel_pide_y_se_compara_de_nuevo(self):
        reloj = Reloj()
        cli = ClienteFalso([{"ok": True}])
        llamadas = []
        lat = hacer(cli, reloj=reloj)
        lat._comprobar = lambda c: llamadas.append(1) or {}
        lat.paso(); esperar_chequeo(lat)
        cli.respuestas = [{"ok": True, "comprobar": True}]
        lat.paso(); esperar_chequeo(lat)
        assert llamadas == [1, 1]

    def test_resumen_de_plan_pura(self):
        assert L.resumen_de_plan({})["estado"] == "ok"
        r = L.resumen_de_plan({"subir": ["a"], "bajar": ["b", "c"]})
        assert r["estado"] == "diferencias" and "1 por copiar a esa PC" in r["detalle"]


def motor_error(msg):
    from consola_obs.sync import motor
    return motor.ErrorSync(msg)


# ------------------------------------------------------------ Consola <-> mini (real, loopback)
class TestExtremoAExtremo:
    def test_cliente_real_contra_el_mini_real(self, estado):
        from consola_obs.sync import motor
        httpd = M.Servidor(("127.0.0.1", 0), M.crear_handler(estado))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            puerto = httpd.server_address[1]
            cli = motor.Cliente("127.0.0.1", puerto, "CLAVE", timeout=4)
            lat = L.Latido(cargar_cfg=lambda: {"ip_remota": "127.0.0.1", "puerto": puerto},
                           hacer_cliente=lambda i, p, k: cli, leer_obs=lambda: (True, "h"),
                           comprobar=lambda c: {"subir": ["a"]}, es_propia=lambda ip: False)
            assert lat.paso() == "ok"
            esperar_chequeo(lat)
            lat.paso()
            s = estado.instantanea()
            assert s["vinculo"] == "ok" and s["obs"]["conectado"] is True
            assert s["archivos"]["estado"] == "diferencias" and s["archivos"]["faltan_aqui"] == 1
            malo = motor.Cliente("127.0.0.1", puerto, "OTRA", timeout=4)
            lat2 = L.Latido(cargar_cfg=lambda: {"ip_remota": "127.0.0.1", "puerto": puerto},
                            hacer_cliente=lambda i, p, k: malo, leer_obs=lambda: (True, ""),
                            es_propia=lambda ip: False)
            assert lat2.paso() == "clave_invalida"
        finally:
            httpd.shutdown()
            httpd.server_close()
