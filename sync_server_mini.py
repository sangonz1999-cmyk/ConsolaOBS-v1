# -*- coding: utf-8 -*-
"""ConsolaOBS - servidor de sync para la PC del OBS (solo stdlib).

Lo lanza obs_sync_panel.lua con pythonw (sin ventana, sin UAC), pero tambien
corre a mano:  python sync_server_mini.py --dir assets --port 4456

API hacia la Consola (la MISMA que consola_obs/sync/servidor.py; todo exige
X-API-Key). NO CAMBIAR: es el protocolo con la Consola.
  GET    /ping                -> {"ok": true}
  GET    /info                -> {"root", "archivos", "version": 1}
  GET    /files               -> [{name, size, mtime, sha256}]
  GET    /download?name=...   -> bytes (+ header X-Mtime)
  POST   /upload?name=...     -> guarda el body (+ header X-Mtime)
  DELETE /file?name=...       -> borra

Discovery/vinculacion UDP 4457 (JSON, app "ConsolaOBS-sync", v 1):
  DISCOVER -> HELLO {host, port, mini:true}
  PAIR     -> PAIRED {ok}   (solo durante la ventana de 120 s, o si la clave
                             ya es la vigente)

Panel local (solo 127.0.0.1, los POST exigen el header X-Panel):
  GET  /panel, GET /api/state
  POST /api/ui/open-pairing   abre la ventana de vinculacion (120 s)
  POST /api/ui/check-files    comprueba archivos contra la Consola (solo lectura)
  POST /api/ui/restart        reinicia este proceso (os.execv)
  (el panel NO apaga el servidor: se apaga con sync.stop o Ctrl+C)

Archivos junto al script:
  sync.key   clave (se genera sola la primera vez)
  sync.peer  la Consola vinculada: {"ip", "port"} (sobrevive reinicios)
  sync.stop  si existe, el servidor se cierra (lo escribe el Lua)
  sync.pair  si existe, se abre la ventana de vinculacion (120 s)
  sync_server.log
"""
import argparse
import hashlib
import hmac
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

CHUNK = 1024 * 1024
CARPETA = os.path.dirname(os.path.abspath(__file__))
RUTA_KEY = os.path.join(CARPETA, "sync.key")
RUTA_STOP = os.path.join(CARPETA, "sync.stop")
RUTA_PAIR = os.path.join(CARPETA, "sync.pair")
RUTA_PEER = os.path.join(CARPETA, "sync.peer")
RUTA_LOG = os.path.join(CARPETA, "sync_server.log")
PUERTO_DISCOVERY = 4457
APP_ID = "ConsolaOBS-sync"
VENTANA_SEG = 120.0
VERIF_SEG = 10.0        # cada cuanto se verifica en vivo a la Consola (GET /ping)
PING_TIMEOUT = 3.0
FILES_TIMEOUT = 300.0   # /files hashea toda la musica en la Consola: puede tardar
RECHEQUEO_SEG = 300.0   # con el vinculo vivo, se vuelve a comprobar cada 5 min
QUIETO_SEG = 8.0        # tras un sync de la Consola: esperar este silencio y comprobar
SYNC_ACTIVO_SEG = 6.0   # tras el ultimo pedido de sync de la Consola se sigue mostrando "sincronizando"
HB_VIGENTE_SEG = 15.0     # el latido de la Consola (cada ~5 s) vale este tiempo: pasado, "sin señal"
HB_MAX_BYTES = 4096       # tope del cuerpo de POST /heartbeat
HB_COMPROBANDO_MAX_SEG = 300.0  # un "comprobando" del latido sin novedades por tanto ya no cuenta
SYNC_COLGADO_SEG = 300.0  # tope: un pedido "en curso" sin novedades por tanto tiempo ya no cuenta
RUTAS_CONTADAS = ("/download", "/upload")   # una transferencia de archivo = un pedido de estos
# Alcance y tolerancia IGUALES a motor.py (ALCANCE_SYNC / TOL_MTIME_SEG).
ALCANCE_SYNC = ("Sondidos_pad/", "Imagenes_pad/", "Musica/")
TOL_MTIME_SEG = 2.0

_lock_log = threading.Lock()


def log(msg):
    """Log a archivo (pythonw no tiene consola: print solo si hay stdout)."""
    linea = time.strftime("%H:%M:%S") + " " + str(msg)
    with _lock_log:
        try:
            if os.path.isfile(RUTA_LOG) and os.path.getsize(RUTA_LOG) > 200000:
                os.replace(RUTA_LOG, RUTA_LOG + ".1")
            with open(RUTA_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass
        try:
            if sys.stdout:
                print(linea, flush=True)
        except Exception:
            pass


# ---------------------------------------------------------------- estado
# REGLAS DEL PANEL (todo sale de hechos verificados; no hay estados "recordados"):
# 1. VINCULO. "ok" solo si la Consola contesta GET /ping (con X-API-Key) AHORA:
#    se verifica cada ~10 s contra el peer (ip + puerto) que llego en el ultimo
#    PAIR y que queda guardado en sync.peer. Sin peer guardado => "no".
#    Peer guardado pero sin respuesta => "sin_respuesta". Ventana de vinculacion
#    abierta (boton Vincular, 120 s) y sin vinculo verificado => "esperando".
#    Al arrancar la ventana esta CERRADA: solo se abre a pedido.
#    "ok" ademas exige CONFIRMACION DE ESTA SESION: un PAIR hecho desde que
#    arranco este servidor, o la Consola sincronizando de verdad (GET /files,
#    /download, /upload o DELETE /file desde la IP del peer). Una IP que solo
#    esta GUARDADA en sync.peer y contesta /ping NO es "vinculado": es
#    "guardada" (neutro). /ping e /info no confirman nada (la Consola los
#    usa por su cuenta, sin que nadie haya vinculado ni sincronizado).
# 2. ARCHIVOS. "Comprobar archivos" es SOLO LECTURA: pide GET /files a la Consola
#    y lo compara con el listado local (mismas reglas y alcance que
#    motor.comparar, sin historial). No copia ni borra nada. Resultado:
#    faltan_aqui (estan en la Consola y no aca), faltan_alla (estan aca y no
#    en la Consola) y diferentes (mismo nombre, otro contenido). Un resultado
#    solo vale mientras el vinculo siga verificado: si el vinculo cambia, vuelve
#    a "pendiente".
# 3. CUANDO SE COMPRUEBA SOLO: al verificarse el vinculo (PAIR nuevo, arranque o
#    la Consola vuelve), cuando la Consola termino un sync (pidio GET /files y
#    luego hubo QUIETO_SEG de silencio) y cada RECHEQUEO_SEG con el vinculo vivo.
# 4. El panel solo muestra lo anterior. No hay "sincronizado" ni "ultima
#    actividad": la sincronizacion la inicia siempre la Consola.
def _en_alcance(nombre):
    try:
        return any((nombre or "").startswith(p) for p in ALCANCE_SYNC)
    except Exception:
        return False


def indexar(listado):
    """[{name, size, mtime, sha256}] -> {name: {size, mtime, sha256}}, solo lo que
    esta dentro del alcance del sync. Ignora entradas mal formadas. Pura."""
    res = {}
    for d in listado or []:
        try:
            nombre = d["name"]
            if not _en_alcance(nombre):
                continue
            res[nombre] = {"size": d.get("size"), "mtime": d.get("mtime"),
                           "sha256": d["sha256"]}
        except Exception:
            continue
    return res


def comparar_listados(local, remoto):
    """Comparacion de SOLO LECTURA, con las mismas reglas que motor.comparar sin
    indice previo. `local` = esta PC (OBS), `remoto` = la Consola; ambos
    {name: {size, mtime, sha256}} (ver indexar). Pura: sin red ni disco.
    Devuelve listas de nombres: faltan_aqui, faltan_alla, diferentes."""
    res = {"faltan_aqui": [], "faltan_alla": [], "diferentes": []}
    for nombre in sorted(set(local) | set(remoto)):
        en_l, en_r = nombre in local, nombre in remoto
        if en_l and not en_r:
            res["faltan_alla"].append(nombre)
        elif en_r and not en_l:
            res["faltan_aqui"].append(nombre)
        else:
            a, b = local[nombre], remoto[nombre]
            if a["sha256"] == b["sha256"]:
                continue
            try:
                if abs(float(a.get("mtime") or 0) - float(b.get("mtime") or 0)) <= TOL_MTIME_SEG \
                        and int(a.get("size", -1)) == int(b.get("size", -2)):
                    continue   # mismo contenido efectivo (redondeo de mtime)
            except Exception:
                pass
            res["diferentes"].append(nombre)
    return res


def describir(aqui, alla, dif):
    """Linea de detalle: 'faltan 3 acá, 5 allá, 2 distintos'. Pura."""
    partes, faltan = [], []
    if aqui:
        faltan.append("%d acá" % aqui)
    if alla:
        faltan.append("%d allá" % alla)
    if faltan:
        verbo = "falta" if (aqui + alla) == 1 else "faltan"
        partes.append(verbo + " " + ", ".join(faltan))
    if dif:
        partes.append("%d distinto%s" % (dif, "" if dif == 1 else "s"))
    return ", ".join(partes)


# ---- peer guardado (sync.peer)
def guardar_peer(ip, puerto, ruta=None):
    destino = ruta or RUTA_PEER
    try:
        tmp = destino + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ip": ip, "port": int(puerto)}, f)
        os.replace(tmp, destino)
        return True
    except Exception as e:
        log("AVISO: no se pudo guardar sync.peer: %s" % e)
        return False


def cargar_peer(ruta=None):
    """(ip, puerto) guardados, o ("", 0) si no hay o el archivo es invalido."""
    try:
        with open(ruta or RUTA_PEER, "r", encoding="utf-8") as f:
            d = json.load(f)
        ip = str(d.get("ip") or "").strip()
        puerto = int(d.get("port"))
        if ip and 0 < puerto < 65536:
            return ip, puerto
    except Exception:
        pass
    return "", 0


def _puerto_de_mensaje(datos, defecto):
    """Puerto HTTP de la Consola segun el mensaje PAIR (si no lo trae, el de
    este servidor: las dos PCs usan el mismo puerto de sync). Pura."""
    for clave in ("port", "puerto"):
        try:
            p = int((datos or {}).get(clave))
            if 0 < p < 65536:
                return p
        except Exception:
            continue
    return int(defecto)


# ---- GET autenticado a la Consola
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # LAN: sin proxy


def pedir(ip, puerto, ruta, key, timeout):
    """GET con X-API-Key. Devuelve (status, bytes). Una respuesta HTTP de error
    (401, 500...) NO lanza: se devuelve su status. Lanza OSError/URLError si no
    hay conexion o se agota el tiempo."""
    req = urllib.request.Request("http://%s:%d%s" % (ip, int(puerto), ruta),
                                 headers={"X-API-Key": key or ""}, method="GET")
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def _causa(exc):
    r = getattr(exc, "reason", exc)
    if isinstance(r, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(r, ConnectionRefusedError):
        return "rechazada"
    return "otro"


def _msg_sin_respuesta(ip, puerto, exc):
    causa = _causa(exc)
    if causa == "rechazada":
        return ("%s:%d rechazó la conexión: la Consola no está abierta "
                "o el puerto no coincide." % (ip, puerto))
    if causa == "timeout":
        return ("Sin respuesta de %s:%d: revisá el firewall del puerto %d en la PC "
                "de la Consola." % (ip, puerto, puerto))
    return "No se pudo hablar con %s:%d (%s)." % (ip, puerto, exc)


def _msg_http(ip, puerto, status):
    if status in (401, 403):
        return "La clave no coincide con la de la Consola. Volvé a vincular."
    return "La Consola (%s:%d) respondió con error HTTP %d." % (ip, puerto, status)


RUTAS_DE_SYNC = ("/files", "/download", "/upload", "/file")

_ESTADOS_ARCHIVOS = ("pendiente", "comprobando", "ok", "diferencias", "error")


def _limpio(valor, largo):
    """Texto corto y sin caracteres de control (viene de la red). Pura."""
    try:
        t = "".join(c for c in str(valor if valor is not None else "") if c.isprintable())
        return t.strip()[:largo]
    except Exception:
        return ""


def _entero(valor, tope=10 ** 6):
    try:
        return max(0, min(int(valor), tope))
    except Exception:
        return 0


def _archivos_de_latido(a):
    """Resumen de archivos que manda la Consola en su latido -> dict del panel
    (o None si no sirve). 'subir' = falta en esta PC; 'bajar' = falta en la
    Consola; 'borrar' (borrados pendientes) se suma en 'diferentes'. Pura."""
    if not isinstance(a, dict) or a.get("estado") not in _ESTADOS_ARCHIVOS:
        return None
    return {"estado": a["estado"], "faltan_aqui": _entero(a.get("subir")),
            "faltan_alla": _entero(a.get("bajar")),
            "diferentes": _entero(a.get("borrar")) + _entero(a.get("diferentes")),
            "detalle": _limpio(a.get("detalle"), 200)}


def _misma_ip(a, b):
    """Compara IPs tolerando el prefijo ::ffff: de IPv4 mapeada. Nunca lanza."""
    try:
        def n(x):
            x = str(x or "").strip().lower()
            return x[7:] if x.startswith("::ffff:") else x
        return n(a) == n(b)
    except Exception:
        return False


def status_no_401(error):
    """True si el texto de error NO es el de clave rechazada (esa se deja)."""
    return "clave no coincide" not in (error or "")


class Estado:
    def __init__(self, raiz, puerto, key, reloj=time.monotonic):
        self._reloj = reloj
        self._l = threading.RLock()
        self.raiz = raiz
        self.puerto = int(puerto)
        self.key = key
        self.fin_ventana = 0.0        # cerrada hasta que alguien apriete Vincular
        self.peer_ip = ""
        self.peer_port = 0
        self.peer_ok = None           # None = todavia sin verificar
        self.peer_error = ""
        self.peer_confirmado = False  # vinculo o sync real EN ESTA SESION
        self.archivos = self._archivos_vacio()
        self._forzar = False          # pedido manual o de vinculo nuevo
        self._post_sync = False       # la Consola pidio /files: comprobar al quedar quieta
        self._ultima_act_peer = 0.0
        self._sync_vuelo = 0          # pedidos de sync de la Consola que estan en curso ahora
        self._sync_ult = None         # ultimo inicio/fin de un pedido de sync de la Consola
        self._sync_hechos = 0         # archivos (subida/bajada) que pidio en este sync
        self._sync_total = None       # pendientes segun la ultima comprobacion (None = no se sabe)
        self._comprobando = False
        # Latido: la Consola avisa cada ~5 s (POST /heartbeat) con el estado de
        # su OBS-WebSocket y de los archivos. Es saliente: no depende de que
        # esta PC pueda entrar al puerto de la Consola.
        self._hb_visto = False        # llego algun latido en esta sesion
        self.hb_ts = None
        self.hb_obs = None            # True/False: OBS-WebSocket de la Consola
        self.hb_obs_host = ""
        self.hb_host = ""
        self.hb_archivos = dict(self._archivos_vacio())
        self._hb_pedir = False        # el panel pidio comprobar: se avisa en la proxima respuesta
        self.reiniciar = False
        self.httpd = None
        self.detener = threading.Event()
        self.despertar = threading.Event()

    @staticmethod
    def _archivos_vacio():
        return {"estado": "pendiente", "faltan_aqui": 0, "faltan_alla": 0,
                "diferentes": 0, "ts": None, "detalle": ""}

    # --- ventana de vinculacion
    def abrir_ventana(self):
        with self._l:
            self.fin_ventana = self._reloj() + VENTANA_SEG
        log("Ventana de vinculacion abierta (%d s)." % int(VENTANA_SEG))

    def cerrar_ventana(self):
        with self._l:
            self.fin_ventana = 0.0

    def ventana_restante(self):
        with self._l:
            return max(0, int(math.ceil(self.fin_ventana - self._reloj())))

    # --- peer
    def cargar_peer_guardado(self):
        ip, puerto = cargar_peer()
        with self._l:
            self.peer_ip, self.peer_port = ip, puerto
            self.peer_ok, self.peer_error = None, ""
            self.peer_confirmado = False   # recordada != vinculada ahora
        return bool(ip)

    def registrar_peer(self, ip, puerto):
        """PAIR exitoso: se guarda la Consola, se cierra la ventana y se pide
        verificar ya (la comprobacion de archivos sale sola al verificarse)."""
        with self._l:
            self.peer_ip, self.peer_port = ip, int(puerto)
            self.peer_ok, self.peer_error = None, ""
            self.peer_confirmado = True    # PAIR hecho ahora
            self.archivos = self._archivos_vacio()
            self.fin_ventana = 0.0
        guardar_peer(ip, puerto)
        log("Vinculada con la Consola %s:%d." % (ip, int(puerto)))
        self.despertar.set()

    def vinculo(self):
        """no | esperando | guardada | ok | sin_respuesta

        guardada = hay una Consola recordada en sync.peer pero NADA la
        confirmó en esta sesión (ni PAIR ni sync real): no se muestra verde."""
        with self._l:
            vivo = self.peer_ok is True and self.peer_confirmado
            if self.ventana_restante() > 0 and not vivo:
                return "esperando"
            if not self.peer_ip:
                return "no"
            if not self.peer_confirmado:
                return "guardada"
            return "ok" if self.peer_ok is True else "sin_respuesta"

    # --- latido de la Consola
    def _hb_fresco_l(self):
        """Con el lock tomado: llego un latido hace poco."""
        return (self._hb_visto and self.hb_ts is not None
                and self._reloj() - self.hb_ts <= HB_VIGENTE_SEG)

    def hb_fresco(self):
        with self._l:
            return self._hb_fresco_l()

    def _archivos_vigentes_l(self):
        """Con el lock tomado: resumen de archivos que se muestra. Con latido,
        el que mide la Consola; sin latido (Consola vieja), el propio."""
        if not self._hb_visto:
            return self.archivos
        a = self.hb_archivos
        if (a["estado"] == "comprobando" and a["ts"] is not None
                and self._reloj() - a["ts"] > HB_COMPROBANDO_MAX_SEG):
            return dict(self._archivos_vacio())
        return a

    def registrar_latido(self, ip, datos, puerto_defecto=None):
        """POST /heartbeat autenticado de la Consola. La clave ya fue validada:
        alcanza como vinculo (igual que un PAIR) y cura cambios de IP. Devuelve
        la respuesta: {"ok": True, "comprobar": bool}. Nunca lanza."""
        datos = datos if isinstance(datos, dict) else {}
        ip = str(ip or "").strip()
        if ip.lower().startswith("::ffff:"):
            ip = ip[7:]
        puerto = _puerto_de_mensaje(datos, puerto_defecto or self.peer_port or self.puerto)
        obs = datos.get("obs") is True
        host = _limpio(datos.get("host"), 60)
        obs_host = _limpio(datos.get("obs_host"), 80)
        arch = _archivos_de_latido(datos.get("archivos"))
        guardar = False
        with self._l:
            ahora = self._reloj()
            cambio = not (_misma_ip(ip, self.peer_ip) and puerto == self.peer_port)
            primero = not self._hb_visto
            obs_previo = self.hb_obs
            fue_fresco = self._hb_fresco_l()
            self.peer_ip, self.peer_port = ip, puerto
            self.peer_ok, self.peer_error = True, ""
            self.peer_confirmado = True
            self.fin_ventana = 0.0
            if cambio:
                self.archivos = self._archivos_vacio()
                self.hb_archivos = dict(self._archivos_vacio())
                guardar = True
            self._hb_visto = True
            self.hb_ts, self.hb_obs = ahora, obs
            self.hb_obs_host, self.hb_host = obs_host, host
            pedir = self._hb_pedir
            self._hb_pedir = False
            if arch is not None:
                if pedir and arch["estado"] != "comprobando":
                    arch["estado"] = "comprobando"   # la orden aun no llego a la Consola
                self.hb_archivos = dict(arch, ts=ahora)
        if guardar:
            guardar_peer(ip, puerto)
        if primero or cambio:
            log("Latido de la Consola %s:%d: vinculo vivo (OBS %s)." %
                (ip, puerto, "conectado" if obs else "NO conectado"))
        elif obs_previo is not obs:
            log("Consola %s: OBS-WebSocket %s." % (ip, "conectado" if obs else "desconectado"))
        elif not fue_fresco:
            log("Consola %s: volvio la señal." % ip)
        return {"ok": True, "comprobar": bool(pedir)}

    def verificar_peer(self, http=None):
        """GET /ping al peer guardado. Actualiza peer_ok/peer_error."""
        http = http or pedir
        with self._l:
            ip, puerto, key = self.peer_ip, self.peer_port, self.key
            if ip and self._hb_fresco_l():
                return self.peer_ok       # el latido ya prueba que esta viva
        if not ip:
            return None
        try:
            status, _cuerpo = http(ip, puerto, "/ping", key, PING_TIMEOUT)
            ok = (status == 200)
            error = "" if ok else _msg_http(ip, puerto, status)
        except Exception as e:
            ok, error = False, _msg_sin_respuesta(ip, puerto, e)
        with self._l:
            if (ip, puerto) != (self.peer_ip, self.peer_port):
                return None           # cambio el peer mientras se verificaba
            if not ok and self._hb_visto and status_no_401(error):
                # antes mandaba latidos: el "rechazo la conexion" confunde
                # (la Consola puede estar abierta con su puerto entrante cerrado)
                error = ("La Consola dejó de avisar hace %d s (¿cerrada, sin red o "
                         "suspendida?)." % max(0, int(self._reloj() - (self.hb_ts or 0))))
            previo = self.peer_ok
            self.peer_ok, self.peer_error = ok, error
            if previo is not ok:
                # el vinculo cambio: lo comprobado antes ya no vale
                self.archivos = self._archivos_vacio()
        if previo is not ok:
            log("Vinculo con %s:%d: %s" % (ip, puerto, "verificado" if ok else "SIN RESPUESTA (%s)" % error))
        return ok

    # --- archivos
    def nota_actividad_peer(self, ruta, metodo, ip=None):
        """La Consola nos pidio algo (autenticado). GET /files = empezo un sync.
        Si el pedido es de sync real (no /ping ni /info) y viene de la IP del
        peer guardado, queda confirmada para esta sesion (-> "ok").
        Devuelve True si es un pedido de sync real del peer: queda "en curso"
        hasta que se llame a fin_actividad_peer() (lo hace el manejador HTTP)."""
        with self._l:
            ahora = self._reloj()
            self._ultima_act_peer = ahora
            if metodo == "GET" and ruta == "/files":
                self._post_sync = True
            if ip is not None and self.peer_ip and _misma_ip(ip, self.peer_ip) \
                    and ruta in RUTAS_DE_SYNC:
                if not self.peer_confirmado:
                    log("Sync real desde %s: vinculo confirmado en esta sesion." % ip)
                self.peer_confirmado = True
                self._anotar_sync(ahora, ruta)
                return True
        return False

    def _anotar_sync(self, ahora, ruta):
        """Con el lock tomado. Arranca una corrida nueva si hubo silencio (cuenta
        desde cero y toma de base lo que dijo la ultima comprobacion)."""
        if not self._sync_activo_l(ahora):
            a = self._archivos_vigentes_l()
            base = (a["faltan_aqui"] + a["faltan_alla"] + a["diferentes"]
                    if a["estado"] == "diferencias" else 0)
            self._sync_hechos = 0
            self._sync_total = base or None
            self._sync_vuelo = 0
        self._sync_ult = ahora
        self._sync_vuelo += 1
        if ruta in RUTAS_CONTADAS:
            self._sync_hechos += 1

    def fin_actividad_peer(self):
        """Termino un pedido de sync del peer (con exito o no)."""
        with self._l:
            self._sync_vuelo = max(0, self._sync_vuelo - 1)
            self._sync_ult = self._reloj()

    def _sync_activo_l(self, ahora):
        """Con el lock tomado: hay un pedido en curso, o el ultimo fue hace poco."""
        if self._sync_ult is None:
            return False
        quieto = ahora - self._sync_ult
        if self._sync_vuelo > 0:
            return quieto <= SYNC_COLGADO_SEG
        return quieto <= SYNC_ACTIVO_SEG

    def sincronizando(self):
        with self._l:
            return self._sync_activo_l(self._reloj())

    def pedir_comprobacion(self):
        """Pedido manual. Devuelve (ok, detalle)."""
        with self._l:
            if self._hb_fresco_l():
                # la Consola es quien compara: se le avisa en la respuesta de su
                # proximo latido (<= ~5 s). Solo salida desde su lado.
                self._hb_pedir = True
                self.hb_archivos = dict(self.hb_archivos, estado="comprobando",
                                        ts=self._reloj())
                return True, ""
            if self.peer_ok is not True or not self.peer_confirmado:
                return False, "Primero vinculá"
            self._forzar = True
        self.despertar.set()
        return True, ""

    def toca_comprobar(self):
        with self._l:
            if self._hb_visto:
                return False      # con latido compara la Consola (no hace falta entrar a su puerto)
            if self.peer_ok is not True or not self.peer_confirmado or self._comprobando:
                return False
            ahora = self._reloj()
            if self._sync_activo_l(ahora):
                return False      # a mitad de un sync la comparacion no vale
            a = self.archivos
            if self._forzar or a["estado"] == "pendiente":
                return True
            if self._post_sync and ahora - self._ultima_act_peer >= QUIETO_SEG:
                return True
            return a["ts"] is not None and ahora - a["ts"] >= RECHEQUEO_SEG

    def comprobar_archivos(self, http=None, listar_local=None):
        """Comprobacion de SOLO LECTURA contra la Consola. Devuelve True si
        corrio. Nunca lanza."""
        http = http or pedir
        listar_local = listar_local or listar
        with self._l:
            if self.peer_ok is not True or not self.peer_confirmado or self._comprobando:
                return False
            self._comprobando = True
            self._forzar = False
            self._post_sync = False
            ip, puerto, key, raiz = self.peer_ip, self.peer_port, self.key, self.raiz
            self.archivos = dict(self._archivos_vacio(), estado="comprobando")
        res = {"estado": "error", "faltan_aqui": 0, "faltan_alla": 0, "diferentes": 0,
               "detalle": ""}
        nombres = None
        try:
            status, cuerpo = http(ip, puerto, "/files", key, FILES_TIMEOUT)
            if status != 200:
                res["detalle"] = _msg_http(ip, puerto, status)
            else:
                remoto = indexar(json.loads(cuerpo.decode("utf-8")))
                local = indexar(listar_local(raiz))
                dif = comparar_listados(local, remoto)
                nombres = dif
                aqui, alla, nd = (len(dif["faltan_aqui"]), len(dif["faltan_alla"]),
                                  len(dif["diferentes"]))
                res.update(estado="ok" if not (aqui or alla or nd) else "diferencias",
                           faltan_aqui=aqui, faltan_alla=alla, diferentes=nd,
                           detalle=describir(aqui, alla, nd))
        except (ValueError, KeyError, TypeError) as e:
            res["detalle"] = "La Consola mandó un listado inválido (%s)." % e
        except Exception as e:
            res["detalle"] = _msg_sin_respuesta(ip, puerto, e)
        with self._l:
            self._comprobando = False
            if (ip, puerto) == (self.peer_ip, self.peer_port) and self.peer_ok is True:
                self.archivos = dict(res, ts=self._reloj())
        log("Comprobar archivos: %s %s" % (res["estado"], res["detalle"]))
        try:
            for clave, titulo in (("faltan_aqui", "faltan acá"), ("faltan_alla", "faltan allá"),
                                  ("diferentes", "distintos")):
                lista = (nombres or {}).get(clave) or []
                if lista:
                    log("  %s: %s%s" % (titulo, ", ".join(lista[:15]),
                                        " (+%d más)" % (len(lista) - 15) if len(lista) > 15 else ""))
        except Exception:
            pass
        return True

    # --- reinicio
    def solicitar_reinicio(self):
        """Marca el reinicio y detiene el servidor; main() re-ejecuta el proceso."""
        self.reiniciar = True
        self.detener.set()
        h = self.httpd
        if h is not None:
            threading.Thread(target=h.shutdown, daemon=True, name="reinicio").start()

    def instantanea(self):
        with self._l:
            v = self.vinculo()
            ahora = self._reloj()
            a = self._archivos_vigentes_l()
            fresco = self._hb_fresco_l()
            activo = self._sync_activo_l(ahora)
            hace = None
            if a["ts"] is not None and a["estado"] in ("ok", "diferencias", "error"):
                hace = max(0, int(ahora - a["ts"]))
            return {
                "running": True,
                "ip": ip_lan(),
                "port": self.puerto,
                "key": self.key,
                "path": self.raiz,
                "vinculo": v,
                "peer": self.peer_ip,
                "peer_port": self.peer_port,
                "peer_confirmado": self.peer_confirmado,
                "peer_error": self.peer_error if v == "sin_respuesta" else "",
                "verificando": bool(self.peer_ip) and self.peer_ok is None,
                "ventana_restante": self.ventana_restante(),
                "archivos": {
                    "estado": a["estado"] if v == "ok" else "pendiente",
                    "faltan_aqui": a["faltan_aqui"],
                    "faltan_alla": a["faltan_alla"],
                    "diferentes": a["diferentes"],
                    "hace_seg": hace if v == "ok" else None,
                    "detalle": a["detalle"] if v == "ok" else "",
                },
                "latido": {
                    "visto": self._hb_visto,
                    "fresco": fresco,
                    "hace_seg": (max(0, int(ahora - self.hb_ts))
                                 if self._hb_visto and self.hb_ts is not None else None),
                    "consola": self.hb_host if self._hb_visto else "",
                },
                "obs": {
                    "conectado": self.hb_obs if fresco else None,
                    "host": self.hb_obs_host if fresco else "",
                },
                "sync": {
                    "activo": activo,
                    "hechos": self._sync_hechos if activo else 0,
                    "total": self._sync_total if activo else None,
                },
            }


def ip_lan():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        try:
            s.close()
        except Exception:
            pass


# ---------------------------------------------------------------- archivos
_cache_hash = {}
_lock_hash = threading.Lock()


def _sha256(ruta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while True:
            bloque = f.read(CHUNK)
            if not bloque:
                break
            h.update(bloque)
    return h.hexdigest()


def _sha256_cacheado(ruta, st):
    """Hash con cache (ruta+tamano+mtime): la musica pesa GB y la consola
    pide /files con timeout corto; sin cache cada sync recalcularia todo."""
    clave = (ruta, st.st_size, st.st_mtime_ns)
    with _lock_hash:
        h = _cache_hash.get(clave)
    if h:
        return clave, h
    h = _sha256(ruta)
    with _lock_hash:
        _cache_hash[clave] = h
    return clave, h


def _es_temporal(nombre):
    bajo = (nombre or "").lower()
    return bajo.endswith(".tmp") or bajo.endswith(".part")


def _ruta_segura(raiz, nombre):
    try:
        if not nombre or not isinstance(nombre, str):
            return None
        rel = nombre.replace("\\", "/").lstrip("/")
        raiz_abs = os.path.abspath(raiz)
        destino = os.path.abspath(os.path.join(raiz_abs, rel))
        if destino != raiz_abs and not destino.startswith(raiz_abs + os.sep):
            return None
        return destino
    except Exception:
        return None


def listar(raiz):
    items, vistos = [], set()
    raiz_abs = os.path.abspath(raiz)
    for dirpath, _dirs, files in os.walk(raiz_abs):
        for fn in files:
            ruta = os.path.join(dirpath, fn)
            try:
                rel = os.path.relpath(ruta, raiz_abs).replace(os.sep, "/")
            except Exception:
                continue
            if _es_temporal(rel):
                continue
            try:
                st = os.stat(ruta)
                clave, h = _sha256_cacheado(ruta, st)
                vistos.add(clave)
                items.append({"name": rel, "size": int(st.st_size),
                              "mtime": float(st.st_mtime), "sha256": h})
            except Exception:
                continue   # bloqueado / sin permiso: no entra hasta poder leerse
    with _lock_hash:
        for k in list(_cache_hash):
            if k not in vistos:
                _cache_hash.pop(k, None)
    items.sort(key=lambda d: d["name"])
    return items


def contar(raiz):
    n = 0
    for _d, _s, files in os.walk(os.path.abspath(raiz)):
        n += sum(1 for f in files if not _es_temporal(f))
    return n


# ---------------------------------------------------------------- clave
def guardar_key(clave):
    try:
        with open(RUTA_KEY, "w", encoding="utf-8") as f:
            f.write(clave)
        return True
    except Exception:
        return False


def resolver_clave(args):
    env = (os.getenv("CONSOLAOBS_SYNC_KEY") or "").strip()
    if env:
        return env, "entorno"
    if (args.key or "").strip():
        return args.key.strip(), "argumento"
    try:
        if os.path.isfile(RUTA_KEY):
            with open(RUTA_KEY, "r", encoding="utf-8") as f:
                vieja = f.read().strip()
            if vieja:
                return vieja, "sync.key"
    except Exception:
        pass
    nueva = secrets.token_urlsafe(24)
    if not guardar_key(nueva):
        log("AVISO: no se pudo guardar sync.key; la clave vale solo por esta sesion.")
    return nueva, "generada"


# ---------------------------------------------------------------- discovery UDP
def _intentar_vinculo(estado, datos):
    nueva = str((datos or {}).get("key") or "").strip()
    if not nueva:
        return False, "Pedido sin clave."
    try:
        if hmac.compare_digest(nueva.encode("utf-8"), (estado.key or "").encode("utf-8")):
            estado.cerrar_ventana()      # ya era la clave vigente: confirmada
            return True, ""
    except Exception:
        pass
    if estado.ventana_restante() <= 0:
        return False, ("La ventana de vinculacion esta cerrada. En el panel del servidor "
                       "(PC del OBS) apreta Vincular (o en OBS: Herramientas > Scripts > "
                       "ConsolaOBS Sync > VINCULAR) y proba de nuevo.")
    estado.key = nueva
    estado.cerrar_ventana()              # se cierra la ventana al vincular
    log("Vinculacion automatica: clave adoptada%s." %
        ("" if guardar_key(nueva) else " (no se pudo guardar, vale esta sesion)"))
    return True, ""


def iniciar_discovery(estado, puerto_disc=PUERTO_DISCOVERY):
    def _correr():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except Exception:
                pass
            s.bind(("0.0.0.0", puerto_disc))
            s.settimeout(0.5)
        except Exception as e:
            log("Discovery UDP %d no disponible: %s" % (puerto_disc, e))
            return
        log("Discovery UDP escuchando en %d." % puerto_disc)
        while not estado.detener.is_set():
            try:
                cuerpo, origen = s.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                time.sleep(0.05)   # p.ej. WSAECONNRESET en Windows: se ignora
                continue
            try:
                datos = json.loads(cuerpo.decode("utf-8", "replace"))
                if not isinstance(datos, dict) or datos.get("app") != APP_ID:
                    continue
                tipo = datos.get("t")
                if tipo == "DISCOVER":
                    resp = {"t": "HELLO", "app": APP_ID, "v": 1,
                            "host": socket.gethostname(),
                            "port": estado.puerto, "mini": True}
                    log("DISCOVER de %s -> HELLO" % origen[0])
                elif tipo == "PAIR":
                    ok, motivo = _intentar_vinculo(estado, datos)
                    if ok:
                        # peer = quien mando el PAIR (ip de origen) + su puerto HTTP
                        estado.registrar_peer(origen[0], _puerto_de_mensaje(datos, estado.puerto))
                    resp = {"t": "PAIRED", "app": APP_ID, "v": 1, "ok": bool(ok)}
                    if motivo:
                        resp["motivo"] = motivo
                    log("PAIR de %s -> %s %s" % (origen[0], ok, motivo))
                else:
                    continue
                s.sendto(json.dumps(resp).encode("utf-8"), origen)
            except Exception as e:
                log("Discovery: error atendiendo a %s: %s" % (origen[0], e))
        try:
            s.close()
        except Exception:
            pass

    hilo = threading.Thread(target=_correr, daemon=True, name="discovery")
    hilo.start()
    return hilo


# ---------------------------------------------------------------- HTTP
def crear_handler(estado):
    class Manejador(BaseHTTPRequestHandler):
        server_version = "ConsolaOBS-SyncMini/2.0"
        _sync_en_vuelo = False

        def handle_one_request(self):
            """Avisa al Estado cuando termina un pedido de sync (aunque falle o
            el cliente corte), para que el panel sepa que sigue o que paro."""
            self._sync_en_vuelo = False
            try:
                super().handle_one_request()
            finally:
                if self._sync_en_vuelo:
                    self._sync_en_vuelo = False
                    try:
                        estado.fin_actividad_peer()
                    except Exception:
                        pass

        def log_message(self, fmt, *args):
            try:
                if self.path.startswith("/api/state"):
                    return
                log("%s %s -> %s" % (self.command, self.path.split("?")[0], args[1:2] or args[:1]))
            except Exception:
                pass

        # --- helpers
        def _es_local(self):
            return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

        def _host_ok(self):
            h = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
            return h in ("127.0.0.1", "localhost", "[::1]")

        def _autorizado(self):
            try:
                dada = (self.headers.get("X-API-Key") or "").encode("utf-8")
                vigente = (estado.key or "").encode("utf-8")
                ok = bool(vigente) and hmac.compare_digest(dada, vigente)
            except Exception:
                ok = False
            if ok and not self._es_local():
                # solo se anota que la Consola hablo (para detectar fin de sync);
                # el peer vinculado lo fija unicamente un PAIR / sync.peer
                if estado.nota_actividad_peer(urlparse(self.path).path, self.command,
                                              self.client_address[0]):
                    self._sync_en_vuelo = True
            return ok

        def _panel_ok(self, es_post=False):
            if not self._es_local() or not self._host_ok():
                self._json(403, {"detail": "solo local"})
                return False
            # Los POST del panel exigen X-Panel: una pagina web cualquiera no puede
            # mandarlo hacia 127.0.0.1 sin permiso (el navegador pide preflight).
            if es_post and not (self.headers.get("X-Panel") or "").strip():
                self._json(403, {"detail": "falta X-Panel"})
                return False
            return True

        def _json(self, codigo, obj):
            try:
                cuerpo = json.dumps(obj).encode("utf-8")
            except Exception:
                cuerpo = b"{}"
            try:
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(cuerpo)
            except Exception:
                pass

        def _nombre(self):
            try:
                return (parse_qs(urlparse(self.path).query).get("name") or [""])[0]
            except Exception:
                return ""

        # --- GET
        def do_GET(self):
            ruta = urlparse(self.path).path
            if ruta == "/panel":
                if not self._panel_ok():
                    return
                cuerpo = PANEL_HTML.encode("utf-8")
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(cuerpo)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(cuerpo)
                except Exception:
                    pass
                return
            if ruta == "/api/state":
                if self._panel_ok():
                    self._json(200, estado.instantanea())
                return
            if not self._autorizado():
                self._json(401, {"detail": "API key invalida"})
                return
            if ruta == "/ping":
                self._json(200, {"ok": True})
            elif ruta == "/info":
                try:
                    self._json(200, {"root": os.path.abspath(estado.raiz),
                                     "archivos": contar(estado.raiz), "version": 1})
                except Exception as e:
                    self._json(200, {"root": "", "archivos": -1, "version": 1,
                                     "error": str(e)})
            elif ruta == "/files":
                try:
                    self._json(200, listar(estado.raiz))
                except Exception as e:
                    self._json(500, {"detail": str(e)})
            elif ruta == "/download":
                destino = _ruta_segura(estado.raiz, self._nombre())
                if not destino or not os.path.isfile(destino):
                    self._json(404, {"detail": "No existe"})
                    return
                try:
                    st = os.stat(destino)
                    f = open(destino, "rb")
                except Exception as e:
                    self._json(500, {"detail": str(e)})
                    return
                try:
                    with f:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(st.st_size))
                        self.send_header("X-Mtime", repr(float(st.st_mtime)))
                        self.end_headers()
                        while True:
                            bloque = f.read(CHUNK)
                            if not bloque:
                                break
                            self.wfile.write(bloque)
                except Exception:
                    pass   # el cliente corto la conexion
            else:
                self._json(404, {"detail": "No existe"})

        # --- POST
        def do_POST(self):
            ruta = urlparse(self.path).path
            if ruta.startswith("/api/ui/"):
                if not self._panel_ok(es_post=True):
                    return
                if ruta in ("/api/ui/open-pairing", "/api/ui/pair"):
                    estado.abrir_ventana()
                    self._json(200, {"ok": True, **estado.instantanea()})
                elif ruta == "/api/ui/check-files":
                    ok, detalle = estado.pedir_comprobacion()
                    self._json(200 if ok else 409, {"ok": ok, "detalle": detalle})
                elif ruta == "/api/ui/restart":
                    self._json(200, {"ok": True})
                    log("Reinicio pedido desde el panel.")
                    estado.solicitar_reinicio()
                else:
                    self._json(404, {"detail": "No existe"})
                return
            if not self._autorizado():
                self._json(401, {"detail": "API key invalida"})
                return
            if ruta == "/heartbeat":
                try:
                    largo = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    largo = 0
                if largo < 0 or largo > HB_MAX_BYTES:
                    self._json(413, {"detail": "Cuerpo demasiado grande"})
                    return
                try:
                    datos = json.loads(self.rfile.read(largo).decode("utf-8")) if largo else {}
                except Exception:
                    datos = {}
                self._json(200, estado.registrar_latido(self.client_address[0], datos))
                return
            if ruta != "/upload":
                self._json(404, {"detail": "No existe"})
                return
            destino = _ruta_segura(estado.raiz, self._nombre())
            if not destino:
                self._json(400, {"detail": "Nombre invalido"})
                return
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except Exception:
                largo = 0
            tmp = destino + ".part"
            try:
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                restante = largo
                with open(tmp, "wb") as f:
                    while restante > 0:
                        bloque = self.rfile.read(min(CHUNK, restante))
                        if not bloque:
                            raise IOError("cuerpo incompleto")
                        f.write(bloque)
                        restante -= len(bloque)
                try:
                    mtime = float(self.headers.get("X-Mtime") or 0)
                except Exception:
                    mtime = 0.0
                if mtime > 0:
                    os.utime(tmp, (mtime, mtime))
                os.replace(tmp, destino)
            except Exception as e:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
                self._json(500, {"detail": str(e)})
                return
            self._json(200, {"ok": True})

        # --- DELETE
        def do_DELETE(self):
            ruta = urlparse(self.path).path
            if not self._autorizado():
                self._json(401, {"detail": "API key invalida"})
                return
            if ruta != "/file":
                self._json(404, {"detail": "No existe"})
                return
            destino = _ruta_segura(estado.raiz, self._nombre())
            if not destino or not os.path.isfile(destino):
                self._json(404, {"detail": "No existe"})
                return
            try:
                os.remove(destino)
            except Exception as e:
                self._json(500, {"detail": str(e)})
                return
            self._json(200, {"ok": True})

    return Manejador


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows SO_REUSEADDR deja abrir DOS servidores en el mismo puerto.
    allow_reuse_address = (os.name != "nt")


def _vigilante(estado, httpd):
    """Mira sync.stop (cerrar) y sync.pair (abrir la ventana de vinculacion)."""
    while not estado.detener.is_set():
        try:
            if os.path.exists(RUTA_STOP):
                log("sync.stop detectado: cerrando el servidor.")
                try:
                    os.remove(RUTA_STOP)
                except Exception:
                    pass
                estado.detener.set()
                httpd.shutdown()
                return
            if os.path.exists(RUTA_PAIR):
                try:
                    os.remove(RUTA_PAIR)
                except Exception:
                    pass
                estado.abrir_ventana()
        except Exception:
            pass
        estado.detener.wait(0.5)


def _verificador(estado):
    """Cada VERIF_SEG (o apenas se lo pide) verifica a la Consola y, si toca,
    lanza la comprobacion de archivos en otro hilo (/files puede tardar)."""
    while not estado.detener.is_set():
        try:
            estado.verificar_peer()
            if estado.toca_comprobar():
                threading.Thread(target=estado.comprobar_archivos, daemon=True,
                                 name="comprobar").start()
        except Exception as e:
            log("Verificador: %s" % e)
        estado.despertar.wait(VERIF_SEG)
        estado.despertar.clear()


def _args_reinicio(argv, exe, windows):
    """Argumentos para re-ejecutar este mismo proceso. En Windows os.execv no
    entrecomilla: se hace a mano para rutas con espacios. Pura."""
    args = [exe] + list(argv)
    if windows:
        args = [('"%s"' % a) if (" " in a and not a.startswith('"')) else a for a in args]
    return args


def _reejecutar():
    """Reemplaza este proceso por uno nuevo con los mismos argumentos."""
    exe = sys.executable
    argv = [os.path.abspath(sys.argv[0])] + sys.argv[1:]
    args = _args_reinicio(argv, exe, os.name == "nt")
    log("Reiniciando: %s" % " ".join(args))
    try:
        os.execv(exe, args)
    except Exception as e:
        log("execv fallo (%s); se intenta lanzar un proceso nuevo." % e)
        try:
            subprocess.Popen([exe] + argv)
        except Exception as e2:
            log("No se pudo reiniciar: %s" % e2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="ConsolaOBS sync (PC del OBS)")
    ap.add_argument("--dir", default="assets")
    ap.add_argument("--port", type=int, default=4456)
    ap.add_argument("--key", default="")
    args = ap.parse_args(argv)

    raiz = args.dir if os.path.isabs(args.dir) else os.path.join(CARPETA, args.dir)
    raiz = os.path.abspath(raiz)
    if not os.path.isdir(raiz):
        log("No existe la carpeta a servir: %s" % raiz)
        return 1
    for basura in (RUTA_STOP, RUTA_PAIR):   # restos de una sesion anterior
        try:
            os.remove(basura)
        except Exception:
            pass
    key, origen = resolver_clave(args)
    estado = Estado(raiz, args.port, key)
    try:
        httpd = Servidor(("0.0.0.0", int(args.port)), crear_handler(estado))
    except OSError as e:
        log("No se pudo abrir el puerto %s: %s (ya hay un servidor andando?)" % (args.port, e))
        return 1
    estado.httpd = httpd
    if estado.cargar_peer_guardado():
        log("Consola guardada: %s:%d (se verifica en vivo)." % (estado.peer_ip, estado.peer_port))
    log("Sirviendo %s en el puerto %s (clave: %s). Vinculacion cerrada: se abre desde el panel." %
        (raiz, args.port, origen))
    hilo_disc = iniciar_discovery(estado)
    threading.Thread(target=listar, args=(raiz,), daemon=True, name="precalentar").start()
    threading.Thread(target=_vigilante, args=(estado, httpd), daemon=True,
                     name="vigilante").start()
    threading.Thread(target=_verificador, args=(estado,), daemon=True,
                     name="verificador").start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        estado.detener.set()
        estado.despertar.set()
        try:
            httpd.server_close()
        except Exception:
            pass
        try:
            hilo_disc.join(2.0)      # suelta el UDP 4457 antes de reiniciar
        except Exception:
            pass
        log("Servidor detenido.")
    if estado.reiniciar:
        _reejecutar()
    return 0


PANEL_HTML = r"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>ConsolaOBS Sync</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{
  --bg:#272A33;
  --idle:#3C404D;
  --idleh:#4A4F5E;
  --ok:#5CB85C;
  --warn:#E0A83A;
  --err:#E0534F;
  --tx:#D0D0D0;
  --tx2:#8A8A8A;
  --bd:#3A3F4B;
  /* Medidas: se achican solas con el alto del dock (ver @media más abajo) */
  --py:12px;--px:16px;--gap:10px;--fs:13px;--fs-s:11px;--big-h:44px;--big-fs:15px;--btn-h:32px;--mini-h:24px
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--tx);font:var(--fs) "Segoe UI",system-ui,sans-serif;height:100%;overflow-x:hidden}
/* min-height (no height) + hijos que NO se achican: si el contenido es más alto que el dock
   nunca se aplasta un botón; en la peor de las situaciones se scrollea. Se centra con márgenes
   automáticos, que (a diferencia de justify-content:center) no cortan la parte de arriba. */
.wrap{display:flex;flex-direction:column;min-height:100%;padding:var(--py) var(--px);gap:var(--gap)}
.wrap>*{flex:none}
.wrap>:first-child{margin-top:auto}
.wrap>:last-child{margin-bottom:auto}
.status{display:flex;align-items:center;gap:8px}
.dot{width:10px;height:10px;border-radius:50%;background:var(--err);flex-shrink:0;transition:background .2s}
.dot.on{background:var(--ok)}
#key{margin-left:auto;font:11px Consolas,monospace;color:var(--tx2);cursor:pointer}
#key:hover{color:var(--tx)}
#route{font:var(--fs-s) Consolas,monospace;color:var(--tx2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;direction:rtl;text-align:left}
#route:empty{display:none}
button{border:0;border-radius:4px;font:600 13px "Segoe UI",system-ui,sans-serif;cursor:pointer;transition:background .15s,color .15s}
button:disabled{opacity:.4;cursor:not-allowed}
/* Cartel grande: estado de la conexion con la Consola y su OBS-WebSocket (no es un boton) */
.big{display:flex;align-items:center;justify-content:center;width:100%;min-height:var(--big-h);padding:4px 10px;border-radius:6px;
  font:600 var(--big-fs)/1.15 "Segoe UI",system-ui,sans-serif;background:var(--idle);color:var(--tx2);text-align:center;
  transition:background .2s,color .2s;overflow:hidden;text-overflow:ellipsis}
.big.ok{background:var(--ok);color:#12210f}
.big.warn{background:var(--warn);color:#2a1d05}
.big.err{background:var(--err);color:#2b0a09}
.row{display:flex;gap:8px;align-items:center}
.sec{width:100%;height:var(--btn-h);font-size:calc(var(--fs) - 1px);background:var(--idle);color:var(--tx);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 8px}
.sec:hover:not(:disabled){background:var(--idleh)}
.sec.ok{background:var(--ok);color:#12210f}
.sec.ok:hover:not(:disabled){background:#6CC86C}
.sec.warn{background:var(--warn);color:#2a1d05}
.sec.warn:hover:not(:disabled){background:#ECB64A}
.mini{flex:0 1 auto;min-width:0;height:var(--mini-h);padding:0 8px;font-size:var(--fs-s);font-weight:400;background:transparent;color:var(--tx2);border:1px solid var(--bd);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mini:hover:not(:disabled){color:var(--tx);background:var(--idle)}
.mini.arm{color:#fff;background:var(--err);border-color:var(--err)}
.foot{justify-content:space-between}
#hint,#detail{font:var(--fs-s) "Segoe UI",system-ui,sans-serif;color:var(--tx2);line-height:1.25;text-align:center}
/* Textos largos: como mucho 3 líneas (hint) / 1 línea (detail); el texto completo va en el tooltip */
#hint{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}
#detail{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#hint:empty,#detail:empty{display:none}
.sec.sync:disabled{opacity:1;cursor:progress}
.pts i{font-style:normal;opacity:0;animation:pt 1.2s infinite}
.pts i:nth-child(2){animation-delay:.2s}
.pts i:nth-child(3){animation-delay:.4s}
@keyframes pt{0%,100%{opacity:0}30%,70%{opacity:1}}
@media (prefers-reduced-motion:reduce){.pts i{animation:none;opacity:1}}
/* Compactación según el alto disponible (un dock de OBS suele medir ~200 px) */
@media (max-height:300px){:root{--py:8px;--px:12px;--gap:6px;--big-h:36px;--big-fs:14px;--btn-h:28px;--mini-h:22px}}
@media (max-height:225px){:root{--py:6px;--px:10px;--gap:4px;--fs:12px;--fs-s:10px;--big-h:32px;--big-fs:13px;--btn-h:26px;--mini-h:22px}}
@media (max-height:175px){#route{display:none}}
@media (max-width:300px){:root{--px:8px;--big-fs:13px}}
</style></head><body>
<div class="wrap">
  <div class="status"><i class="dot" id="dot"></i><span id="st">Cargando</span><span id="key" title="Copiar clave"></span></div>
  <div id="route"></div>
  <div class="big" id="big" role="status" aria-live="polite">Cargando…</div>
  <div id="hint"></div>
  <button class="sec" id="chk" onclick="onCheck()" disabled>Comprobar archivos</button>
  <div id="detail"></div>
  <div class="row foot">
    <button class="mini" id="pair" onclick="onPair()" title="Abre la vinculación por 120 s (solo hace falta la primera vez)">Vincular</button>
    <button class="mini" id="rst" onclick="onRestart()" title="Reinicia el servidor de sync (pide confirmación)">Reiniciar servidor</button>
  </div>
</div>
<script>
const $=id=>document.getElementById(id);
const post=p=>fetch("/api/ui/"+p,{method:"POST",headers:{"X-Panel":"1"},body:"{}"}).then(r=>r.json().catch(()=>({})));
let fullKey="",last=null,armed=0,armedPair=0,restarting=false,sawDown=false,restartAt=0;
function hace(s){
  if(s===null||s===undefined||s<0)return "";
  if(s<10)return "hace un momento";
  if(s<60)return "hace "+s+" s";
  if(s<3600)return "hace "+Math.floor(s/60)+" min";
  return "hace "+Math.floor(s/3600)+" h";
}
function copiar(txt){
  try{return navigator.clipboard.writeText(txt)}catch(e){}
  return new Promise((ok,no)=>{
    try{const t=document.createElement("textarea");t.value=txt;document.body.appendChild(t);t.select();
    const r=document.execCommand("copy");t.remove();r?ok():no()}catch(e){no()}
  });
}
$("key").onclick=()=>{
  if(!fullKey)return;
  const k=$("key"),t=k.textContent;
  copiar(fullKey).then(()=>{k.textContent="copiada";setTimeout(()=>k.textContent=t,1000)}).catch(()=>{});
};
// Vincular: solo la primera vez. Con la Consola ya conectada pide confirmar.
function onPair(){
  if(!last)return;
  if(last.vinculo==="ok"&&!armedPair){
    armedPair=setTimeout(()=>{armedPair=0;pintarVincular()},4000);pintarVincular();return;
  }
  if(armedPair){clearTimeout(armedPair);armedPair=0}
  post("open-pairing").then(tick).catch(()=>{});
}
function pintarVincular(){
  const b=$("pair"),v=last&&last.vinculo;
  b.className="mini"+(armedPair?" arm":"");
  b.textContent=armedPair?"¿Seguro? Confirmar":"Vincular";
  b.disabled=(v==="esperando");
}
function onCheck(){post("check-files").then(tick).catch(()=>{})}
function disarm(){armed=0;pintarReiniciar()}
function onRestart(){
  if(restarting)return;
  if(!armed){armed=setTimeout(disarm,4000);pintarReiniciar();return}
  clearTimeout(armed);armed=0;
  restarting=true;sawDown=false;restartAt=Date.now();
  pintarReiniciar();
  post("restart").catch(()=>{});
}
function pintarReiniciar(){
  const b=$("rst");
  b.disabled=restarting;
  b.className="mini"+(armed?" arm":"");
  b.textContent=restarting?"Reiniciando…":armed?"¿Seguro? Confirmar":"Reiniciar servidor";
}
function pintar(s){
  const v=s.vinculo,a=s.archivos||{},peer=s.peer||"",lat=s.latido||{},obs=s.obs||{};
  $("dot").className="dot on";
  $("st").textContent="Servidor activo";
  $("st").title=s.ip+":"+s.port;
  fullKey=s.key||"";
  $("key").textContent=fullKey?fullKey.slice(0,6)+"…":"";
  const route=s.path||"";
  $("route").textContent=route;$("route").title=route;

  // --- cartel grande: ¿la Consola esta conectada a su OBS-WebSocket?
  const m=$("big");let hint="",cls="big",txt="",tip="";
  const quien=(lat.consola?lat.consola+" · ":"")+peer;
  if(v==="ok"&&lat.fresco&&obs.conectado===true){
    cls="big ok";txt="✓ Conectado a OBS";
    hint="Consola "+quien+(obs.host?" · OBS en "+obs.host:"");
    tip="La Consola avisa cada pocos segundos que su OBS-WebSocket está activo";
  }else if(v==="ok"&&lat.fresco){
    cls="big warn";txt="Consola abierta, sin conexión a OBS";
    hint="Consola "+quien+". Abrí OBS (con WebSocket activo): la Consola se conecta sola.";
  }else if(v==="ok"&&lat.visto){
    cls="big warn";txt="Consola en línea, sin señal de OBS";
    hint="La Consola contesta pero dejó de avisar su estado "+hace(lat.hace_seg)+".";
  }else if(v==="ok"){
    cls="big ok";txt="✓ Vinculado con "+peer;
    hint="Esta Consola es de una versión que no avisa el estado de OBS: actualizala para verlo acá.";
    tip="Verificado en vivo: la Consola contesta";
  }else if(v==="esperando"){
    cls="big";txt="Esperando a la Consola… ("+s.ventana_restante+" s)";
    hint="En la Consola: BUSCAR PCS y VINCULAR";
  }else if(v==="sin_respuesta"&&s.verificando){
    cls="big";txt="Verificando "+peer+"…";
  }else if(v==="sin_respuesta"){
    cls="big err";txt=lat.visto?"Sin señal de la Consola":"Sin respuesta de "+peer;
    hint=(s.peer_error||"La Consola no contesta.")+" Si la clave cambió, usá Vincular (abajo).";
  }else if(v==="guardada"){
    cls="big";txt="Esperando a la Consola…";
    hint="Última Consola: "+peer+". Se conecta sola cuando abra el programa (Vincular solo la primera vez).";
  }else{
    cls="big";txt="Sin Consola vinculada";
    hint="Tocá Vincular (abajo) y, en la Consola, BUSCAR PCS y VINCULAR.";
  }
  if(v==="ok"&&s.ventana_restante>0)hint="Vinculación abierta ("+s.ventana_restante+" s): en la Consola, VINCULAR.";
  m.className=cls;m.textContent=txt;m.title=tip||txt;
  $("hint").textContent=hint;$("hint").title=hint;

  // --- archivos
  const c=$("chk");let det="";
  const sy=s.sync||{};
  c.disabled=false;
  if(v==="ok"&&sy.activo){
    // La Consola esta sincronizando ahora: los puntos se arman UNA vez
    // (si se re-escribieran cada segundo la animacion se reiniciaria).
    if(c.dataset.modo!=="sync"){
      c.innerHTML='Sincronizando<span class="pts"><i>.</i><i>.</i><i>.</i></span>';
      c.dataset.modo="sync";
    }
    c.className="sec warn sync";c.disabled=true;
    c.title="La Consola está sincronizando archivos ahora";
    const h=sy.hechos||0,t=sy.total;
    if(!h)det="La Consola está comparando archivos…";
    else if(t&&h<=t)det="Archivo "+h+" de "+t+" (según la última comprobación)";
    else det="Van "+h+" archivos";
  }else if(v!=="ok"){
    c.dataset.modo="";
    c.className="sec";c.disabled=true;c.textContent="Comprobar archivos";
    c.title=(v==="sin_respuesta")?(s.verificando?"Verificando la Consola…":"La Consola no responde"):(v==="guardada"?"Todavía no hay señal de la Consola en esta sesión":"Primero vinculá");
  }else{
    c.dataset.modo="";
    c.title="Compara los archivos con la Consola (no copia ni borra nada)";
    if(a.estado==="ok"){
      c.className="sec ok";c.textContent="✓ Archivos al día";det="Comprobado "+hace(a.hace_seg);
    }else if(a.estado==="diferencias"){
      const n=(a.faltan_aqui||0)+(a.faltan_alla||0)+(a.diferentes||0);
      c.className="sec warn";c.textContent="Faltan "+n;det=a.detalle||"";
    }else if(a.estado==="comprobando"){
      c.className="sec";c.disabled=true;c.textContent="Comprobando…";
    }else if(a.estado==="error"){
      c.className="sec warn";c.textContent="No se pudo comprobar";det=a.detalle||"";
    }else{
      c.className="sec";c.textContent="Comprobar archivos";
    }
  }
  $("detail").textContent=det;$("detail").title=det;
  pintarVincular();
  pintarReiniciar();
  ajustar();
}
function sinConexion(){
  $("dot").className="dot";
  $("st").textContent=restarting?"Reiniciando…":"Sin conexión";
  $("big").className="big err";$("big").textContent=restarting?"Reiniciando el servidor…":"Servidor de sync sin respuesta";
  $("pair").disabled=true;$("chk").disabled=true;
  $("hint").textContent="";$("detail").textContent="";
  ajustar();
}
// Red de seguridad: si aun compactado el contenido no entra en el recuadro, se achica
// TODO el conjunto (hasta 70 %) para que se vea entero; recién por debajo de eso scrollea.
const ESCALA_MIN=0.7;
function ajustar(){
  // Nunca debe lanzar: se llama desde pintar(), y un error ahí se leería como "servidor sin respuesta".
  try{
    const w=document.querySelector(".wrap");
    w.style.transform="";w.style.width="";w.style.position="";w.style.top="";w.style.left="";
    document.body.style.overflowY="";
    const W=innerWidth,H=innerHeight,nec=w.scrollHeight;
    if(H<60||nec<=H+1)return;
    const k=Math.max(ESCALA_MIN,H/nec);
    w.style.transformOrigin="0 0";w.style.transform="scale("+k+")";
    w.style.width=(W/k)+"px";w.style.position="absolute";w.style.left="0";
    const h2=w.scrollHeight*k;
    if(h2<=H+1){w.style.top=Math.max(0,(H-h2)/2)+"px";document.body.style.overflowY="hidden"}
    else{w.style.top="0"}
  }catch(e){}
}
addEventListener("resize",ajustar);
async function tick(){
  try{
    const s=await (await fetch("/api/state")).json();
    if(!s.running)throw 0;
    if(restarting){
      if(sawDown||Date.now()-restartAt>20000){restarting=false}
    }
    last=s;pintar(s);
  }catch(e){
    if(restarting)sawDown=true;
    last=null;sinConexion();
  }
}
tick();setInterval(tick,1000);
</script>
</body></html>"""


if __name__ == "__main__":
    sys.exit(main())
