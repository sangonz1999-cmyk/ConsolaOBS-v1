"""Pruebas del servidor de sync mini: Estado (vinculo y archivos) y comparacion.

Sin red: la Consola se simula con funciones `http` y `listar_local` falsas, y el
tiempo con un reloj falso. Correr con:  py -m pytest tests

Si sync_server_mini.py no esta en la raiz del repo, ajustar RAIZ_MINI.
"""
import json
import os
import socket
import sys
import urllib.error

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAIZ_MINI = RAIZ
sys.path.insert(0, RAIZ_MINI)

import sync_server_mini as M  # noqa: E402


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def avanzar(self, seg):
        self.t += seg


@pytest.fixture
def reloj():
    return Reloj()


@pytest.fixture(autouse=True)
def sin_archivos_reales(tmp_path, monkeypatch):
    """sync.peer / sync.key / log van a una carpeta temporal."""
    monkeypatch.setattr(M, "RUTA_PEER", str(tmp_path / "sync.peer"))
    monkeypatch.setattr(M, "RUTA_KEY", str(tmp_path / "sync.key"))
    monkeypatch.setattr(M, "RUTA_LOG", str(tmp_path / "sync_server.log"))
    monkeypatch.setattr(M, "ip_lan", lambda: "192.168.0.10")


@pytest.fixture
def estado(reloj):
    return M.Estado("/assets", 4456, "CLAVE", reloj=reloj)


def f(nombre, sha="a", size=10, mtime=1000.0):
    return {"name": nombre, "size": size, "mtime": mtime, "sha256": sha}


def http_ok(cuerpo=b'{"ok": true}'):
    def _http(ip, puerto, ruta, key, timeout):
        return 200, cuerpo
    return _http


def http_status(codigo):
    def _http(ip, puerto, ruta, key, timeout):
        return codigo, b""
    return _http


def http_falla(exc):
    def _http(ip, puerto, ruta, key, timeout):
        raise exc
    return _http


def vincular(estado, ip="192.168.0.20", puerto=4456):
    estado.registrar_peer(ip, puerto)
    assert estado.verificar_peer(http_ok()) is True


# ------------------------------------------------------------ comparacion
class TestComparar:
    def test_iguales(self):
        a = M.indexar([f("Musica/a.mp3")])
        b = M.indexar([f("Musica/a.mp3")])
        assert M.comparar_listados(a, b) == {"faltan_aqui": [], "faltan_alla": [], "diferentes": []}

    def test_faltan_de_cada_lado(self):
        local = M.indexar([f("Musica/solo_aca.mp3"), f("Sondidos_pad/x.wav")])
        remoto = M.indexar([f("Sondidos_pad/x.wav"), f("Imagenes_pad/solo_alla.png")])
        r = M.comparar_listados(local, remoto)
        assert r["faltan_alla"] == ["Musica/solo_aca.mp3"]      # esta aca, falta en la Consola
        assert r["faltan_aqui"] == ["Imagenes_pad/solo_alla.png"]  # esta en la Consola, falta aca
        assert r["diferentes"] == []

    def test_distinto_contenido(self):
        local = M.indexar([f("Musica/a.mp3", sha="1", size=10, mtime=1000)])
        remoto = M.indexar([f("Musica/a.mp3", sha="2", size=11, mtime=5000)])
        assert M.comparar_listados(local, remoto)["diferentes"] == ["Musica/a.mp3"]

    def test_mtime_redondeado_no_cuenta(self):
        # misma regla que motor.comparar: hash distinto pero mismo tamano y mtime
        # a menos de TOL_MTIME_SEG => mismo contenido efectivo
        local = M.indexar([f("Musica/a.mp3", sha="1", size=10, mtime=1000.0)])
        remoto = M.indexar([f("Musica/a.mp3", sha="2", size=10, mtime=1001.5)])
        assert M.comparar_listados(local, remoto)["diferentes"] == []
        remoto = M.indexar([f("Musica/a.mp3", sha="2", size=10, mtime=1003.0)])
        assert M.comparar_listados(local, remoto)["diferentes"] == ["Musica/a.mp3"]

    def test_alcance_ignora_archivos_del_programa(self):
        lista = [f("Musica/a.mp3"), f("iconos/logo.ico"), f("LEEME.txt"), f("Imagenes_pad/i.png")]
        assert sorted(M.indexar(lista)) == ["Imagenes_pad/i.png", "Musica/a.mp3"]

    def test_indexar_tolera_basura(self):
        assert M.indexar([None, {}, {"name": "Musica/a"}, 5, f("Musica/ok.mp3")]) == {
            "Musica/ok.mp3": {"size": 10, "mtime": 1000.0, "sha256": "a"}}
        assert M.indexar(None) == {}

    def test_misma_regla_que_motor(self):
        """Paridad con motor.comparar (previo vacio). Se saltea si el paquete
        consola_obs no esta disponible en este entorno."""
        try:
            from consola_obs.sync import motor
        except Exception:
            pytest.skip("consola_obs no disponible")
        assert M.ALCANCE_SYNC == motor.ALCANCE_SYNC
        assert M.TOL_MTIME_SEG == motor.TOL_MTIME_SEG
        local = M.indexar([f("Musica/solo_aca.mp3"), f("Musica/igual.mp3", sha="1"),
                           f("Musica/dist.mp3", sha="1", size=1, mtime=1),
                           f("Musica/redondeo.mp3", sha="1", size=5, mtime=100.0)])
        remoto = M.indexar([f("Imagenes_pad/solo_alla.png"), f("Musica/igual.mp3", sha="1"),
                            f("Musica/dist.mp3", sha="2", size=2, mtime=999),
                            f("Musica/redondeo.mp3", sha="2", size=5, mtime=101.0)])
        mio = M.comparar_listados(local, remoto)
        plan = motor.comparar(local, remoto, {})
        assert mio["faltan_alla"] == [n for n in plan["subir"] if n not in dict(plan["conflictos"])]
        assert mio["faltan_aqui"] == plan["bajar"]
        assert mio["diferentes"] == [n for n, _g in plan["conflictos"]]


class TestDescribir:
    def test_ambos_lados(self):
        assert M.describir(3, 5, 0) == "faltan 3 acá, 5 allá"

    def test_un_solo_faltante(self):
        assert M.describir(0, 1, 0) == "falta 1 allá"

    def test_con_distintos(self):
        assert M.describir(0, 2, 1) == "faltan 2 allá, 1 distinto"
        assert M.describir(0, 0, 4) == "4 distintos"

    def test_nada(self):
        assert M.describir(0, 0, 0) == ""


# ------------------------------------------------------------ peer guardado
class TestPeerGuardado:
    def test_ida_y_vuelta(self):
        assert M.guardar_peer("192.168.0.20", 4456)
        assert M.cargar_peer() == ("192.168.0.20", 4456)

    def test_sin_archivo_no_hay_peer(self):
        assert M.cargar_peer() == ("", 0)

    @pytest.mark.parametrize("contenido", ["", "no es json", "[]", '{"ip": "1.2.3.4"}',
                                           '{"ip": "", "port": 4456}', '{"ip": "1.2.3.4", "port": 99999}'])
    def test_archivo_invalido_se_ignora(self, contenido):
        with open(M.RUTA_PEER, "w", encoding="utf-8") as fh:
            fh.write(contenido)
        assert M.cargar_peer() == ("", 0)

    def test_estado_lo_carga_al_arrancar(self, estado):
        M.guardar_peer("192.168.0.20", 4460)
        assert estado.cargar_peer_guardado() is True
        assert (estado.peer_ip, estado.peer_port) == ("192.168.0.20", 4460)
        assert estado.peer_ok is None            # todavia sin verificar


class TestPuertoDeMensaje:
    def test_port_y_puerto(self):
        assert M._puerto_de_mensaje({"port": 4470}, 4456) == 4470
        assert M._puerto_de_mensaje({"puerto": "4471"}, 4456) == 4471

    @pytest.mark.parametrize("datos", [{}, None, {"port": "x"}, {"port": 0}, {"port": 70000}])
    def test_cae_al_puerto_del_servidor(self, datos):
        assert M._puerto_de_mensaje(datos, 4456) == 4456


# ------------------------------------------------------------ vinculo
class TestVinculo:
    def test_sin_peer_no_esta_vinculado(self, estado):
        assert estado.vinculo() == "no"

    def test_la_ventana_arranca_cerrada(self, estado):
        assert estado.ventana_restante() == 0

    def test_esperando_con_cuenta_regresiva(self, estado, reloj):
        estado.abrir_ventana()
        assert estado.vinculo() == "esperando"
        assert estado.ventana_restante() == 120
        reloj.avanzar(30)
        assert estado.ventana_restante() == 90

    def test_la_ventana_vence_y_vuelve_a_no(self, estado, reloj):
        estado.abrir_ventana()
        reloj.avanzar(121)
        assert estado.ventana_restante() == 0
        assert estado.vinculo() == "no"

    def test_peer_sin_verificar_no_es_ok(self, estado):
        estado.registrar_peer("192.168.0.20", 4456)
        assert estado.vinculo() == "sin_respuesta"
        assert estado.instantanea()["verificando"] is True

    def test_ok_solo_si_responde_el_ping(self, estado):
        estado.registrar_peer("192.168.0.20", 4456)
        assert estado.verificar_peer(http_ok()) is True
        assert estado.vinculo() == "ok"
        assert estado.instantanea()["verificando"] is False

    def test_el_ping_lleva_ip_puerto_y_clave(self, estado):
        visto = {}

        def http(ip, puerto, ruta, key, timeout):
            visto.update(ip=ip, puerto=puerto, ruta=ruta, key=key)
            return 200, b"{}"
        estado.registrar_peer("192.168.0.20", 4461)
        estado.verificar_peer(http)
        assert visto == {"ip": "192.168.0.20", "puerto": 4461, "ruta": "/ping", "key": "CLAVE"}

    def test_error_de_conexion_es_sin_respuesta(self, estado):
        vincular(estado)
        assert estado.verificar_peer(http_falla(ConnectionRefusedError())) is False
        assert estado.vinculo() == "sin_respuesta"
        assert "192.168.0.20:4456" in estado.instantanea()["peer_error"]

    def test_timeout_sugiere_firewall_del_puerto(self, estado):
        vincular(estado, puerto=4456)
        estado.verificar_peer(http_falla(socket.timeout("timed out")))
        assert "firewall del puerto 4456" in estado.instantanea()["peer_error"]

    def test_url_error_con_conexion_rechazada(self, estado):
        vincular(estado)
        estado.verificar_peer(http_falla(urllib.error.URLError(ConnectionRefusedError())))
        assert "rechazó" in estado.instantanea()["peer_error"]

    def test_401_es_clave_distinta(self, estado):
        vincular(estado)
        estado.verificar_peer(http_status(401))
        assert estado.vinculo() == "sin_respuesta"
        assert "clave" in estado.instantanea()["peer_error"]

    def test_vuelve_a_ok_cuando_la_consola_reaparece(self, estado):
        vincular(estado)
        estado.verificar_peer(http_falla(OSError("x")))
        assert estado.vinculo() == "sin_respuesta"
        estado.verificar_peer(http_ok())
        assert estado.vinculo() == "ok"
        assert estado.instantanea()["peer_error"] == ""

    def test_ok_gana_a_la_ventana_abierta(self, estado):
        vincular(estado)
        estado.abrir_ventana()
        assert estado.vinculo() == "ok"

    def test_ventana_abierta_con_peer_caido_es_esperando(self, estado):
        vincular(estado)
        estado.verificar_peer(http_falla(OSError("x")))
        estado.abrir_ventana()
        assert estado.vinculo() == "esperando"

    def test_registrar_peer_cierra_la_ventana_y_persiste(self, estado):
        estado.abrir_ventana()
        estado.registrar_peer("192.168.0.20", 4456)
        assert estado.ventana_restante() == 0
        assert M.cargar_peer() == ("192.168.0.20", 4456)

    def test_peer_que_cambia_durante_la_verificacion_se_descarta(self, estado):
        estado.registrar_peer("192.168.0.20", 4456)

        def http(ip, puerto, ruta, key, timeout):
            estado.registrar_peer("192.168.0.99", 4456)   # otro PAIR en medio
            return 200, b"{}"
        estado.verificar_peer(http)
        assert estado.peer_ip == "192.168.0.99"
        assert estado.peer_ok is None


# ------------------------------------------------------------ _intentar_vinculo
class TestIntentarVinculo:
    def test_sin_clave(self, estado):
        assert M._intentar_vinculo(estado, {})[0] is False

    def test_ventana_cerrada_clave_nueva_se_rechaza(self, estado):
        ok, motivo = M._intentar_vinculo(estado, {"key": "OTRA"})
        assert ok is False and "Vincular" in motivo
        assert estado.key == "CLAVE"

    def test_ventana_abierta_adopta_la_clave_y_cierra(self, estado):
        estado.abrir_ventana()
        ok, _ = M._intentar_vinculo(estado, {"key": "OTRA"})
        assert ok is True
        assert estado.key == "OTRA"
        assert estado.ventana_restante() == 0

    def test_clave_vigente_se_acepta_con_la_ventana_cerrada(self, estado):
        assert M._intentar_vinculo(estado, {"key": "CLAVE"})[0] is True


# ------------------------------------------------------------ archivos
class TestComprobarArchivos:
    def consola(self, lista):
        return http_ok(json.dumps(lista).encode("utf-8"))

    def test_al_dia(self, estado):
        vincular(estado)
        lista = [f("Musica/a.mp3")]
        assert estado.comprobar_archivos(self.consola(lista), lambda raiz: lista) is True
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "ok" and a["detalle"] == ""
        assert (a["faltan_aqui"], a["faltan_alla"], a["diferentes"]) == (0, 0, 0)

    def test_diferencias(self, estado):
        vincular(estado)
        local = [f("Musica/solo_aca.mp3"), f("Sondidos_pad/x.wav")]
        remoto = [f("Sondidos_pad/x.wav"), f("Musica/n1.mp3"), f("Musica/n2.mp3"), f("Musica/n3.mp3")]
        estado.comprobar_archivos(self.consola(remoto), lambda raiz: local)
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "diferencias"
        assert (a["faltan_aqui"], a["faltan_alla"]) == (3, 1)
        assert a["detalle"] == "faltan 3 acá, 1 allá"

    def test_es_de_solo_lectura(self, estado, tmp_path):
        """No toca el disco local ni pide nada que no sea GET /files."""
        raiz = tmp_path / "assets"
        (raiz / "Musica").mkdir(parents=True)
        (raiz / "Musica" / "a.mp3").write_bytes(b"data")
        estado.raiz = str(raiz)
        vincular(estado)
        pedidos = []

        def http(ip, puerto, ruta, key, timeout):
            pedidos.append(ruta)
            return 200, b"[]"
        estado.comprobar_archivos(http)
        assert pedidos == ["/files"]
        assert sorted(os.listdir(raiz / "Musica")) == ["a.mp3"]

    def test_consola_sin_respuesta_da_mensaje_claro(self, estado):
        vincular(estado, puerto=4456)
        estado.comprobar_archivos(http_falla(socket.timeout("t")), lambda raiz: [])
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "error"
        assert "firewall del puerto 4456" in a["detalle"]

    def test_clave_incorrecta(self, estado):
        vincular(estado)
        estado.comprobar_archivos(http_status(401), lambda raiz: [])
        assert "clave" in estado.instantanea()["archivos"]["detalle"]

    def test_listado_invalido(self, estado):
        vincular(estado)
        estado.comprobar_archivos(http_ok(b"esto no es json"), lambda raiz: [])
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "error" and "inválido" in a["detalle"]

    def test_sin_vinculo_no_comprueba(self, estado):
        llamadas = []
        assert estado.comprobar_archivos(lambda *a: llamadas.append(a), lambda raiz: []) is False
        assert llamadas == []

    def test_no_se_pisan_dos_comprobaciones(self, estado):
        vincular(estado)
        estado._comprobando = True
        assert estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: []) is False

    def test_hace_seg(self, estado, reloj):
        vincular(estado)
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])
        reloj.avanzar(42)
        assert estado.instantanea()["archivos"]["hace_seg"] == 42

    def test_si_cae_el_vinculo_el_resultado_deja_de_valer(self, estado):
        vincular(estado)
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])
        assert estado.instantanea()["archivos"]["estado"] == "ok"
        estado.verificar_peer(http_falla(OSError("x")))
        a = estado.instantanea()["archivos"]
        assert a["estado"] == "pendiente" and a["hace_seg"] is None

    def test_si_cambia_el_peer_durante_la_comprobacion_no_se_guarda(self, estado):
        vincular(estado)

        def http(ip, puerto, ruta, key, timeout):
            estado.registrar_peer("192.168.0.99", 4456)
            return 200, b"[]"
        estado.comprobar_archivos(http, lambda raiz: [])
        assert estado.archivos["estado"] == "pendiente"


class TestCuandoComprobar:
    def listo(self, estado):
        vincular(estado)
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])

    def test_sin_vinculo_nunca(self, estado):
        assert estado.toca_comprobar() is False
        estado.registrar_peer("192.168.0.20", 4456)   # sin verificar
        assert estado.toca_comprobar() is False

    def test_recien_verificado_toca(self, estado):
        vincular(estado)
        assert estado.toca_comprobar() is True

    def test_despues_de_comprobar_espera(self, estado, reloj):
        self.listo(estado)
        assert estado.toca_comprobar() is False
        reloj.avanzar(M.RECHEQUEO_SEG - 1)
        assert estado.toca_comprobar() is False

    def test_a_los_5_minutos_se_repite(self, estado, reloj):
        self.listo(estado)
        reloj.avanzar(M.RECHEQUEO_SEG)
        assert estado.toca_comprobar() is True

    def test_pedido_manual(self, estado):
        self.listo(estado)
        assert estado.pedir_comprobacion() == (True, "")
        assert estado.toca_comprobar() is True
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])
        assert estado.toca_comprobar() is False       # el pedido se consume

    def test_pedido_manual_sin_vinculo(self, estado):
        ok, detalle = estado.pedir_comprobacion()
        assert ok is False and detalle == "Primero vinculá"

    def test_no_comprueba_mientras_comprueba(self, estado):
        vincular(estado)
        estado._comprobando = True
        assert estado.toca_comprobar() is False

    def test_fin_de_sync_de_la_consola(self, estado, reloj):
        self.listo(estado)
        estado.nota_actividad_peer("/files", "GET")     # empezo un sync
        reloj.avanzar(1)
        estado.nota_actividad_peer("/upload", "POST")   # sigue copiando
        reloj.avanzar(M.QUIETO_SEG - 1)
        assert estado.toca_comprobar() is False         # todavia hay movimiento
        reloj.avanzar(1)
        assert estado.toca_comprobar() is True          # quedo quieta: termino
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])
        assert estado.toca_comprobar() is False

    def test_actividad_sin_files_no_dispara(self, estado, reloj):
        self.listo(estado)
        estado.nota_actividad_peer("/ping", "GET")
        reloj.avanzar(60)
        assert estado.toca_comprobar() is False


# ------------------------------------------------------------ contrato de /api/state
class TestInstantanea:
    def test_claves(self, estado):
        s = estado.instantanea()
        for clave in ("vinculo", "peer", "peer_port", "ventana_restante", "archivos"):
            assert clave in s
        assert set(s["archivos"]) == {"estado", "faltan_aqui", "faltan_alla", "diferentes",
                                      "hace_seg", "detalle"}
        assert s["vinculo"] in ("no", "esperando", "ok", "sin_respuesta")
        assert json.dumps(s)    # serializable

    def test_no_quedan_las_reglas_viejas(self, estado):
        s = estado.instantanea()
        for vieja in ("pair_state", "synced", "last_sync_secs", "last_activity_secs", "pair_remaining"):
            assert vieja not in s

    def test_estados_de_archivos_validos(self, estado):
        vincular(estado)
        assert estado.instantanea()["archivos"]["estado"] == "pendiente"
        estado.comprobar_archivos(http_ok(b"[]"), lambda raiz: [])
        assert estado.instantanea()["archivos"]["estado"] in ("ok", "diferencias", "error")


# ------------------------------------------------------------ reinicio
class TestReinicio:
    def test_args_linux(self):
        assert M._args_reinicio(["/srv/m.py", "--dir", "assets"], "/usr/bin/python3", False) == [
            "/usr/bin/python3", "/srv/m.py", "--dir", "assets"]

    def test_args_windows_con_espacios(self):
        args = M._args_reinicio(["C:\\Mis Cosas\\m.py", "--port", "4456"], "C:\\Py\\pythonw.exe", True)
        assert args == ["C:\\Py\\pythonw.exe", '"C:\\Mis Cosas\\m.py"', "--port", "4456"]

    def test_solicitar_reinicio_marca_y_detiene(self, estado):
        apagado = []

        class FalsoHttpd:
            def shutdown(self):
                apagado.append(True)
        estado.httpd = FalsoHttpd()
        estado.solicitar_reinicio()
        assert estado.reiniciar is True
        assert estado.detener.is_set()
        for _ in range(100):
            if apagado:
                break
            import time
            time.sleep(0.01)
        assert apagado == [True]


# ------------------------------------------------------------ panel HTTP (solo loopback)
class TestPanelHTTP:
    @pytest.fixture
    def servidor(self, estado):
        import threading
        import urllib.request
        httpd = M.Servidor(("127.0.0.1", 0), M.crear_handler(estado))
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()
        base = "http://127.0.0.1:%d" % httpd.server_address[1]

        def llamar(metodo, ruta, headers=None):
            req = urllib.request.Request(base + ruta, method=metodo,
                                         data=b"{}" if metodo == "POST" else None,
                                         headers=headers or {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        yield llamar
        httpd.shutdown()
        httpd.server_close()

    def test_state_y_panel(self, servidor):
        st, cuerpo = servidor("GET", "/api/state")
        assert st == 200 and json.loads(cuerpo)["vinculo"] == "no"
        st, html = servidor("GET", "/panel")
        assert st == 200 and b"Comprobar archivos" in html

    def test_el_panel_no_tiene_boton_detener(self, servidor):
        _st, html = servidor("GET", "/panel")
        assert b"Detener" not in html and b"post('stop')" not in html

    def test_post_exige_x_panel(self, servidor):
        assert servidor("POST", "/api/ui/open-pairing")[0] == 403
        assert servidor("POST", "/api/ui/open-pairing", {"X-Panel": "1"})[0] == 200

    def test_ya_no_existe_stop_ni_sync(self, servidor):
        for ruta in ("/api/ui/stop", "/api/ui/sync", "/api/ui/sync-now"):
            assert servidor("POST", ruta, {"X-Panel": "1"})[0] == 404

    def test_check_files_sin_vinculo_es_409(self, servidor):
        st, cuerpo = servidor("POST", "/api/ui/check-files", {"X-Panel": "1"})
        assert st == 409 and json.loads(cuerpo)["ok"] is False

    def test_abrir_vinculacion_cambia_el_estado(self, servidor):
        servidor("POST", "/api/ui/open-pairing", {"X-Panel": "1"})
        s = json.loads(servidor("GET", "/api/state")[1])
        assert s["vinculo"] == "esperando" and s["ventana_restante"] > 0

    def test_la_api_de_la_consola_pide_clave(self, servidor):
        for ruta in ("/ping", "/info", "/files"):
            assert servidor("GET", ruta)[0] == 401


# ------------------------------------------- verde solo si se confirmo en ESTA sesion
class TestConfirmacionDeSesion:
    def _recordada(self, estado, ip="192.168.0.20"):
        """Como al arrancar el servidor con un sync.peer viejo que contesta /ping."""
        M.guardar_peer(ip, 4456)
        assert estado.cargar_peer_guardado() is True
        assert estado.verificar_peer(http_ok()) is True

    def test_recordada_que_contesta_ping_no_es_ok(self, estado):
        self._recordada(estado)
        assert estado.vinculo() == "guardada"
        assert estado.instantanea()["archivos"]["estado"] == "pendiente"
        assert estado.instantanea()["peer_confirmado"] is False

    def test_recordada_no_comprueba_archivos_ni_acepta_pedido(self, estado):
        self._recordada(estado)
        assert estado.toca_comprobar() is False
        assert estado.pedir_comprobacion() == (False, "Primero vinculá")
        assert estado.comprobar_archivos(http=http_ok(b"[]"), listar_local=lambda r: []) is False

    def test_ping_e_info_de_la_consola_no_confirman(self, estado):
        self._recordada(estado)
        estado.nota_actividad_peer("/ping", "GET", "192.168.0.20")
        estado.nota_actividad_peer("/info", "GET", "192.168.0.20")
        assert estado.vinculo() == "guardada"

    @pytest.mark.parametrize("ruta,metodo", [("/files", "GET"), ("/download", "GET"),
                                              ("/upload", "POST"), ("/file", "DELETE")])
    def test_sync_real_desde_la_ip_del_peer_confirma(self, estado, ruta, metodo):
        self._recordada(estado)
        estado.nota_actividad_peer(ruta, metodo, "192.168.0.20")
        assert estado.vinculo() == "ok"

    def test_sync_desde_otra_ip_no_confirma(self, estado):
        self._recordada(estado)
        estado.nota_actividad_peer("/files", "GET", "192.168.0.77")
        assert estado.vinculo() == "guardada"

    def test_ip_ipv4_mapeada_cuenta_como_la_misma(self, estado):
        self._recordada(estado)
        estado.nota_actividad_peer("/files", "GET", "::ffff:192.168.0.20")
        assert estado.vinculo() == "ok"

    def test_un_pair_nuevo_si_confirma(self, estado):
        vincular(estado)
        assert estado.vinculo() == "ok"
        assert estado.instantanea()["peer_confirmado"] is True

    def test_al_reiniciar_vuelve_a_recordada(self, estado):
        vincular(estado)
        assert estado.vinculo() == "ok"
        assert estado.cargar_peer_guardado() is True   # arranque nuevo
        estado.verificar_peer(http_ok())
        assert estado.vinculo() == "guardada"

    def test_confirmada_que_deja_de_responder_es_sin_respuesta(self, estado):
        self._recordada(estado)
        estado.nota_actividad_peer("/files", "GET", "192.168.0.20")
        estado.verificar_peer(http_falla(OSError("caida")))
        assert estado.vinculo() == "sin_respuesta"
