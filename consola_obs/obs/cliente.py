import functools
import re
import time
import unicodedata
from tkinter import messagebox
import obsws_python as obs

try:
    # obsws-python loguea con traceback CADA request fallido, aunque
    # lo manejemos bien (como los 600 esperables de filtros/principales
    # inexistentes): se silencia al cargar la capa OBS. Nuestros
    # diagnósticos propios (prints, messagebox, conexion.log) siguen.
    import logging
    logging.getLogger("obsws_python").setLevel(logging.CRITICAL)
except Exception:
    pass

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import configuracion as mod_configuracion
from consola_obs import red as mod_red
from consola_obs.obs import eventos as mod_obs_eventos


def _ui_tarjeta():
    """Importación DIFERIDA de la interfaz: la capa OBS (y la de audio)
    no deben cargar Tkinter al importarse, o se arma el ciclo
    obs/cliente -> ui/tarjeta_fuente -> obs/cliente y la app no arranca."""
    from consola_obs.ui import tarjeta_fuente as mod
    return mod


class _ClienteOBSSincronizado:
    """Envoltorio fino sobre el ReqClient real: cada llamada a un método
    (get_input_list, set_input_volume, etc.) pasa por _lock_pedidos_obs
    antes de tocar el socket, así nunca hay dos pedidos en simultáneo
    sin importar desde qué hilo se llamen."""

    def __init__(self, cliente_real, host=None, puerto=None, password=""):
        self._cliente_real = cliente_real
        # Se guarda también la conexión: tras un timeout el socket de
        # pedidos queda desfasado (una respuesta vieja se lee como la
        # nueva) y la ÚNICA cura segura es abrir uno nuevo. Sin estos
        # datos no se podía reabrir y el mute/auricular respondía de
        # cualquiera hasta reconectar a mano.
        self._datos_conexion = (host, puerto, password)

    def _reabrir_socket_pedidos(self):
        """Abre un socket de pedidos nuevo y descarta el desfasado.
        Devuelve True si lo logró. Nunca lanza."""
        host, puerto, password = self._datos_conexion
        if host is None or puerto is None:
            return False
        try:
            viejo = self._cliente_real
            nuevo = obs.ReqClient(host=host, port=puerto,
                                  password=password, timeout=5)
            self._cliente_real = nuevo
            try:
                viejo.disconnect()
            except Exception:
                pass
            mod_red.log_conexion(
                "PEDIDOS", "socket de pedidos reabierto tras un corte/timeout")
            return True
        except Exception as e:
            mod_red.log_conexion(
                "PEDIDOS", f"no se pudo reabrir el socket de pedidos: {e!r}")
            return False

    def lote(self, pedidos, tamano=60):
        """Manda varios pedidos en UN viaje (RequestBatch de obs-websocket
        5, que obsws-python no trae). `pedidos` es [(tipo, datos)];
        devuelve [(ok, datos o código)] en el MISMO orden. Un pedido
        rechazado no frena a los demás. Lo usan la resincronización de
        audio y el sondeo de ganancia (eventos.py)."""
        resultados = []
        for desde in range(0, len(pedidos), tamano):
            resultados += self._lote_tramo(pedidos[desde:desde + tamano])
        return resultados

    def _lote_tramo(self, tramo):
        import json as _json
        import random as _random
        id_lote = f"lote-{_random.randint(1, 10**9)}"
        mensaje = {"op": 8, "d": {
            "requestId": id_lote,
            "haltOnFailure": False,
            "executionType": 0,   # en serie, en el orden dado
            "requests": [
                dict({"requestType": tipo, "requestId": str(k)},
                     **({"requestData": datos} if datos else {}))
                for k, (tipo, datos) in enumerate(tramo)
            ],
        }}
        with E._lock_pedidos_obs:
            try:
                ws = self._cliente_real.base_client.ws
                ws.send(_json.dumps(mensaje))
                # El socket de pedidos sólo recibe respuestas: se
                # descartan las de pedidos anteriores hasta encontrar
                # el requestId de ESTE lote.
                for _ in range(20):
                    respuesta = _json.loads(ws.recv())
                    datos = respuesta.get("d") or {}
                    if respuesta.get("op") == 9 and datos.get("requestId") == id_lote:
                        break
                else:
                    raise RuntimeError("OBS no devolvió el lote pedido")
            except Exception:
                if E.conectado:
                    if self._reabrir_socket_pedidos():
                        E._resync_pendiente = True
                    else:
                        E._socket_pedidos_roto = True
                raise
        por_id = {r.get("requestId"): r for r in datos.get("results") or []}
        salida = []
        for k in range(len(tramo)):
            r = por_id.get(str(k)) or {}
            estado = r.get("requestStatus") or {}
            if estado.get("result"):
                salida.append((True, r.get("responseData") or {}))
            else:
                salida.append((False, estado.get("code")))
        return salida

    def __getattr__(self, nombre_attr):
        if nombre_attr.startswith("_"):
            raise AttributeError(nombre_attr)
        atributo = getattr(self._cliente_real, nombre_attr)
        if not callable(atributo):
            return atributo

        def _llamada_con_lock(*args, **kwargs):
            with E._lock_pedidos_obs:
                try:
                    return atributo(*args, **kwargs)
                except obs.error.OBSSDKRequestError:
                    # Error bien formado de OBS (p.ej. 600 "no existe"):
                    # el socket SIGUE sincronizado, no se toca.
                    raise
                except Exception:
                    if nombre_attr == "disconnect" or not E.conectado:
                        raise
                    if self._reabrir_socket_pedidos():
                        E._resync_pendiente = True
                    else:
                        E._socket_pedidos_roto = True
                    raise

        return _llamada_con_lock


def _seguro(funcion):
    """Envuelve un callback de evento de OBS. La librería obsws-python
    NO captura las excepciones de los callbacks: la primera que se
    escapa mata el hilo de eventos EN SILENCIO y la consola queda sorda
    (mute/auricular dejan de actualizarse hasta reconectar). Acá se
    capturan y se anota cuándo llegó el último evento. `functools.wraps`
    conserva __name__, que obsws usa para despachar por nombre."""
    @functools.wraps(funcion)
    def _envuelto(datos):
        E._ultimo_evento_obs = time.monotonic()
        try:
            return funcion(datos)
        except Exception as e:
            try:
                mod_red.log_conexion(
                    "EVENTO", f"error en {funcion.__name__}: "
                              f"{type(e).__name__}: {e}")
            except Exception:
                pass
    return _envuelto


def _host_es_esta_pc(host, ips_resueltas=()):
    """True si el Host de conexión apunta a esta misma PC."""
    try:
        if str(host).strip().lower() in ("localhost", "127.0.0.1", "::1"):
            return True
        propias = set(mod_red.obtener_todas_ips_locales() or [])
        resueltas = set(ips_resueltas or [])
        if any(ip.startswith("127.") or ip == "::1" for ip in resueltas):
            return True
        return bool(propias & (resueltas | {str(host).strip()}))
    except Exception:
        return False


def _version_obs_soportada(version_obs):
    """True si el OBS remoto sirve (28+ con WebSocket 5.x). Lo ilegible
    NO bloquea (devuelve True): ante la duda se conecta igual y los
    errores concretos avisarán. Pura y testeable. Nunca lanza."""
    try:
        mayor = int(str(version_obs or "").strip().split(".")[0])
        return mayor >= 28
    except Exception:
        return True


def _lista_de(respuesta, *nombres):
    """Lee una lista de una respuesta de OBS tolerando todo: respuesta
    None (el servidor contestó OK pero sin datos: típico de OBS viejos
    o cortes a mitad del pedido), campo ausente o con otro nombre.
    Devuelve [] si no hay nada legible. Nunca lanza."""
    try:
        if respuesta is None:
            return []
        valor = mod_obs_eventos._valor(respuesta, *nombres)
        if isinstance(valor, (list, tuple)):
            return list(valor)
        return []
    except Exception:
        return []


def _leer_fuentes_globales_obs():
    """Los canales de audio 'globales' de OBS (Desktop Audio 1/2, Mic/Aux
    1 a 4, los que se eligen desde Configuración > Audio, no desde una
    escena puntual) no son parte de NINGUNA escena: suenan siempre,
    tanto si la escena al aire los tiene como si no, porque OBS los
    mezcla por canal y no como ítem de escena. Como get_scene_item_list()
    nunca los va a devolver, sin este chequeo aparte el programa no podía
    detectarlos como "activos" y los pintaba en gris permanentemente
    (como si estuvieran fuera de la escena), aunque en realidad sonaran
    siempre. Achican esto tratándolos igual que una fuente 'principal':
    siempre cuentan como en escena."""
    try:
        especiales = E.cliente_obs.get_special_inputs()
    except Exception as e:
        print(f"No se pudieron leer las fuentes de audio globales de OBS: {e}")
        return set()

    nombres = set()
    for campo in ("desktop1", "desktop2", "mic1", "mic2", "mic3", "mic4"):
        nombre = mod_obs_eventos._valor(especiales, campo)
        if nombre:
            nombres.add(nombre)
    return nombres


def _nombres_escenas_conocidas():
    """Set con los nombres de todas las escenas (para detectar una escena
    anidada como fuente: OBS la lista como ítem cuyo sourceName es otra
    escena). Nunca lanza: set() si falla."""
    try:
        escenas = _lista_de(E.cliente_obs.get_scene_list(), "scenes", "scenes")
    except Exception:
        return set()
    nombres = set()
    for e in escenas or []:
        try:
            nm = mod_obs_eventos._valor(e, "scene_name", "sceneName")
        except Exception:
            continue
        if nm:
            nombres.add(nm)
    return nombres


def _clave_comparacion(nombre):
    """Clave tolerante para comparar nombres de fuentes: quita tildes,
    mayúsculas, espacios y guiones. Así 'Soundboard_Efectos',
    'soundboard efectos' y 'SOUND-BOARD_EFECTOS' son el mismo nombre.
    Se usa SOLO para comparar: lo que se guarda es el nombre exacto
    que reportó OBS. Nunca lanza."""
    try:
        texto = str(nombre or "").strip().casefold()
        texto = "".join(c for c in unicodedata.normalize("NFKD", texto)
                        if not unicodedata.combining(c))
        # Se quitan los separadores (no se reemplazan por '_') para que
        # 'Soundboard_Efectos' y 'soundboard efectos' den la misma clave.
        return re.sub(r"[\s\-_]+", "", texto)
    except Exception:
        return str(nombre or "").strip().casefold()


def _nombres_internos_objetivo():
    return {_clave_comparacion(C.NOMBRE_FUENTE_EFECTOS),
            _clave_comparacion(C.NOMBRE_FUENTE_MUSICA)}


def detectar_escenas_con_internas(escenas=None):
    """Escenas donde YA están Efectos/Música, con los nombres EXACTOS
    que usa OBS. Es la autodetección de "Escenas permitidas".

    Mira también escenas metidas como fuente (Agregar > Escena) y
    grupos, reutilizando expandir_escena_a_fuentes: antes sólo se
    miraba el primer nivel y una escena anidada nunca se detectaba.
    Cuenta la PRESENCIA del item (aunque tenga el 'ojito' apagado):
    la lista blanca dice DÓNDE pueden estar, no si están activos.

    `escenas` permite pasar la lista de nombres (para pruebas); si no
    se da, se lee de OBS. Nunca lanza."""
    try:
        conocidas = set(escenas) if escenas is not None else _nombres_escenas_conocidas()
    except Exception:
        conocidas = set()
    objetivo = _nombres_internos_objetivo()
    halladas = set()
    for escena in sorted(conocidas):
        if not escena:
            continue
        try:
            _activos, orden = expandir_escena_a_fuentes(escena, conocidas)
        except Exception:
            continue
        if any(_clave_comparacion(n) in objetivo for n in orden):
            halladas.add(escena)
    return halladas


def adoptar_escenas_detectadas(escenas=None, coleccion=None):
    """Detecta y AGREGA escenas a `escenas_permitidas` de la colección
    al aire. NUNCA quita lo que el usuario tildó a mano (ni aunque la
    escena ya no tenga Efectos/Música): la detección es sólo ayuda.

    Compara con _clave_comparacion para no guardar dos veces la misma
    escena con distinta capitalización. Devuelve (agregadas, todas).
    Nunca lanza."""
    col = coleccion
    if not col:
        try:
            _lista_col, col = _leer_coleccion_actual()
        except Exception:
            col = ""
        col = col or str(getattr(E, "coleccion_actual", "") or "")

    def _actuales():
        mapa = getattr(E, "escenas_permitidas", None)
        if not isinstance(mapa, dict):
            return set()
        return set(mapa.get(col) or [])

    if not E.conectado:
        return set(), _actuales()
    try:
        detectadas = detectar_escenas_con_internas(escenas)
    except Exception:
        detectadas = set()
    if not detectadas or not col:
        return set(), _actuales()
    # Migra primero la config vieja (lista plana) para no pisar tildes
    # del usuario hechas con una versión anterior.
    try:
        _ui_tarjeta()._migrar_permitidas_legacy()
    except Exception:
        pass
    if not isinstance(getattr(E, "escenas_permitidas", None), dict):
        E.escenas_permitidas = {}
    grupo = E.escenas_permitidas.get(col)
    if not isinstance(grupo, set):
        grupo = set(grupo or [])
        E.escenas_permitidas[col] = grupo
    ya = {_clave_comparacion(n) for n in grupo}
    agregadas = set()
    for escena in sorted(detectadas):
        if _clave_comparacion(escena) in ya:
            continue
        grupo.add(escena)
        agregadas.add(escena)
    if agregadas:
        try:
            _ui_tarjeta()._guardar_permitidas()
        except Exception:
            pass
        try:
            mod_red.log_conexion(
                "FUENTES",
                f"escenas permitidas detectadas solas en '{col}': "
                + ", ".join(sorted(agregadas)))
        except Exception:
            pass
    return agregadas, set(grupo)


def _es_item_grupo(item):
    """True si el ítem es un grupo (hay que expandirlo con
    get_group_scene_item_list). Tolerante a dict/objeto y a ambos
    nombres de campo."""
    try:
        val = mod_obs_eventos._valor(item, "is_group", "isGroup")
        if val is True:
            return True
        if isinstance(val, (int, float)) and int(val) == 1:
            return True
    except Exception:
        pass
    return False


def _es_item_escena(item, escenas_conocidas):
    """True si el ítem es una escena anidada (Agregado como fuente con
    Agregar > Escena). Se detecta por sourceType que contenga SCENE o,
    como respaldo, porque el nombre existe en la lista de escenas."""
    try:
        tipo = mod_obs_eventos._valor(item, "source_type", "sourceType")
        if isinstance(tipo, str) and "SCENE" in tipo.upper():
            return True
    except Exception:
        pass
    try:
        nm = mod_obs_eventos._valor(item, "source_name", "sourceName")
        if nm and escenas_conocidas and nm in escenas_conocidas:
            return True
    except Exception:
        pass
    return False


def _listar_items_contenedor(nombre):
    """Lista los ítems de una escena o grupo, probando primero como
    escena y después como grupo (en OBS un grupo también responde a
    get_group_scene_item_list). Devuelve [] si falla. Nunca lanza."""
    try:
        items = _lista_de(E.cliente_obs.get_scene_item_list(nombre),
                          "scene_items", "sceneItems")
        # Un grupo NO responde como escena: algunos OBS devuelven []
        # en vez de error. Sin este chequeo, un grupo nunca se expandía
        # y las fuentes adentro no se veían (ni se detectaban).
        if items:
            return items
    except Exception:
        pass
    try:
        return _lista_de(E.cliente_obs.get_group_scene_item_list(nombre),
                         "scene_items", "sceneItems")
    except Exception:
        return []


def expandir_escena_a_fuentes(nombre_raiz, escenas_conocidas=None):
    """Expande una escena al aire a (activos, orden) incluyendo fuentes
    anidadas: escenas agregadas como fuente (Agregar > Escena) y grupos.

    Antes sólo se miraba el primer nivel de get_scene_item_list(), así
    que un audio de navegador/Brave metido dentro de una escena anidada
    o de un grupo nunca aparecía en escena_actual_nombres y la tarjeta
    quedaba en gris aunque sonara al aire.

    - activos: set de sourceName con cadena de 'ojitos' prendida hasta
      la raíz (si el padre está apagado, el hijo no cuenta aunque él
      esté prendido).
    - orden: lista en orden de aparición (padres antes que hijos),
      incluye también los apagados (igual que antes, para el borde
      blanco / criterio de escena).
    Nunca lanza."""
    activos = set()
    orden = []
    if not nombre_raiz:
        return activos, orden
    try:
        if escenas_conocidas is None:
            escenas_conocidas = _nombres_escenas_conocidas()
    except Exception:
        escenas_conocidas = set()
    visitados = set()
    # Pila DFS: (nombre_contenedor, padre_habilitado). Se marca visitado
    # al desapilar para evitar ciclos (A contiene B, B contiene A).
    pila = [(nombre_raiz, True)]
    try:
        visitados.add(nombre_raiz)
    except Exception:
        pass
    while pila:
        try:
            contenedor, padre_on = pila.pop()
        except Exception:
            break
        try:
            items = _listar_items_contenedor(contenedor)
        except Exception:
            items = []
        for it in items or []:
            try:
                nm = mod_obs_eventos._valor(it, "source_name", "sourceName")
                hab = mod_obs_eventos._valor(it, "scene_item_enabled", "sceneItemEnabled")
            except Exception:
                continue
            if not nm:
                continue
            try:
                if nm not in orden:
                    orden.append(nm)
            except Exception:
                pass
            cadena_on = bool(padre_on and hab)
            if cadena_on:
                try:
                    activos.add(nm)
                except Exception:
                    pass
            # ¿Contenedor anidable? Grupo o escena anidada.
            try:
                es_cont = _es_item_grupo(it) or _es_item_escena(it, escenas_conocidas)
            except Exception:
                es_cont = False
            if es_cont and nm not in visitados:
                try:
                    visitados.add(nm)
                except Exception:
                    pass
                # Aunque el padre esté apagado se expande igual para el
                # orden, pero los hijos no contarán como activos porque
                # la cadena ya viene apagada.
                pila.append((nm, cadena_on))
    return activos, orden


def _leer_coleccion_actual():
    """(lista, actual) de colecciones de escenas de OBS. La respuesta
    trae el nombre de la actual junto a la lista (currentScene-
    CollectionName). Nunca lanza: ([], "") si falla."""
    try:
        respuesta = E.cliente_obs.get_scene_collection_list()
    except Exception as e:
        print(f"No se pudieron leer las colecciones de escenas: {e}")
        return [], ""
    try:
        actual = mod_obs_eventos._valor(
            respuesta, "current_scene_collection_name",
            "currentSceneCollectionName") or ""
    except Exception:
        actual = ""
    try:
        lista = mod_obs_eventos._valor(
            respuesta, "scene_collections", "sceneCollections") or []
    except Exception:
        lista = []
    return lista, actual


def _refrescar_membresia_escena():
    """Vuelve a leer qué fuentes están presentes Y activas en la escena
    que está al aire ahora mismo, para poder mostrar en gris las que no
    lo están. Se llama al conectar, al actualizar fuentes, y cada vez
    que la escena activa cambia (evento de OBS). Con generación: si dos
    refrescos se enciman, el viejo no pisa al nuevo. Cada paso tolera
    fallos por separado para no abortar todo."""
    if not E.conectado:
        return
    try:
        E._gen_membresia_escena = int(getattr(E, "_gen_membresia_escena", 0) or 0) + 1
        gen = E._gen_membresia_escena
    except Exception:
        gen = None
    try:
        respuesta_escena = E.cliente_obs.get_current_program_scene()
        escena_actual = mod_obs_eventos._valor(
            respuesta_escena,
            "current_program_scene_name", "currentProgramSceneName",
            "scene_name", "sceneName"
        )
    except Exception as e:
        print(f"No se pudo actualizar la escena activa: {e}")
        return
    try:
        E.escena_actual_nombre = escena_actual or ""
    except Exception:
        pass
    # Colección: si cambió, cambiaron TODAS las escenas y TODAS las
    # fuentes → refresco completo de la lista (agrupado, no uno por
    # evento). Sin cambio no se hace nada de más.
    try:
        _lista_col, coleccion = _leer_coleccion_actual()
        if coleccion and coleccion != getattr(E, "coleccion_actual", ""):
            E.coleccion_actual = coleccion
            try:
                mod_red.log_conexion("FUENTES", f"colección '{coleccion}': refresco completo")
            except Exception:
                pass
            try:
                mod_obs_eventos._programar_refresco_lista_fuentes()
            except Exception:
                pass
    except Exception:
        pass
    nombres_en_escena = set()
    orden_escena = []
    try:
        escenas_conocidas = _nombres_escenas_conocidas()
    except Exception:
        escenas_conocidas = set()
    if escena_actual:
        try:
            activos, orden = expandir_escena_a_fuentes(escena_actual, escenas_conocidas)
            nombres_en_escena |= activos
            for nm in orden:
                if nm not in orden_escena:
                    orden_escena.append(nm)
        except Exception as e:
            print(f"No se pudieron listar los ítems de '{escena_actual}': {e}")
    try:
        globales = _leer_fuentes_globales_obs()
    except Exception:
        globales = set()
    try:
        nombres_en_escena |= globales
    except Exception:
        pass
    try:
        for g in sorted(globales or set()):
            if g not in orden_escena:
                orden_escena.append(g)
    except Exception:
        pass
    # Modo estudio: la preview también suena al lado del programa.
    try:
        en_estudio = False
        try:
            resp_estudio = E.cliente_obs.get_studio_mode_enabled()
            en_estudio = bool(mod_obs_eventos._valor(resp_estudio, "studio_mode_enabled", "studioModeEnabled"))
        except Exception:
            en_estudio = False
        if en_estudio:
            try:
                resp_previa = E.cliente_obs.get_current_preview_scene()
                escena_previa = mod_obs_eventos._valor(
                    resp_previa, "current_preview_scene_name", "currentPreviewSceneName",
                    "scene_name", "sceneName")
            except Exception:
                escena_previa = None
            if escena_previa and escena_previa != escena_actual:
                try:
                    activos_prev, orden_prev = expandir_escena_a_fuentes(
                        escena_previa, escenas_conocidas)
                    nombres_en_escena |= activos_prev
                    for nm in orden_prev:
                        if nm not in orden_escena:
                            orden_escena.append(nm)
                except Exception as e:
                    print(f"No se pudieron listar los ítems de preview '{escena_previa}': {e}")
    except Exception:
        pass
    try:
        mod_red.log_conexion("FUENTES", f"escena '{escena_actual}': "
                             f"{len(orden_escena)} ítems, {len(nombres_en_escena)} activos")
    except Exception:
        pass
    try:
        if gen is not None and int(getattr(E, "_gen_membresia_escena", 0) or 0) != gen:
            return
    except Exception:
        pass
    try:
        E.ventana.after(0, lambda: _aplicar_membresia_escena(nombres_en_escena, orden_escena))
    except Exception:
        pass
    # La escena al aire cambió (o se releyó): las internas tienen que
    # estar ahí para que efectos/música suenen. En hilo aparte porque
    # este camino también lo usa la vigilancia desde el hilo de UI.
    try:
        import threading as _th
        _th.Thread(target=asegurar_internas_en_escena_actual, daemon=True).start()
    except Exception:
        pass


def _aplicar_membresia_escena(nombres_en_escena, orden_escena=None):
    E.escena_actual_nombres = nombres_en_escena
    E.escena_actual_obtenida = True
    try:
        E.orden_escena_actual = list(orden_escena or [])
    except Exception:
        pass
    for nombre in list(E.fuentes.keys()):
        try:
            _ui_tarjeta()._actualizar_estado_gris(nombre)
        except Exception:
            pass
    try:
        _ui_tarjeta()._refrescar_titulo_escena()
    except Exception:
        pass
    try:
        _ui_tarjeta()._reubicar_si_hay_criterio()
    except Exception:
        pass


def conectar_obs():

    if E.conectado:
        desconectar_obs()
        return

    host = E.entrada_host.get().strip() or "localhost"
    texto_puerto = E.entrada_puerto.get().strip() or "4455"
    password = E.entrada_password.get()
    paso = "INICIO"

    try:
        puerto = int(texto_puerto)
    except ValueError:
        mod_red.log_conexion("INICIO", f"puerto invalido {texto_puerto!r}")
        messagebox.showerror("Puerto inválido", "El puerto debe ser un número.")
        return

    try:
        _ip_propia = mod_red.obtener_ip_local() or "(no detectada)"
    except Exception:
        _ip_propia = "(no detectada)"
    mod_red.log_conexion("INICIO", f"host={host} puerto={puerto} pass_len={len(password or '')} mi_ip={_ip_propia}")

    # 1) Resolver el host (DNS / IP). Si esto falla, ni se intenta el socket.
    paso = "RESOLVER_HOST"
    try:
        import socket as _socket
        _info = _socket.getaddrinfo(host, puerto, type=_socket.SOCK_STREAM)
        _ips = sorted({x[4][0] for x in _info})
        mod_red.log_conexion("RESOLVER_HOST", f"OK {host} -> {_ips}")
    except Exception as e:
        mod_red.log_conexion("RESOLVER_HOST", f"FALLO no se pudo resolver {host!r}: {e!r}")
        E.conectado = False
        messagebox.showerror(
            "Error de conexión",
            f"No se pudo resolver el Host {host!r}.\nRevisá que sea una IP (ej. 192.168.1.76) o 'localhost'.\n\nDetalle: {e}\n(Más detalle en la terminal y en config/conexion.log)",
        )
        return

    # Firewall automático (mejor esfuerzo, sin frenar la conexión):
    # en la PC del OBS el puerto tiene que estar permitido inbound.
    # Si ya existe la regla no hace nada; si falta y no hay admin,
    # solo queda registrado para avisar en el error.
    paso = "FIREWALL"
    try:
        ok_fw, admin_fw, msg_fw = mod_red.asegurar_regla_firewall(puerto)
        mod_red.log_conexion("FIREWALL", f"ok={ok_fw} necesita_admin={admin_fw} {msg_fw}")
    except Exception as e:
        mod_red.log_conexion("FIREWALL", f"no se pudo chequear: {e!r}")

    try:
        paso = "REQCLIENT_CONNECT"
        mod_red.log_conexion(paso, f"conectando ReqClient a {host}:{puerto} timeout=5 ...")
        nuevo_cliente = obs.ReqClient(host=host, port=puerto, password=password, timeout=5)
        mod_red.log_conexion(paso, "OK socket TCP + handshake websocket")

        paso = "GET_VERSION"
        mod_red.log_conexion(paso, "pidiendo get_version ...")
        _ver = nuevo_cliente.get_version()
        _vobs, _vws = "?", "?"
        try:
            _vobs = getattr(_ver, "obs_version", "?")
            _vws = getattr(_ver, "obs_websocket_version", "?")
            mod_red.log_conexion(paso, f"OK obs={_vobs} websocket={_vws} (auth correcta)")
        except Exception:
            mod_red.log_conexion(paso, "OK (sin detalle de version)")
        # Plataforma del OBS (windows/linux/macos): sirve para validar
        # la Carpeta OBS (una ruta D:\... en un OBS Linux nunca anda).
        try:
            E.plataforma_obs = str(getattr(_ver, "platform", "") or "").strip().lower()
        except Exception:
            E.plataforma_obs = ""
        if getattr(E, "plataforma_obs", ""):
            mod_red.log_conexion(paso, f"plataforma OBS: {E.plataforma_obs}")
        # Puerta de versión: la consola necesita OBS 28+ (WebSocket 5.x
        # integrado). Con un OBS viejo la lista de fuentes llega vacía o
        # malformada y nada funciona: se avisa claro (no se bloquea, por
        # si el número viene en un formato raro).
        if not _version_obs_soportada(_vobs):
            try:
                mod_red.log_conexion(paso, f"OBS viejo o ilegible ({_vobs}): aviso")
            except Exception:
                pass
            messagebox.showwarning(
                "OBS desactualizado",
                f"Ese OBS es la versión {_vobs} y la consola necesita OBS 28 o más "
                "nuevo (con WebSocket 5.x).\n\nActualizá OBS en la otra PC "
                "(Ayuda > Buscar actualizaciones) y volvé a conectar: con "
                "versiones viejas la lista de fuentes llega vacía y nada funciona.")
        # Lista de tipos de fuente que trae ese OBS: sirve para elegir
        # kinds creables sin adivinar (y para diagnosticar 605).
        try:
            _rk = nuevo_cliente.get_input_kind_list(True)
            _ks = None
            try:
                _ks = list(getattr(_rk, "input_kinds", None) or [])
            except Exception:
                _ks = None
            if not _ks:
                try:
                    _ks = list(_rk.get("inputKinds", []) or [])
                except Exception:
                    _ks = None
            if _ks:
                mod_red.log_conexion(paso, f"kinds OBS ({len(_ks)}): {sorted(str(k) for k in _ks)}")
        except Exception as e:
            mod_red.log_conexion(paso, f"kinds OBS: no se pudieron listar ({e!r})")

        paso = "EVENTCLIENT_CONNECT"
        mod_red.log_conexion(paso, f"conectando EventClient a {host}:{puerto} ...")
        nuevo_cliente_eventos = obs.EventClient(
            host=host, port=puerto, password=password,
            subs=(
                obs.Subs.LOW_VOLUME | obs.Subs.INPUTVOLUMEMETERS |
                obs.Subs.INPUTS | obs.Subs.SCENES | obs.Subs.SCENEITEMS |
                obs.Subs.FILTERS | obs.Subs.MEDIAINPUTS | obs.Subs.GENERAL
            )
        )
        mod_red.log_conexion(paso, "OK")
        paso = "REGISTRO_CALLBACKS"
        # Todos van por _seguro: si un evento trae un campo raro, se
        # registra y se sigue; antes se moría el hilo de eventos entero.
        for _nombre_cb in (
            "on_input_volume_meters", "on_media_input_playback_started",
            "on_media_input_playback_ended", "on_scene_created",
            "on_current_program_scene_changed",
            "on_current_scene_collection_changed",
            "on_scene_item_enable_state_changed", "on_scene_item_created",
            "on_scene_item_removed", "on_input_created", "on_input_removed",
            "on_input_mute_state_changed", "on_input_volume_changed",
            "on_input_audio_monitor_type_changed", "on_input_name_changed",
            "on_source_filter_created", "on_source_filter_removed",
            "on_source_filter_enable_state_changed",
            "on_source_filter_list_reindexed", "on_source_filter_name_changed",
        ):
            _cb = getattr(mod_obs_eventos, _nombre_cb, None)
            if callable(_cb):
                nuevo_cliente_eventos.callback.register(_seguro(_cb))

    except Exception as e:
        import traceback as _tb
        try:
            _detalle_tb = "".join(_tb.format_exception(type(e), e, e.__traceback__)).strip()[-2000:]
        except Exception:
            _detalle_tb = ""
        mod_red.log_conexion(paso, f"FALLO en {paso}: {type(e).__name__}: {e}")
        if _detalle_tb:
            mod_red.log_conexion(paso, f"traceback: {_detalle_tb}")
        E.conectado = False
        try:
            texto = mod_red.mensaje_error_conexion(e, host, puerto)
        except Exception:
            texto = f"No se pudo conectar a OBS.\n\n{e}"
        texto += f"\n\n(Falló en paso {paso}. Detalle en la terminal y en config/conexion.log)"
        messagebox.showerror("Error de conexión", texto)
        return

    # Música en PC: antes de marcar la conexión se avisa a musica.py para
    # que el sondeo no vea la fuente de OBS vacía y corte el audio local
    # mientras se decide cómo sincronizarlos.
    try:
        from consola_obs.audio import musica as mod_audio_musica_conexion
        mod_audio_musica_conexion.antes_de_conectar_obs()
    except Exception:
        pass
    E.cliente_obs = _ClienteOBSSincronizado(nuevo_cliente, host, puerto, password)
    E.cliente_eventos = nuevo_cliente_eventos
    E.conectado = True
    E.host_conectado = host
    E._base_obs_dudosa = False
    E._base_adoptada = False
    try:
        refrescar = getattr(E, "refrescar_hint_base_obs", None)
        if refrescar:
            refrescar()
    except Exception:
        pass
    # Sincroniza el audio local de la PC con lo que tenga OBS (en un
    # hilo; OBS manda y no se le toca nada). Ver musica.al_conectar_obs.
    try:
        mod_audio_musica_conexion.al_conectar_obs()
    except Exception as e:
        mod_red.log_conexion("SYNC", f"no se pudo sincronizar la música local: {e!r}")
    mod_red.log_conexion("EXITO", f"conectado a {host}:{puerto}, config guardada")

    # Autodetección al conectar: si el OBS ya tiene Efectos/Música en
    # alguna escena (incluso anidada), se tilda sola. Es aditiva: lo
    # tildado a mano nunca se quita. En hilo porque lista escenas.
    try:
        import threading as _th
        _th.Thread(target=adoptar_escenas_detectadas, daemon=True,
                   name="detectar-permitidas").start()
    except Exception:
        pass

    mod_configuracion.guardar_config_conexion(host, puerto, password)
    _guardar_base_obs_del_campo()
    actualizar_estado_conexion()
    _ui_tarjeta().actualizar()


def _guardar_base_obs_del_campo():
    """Guarda la Carpeta OBS del campo, pero NUNCA pisa una base buena
    con un campo vacío (eso borraba lo aprendido solo con reconectar).
    Devuelve lo guardado o None."""
    try:
        texto = (E.entrada_base_obs.get() or "").strip()
    except Exception:
        return None
    if not texto:
        return None
    try:
        mod_configuracion.guardar_config_interfaz({"carpeta_base_obs": texto})
    except Exception:
        return None
    return texto


def _desconectar_solo_red():
    """Suelta los sockets y limpia referencias, SIN tocar widgets (para
    el cierre de la app, que ya destruyó la ventana). Nunca lanza."""
    try:
        from consola_obs.audio import musica as mod_audio_musica
        mod_audio_musica.detener_y_vaciar_musica()
    except Exception:
        pass
    try:
        E.conectado = False
    except Exception:
        pass
    try:
        E.host_conectado = None
    except Exception:
        pass
    try:
        E.plataforma_obs = ""
    except Exception:
        pass
    for cliente in (E.cliente_obs, E.cliente_eventos):
        try:
            if cliente is not None:
                cliente.disconnect()
        except Exception:
            pass
    try:
        E.cliente_obs = None
    except Exception:
        pass
    try:
        E.cliente_eventos = None
    except Exception:
        pass


def _reconectar_con_lo_guardado():
    """Clic sobre el cartel de estado: reconecta con el host/puerto/
    contraseña que quedaron guardados de la última conexión exitosa.

    No es un atajo a conectar_obs() sin más, porque conectar_obs() es un
    interruptor: si ya hay conexión desconecta. Y el cartel se usa
    justamente para reconectar, así que acá se decide:

    - ya conectado -> no hace nada (cortar la conexión sigue siendo el
      botón explícito de Ajustes);
    - sin configuración guardada -> no hay nada con qué reconectar, así
      que abre Ajustes en Conexión en vez de adivinar un host;
    - si falla, el error lo muestra conectar_obs() como siempre."""
    if getattr(E, "conectado", False):
        return
    if not mod_configuracion.hay_config_conexion_guardada():
        try:
            from consola_obs.ui import cabecera as mod_ui_cabecera
            mod_ui_cabecera.abrir_ajustes("Conexión")
        except Exception:
            pass
        return
    datos = mod_configuracion.cargar_config_conexion() or {}
    host = str(datos.get("host") or "localhost").strip() or "localhost"
    puerto = str(datos.get("puerto") or "4455").strip() or "4455"
    password = datos.get("password") or ""
    # conectar_obs() lee de los campos de Ajustes: se rellenan para que
    # conecte con lo guardado y para que el usuario vea de dónde salió.
    try:
        E.entrada_host.delete(0, "end")
        E.entrada_host.insert(0, host)
        E.entrada_puerto.delete(0, "end")
        E.entrada_puerto.insert(0, puerto)
        E.entrada_password.delete(0, "end")
        if password:
            E.entrada_password.insert(0, password)
    except Exception:
        pass
    conectar_obs()


def desconectar_obs():

    # La música sigue sonando en OBS: no se detiene al desconectar.
    # Al reconectar, el sondeo sincroniza el estado automáticamente.

    E.conectado = False
    E.host_conectado = None
    E.plataforma_obs = ""

    for cliente in (E.cliente_obs, E.cliente_eventos):
        try:
            if cliente is not None:
                cliente.disconnect()
        except Exception:
            pass

    E.cliente_obs = None
    E.cliente_eventos = None

    for nombre in list(E.fuentes.keys()):
        E.fuentes[nombre]["tarjeta_sombra"].destroy()
        del E.fuentes[nombre]
    E.niveles_actuales.clear()
    E.niveles_crudos.clear()
    E.niveles_entrada.clear()
    E.niveles_antes_mute.clear()
    E.ultima_vez_saturado.clear()
    E.orden_fuentes.clear()
    E.escena_actual_nombres = set()
    E.escena_actual_obtenida = False
    try:
        E.coleccion_actual = ""
    except Exception:
        pass

    actualizar_estado_conexion()


def copiar_ip_local():
    """Copia 'mi IP LAN' al portapapeles: es la que hay que poner como
    Host en LA OTRA PC."""
    try:
        ip = mod_red.obtener_ip_local()
    except Exception:
        ip = ""
    if not ip:
        messagebox.showwarning(
            "Sin IP local",
            "No pude detectar una IP de red local.\n"
            "Conectate a la misma WiFi/red y probá de nuevo,\n"
            "o ejecutá 'ipconfig' para ver tu IPv4.",
        )
        return
    try:
        E.ventana.clipboard_clear()
        E.ventana.clipboard_append(ip)
    except Exception:
        pass
    messagebox.showinfo(
        "IP copiada",
        f"Tu IP en esta red es {ip} (copiada).\n\n"
        "En LA OTRA PC poné esa IP en Ajustes → Host.\n"
        "Acá dejá localhost si el OBS está en esta misma PC.",
    )


def abrir_firewall_ahora():
    """Botón '🛡 Firewall': crea la regla inbound para el puerto actual."""
    try:
        texto_puerto = E.entrada_puerto.get().strip() or "4455"
        puerto = int(texto_puerto)
    except ValueError:
        messagebox.showerror("Puerto inválido", "El puerto debe ser un número.")
        return
    ok, necesita_admin, mensaje = mod_red.asegurar_regla_firewall(puerto)
    if ok:
        messagebox.showinfo("Firewall", mensaje)
    elif necesita_admin:
        messagebox.showwarning(
            "Hace falta administrador",
            f"{mensaje}\n\n"
            "Cerrá el programa y abrilo con 'Ejecutar como administrador',\n"
            f"apretá CONECTAR o el botón Firewall una vez, y listo.\n"
            f"(Puerto {puerto} TCP entrante).",
        )
    else:
        messagebox.showerror("Firewall", mensaje)


def actualizar_estado_conexion():
    if E.conectado:
        E.estado.config(text="● CONECTADO", fg=E.color_acento())
        E.estado_chip.config(highlightbackground=E.color_acento())
        E.boton_conectar.config(text="DESCONECTAR", bg="#ff5567", activebackground="#cb3542")
    else:
        E.estado.config(text="● DESCONECTADO", fg="#ff5d6c")
        E.estado_chip.config(highlightbackground="#3f4a5e")
        E.boton_conectar.config(text="CONECTAR", bg=E.color_acento(), activebackground=E.color_acento_claro())


def _sesion_efecto_activa():
    """Hay un efecto sonando o apagándose (la sesión es dueña del
    transporte): el refresco no debe tocarlo."""
    try:
        return E._sesion_reproduccion.get("indice") is not None
    except Exception:
        return False


def _musica_ociosa():
    """True si la música está detenida (se puede ordenar sin pisar
    nada). Sonando/pausada/abriendo: manos afuera (vaciarle el archivo
    la pausaría y perdería la posición)."""
    try:
        from consola_obs.audio import musica as mod_audio_musica
        # Si OBS suena un tema ajeno a la biblioteca (el programa no lo
        # controla) no está "ociosa": no se vacía ni se frena.
        if mod_audio_musica._sesion.get("obs_ajeno"):
            return False
        return mod_audio_musica._sesion.get("estado") == "DETENIDA"
    except Exception:
        return True


def _nombre_programa_actual():
    """Nombre de la escena que está al aire ahora mismo ('' si no se
    puede leer). El audio sólo sale por esa escena: es la única que el
    programa necesita tocar."""
    try:
        respuesta = E.cliente_obs.get_current_program_scene()
        return mod_obs_eventos._valor(
            respuesta, "current_program_scene_name", "currentProgramSceneName",
            "scene_name", "sceneName") or ""
    except Exception as e:
        print(f"No se pudo leer la escena activa: {e}")
        return ""


def _lista_blanca_activa():
    """True si hay ALGÚN tilde en ALGUNA colección. Si nadie tildó nada
    todavía, no hay nada que proteger: la escena al aire vale (si no,
    con una colección nueva nada suena ni se crea y parece todo roto).
    En cuanto se tilda la primera, rige estricto."""
    try:
        mapa = getattr(E, "escenas_permitidas", None) or {}
        return bool(isinstance(mapa, dict)
                    and any(mapa.get(col) for col in mapa))
    except Exception:
        return False


def _avisar_fallback_permitidas():
    """Avisa una vez por sesión que, sin tildes, vale la escena al aire."""
    try:
        if getattr(E, "_aviso_permitidas_vacias", False):
            return
        E._aviso_permitidas_vacias = True
        mod_red.log_conexion(
            "FUENTES",
            "sin escenas tildadas en permitidas: vale la del aire "
            "(tildá en ✅ Escenas permitidas para proteger)")
    except Exception:
        pass


def _permitidas_actuales():
    """Set permitido para la colección al aire (vacío si no se sabe).
    Clave por colección porque los nombres se repiten entre colecciones
    y entre PCs: un set global tildaría homónimas sin configurar."""
    try:
        col = str(getattr(E, "coleccion_actual", "") or "")
        mapa = getattr(E, "escenas_permitidas", None) or {}
        if isinstance(mapa, dict) and col:
            return set(mapa.get(col) or set())
    except Exception:
        pass
    return set()


def _escena_permitida(nombre_escena):
    """True si la escena está tildada para la colección al aire (sólo
    ahí pueden estar Efectos/Música). Sin colección o sin tildes =
    ninguna (cierra por defecto). Pura respecto a red. Nunca lanza."""
    try:
        return bool(nombre_escena) and nombre_escena in _permitidas_actuales()
    except Exception:
        return False


def programa_actual_permitido():
    """True si la escena que está al aire AHORA está permitida (lectura
    en vivo: sólo para hilos, nunca desde el hilo de UI). Sin ningún
    tilde en ningún lado, la del aire vale (ver _lista_blanca_activa)."""
    try:
        if not _lista_blanca_activa():
            _avisar_fallback_permitidas()
            return bool(_nombre_programa_actual())
        return _escena_permitida(_nombre_programa_actual())
    except Exception:
        return False


def _asegurar_item_en_escena(nombre_fuente, escena):
    """Asegura el ÍTEM de una fuente (que ya existe como input) en UNA
    escena puntual: si falta se agrega activado; si está deshabilitado
    ('ojito' apagado) se habilita. No crea inputs ni toca ninguna otra
    escena. Sólo en escenas permitidas (en las demás devuelve False sin
    tocar nada); sin ningún tilde, la del aire vale. Serializada con
    _lock_sincronizar_escenas para no duplicar el ítem si dos hilos la
    piden a la vez. Devuelve True si quedó bien."""
    if not E.conectado or not escena or not nombre_fuente:
        return False
    if not _escena_permitida(escena) and _lista_blanca_activa():
        return False
    if not _lista_blanca_activa():
        _avisar_fallback_permitidas()
    with E._lock_sincronizar_escenas:
        try:
            items = _lista_de(E.cliente_obs.get_scene_item_list(escena),
                              "scene_items", "sceneItems")
        except Exception as e:
            print(f"No se pudieron listar los ítems de '{escena}': {e}")
            return False
        item_existente = None
        for it in items or []:
            try:
                if mod_obs_eventos._valor(it, "source_name", "sourceName") == nombre_fuente:
                    item_existente = it
                    break
            except Exception:
                continue
        try:
            if item_existente is None:
                E.cliente_obs.create_scene_item(escena, nombre_fuente, True)
            elif not mod_obs_eventos._valor(item_existente, "scene_item_enabled", "sceneItemEnabled"):
                item_id = mod_obs_eventos._valor(item_existente, "scene_item_id", "sceneItemId")
                if item_id is not None:
                    E.cliente_obs.set_scene_item_enabled(escena, item_id, True)
        except Exception as e:
            print(f"No se pudo asegurar '{nombre_fuente}' en '{escena}': {e}")
            return False
    return True


def asegurar_interna_en_escena_actual(nombre_fuente, kind, ajustes):
    """Asegura una fuente INTERNA (Efectos/Música) en la escena que está
    al aire AHORA: si el input no existe se crea ahí; si existe pero le
    falta el ítem, se agrega activado. NUNCA toca otras escenas, y sólo
    si la del aire está permitida (si no, no se hace nada y devuelve
    False: lo no tildado no se toca por más que esté al aire). Sin ningún
    tilde, la del aire vale. Devuelve True si quedó bien."""
    if not E.conectado:
        return False
    escena = _nombre_programa_actual()
    if not escena:
        return False
    if not _escena_permitida(escena) and _lista_blanca_activa():
        return False
    if not _lista_blanca_activa():
        _avisar_fallback_permitidas()
    with E._lock_sincronizar_escenas:
        try:
            entradas = [mod_obs_eventos._valor(i, "input_name", "inputName")
                        for i in _lista_de(E.cliente_obs.get_input_list(),
                                           "inputs", "inputs")]
        except Exception as e:
            print(f"No se pudieron listar las entradas: {e}")
            return False
        if nombre_fuente not in entradas:
            try:
                E.cliente_obs.create_input(escena, nombre_fuente, kind, ajustes, True)
            except Exception as e:
                print(f"No se pudo crear '{nombre_fuente}': {e}")
                return False
    return _asegurar_item_en_escena(nombre_fuente, escena)


def asegurar_todo_en_escena(escena):
    """Al tildar una escena en permitidas: deja ahí Efectos/Música (sólo
    si sus inputs ya existen; crearlos de cero sólo pasa al aire) +
    todas las favoritas. Idempotente."""
    if not E.conectado or not escena:
        return
    try:
        entradas = set(mod_obs_eventos._valor(i, "input_name", "inputName")
                       for i in _lista_de(E.cliente_obs.get_input_list(), "inputs"))
    except Exception as e:
        print(f"No se pudieron listar las entradas: {e}")
        return
    for interno in (C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FUENTE_MUSICA):
        if interno in entradas:
            try:
                _asegurar_item_en_escena(interno, escena)
            except Exception:
                pass
    try:
        asegurar_principales_en_permitidas()
    except Exception:
        pass


def asegurar_internas_en_escena_actual():
    """Efectos + Música presentes y activas en la escena al aire
    (barato e idempotente). Para llamar al cambiar de escena o antes de
    disparar, sin tocar ninguna otra escena."""
    try:
        escena = _nombre_programa_actual()
    except Exception:
        return
    if not escena:
        return
    try:
        _asegurar_item_en_escena(C.NOMBRE_FUENTE_EFECTOS, escena)
    except Exception:
        pass
    try:
        _asegurar_item_en_escena(C.NOMBRE_FUENTE_MUSICA, escena)
    except Exception:
        pass


def quitar_internas_de_otras_escenas():
    """Limpieza para escenas ya 'contaminadas' por el modo anterior
    (que metía Efectos/Música en todas): quita esos ítems de TODAS las
    escenas SALVO la que está al aire. Los inputs NO se borran (siguen
    existiendo para usarse donde corresponde). Sólo ítems de primer
    nivel. Devuelve (programa, quitadas)."""
    if not E.conectado:
        return "", 0
    programa = _nombre_programa_actual()
    quitadas = 0
    with E._lock_sincronizar_escenas:
        try:
            escenas = [mod_obs_eventos._valor(e, "scene_name", "sceneName")
                       for e in _lista_de(E.cliente_obs.get_scene_list(),
                                          "scenes", "scenes")]
        except Exception as e:
            print(f"No se pudieron listar las escenas: {e}")
            return programa, quitadas
        for escena in escenas:
            if not escena or escena == programa:
                continue
            try:
                items = _lista_de(E.cliente_obs.get_scene_item_list(escena),
                                  "scene_items", "sceneItems")
            except Exception as e:
                print(f"No se pudieron listar los ítems de '{escena}': {e}")
                continue
            for it in items or []:
                try:
                    if mod_obs_eventos._valor(it, "source_name", "sourceName") not in (
                            C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FUENTE_MUSICA):
                        continue
                    item_id = mod_obs_eventos._valor(it, "scene_item_id", "sceneItemId")
                    if item_id is None:
                        continue
                    E.cliente_obs.remove_scene_item(escena, item_id)
                    quitadas += 1
                except Exception as e:
                    print(f"No se pudo limpiar '{escena}': {e}")
    return programa, quitadas


def _tiene_filtros_activos(nombre_fuente):
    """True si la fuente tiene al menos un filtro HABILITADO (los
    apagados no cuentan, y el Nivelador propio tampoco porque lo pone
    el programa solo al nivelar, no el usuario). Para el criterio de
    orden "con filtros primero". Nunca lanza."""
    if not E.conectado or not nombre_fuente:
        return False
    try:
        filtros = _lista_de(E.cliente_obs.get_source_filter_list(nombre_fuente),
                            "filters")
    except Exception:
        return False
    for filtro in filtros or []:
        try:
            if not mod_obs_eventos._valor(filtro, "filter_enabled", "filterEnabled"):
                continue
            if mod_obs_eventos._valor(filtro, "filter_name", "filterName") == C.NOMBRE_FILTRO_NIVEL:
                continue
            return True
        except Exception:
            continue
    return False


def quitar_fuente_de_todas_las_escenas(nombre_fuente):
    """Saca 'nombre_fuente' de TODAS las escenas (RemoveSceneItem por
    cada ítem de primer nivel que la referencie) SIN borrar el input de
    OBS: la fuente sigue existiendo y se puede volver a agregar a
    cualquier escena desde OBS. Sólo cubre ítems de primer nivel (no
    los anidados dentro de grupos). Serializada con
    _lock_sincronizar_escenas. Devuelve en cuántas escenas estaba."""
    quitadas = 0
    if not E.conectado:
        return quitadas
    with E._lock_sincronizar_escenas:
        try:
            escenas = [mod_obs_eventos._valor(e, "scene_name", "sceneName")
                       for e in _lista_de(E.cliente_obs.get_scene_list(), "scenes")]
        except Exception as e:
            print(f"No se pudieron listar las escenas: {e}")
            return quitadas
        for escena in escenas:
            if not escena:
                continue
            try:
                items = _lista_de(E.cliente_obs.get_scene_item_list(escena),
                                  "scene_items", "sceneItems")
            except Exception as e:
                print(f"No se pudieron listar los ítems de '{escena}': {e}")
                continue
            for it in items:
                try:
                    if mod_obs_eventos._valor(it, "source_name", "sourceName") != nombre_fuente:
                        continue
                    item_id = mod_obs_eventos._valor(it, "scene_item_id", "sceneItemId")
                    if item_id is None:
                        continue
                    E.cliente_obs.remove_scene_item(escena, item_id)
                    quitadas += 1
                except Exception as e:
                    print(f"No se pudo quitar '{nombre_fuente}' de '{escena}': {e}")
    return quitadas


def asegurar_fuentes_principales_en_todas_las_escenas():
    """Compatibilidad: ahora asegura las principales sólo en permitidas."""
    asegurar_principales_en_permitidas()


def asegurar_principales_en_permitidas(solo_nombre=None):
    """Crea/activa las fuentes marcadas como favoritas (★) en las
    escenas PERMITIDAS (y en ninguna otra): si el input no existe en OBS
    se poda de favoritas con aviso (era un nombre viejo); si existe pero
    falta el ítem en una permitida, se agrega activado. Con solo_nombre
    se limita a esa fuente (al marcarla o al tildar una escena)."""
    if not E.conectado:
        return
    try:
        permitidas = sorted(_permitidas_actuales())
    except Exception:
        permitidas = []
    if not permitidas:
        return
    try:
        nombres = [solo_nombre] if solo_nombre else list(E.fuentes_principales)
    except Exception:
        return
    with E._lock_sincronizar_escenas:
        try:
            entradas = set(mod_obs_eventos._valor(i, "input_name", "inputName")
                           for i in _lista_de(E.cliente_obs.get_input_list(), "inputs"))
        except Exception as e:
            print(f"No se pudieron listar las entradas: {e}")
            return
        for nombre in nombres:
            if not nombre:
                continue
            if nombre not in entradas:
                print(f"'{nombre}' no existe en OBS: se quita de favoritas.")
                try:
                    E.fuentes_principales.discard(nombre)
                    mod_configuracion.guardar_config_interfaz(
                        {"fuentes_principales": sorted(E.fuentes_principales)})
                except Exception:
                    pass
                continue
            for escena in permitidas:
                try:
                    items = _lista_de(E.cliente_obs.get_scene_item_list(escena),
                                      "scene_items", "sceneItems")
                except Exception as e:
                    print(f"No se pudieron listar los ítems de '{escena}': {e}")
                    continue
                existente = None
                for it in items or []:
                    try:
                        if mod_obs_eventos._valor(it, "source_name", "sourceName") == nombre:
                            existente = it
                            break
                    except Exception:
                        continue
                try:
                    if existente is None:
                        E.cliente_obs.create_scene_item(escena, nombre, True)
                    elif not mod_obs_eventos._valor(
                            existente, "scene_item_enabled", "sceneItemEnabled"):
                        item_id = mod_obs_eventos._valor(
                            existente, "scene_item_id", "sceneItemId")
                        if item_id is not None:
                            E.cliente_obs.set_scene_item_enabled(escena, item_id, True)
                except Exception as e:
                    print(f"No se pudo asegurar '{nombre}' en '{escena}': {e}")


def preparar_fuente_efectos():
    """Deja lista la fuente compartida del soundboard, SÓLO en la escena
    que está al aire: si no existe se crea ahí; si existe se la ordena a
    vacío/detenida (sólo sin efecto en curso, para no matar lo que suena
    cada vez que se refresca). Las demás escenas no se tocan: las de
    cámaras o capturas quedan intactas. Serializada (vía
    asegurar_interna_en_escena_actual) para no duplicarla si dos hilos
    la piden a la vez."""
    if not E.conectado:
        return
    try:
        asegurar_interna_en_escena_actual(
            C.NOMBRE_FUENTE_EFECTOS, "ffmpeg_source", C.AJUSTES_FUENTE_EFECTOS)
    except Exception as e:
        print(f"No se pudo preparar la fuente de efectos: {e}")
        return
    # STOP de orden: solo sin sesión activa (con un efecto en curso
    # lo mataría: era parte del bug de "agregar fuente corta todo").
    if _sesion_efecto_activa():
        return
    try:
        E.cliente_obs.set_input_settings(
            C.NOMBRE_FUENTE_EFECTOS,
            {
                "local_file": "",
                "restart_on_activate": False,
                "close_when_inactive": False,
            },
            True
        )
    except Exception as e:
        print(f"No se pudo ajustar 'restart_on_activate': {e}")
    try:
        E.cliente_obs.trigger_media_input_action(
            C.NOMBRE_FUENTE_EFECTOS, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
        )
    except Exception:
        pass


def preparar_fuente_musica():
    """Espejo de preparar_fuente_efectos para la música de fondo: crea
    la fuente 'Musica' (ffmpeg_source, sin loop propio) si falta, SÓLO
    en la escena al aire, arrancando detenida y vacía. El programa es el
    dueño del transporte (qué tema suena y en qué momento); OBS solo
    ejecuta. Las demás escenas no se tocan."""
    if not E.conectado:
        return
    try:
        asegurar_interna_en_escena_actual(
            C.NOMBRE_FUENTE_MUSICA, "ffmpeg_source", C.AJUSTES_FUENTE_MUSICA)
    except Exception as e:
        print(f"No se pudo preparar la fuente de música: {e}")
        return
    # Fuente existente: solo se vacía si la música está detenida
    # (vaciarla sonando la pausa y pierde la posición: era el bug de
    # "agregar fuente corta la música").
    if not _musica_ociosa():
        return
    try:
        E.cliente_obs.set_input_settings(
            C.NOMBRE_FUENTE_MUSICA,
            {
                "local_file": "",
                "looping": False,
                "restart_on_activate": False,
                "close_when_inactive": False,
            },
            True
        )
    except Exception as e:
        print(f"No se pudo ajustar la fuente de música: {e}")
    try:
        E.cliente_obs.trigger_media_input_action(
            C.NOMBRE_FUENTE_MUSICA, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
        )
    except Exception:
        pass


def preparar_fuentes_en_todas_las_escenas():
    """OBSOLETA a propósito: antes esto forzaba TODAS las fuentes de
    audio a existir en TODAS las escenas, lo cual era invasivo (tocaba
    escenas del usuario sin que lo pidiera explícitamente, y rompía
    escenas especiales de cámaras o capturas). Ahora no se fuerza NADA
    en ninguna escena salvo las internas (Efectos/Música) y sólo en la
    escena al aire — ver asegurar_interna_en_escena_actual().
    Se deja esta función vacía (en vez de borrarla) por si algo viejo
    todavía la llama."""
    pass
