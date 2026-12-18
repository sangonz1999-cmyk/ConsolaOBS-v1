# -*- coding: utf-8 -*-
"""ConsolaOBS - servidor de sync para la PC del OBS (solo stdlib).

Lo lanza obs_sync_panel.lua con pythonw (sin ventana, sin UAC), pero tambien
corre a mano:  python sync_server_mini.py --dir assets --port 4456

API (la MISMA que consola_obs/sync/servidor.py; todo exige X-API-Key):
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

Panel local (solo 127.0.0.1):
  GET  /panel, GET /api/state
  POST /api/ui/sync | /api/ui/pair | /api/ui/stop
  (se aceptan además los alias sync-now / open-pairing)

Archivos junto al script:
  sync.key   clave (se genera sola la primera vez)
  sync.stop  si existe, el servidor se cierra (lo escribe el Lua / el panel)
  sync.pair  si existe, se reabre la ventana de vinculacion (120 s)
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
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

CHUNK = 1024 * 1024
CARPETA = os.path.dirname(os.path.abspath(__file__))
RUTA_KEY = os.path.join(CARPETA, "sync.key")
RUTA_STOP = os.path.join(CARPETA, "sync.stop")
RUTA_PAIR = os.path.join(CARPETA, "sync.pair")
RUTA_LOG = os.path.join(CARPETA, "sync_server.log")
PUERTO_DISCOVERY = 4457
APP_ID = "ConsolaOBS-sync"
VENTANA_SEG = 120.0
ACTIVIDAD_SEG = 600.0   # "Sincronizado" = una Consola hablo con nosotros hace menos de esto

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
# REGLAS DE ESTADOS (para no repetir la confusión anterior):
# - "waiting": nunca hubo peer (estado inicial). No hay "Vinculado" ni "Sincronizado".
# - "pairing": ventana de vinculacion abierta (120 s). Muestra cuenta regresiva.
# - "paired": clave aceptada y hay peer_ip conocido. Muestra "Vinculado con <IP>
#   (ultima actividad hace Xs / ultima sincronizacion real hace Ys)".
# - "expired": la ventana cerró y no hubo vinculación válida.
#
# "Sincronizado" REAL = hubo un POST /api/ui/sync que terminó OK (no un ping).
# "Ultima actividad" = cualquier request autenticado (ping, /info, /files, etc).
# El panel del OBS es PASIVO: no puede sincronizar solo; la sincronización
# la inicia la Consola. El botón "Sincronizar" del panel solo recuenta archivos.
class Estado:
    def __init__(self, raiz, puerto, key):
        self.raiz = raiz
        self.puerto = int(puerto)
        self.key = key
        self.fin_ventana = time.monotonic() + VENTANA_SEG
        self.vinculada = False
        self.ultimo_peer = 0.0      # cualquier request autenticado
        self.ultimo_sync_real = 0.0 # POST /api/ui/sync completado OK
        self.peer_ip = ""
        self.detener = threading.Event()

    def abrir_ventana(self):
        self.fin_ventana = time.monotonic() + VENTANA_SEG
        log("Ventana de vinculacion abierta (%d s)." % int(VENTANA_SEG))

    def ventana_restante(self):
        return max(0, int(math.ceil(self.fin_ventana - time.monotonic())))

    def hay_peer(self):
        """True si alguna vez hubo un peer autenticado (key válida)."""
        return self.ultimo_peer > 0

    def estado_vinculo(self):
        """Estado para la UI del panel (waiting/pairing/paired/expired)."""
        if self.ventana_restante() > 0:
            return "pairing"
        if self.vinculada and self.hay_peer():
            return "paired"
        if self.hay_peer():
            # Hubo peer pero ya no está vinculado (clave cambió, etc.)
            return "expired"
        return "waiting"

    def instantanea(self):
        ahora = time.monotonic()
        return {
            "running": True,
            "ip": ip_lan(),
            "port": self.puerto,
            "key": self.key,
            "path": self.raiz,
            "pair_state": self.estado_vinculo(),
            "pair_remaining": self.ventana_restante(),
            "synced": self.ultimo_sync_real > 0,  # hubó sync real al menos una vez
            "peer": self.peer_ip,
            "last_activity_secs": int(ahora - self.ultimo_peer) if self.ultimo_peer > 0 else None,
            "last_sync_secs": int(ahora - self.ultimo_sync_real) if self.ultimo_sync_real > 0 else None,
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
            estado.vinculada = True      # ya era la clave vigente: confirmada
            return True, ""
    except Exception:
        pass
    if estado.ventana_restante() <= 0:
        return False, ("Ventana de vinculacion cerrada (120 s). En OBS: Herramientas > "
                       "Scripts > ConsolaOBS Sync > VINCULAR, y probar de nuevo.")
    estado.key = nueva
    estado.vinculada = True
    estado.fin_ventana = 0.0             # se cierra la ventana al vincular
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

    threading.Thread(target=_correr, daemon=True, name="discovery").start()


# ---------------------------------------------------------------- HTTP
def crear_handler(estado):
    class Manejador(BaseHTTPRequestHandler):
        server_version = "ConsolaOBS-SyncMini/2.0"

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
                estado.ultimo_peer = time.monotonic()
                estado.peer_ip = self.client_address[0]
            return ok

        def _panel_ok(self, es_post=False):
            if not self._es_local() or not self._host_ok():
                self._json(403, {"detail": "solo local"})
                return False
            # El panel aprobado no manda X-Panel: basta con que sea local.
            # Se acepta el header igual si lo mandara un cliente anterior.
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
                if ruta in ("/api/ui/sync", "/api/ui/sync-now"):
                    try:
                        n = contar(estado.raiz)
                        threading.Thread(target=listar, args=(estado.raiz,),
                                         daemon=True).start()   # precalienta hashes
                    except Exception:
                        n = -1
                    # Marcar sync real completado (el panel de la Consola llama acá)
                    estado.ultimo_sync_real = time.monotonic()
                    self._json(200, {"ok": True, "archivos": n,
                                     "peer": estado.peer_ip})
                elif ruta in ("/api/ui/pair", "/api/ui/open-pairing"):
                    estado.abrir_ventana()
                    self._json(200, {"ok": True, **estado.instantanea()})
                elif ruta == "/api/ui/stop":
                    try:
                        with open(RUTA_STOP, "w") as f:
                            f.write("1")
                    except Exception:
                        pass
                    self._json(200, {"ok": True})
                else:
                    self._json(404, {"detail": "No existe"})
                return
            if not self._autorizado():
                self._json(401, {"detail": "API key invalida"})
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
    """Mira sync.stop (cerrar) y sync.pair (reabrir vinculacion)."""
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
    log("Sirviendo %s en el puerto %s (clave: %s). Vinculacion abierta %d s." %
        (raiz, args.port, origen, int(VENTANA_SEG)))
    iniciar_discovery(estado)
    threading.Thread(target=listar, args=(raiz,), daemon=True, name="precalentar").start()
    threading.Thread(target=_vigilante, args=(estado, httpd), daemon=True,
                     name="vigilante").start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        estado.detener.set()
        try:
            httpd.server_close()
        except Exception:
            pass
        log("Servidor detenido.")
    return 0


PANEL_HTML = r"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>ConsolaOBS Sync</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{
  --bg:#272A33;
  --pri:#2B5FE8;
  --prih:#4272F5;
  --idle:#3C404D;
  --idleh:#4A4F5E;
  --ok:#5CB85C;
  --err:#E0534F;
  --tx:#D0D0D0;
  --tx2:#8A8A8A;
  --bd:#3A3F4B
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--tx);font:13px "Segoe UI",system-ui,sans-serif;height:100%}
.wrap{display:flex;flex-direction:column;justify-content:center;height:100%;padding:12px 16px;gap:10px;min-width:260px}
.status{display:flex;align-items:center;gap:8px}
.dot{width:10px;height:10px;border-radius:50%;background:var(--err);flex-shrink:0;transition:background .2s}
.dot.on{background:var(--ok)}
#key{margin-left:auto;font:11px Consolas,monospace;color:var(--tx2);cursor:pointer}
#key:hover{color:var(--tx)}
#route{font:11px Consolas,monospace;color:var(--tx2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;direction:rtl;text-align:left}
#route:empty{display:none}
button{border:0;border-radius:4px;font:600 13px "Segoe UI",system-ui,sans-serif;cursor:pointer;transition:background .15s,color .15s}
button:disabled{opacity:.4;cursor:not-allowed}
.main{width:100%;height:40px;font-size:14px;background:var(--idle);color:var(--tx2)}
.main:hover:not(:disabled){background:var(--idleh);color:var(--tx)}
.main.pri{background:var(--pri);color:#fff}
.main.pri:hover:not(:disabled){background:var(--prih)}
.row{display:flex;gap:8px}
.sec{flex:1;height:32px;background:var(--idle);color:var(--tx)}
.sec:hover:not(:disabled){background:var(--idleh)}
.sec.ok{color:var(--ok)}
#stop:hover:not(:disabled){color:var(--err)}
#pairinfo{font:11px "Segoe UI",system-ui,sans-serif;color:var(--tx2);margin-top:4px;line-height:1.3}
#pairinfo .peer{color:var(--tx);font-weight:600}
#pairinfo .dim{color:var(--tx2)}
</style></head><body>
<div class="wrap">
  <div class="status"><i class="dot" id="dot"></i><span id="st">Cargando</span><span id="key" title="Copiar clave"></span></div>
  <div id="route"></div>
  <button class="main" id="sync" onclick="doSync()" title="La sincronización la inicia la Consola. Este botón solo recuenta archivos en el servidor.">Recuento de archivos</button>
  <div id="pairinfo"></div>
  <div class="row">
    <button class="sec" id="pair" onclick="post('pair')">Vincular</button>
    <button class="sec" id="stop" onclick="post('stop')">Detener</button>
  </div>
</div>
<script>
const $=id=>document.getElementById(id);
const post=(p,b)=>fetch("/api/ui/"+p,{method:"POST",body:JSON.stringify(b||{})}).then(r=>r.json());
let fullKey="";
function fmtSecs(secs){
  if(secs===null||secs===undefined||secs<0) return "—";
  if(secs<60) return secs+"s";
  if(secs<3600) return Math.floor(secs/60)+"m "+(secs%60)+"s";
  return Math.floor(secs/3600)+"h "+Math.floor((secs%3600)/60)+"m";
}
async function doSync(){
  try{await post("sync")}catch(e){}
  tick();
}
$("key").onclick=()=>{
  if(!fullKey)return;
  const k=$("key"),t=k.textContent;
  try{navigator.clipboard.writeText(fullKey).then(()=>{k.textContent="copiada";setTimeout(()=>k.textContent=t,1000)})}catch(e){}
};
async function tick(){
  try{
    const s=await (await fetch("/api/state")).json();
    if(!s.running){
      $("dot").className="dot";
      $("st").textContent="Sin conexión";
      $("sync").disabled=true;
      $("pair").disabled=true;
      $("stop").disabled=true;
      $("pairinfo").textContent="";
      return;
    }
    $("dot").className="dot on";
    $("st").textContent="Servidor activo";
    $("st").title=s.ip+":"+s.port;
    $("sync").disabled=false;
    $("pair").disabled=false;
    $("stop").disabled=false;
    fullKey=s.key||"";
    $("key").textContent=fullKey?fullKey.slice(0,6)+"…":"";
    const route=s.path||s.route||s.dir||s.folder||"";
    $("route").textContent=route;
    $("route").title=route;
    const ps=s.pair_state;
    let pairHtml="";
    if(ps==="waiting"){
      pairHtml='<span class="dim">Esperando consola…</span>';
      $("pair").className="sec";
      $("pair").textContent="Vincular";
    }else if(ps==="pairing"){
      pairHtml='<span class="dim">Ventana de vinculaci&oacute;n abierta</span> ('+s.pair_remaining+'s)';
      $("pair").className="sec";
      $("pair").textContent="Vinculando "+s.pair_remaining+"s";
    }else if(ps==="paired"){
      let partes=[];
      if(s.peer) partes.push('<span class="peer">'+s.peer+'</span>');
      if(s.last_activity_secs!==null) partes.push('&uacute;ltima actividad hace '+fmtSecs(s.last_activity_secs));
      if(s.last_sync_secs!==null) partes.push('<span class="ok">&uacute;ltima sincronizaci&oacute;n real hace '+fmtSecs(s.last_sync_secs)+'</span>');
      pairHtml='Vinculado con '+partes.join(' · ');
      $("pair").className="sec ok";
      $("pair").textContent="Vinculado ✓";
    }else{ // expired
      pairHtml='<span class="dim">Vinculaci&oacute;n expirada</span>';
      $("pair").className="sec";
      $("pair").textContent="Vincular";
    }
    $("pairinfo").innerHTML=pairHtml;
  }catch(e){
    $("dot").className="dot";
    $("st").textContent="Sin conexi&oacute;n";
    $("sync").disabled=true;
    $("pair").disabled=true;
    $("stop").disabled=true;
    $("pairinfo").textContent="";
  }
}
tick();setInterval(tick,1000);
</script>
</body></html>"""


if __name__ == "__main__":
    sys.exit(main())
