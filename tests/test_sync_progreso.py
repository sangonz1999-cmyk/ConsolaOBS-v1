"""Indicador de "sincronizando" en vivo.

- Servidor mini (panel web): sabe que la Consola esta sincronizando por los
  pedidos reales que recibe (/files, /upload, /download, /file) de la IP del
  peer, y lo informa en /api/state ("sync"). Sin red: reloj y pedidos falsos.
- Programa del sonidista: los tres puntos de "Sincronizando" se animan mientras
  dura el sync y se detienen al terminar (con exito o con error).

Correr con:  python -m pytest -q tests
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import sync_server_mini as M  # noqa: E402

from consola_obs import estado as E  # noqa: E402
from consola_obs.sync import ui as sync_ui  # noqa: E402

PEER = "192.168.0.20"


# ============================================================ servidor mini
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
    monkeypatch.setattr(M, "RUTA_PEER", str(tmp_path / "sync.peer"))
    monkeypatch.setattr(M, "RUTA_KEY", str(tmp_path / "sync.key"))
    monkeypatch.setattr(M, "RUTA_LOG", str(tmp_path / "sync_server.log"))
    monkeypatch.setattr(M, "ip_lan", lambda: "192.168.0.10")


@pytest.fixture
def estado(reloj):
    est = M.Estado("/assets", 4456, "CLAVE", reloj=reloj)
    est.registrar_peer(PEER, 4456)
    assert est.verificar_peer(lambda ip, p, r, k, t: (200, b"{}")) is True
    return est


def _archivos_con_diferencias(estado, n_aqui=100, n_alla=90, n_dif=3):
    estado.archivos = dict(estado._archivos_vacio(), estado="diferencias",
                           faltan_aqui=n_aqui, faltan_alla=n_alla, diferentes=n_dif,
                           ts=estado._reloj())


class TestSincronizandoServidor:
    def test_al_arrancar_no_sincroniza(self, estado):
        assert estado.sincronizando() is False
        assert estado.instantanea()["sync"] == {"activo": False, "hechos": 0, "total": None}

    @pytest.mark.parametrize("ruta,metodo", [("/files", "GET"), ("/download", "GET"),
                                              ("/upload", "POST"), ("/file", "DELETE")])
    def test_pedido_de_sync_del_peer_lo_marca(self, estado, ruta, metodo):
        assert estado.nota_actividad_peer(ruta, metodo, PEER) is True
        estado.fin_actividad_peer()
        assert estado.sincronizando() is True

    def test_ping_e_info_no_cuentan(self, estado):
        assert estado.nota_actividad_peer("/ping", "GET", PEER) is False
        assert estado.nota_actividad_peer("/info", "GET", PEER) is False
        assert estado.sincronizando() is False

    def test_otra_ip_no_cuenta(self, estado):
        assert estado.nota_actividad_peer("/upload", "POST", "192.168.0.77") is False
        assert estado.sincronizando() is False

    def test_ip_sin_dato_no_cuenta(self, estado):
        assert estado.nota_actividad_peer("/files", "GET") is False
        assert estado.sincronizando() is False

    def test_sigue_activo_entre_archivos_y_se_apaga_en_silencio(self, estado, reloj):
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.fin_actividad_peer()
        reloj.avanzar(M.SYNC_ACTIVO_SEG - 0.5)
        assert estado.sincronizando() is True        # pausa corta entre archivos
        reloj.avanzar(1.0)
        assert estado.sincronizando() is False       # silencio: termino

    def test_un_archivo_grande_en_curso_sigue_sincronizando(self, estado, reloj):
        estado.nota_actividad_peer("/upload", "POST", PEER)   # empieza y NO termina
        reloj.avanzar(M.SYNC_ACTIVO_SEG * 5)                   # 30 s de subida
        assert estado.sincronizando() is True
        estado.fin_actividad_peer()
        assert estado.sincronizando() is True                  # ventana de gracia
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 1)
        assert estado.sincronizando() is False

    def test_pedido_colgado_no_deja_sincronizando_para_siempre(self, estado, reloj):
        estado.nota_actividad_peer("/upload", "POST", PEER)   # nunca llama a fin
        reloj.avanzar(M.SYNC_COLGADO_SEG + 1)
        assert estado.sincronizando() is False

    def test_cuenta_solo_subidas_y_bajadas(self, estado):
        _archivos_con_diferencias(estado)
        for ruta, metodo in [("/files", "GET"), ("/upload", "POST"), ("/upload", "POST"),
                             ("/download", "GET"), ("/file", "DELETE")]:
            estado.nota_actividad_peer(ruta, metodo, PEER)
            estado.fin_actividad_peer()
        s = estado.instantanea()["sync"]
        assert s["activo"] is True
        assert s["hechos"] == 3
        assert s["total"] == 193       # base: lo que dijo la ultima comprobacion

    def test_sin_comprobacion_previa_no_hay_total(self, estado):
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.fin_actividad_peer()
        s = estado.instantanea()["sync"]
        assert s["hechos"] == 1 and s["total"] is None

    def test_corrida_nueva_empieza_de_cero(self, estado, reloj):
        _archivos_con_diferencias(estado, 5, 0, 0)
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.fin_actividad_peer()
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 1)
        _archivos_con_diferencias(estado, 2, 0, 0)
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.fin_actividad_peer()
        s = estado.instantanea()["sync"]
        assert s["hechos"] == 1 and s["total"] == 2

    def test_dos_pedidos_en_paralelo(self, estado, reloj):
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.nota_actividad_peer("/download", "GET", PEER)
        estado.fin_actividad_peer()
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 1)
        assert estado.sincronizando() is True        # queda uno en curso
        estado.fin_actividad_peer()
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 1)
        assert estado.sincronizando() is False

    def test_fuera_de_sync_no_muestra_numeros_viejos(self, estado, reloj):
        _archivos_con_diferencias(estado)
        estado.nota_actividad_peer("/upload", "POST", PEER)
        estado.fin_actividad_peer()
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 1)
        assert estado.instantanea()["sync"] == {"activo": False, "hechos": 0, "total": None}

    def test_json_serializable(self, estado):
        estado.nota_actividad_peer("/upload", "POST", PEER)
        assert json.dumps(estado.instantanea())

    def test_no_compara_a_mitad_de_un_sync(self, estado, reloj):
        estado.nota_actividad_peer("/files", "GET", PEER)
        estado.fin_actividad_peer()
        estado.pedir_comprobacion()                   # pedido manual en pleno sync
        assert estado.toca_comprobar() is False
        reloj.avanzar(M.SYNC_ACTIVO_SEG + 0.1)
        assert estado.toca_comprobar() is True        # termino: ahora si

    def test_recheck_de_5_minutos_no_pisa_un_sync_largo(self, estado, reloj):
        _archivos_con_diferencias(estado)
        reloj.avanzar(M.RECHEQUEO_SEG + 1)
        estado.nota_actividad_peer("/upload", "POST", PEER)   # sync en curso
        assert estado.toca_comprobar() is False

    def test_el_fin_de_sync_sigue_comprobando_a_los_8s(self, estado, reloj):
        # no se rompe el comportamiento previo
        estado.comprobar_archivos(lambda *a: (200, b"[]"), lambda raiz: [])
        estado.nota_actividad_peer("/files", "GET", PEER)
        estado.fin_actividad_peer()
        reloj.avanzar(M.QUIETO_SEG)
        assert estado.toca_comprobar() is True


class TestManejadorHTTP:
    """Servidor real en un puerto libre; la 'Consola' es 127.0.0.1 hecha pasar
    por no-local para que el servidor la trate como el peer."""

    @pytest.fixture
    def servidor(self, estado, tmp_path, monkeypatch):
        raiz = tmp_path / "assets"
        (raiz / "Musica").mkdir(parents=True)
        (raiz / "Musica" / "a.mp3").write_bytes(b"x" * 10)
        estado.raiz = str(raiz)
        estado.registrar_peer("127.0.0.1", 4456)
        estado.verificar_peer(lambda ip, p, r, k, t: (200, b"{}"))
        manejador = M.crear_handler(estado)
        monkeypatch.setattr(manejador, "_es_local", lambda self: False)
        httpd = M.Servidor(("127.0.0.1", 0), manejador)
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()
        yield estado, httpd.server_address[1]
        httpd.shutdown()
        httpd.server_close()

    def _pedir(self, puerto, ruta, metodo="GET"):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (puerto, ruta), method=metodo,
                                     headers={"X-API-Key": "CLAVE"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    @staticmethod
    def _esperar(cond, seg=2.0):
        """El cliente recibe la respuesta un instante antes de que el servidor
        ejecute el cierre del pedido: se espera en vez de mirar al instante."""
        limite = time.time() + seg
        while time.time() < limite:
            if cond():
                return True
            time.sleep(0.01)
        return cond()

    def test_pedido_terminado_no_queda_en_curso(self, servidor):
        estado, puerto = servidor
        assert self._pedir(puerto, "/files") == 200
        assert self._esperar(lambda: estado._sync_vuelo == 0)
        assert estado.sincronizando() is True        # ventana de gracia

    def test_pedido_que_falla_tambien_se_cierra(self, servidor):
        estado, puerto = servidor
        assert self._pedir(puerto, "/download?name=Musica/no_existe.mp3") == 404
        assert self._esperar(lambda: estado._sync_vuelo == 0)

    def test_descarga_cuenta_un_archivo(self, servidor):
        estado, puerto = servidor
        assert self._pedir(puerto, "/download?name=Musica/a.mp3") == 200
        assert self._esperar(lambda: estado._sync_vuelo == 0)
        assert estado._sync_hechos == 1

    def test_ping_no_marca_sync(self, servidor):
        estado, puerto = servidor
        assert self._pedir(puerto, "/ping") == 200
        assert estado.sincronizando() is False


def test_el_panel_tiene_los_puntos_animados():
    html = M.PANEL_HTML
    assert "@keyframes pt" in html
    assert "Sincronizando" in html
    assert "sy.activo" in html
    # los puntos se arman una sola vez (si no, la animacion se reinicia cada tick)
    assert 'c.dataset.modo!=="sync"' in html


# ============================================================ programa (Tk simulado)
class EtiquetaFalsa:
    def __init__(self, texto=""):
        self.texto, self.fg = texto, None
        self.historial = []

    def config(self, **kw):
        if "text" in kw:
            self.texto = kw["text"]
            self.historial.append(kw["text"])
        if "fg" in kw:
            self.fg = kw["fg"]

    def cget(self, k):
        return self.texto if k == "text" else None


class BotonFalso:
    def __init__(self):
        self.estado, self.texto = "normal", "🔄 SINCRONIZAR CON LA OTRA PC"

    def config(self, **kw):
        self.estado = kw.get("state", self.estado)
        self.texto = kw.get("text", self.texto)


class VentanaFalsa:
    """after(): cola de callbacks que el test dispara a mano."""

    def __init__(self):
        self.cola = []
        self._n = 0

    def after(self, ms, fn):
        self._n += 1
        self.cola.append((self._n, ms, fn))
        return self._n

    def after_cancel(self, ident):
        self.cola = [c for c in self.cola if c[0] != ident]

    def correr(self, max_pasos=50):
        """Corre los after(0) pendientes (no los de animacion)."""
        for _ in range(max_pasos):
            pend = [c for c in self.cola if c[1] == 0]
            if not pend:
                return
            for c in pend:
                self.cola.remove(c)
                c[2]()

    def tic(self):
        """Dispara UN tick de animacion (el after con intervalo > 0)."""
        anim = [c for c in self.cola if c[1] > 0]
        assert anim, "no hay animacion programada"
        self.cola.remove(anim[0])
        anim[0][2]()

    def hay_animacion(self):
        return any(c[1] > 0 for c in self.cola)


@pytest.fixture
def tk_falso(monkeypatch):
    E.ventana = VentanaFalsa()
    E.etiqueta_sync_estado = EtiquetaFalsa("Sin sincronizar")
    E.boton_sync = BotonFalso()
    E.entrada_sync_ip = type("X", (), {"get": lambda s: "192.168.0.20"})()
    E.entrada_sync_puerto = type("X", (), {"get": lambda s: "4456"})()
    E._detener_puntos_sync = None
    monkeypatch.setattr(sync_ui.cfg_sync, "guardar", lambda d: None)
    monkeypatch.setattr(sync_ui, "abrir_ventana_log", lambda: None)
    monkeypatch.setattr(sync_ui, "_log_a_ventana", lambda l: None)
    monkeypatch.setattr(sync_ui.mod_red, "log_conexion", lambda *a, **k: None)
    avisos = []
    monkeypatch.setattr(sync_ui.messagebox, "showwarning", lambda *a, **k: avisos.append(a))
    monkeypatch.setattr(sync_ui.messagebox, "showerror", lambda *a, **k: avisos.append(a))

    class HiloSincrono:      # el "hilo" corre al instante, en el mismo hilo
        def __init__(self, target=None, daemon=None, **kw):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(sync_ui.threading, "Thread", HiloSincrono)
    yield E.ventana, avisos
    for nombre in ("ventana", "etiqueta_sync_estado", "boton_sync", "entrada_sync_ip",
                   "entrada_sync_puerto", "_detener_puntos_sync"):
        try:
            delattr(E, nombre)
        except AttributeError:
            pass


class TestTextoConPuntos:
    def test_ciclo(self):
        assert [sync_ui.texto_con_puntos("Sincronizando", i).rstrip() for i in range(5)] == [
            "Sincronizando", "Sincronizando.", "Sincronizando..", "Sincronizando...",
            "Sincronizando"]

    def test_ancho_constante(self):
        assert len({len(sync_ui.texto_con_puntos("Sincronizando", i)) for i in range(8)}) == 1


class TestAnimarPuntos:
    def test_los_puntos_aparecen_y_desaparecen(self, tk_falso):
        ventana, _ = tk_falso
        sync_ui.animar_puntos("Sincronizando")
        vistos = [E.etiqueta_sync_estado.texto.count(".")]
        for _ in range(7):
            ventana.tic()
            vistos.append(E.etiqueta_sync_estado.texto.count("."))
        assert set(vistos) == {0, 1, 2, 3}
        assert E.etiqueta_sync_estado.fg == "#ffb84d"

    def test_detener_frena_y_no_deja_tareas(self, tk_falso):
        ventana, _ = tk_falso
        detener = sync_ui.animar_puntos("Sincronizando")
        assert ventana.hay_animacion()
        detener()
        assert not ventana.hay_animacion()
        antes = E.etiqueta_sync_estado.texto
        E.etiqueta_sync_estado.config(text="Sincronizado ✓")
        assert E.etiqueta_sync_estado.texto != antes

    def test_si_otro_cambia_el_texto_no_se_lo_pisa(self, tk_falso):
        ventana, _ = tk_falso
        sync_ui.animar_puntos("Sincronizando")
        E.etiqueta_sync_estado.config(text="Con errores (ver registro)", fg="#ff5d6c")
        if ventana.hay_animacion():
            ventana.tic()
        assert E.etiqueta_sync_estado.texto == "Con errores (ver registro)"
        assert E.etiqueta_sync_estado.fg == "#ff5d6c"
        assert not ventana.hay_animacion()

    def test_no_explota_sin_etiqueta(self, tk_falso):
        del E.etiqueta_sync_estado
        sync_ui.animar_puntos("Sincronizando")     # no lanza


class TestSincronizarAhora:
    def test_mientras_sincroniza_hay_animacion_y_al_final_se_apaga(self, tk_falso, monkeypatch):
        ventana, _ = tk_falso
        plan = {"borrar_local": [], "borrar_remoto": [], "subir": [], "bajar": [],
                "conflictos": []}
        estado_anim = {}

        def planificar(log=None):
            estado_anim["durante"] = ventana.hay_animacion()
            return plan, {}
        monkeypatch.setattr(sync_ui.motor_sync, "planificar", planificar)
        monkeypatch.setattr(sync_ui.motor_sync, "ejecutar",
                            lambda p, c, b, log=None: (True, {"subidos": 0, "bajados": 0,
                                                               "errores": []}))
        sync_ui.sincronizar_ahora()
        assert estado_anim["durante"] is True
        ventana.correr()
        assert E.etiqueta_sync_estado.texto == "Sincronizado ✓"
        assert not ventana.hay_animacion()
        assert E.boton_sync.estado == "normal"

    def test_error_al_planificar_no_deja_la_pantalla_trabada(self, tk_falso, monkeypatch):
        """Antes del arreglo: NameError (la funcion de cierre se definia DESPUES
        de usarse en esta rama) y la etiqueta quedaba en 'Sincronizando…' para
        siempre con el boton deshabilitado."""
        ventana, avisos = tk_falso

        def planificar(log=None):
            raise RuntimeError("no hay conexion")
        monkeypatch.setattr(sync_ui.motor_sync, "planificar", planificar)
        sync_ui.sincronizar_ahora()
        ventana.correr()
        assert E.etiqueta_sync_estado.texto == "No se pudo."
        assert E.etiqueta_sync_estado.fg == "#ff5d6c"
        assert E.boton_sync.estado == "normal"
        assert not ventana.hay_animacion()
        assert avisos and "no hay conexion" in str(avisos[0])

    def test_sync_con_errores_apaga_la_animacion(self, tk_falso, monkeypatch):
        ventana, _ = tk_falso
        plan = {"borrar_local": [], "borrar_remoto": [], "subir": [], "bajar": [],
                "conflictos": []}
        monkeypatch.setattr(sync_ui.motor_sync, "planificar", lambda log=None: (plan, {}))
        monkeypatch.setattr(sync_ui.motor_sync, "ejecutar",
                            lambda p, c, b, log=None: (False, {"subidos": 1, "bajados": 0,
                                                                "errores": ["x"]}))
        sync_ui.sincronizar_ahora()
        ventana.correr()
        assert E.etiqueta_sync_estado.texto == "Con errores (ver registro)"
        assert not ventana.hay_animacion()

    def test_dos_clicks_seguidos_no_duplican_animaciones(self, tk_falso, monkeypatch):
        ventana, _ = tk_falso
        monkeypatch.setattr(sync_ui.threading, "Thread",
                            type("H", (), {"__init__": lambda s, target=None, daemon=None, **k: None,
                                           "start": lambda s: None}))
        sync_ui.sincronizar_ahora()
        sync_ui.sincronizar_ahora()
        assert len([c for c in ventana.cola if c[1] > 0]) == 1
