"""Latido hacia el panel de la PC del OBS.

Cada pocos segundos la Consola le avisa al servidor de sync de la otra PC
(POST /heartbeat, con la clave) tres cosas:
  - si su OBS-WebSocket está conectado AHORA (el indicador que importa),
  - quién es (nombre de la PC y puerto de su servidor de sync),
  - cómo están los archivos (comparación de SOLO LECTURA, ver abajo).

Es una conexión SALIENTE de la Consola: funciona aunque la otra PC no pueda
entrar al puerto de esta (firewall, otro programa en el puerto, etc.), que era
lo que dejaba el panel en "Sin respuesta" con la Consola abierta y vinculada.
Si la Consola se cierra, el panel se queda sin latidos y lo dice.

La comparación de archivos (motor.planificar) no copia ni borra nada; pesa
(hashea carpetas), así que corre en otro hilo, al conectar, cada 10 minutos,
al terminar un SINCRONIZAR, cuando el panel la pide (botón "Comprobar
archivos") y nunca mientras hay un sync en curso.
"""
import socket
import threading
import time

from consola_obs import estado as E
from consola_obs.sync import configuracion as cfg_sync
from consola_obs.sync import motor

INTERVALO_SEG = 5.0          # cada cuánto se avisa (el panel da por válido ~15 s)
INTERVALO_LENTO_SEG = 60.0   # si el panel es de una versión sin /heartbeat
RECHEQUEO_SEG = 600.0        # comparación de archivos periódica
REINTENTO_ERROR_SEG = 60.0   # si la comparación falló
TIMEOUT_SEG = 4.0


def resumen_de_plan(plan):
    """Plan de motor.planificar -> resumen que viaja en el latido. Pura.
    subir = falta en la PC del OBS; bajar = falta en esta; borrar = borrados
    que se propagarían (conflictos ya cuentan dentro de subir)."""
    plan = plan or {}
    n_subir = len(plan.get("subir") or [])
    n_bajar = len(plan.get("bajar") or [])
    n_borrar = len(plan.get("borrar_local") or []) + len(plan.get("borrar_remoto") or [])
    partes = []
    if n_subir:
        partes.append(f"{n_subir} por copiar a esa PC")
    if n_bajar:
        partes.append(f"{n_bajar} por copiar a la Consola")
    if n_borrar:
        partes.append(f"{n_borrar} por borrar")
    return {"estado": "diferencias" if partes else "ok",
            "subir": n_subir, "bajar": n_bajar, "borrar": n_borrar,
            "detalle": ", ".join(partes)}


def _comprobar_real(cfg):
    plan, _ctx = motor.planificar(config=cfg, log=lambda _m: None)
    return plan


class Latido:
    """Estado y lógica del latido. Todo lo externo se inyecta (para probar)."""

    def __init__(self, cargar_cfg=None, hacer_cliente=None, leer_obs=None,
                 comprobar=None, es_propia=None, reloj=time.monotonic, log=None):
        self._cargar_cfg = cargar_cfg or cfg_sync.cargar
        self._hacer_cliente = hacer_cliente or self._cliente_real
        self._leer_obs = leer_obs or self._obs_real
        self._comprobar = comprobar or _comprobar_real
        self._es_propia = es_propia or self._es_propia_real
        self._reloj = reloj
        self._log = log or (lambda _m: None)
        self._l = threading.Lock()
        self.estado = "inicio"       # inicio|sin_config|ok|clave_invalida|sin_respuesta|panel_viejo
        self.archivos = {"estado": "pendiente"}
        self._pedido = False         # el panel (o un sync) pidió comparar
        self._ult_chequeo = None
        self._chequeando = False
        self._reintento_en = None
        self._sync_en_curso = False
        self.detener = threading.Event()

    # --- piezas reales
    @staticmethod
    def _cliente_real(ip, puerto, clave):
        return motor.Cliente(ip, puerto, clave, timeout=TIMEOUT_SEG)

    @staticmethod
    def _obs_real():
        return bool(getattr(E, "conectado", False)), str(getattr(E, "host_conectado", "") or "")

    _ips_cache = {"t": 0.0, "ips": set()}

    def _es_propia_real(self, ip):
        ahora = self._reloj()
        c = Latido._ips_cache
        if ahora - c["t"] > 60 or not c["ips"]:
            try:
                from consola_obs import red as mod_red
                c["ips"] = set(mod_red.obtener_todas_ips_locales())
            except Exception:
                c["ips"] = set()
            c["t"] = ahora
        return ip in c["ips"]

    # --- control desde afuera
    def pedir_chequeo(self):
        """Pide comparar archivos en cuanto se pueda (p. ej. al terminar un sync)."""
        with self._l:
            self._pedido = True

    def sync_en_curso(self, activo):
        with self._l:
            self._sync_en_curso = bool(activo)

    # --- un latido
    def _cuerpo(self, puerto):
        obs, obs_host = self._leer_obs()
        try:
            host = socket.gethostname()
        except Exception:
            host = ""
        with self._l:
            arch = dict(self.archivos)
        return {"obs": bool(obs), "obs_host": obs_host, "host": host,
                "port": int(puerto), "archivos": arch}

    def _cambiar(self, nuevo, mensaje=""):
        with self._l:
            previo, self.estado = self.estado, nuevo
        if previo != nuevo and mensaje:
            self._log(mensaje)

    def paso(self):
        """Un latido. Devuelve el estado resultante. Nunca lanza."""
        try:
            cfg = dict(self._cargar_cfg())
            ip = (cfg.get("ip_remota") or "").strip()
            if not ip or self._es_propia(ip):
                self._cambiar("sin_config")
                return "sin_config"
            puerto = int(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO)
            clave = cfg_sync.obtener_api_key(cfg)
            cli = self._hacer_cliente(ip, puerto, clave)
            try:
                resp = cli.latido(self._cuerpo(puerto))
            except Exception as e:
                t = str(e)
                if "HTTP 401" in t or "HTTP 403" in t:
                    self._cambiar("clave_invalida",
                                  f"Sync: el panel de {ip} rechazó la clave del latido: "
                                  "usá 🔗 VINCULAR otra vez.")
                elif "HTTP 404" in t:
                    self._cambiar("panel_viejo",
                                  f"Sync: el panel de {ip} no entiende el latido (versión "
                                  "vieja de sync_server_mini.py): actualizalo allá.")
                else:
                    self._cambiar("sin_respuesta",
                                  f"Sync: sin respuesta del panel de {ip}:{puerto} (latido).")
                return self.estado
            self._cambiar("ok", f"Sync: latido al panel de {ip}:{puerto} activo.")
            if isinstance(resp, dict) and resp.get("comprobar"):
                self.pedir_chequeo()
            self._quizas_comprobar(cfg)
            return "ok"
        except Exception:
            return self.estado

    # --- comparación de archivos (en otro hilo)
    def _toca(self, ahora):
        with self._l:
            if self._chequeando or self._sync_en_curso:
                return False
            if self._pedido or self._ult_chequeo is None:
                return True
            espera = REINTENTO_ERROR_SEG if self.archivos.get("estado") == "error" else RECHEQUEO_SEG
            return ahora - self._ult_chequeo >= espera

    def _quizas_comprobar(self, cfg):
        if not self._toca(self._reloj()):
            return False
        with self._l:
            self._chequeando = True
            self._pedido = False
            self.archivos = {"estado": "comprobando"}
        threading.Thread(target=self._correr_chequeo, args=(cfg,), daemon=True,
                         name="latido-archivos").start()
        return True

    def _correr_chequeo(self, cfg):
        try:
            res = resumen_de_plan(self._comprobar(cfg))
        except Exception as e:
            res = {"estado": "error", "detalle": str(e)[:200]}
        with self._l:
            self.archivos = res
            self._ult_chequeo = self._reloj()
            self._chequeando = False

    # --- hilo
    def bucle(self):
        while not self.detener.is_set():
            est = self.paso()
            self.detener.wait(INTERVALO_LENTO_SEG if est == "panel_viejo" else INTERVALO_SEG)


_unico = None


def instancia(log=None):
    """El latido único de la aplicación."""
    global _unico
    if _unico is None:
        _unico = Latido(log=log)
    return _unico


def iniciar(log=None):
    """Arranca el hilo del latido (una sola vez). Nunca lanza."""
    try:
        lat = instancia(log=log)
        if getattr(lat, "_hilo", None) and lat._hilo.is_alive():
            return lat
        lat._hilo = threading.Thread(target=lat.bucle, daemon=True, name="latido")
        lat._hilo.start()
        return lat
    except Exception:
        return None
