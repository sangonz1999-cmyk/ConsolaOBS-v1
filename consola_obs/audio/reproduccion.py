import os
import contextlib
import threading
import time

from tkinter import messagebox

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import configuracion as mod_configuracion
from consola_obs import red as mod_red
from consola_obs.obs import eventos as mod_obs_eventos
from consola_obs.audio import nivelacion as mod_nivelacion
from consola_obs.audio import rutas_obs as mod_rutas_obs
from consola_obs.audio import volumen_salida as mod_volumen_salida
from consola_obs.audio import rampa_ganancia as mod_rampa_ganancia
from consola_obs.audio import motor_mci as mod_motor_mci
from consola_obs.audio import estado_audio_local as mod_estado_audio_local
from consola_obs.nucleo import avisos

_reproduccion_local = {"dispositivo": None, "token": None}
_aviso_miniaudio = {"mostrado": False}
DURACION_FUNDIDO_LOCAL_SEG = 2.0
# Si 'deteniendo' lleva más que esto activo, se lo considera atascado.
_TOPE_DETENIENDO_SEG = 8.0
# Tiempo de espera del 2.º clic: un clic sobre un sonido que ACABA de arrancar
# no dispara un fundido (arranque y fundido a la vez = el "mareo"). No frena a
# un efecto corto que ya terminó: ese se puede repetir tan rápido como se quiera.
ANTIREBOTE_FUNDIDO_SEG = 0.4
# Pasada la duración del archivo + este margen, el sonido TERMINÓ aunque OBS no
# lo haya informado (fuente vaciada, escena no permitida, evento perdido): un clic
# es "tocar de nuevo", nunca un fundido.
MARGEN_FIN_POR_RELOJ_SEG = 0.3

# Robo de voz ordenado (pads encimados): una sola sesión a la vez
# toca la fuente compartida. El candado se toma con timeout y de todos
# modos cada escritura re-chequea el token: si una sesión vieja llega
# tarde, muere en silencio sin pisar al sonido nuevo (ni archivo viejo
# re-fijado, ni trigger rancio, ni volumen a medias).
_lock_envio_efecto = threading.Lock()
_fade_obs = {"activo": False, "listo": None, "vol_base_db": None}
_fade_obs["listo"] = threading.Event()
_fade_obs["listo"].set()


def _sesion_vigente(token):
    try:
        return E._sesion_reproduccion.get("token") == token
    except Exception:
        return False


def _arranque_cancelado(token):
    """True si el arranque de esta sesión ya no tiene sentido: la superó otro
    sonido, o el usuario ya pidió pararlo (fundido en marcha). Sin esto un
    arranque lento seguía mandando archivo/volumen/RESTART a OBS en pleno
    fundido y las dos cosas se pisaban."""
    try:
        return (not _sesion_vigente(token)) or bool(E._sesion_reproduccion.get("deteniendo"))
    except Exception:
        return True


def _local_sigue_sonando(token):
    """True si el audio LOCAL (parlantes) sigue sonando con ese token.
    Sirve para no matar la sesión visual cuando OBS informa ENDED pero
    acá se sigue escuchando (fuente inactiva: el trigger no suena allá
    pero sí acá; lo visual lo manda el reloj local)."""
    try:
        return token is not None and _reproduccion_local.get("token") == token
    except Exception:
        return False


def _esperar_fade_o_aborto(token, tope=1.5):
    """Espera a que no haya fundido en curso, pero aborta enseguida si
    esta sesión ya fue superada (para no demorar un sonido nuevo)."""
    try:
        limite = time.time() + tope
        while time.time() < limite:
            if not _sesion_vigente(token):
                return False
            try:
                if _fade_obs["listo"].is_set():
                    return True
            except Exception:
                return True
            time.sleep(0.05)
    except Exception:
        pass
    return _sesion_vigente(token)
# Racha de lecturas terminales seguidas para apagar la luz (ver
# _consultar_estado_reproduccion): una sola lectura puede ser un eco
# viejo del RESTART todavía no aplicado.
_fin_confirmado = {"token": None, "rachas": 0}
# Racha de sondeos sin duración ni reproducción en un OBS remoto con
# archivo mandado: si llega al umbral, el archivo no existe allá
# (base mal puesta). Solo marca la sospecha para el hint, no frena.
_sospecha_base = {"token": None, "rachas": 0}
_UMBRAL_SOSPECHA_BASE = 10


def nota_volumen_usuario(db):
    """El usuario movió el fader de efectos (acá o en OBS): ese es el
    nivel base al que se vuelve tras cada fundido. Durante un fundido
    no vale (ahí manda el fundido)."""
    try:
        if not _fade_obs.get("activo"):
            _fade_obs["vol_base_db"] = float(db)
    except Exception:
        pass


def _aplicar_ganancia(trozo, ganancia):
    """Multiplica las muestras por la ganancia (0.0 a 1.0), con saturación
    según el formato. Se usa para el fundido de salida del audio local."""
    if ganancia >= 1.0:
        return trozo
    formato = getattr(trozo, "typecode", None)
    try:
        if formato == "h":
            for j in range(len(trozo)):
                valor = int(trozo[j] * ganancia)
                trozo[j] = 32767 if valor > 32767 else (-32768 if valor < -32768 else valor)
        elif formato in ("f", "d"):
            for j in range(len(trozo)):
                valor = trozo[j] * ganancia
                trozo[j] = 1.0 if valor > 1.0 else (-1.0 if valor < -1.0 else valor)
    except Exception:
        pass
    return trozo


def _ganancia_fundido(progreso, db_inicial=0.0):
    """Ganancia del fundido local para un progreso 0.0→1.0, con la MISMA
    curva que el fundido de OBS (lineal en dB desde db_inicial hasta
    silencio): así los dos se callan juntos en vez de ir desfasados."""
    try:
        db = db_inicial + (E.UMBRAL_SILENCIO - db_inicial) * min(1.0, max(0.0, progreso))
        return 10.0 ** (db / 20.0)
    except Exception:
        return max(0.0, 1.0 - progreso)


def _detener_local(token=None, fundido=False, db_inicial=0.0):
    with _tomar_lock_local():
        return _detener_local_cuerpo(token, fundido, db_inicial)


def _detener_local_cuerpo(token=None, fundido=False, db_inicial=0.0):
    """Corta el sonido que esté saliendo por la PC. Si se pasa un token,
    sólo lo toca cuando sigue siendo la sesión vigente (para que el
    fundido de una sesión vieja no corte el sonido nuevo).

    Con fundido=True no corta en seco: marca el inicio de una rampa
    igual que la de OBS y el stream se apaga solo al llegar a silencio.
    Devuelve True si se inició un fundido."""
    if token is not None and _reproduccion_local.get("token") != token:
        return False
    if fundido and _reproduccion_local.get("dispositivo") is not None:
        _reproduccion_local["fundido_inicio"] = time.time()
        _reproduccion_local["fundido_db"] = db_inicial
        return True
    _reproduccion_local.pop("fundido_inicio", None)
    _reproduccion_local.pop("fundido_db", None)
    _reproduccion_local.pop("ganancia_viva", None)
    cancelado = _reproduccion_local.pop("cancelar", None)
    if cancelado is not None:
        try:
            cancelado.set()
        except Exception:
            pass
    dispositivo = _reproduccion_local.pop("dispositivo", None)
    _reproduccion_local["token"] = None
    if dispositivo is None:
        return False
    try:
        dispositivo.stop()
    except Exception:
        pass
    try:
        dispositivo.close()
    except Exception:
        pass
    return False


# Entrega atómica del parlante local: sin este candado, dos pads
# rapidísimos se entrelazaban (uno frenaba "nada" mientras el otro aún
# no guardaba su dispositivo) y quedaban 2-3 sonidos sonando a la vez,
# imposibles de frenar. Reentrante porque _reproducir_local lo toma y
# adentro llama a _detener_local, que también lo toma.
_lock_local = threading.RLock()


@contextlib.contextmanager
def _tomar_lock_local(timeout=3.0):
    """Toma _lock_local pero con tope de espera. Si otro hilo lo tiene
 atascado (p. ej. un dispositivo de audio que no cierra), se sigue igual
 tras el timeout en vez de colgar para siempre a todos los pads
 siguientes (mismo criterio que _lock_envio_efecto)."""
    tomado = False
    try:
        tomado = _lock_local.acquire(timeout=timeout)
    except Exception:
        tomado = False
    if not tomado:
        try:
            mod_red.log_conexion(
                "AUDIO", "el candado de audio local seguía ocupado: se continúa sin él")
        except Exception:
            pass
    try:
        yield
    finally:
        if tomado:
            try:
                _lock_local.release()
            except Exception:
                pass


def _soltar_dispositivo_local(dispositivo):
    """Saca el dispositivo del registro si es el vigente y lo cierra.
    Idempotente: llamar dos veces no hace daño."""
    try:
        if _reproduccion_local.get("dispositivo") is dispositivo:
            _reproduccion_local.pop("dispositivo", None)
            _reproduccion_local["token"] = None
            _reproduccion_local.pop("cancelar", None)
            _reproduccion_local.pop("ganancia_viva", None)
            _reproduccion_local.pop("fundido_inicio", None)
            _reproduccion_local.pop("fundido_db", None)
    except Exception:
        pass
    try:
        dispositivo.close()
    except Exception:
        pass


def _apagar_pad_si_desconectado(token):
    """Apaga el pad cuando NO hay OBS que maneje la luz (sin conexión la
    maneja este hilo local): si la sesión ya cambió, no toca nada."""
    if E.conectado:
        return
    try:
        indice = E._sesion_reproduccion.get("indice")
        E.ventana.after(
            0,
            lambda: avisos.emitir("pad_terminado", indice, token))
    except Exception:
        pass


def _reproducir_local_miniaudio(ruta, token, ganancia_lineal=1.0):
    """Reproduce el archivo por la salida de audio de la PC (parlantes /
    auriculares) con miniaudio, en paralelo a OBS. Corre en su propio
    hilo. ganancia_lineal es la nivelación del pad (1.0 = sin tocar).

    OJO: device.start() NO bloquea (arranca y vuelve enseguida), así
    que hay que quedarse esperando a que el stream se agote o a que lo
    cancelen; si se cerrara el dispositivo al salir, no sonaría nada."""
    try:
        import miniaudio
    except Exception as e:
        mod_red.log_conexion("AUDIO", f"miniaudio no disponible: {e}")
        return False
    # Entrega atómica: frenar el anterior, abrir, guardar y arrancar
    # el nuevo pasan como una sola operación. Sin esto, dos pads
    # rapidísimos se entrelazaban y quedaban sonidos huérfanos
    # superpuestos (el bug de "3 sonidos a la vez").
    with _tomar_lock_local():
        _detener_local()
        try:
            flujo = miniaudio.stream_file(ruta)
        except Exception as e:
            mod_red.log_conexion("AUDIO", f"miniaudio no pudo abrir {ruta}: {e}")
            return False
        try:
            dispositivo = miniaudio.PlaybackDevice()
        except Exception as e:
            mod_red.log_conexion("AUDIO", f"miniaudio no pudo abrir la salida de la PC: {e}")
            return False
        terminado = threading.Event()
        cancelado = threading.Event()
        if ganancia_lineal <= 0.0:
            print("Audio local: el pad suena con ganancia 0 (volumen de parlantes "
                  "o del pad en silencio). Subí 'Volumen parlantes (PC)' en Ajustes > Audio.")
        # Ganancia "viva": el volumen del pad (clic derecho) la cambia en
        # pleno sonido sin reabrir nada (ver establecer_volumen_pad).
        ganancia_viva = {"v": float(ganancia_lineal)}

        def _flujo_envuelto():
            # El primer yield vacío es el apretón de manos: miniaudio exige
            # el generador ya arrancado (device.start le hace send() con la
            # cantidad de frames que quiere) y arrancar con next() evita el
            # TypeError sin consumir audio real del decodificador. Además,
            # cada pedido del device se reenvía al decodificador tal cual,
            # para darle siempre la cantidad exacta que pidió.
            pedido = yield b""
            rampa = mod_rampa_ganancia.RampaGanancia()
            try:
                try:
                    trozo = next(flujo)
                except StopIteration:
                    return
                while True:
                    if cancelado.is_set():
                        break
                    # La ganancia se calcula JUSTO antes de entregar cada
                    # trozo: volumen del pad x volumen de los parlantes
                    # (Ajustes > Audio) x fundido. Así cualquier cambio se
                    # escucha en vivo, con rampa suave (analógico).
                    g = ganancia_viva["v"]
                    try:
                        g *= mod_volumen_salida.factor_pc()
                    except Exception:
                        pass
                    inicio_fundido = _reproduccion_local.get("fundido_inicio")
                    if inicio_fundido is not None:
                        progreso = (time.time() - inicio_fundido) / DURACION_FUNDIDO_LOCAL_SEG
                        if progreso >= 1.0:
                            break
                        g *= _ganancia_fundido(
                            progreso, _reproduccion_local.get("fundido_db", 0.0))
                    salida = rampa.aplicar(trozo, g)
                    try:
                        pedido = yield salida
                    except GeneratorExit:
                        break
                    try:
                        trozo = flujo.send(pedido) if pedido else next(flujo)
                    except StopIteration:
                        break
            finally:
                try:
                    flujo.close()
                except Exception:
                    pass
                terminado.set()

        generador = _flujo_envuelto()
        try:
            next(generador)
        except StopIteration:
            try:
                dispositivo.close()
            except Exception:
                pass
            _apagar_pad_si_desconectado(token)
            return True
        _reproduccion_local["dispositivo"] = dispositivo
        _reproduccion_local["token"] = token
        _reproduccion_local["cancelar"] = cancelado
        _reproduccion_local["ganancia_viva"] = ganancia_viva
        _reproduccion_local.pop("fundido_inicio", None)
        _reproduccion_local.pop("fundido_db", None)
        if E._sesion_reproduccion.get("token") != token \
                or E._sesion_reproduccion.get("deteniendo"):
            # La sesión se canceló mientras se abría el archivo (clic rapidísimo
            # + fundido inmediato): no se arranca para no dejar un sonido huérfano.
            _reproduccion_local.pop("dispositivo", None)
            _reproduccion_local["token"] = None
            _reproduccion_local.pop("cancelar", None)
            try:
                dispositivo.close()
            except Exception:
                pass
            return True
        try:
            dispositivo.start(generador)
        except Exception as e:
            mod_red.log_conexion("AUDIO", f"miniaudio no pudo arrancar: {e}")
            _soltar_dispositivo_local(dispositivo)
            return False
    try:
        while not terminado.wait(timeout=0.1):
            if cancelado.is_set():
                break
    except Exception as e:
        print(f"Error reproduciendo en la PC: {e}")
    finally:
        _soltar_dispositivo_local(dispositivo)
        # Fin del audio local (natural, fundido o cancelado): sin OBS
        # nadie más va a apagar la luz del pad.
        _apagar_pad_si_desconectado(token)
    return True


def _reproducir_local_mci(ruta, token, ganancia_lineal=1.0):
    """Mismo trabajo que _reproducir_local_miniaudio pero con el
    reproductor de Windows (MCI). El volumen se recalcula cada ~25 ms
    (pad x parlantes x fundido), así que se oye en vivo y de forma
    continua."""
    rep = mod_motor_mci.Reproductor()
    cancelado = threading.Event()

    class _Disp:
        def stop(self):
            cancelado.set()

        def close(self):
            pass

    disp = _Disp()
    ganancia_viva = {"v": float(ganancia_lineal)}
    with _tomar_lock_local():
        _detener_local()
        if not rep.abrir(ruta):
            mod_red.log_conexion("AUDIO", f"MCI no pudo abrir {ruta}: {rep.error}")
            _apagar_pad_si_desconectado(token)
            return
        _reproduccion_local["dispositivo"] = disp
        _reproduccion_local["token"] = token
        _reproduccion_local["cancelar"] = cancelado
        _reproduccion_local["ganancia_viva"] = ganancia_viva
        _reproduccion_local.pop("fundido_inicio", None)
        _reproduccion_local.pop("fundido_db", None)
        if E._sesion_reproduccion.get("token") != token:
            _reproduccion_local.pop("dispositivo", None)
            _reproduccion_local["token"] = None
            _reproduccion_local.pop("cancelar", None)
            rep.cerrar()
            return
        try:
            rep.volumen(ganancia_viva["v"] * mod_volumen_salida.factor_pc())
        except Exception:
            pass
        if not rep.reproducir():
            mod_red.log_conexion("AUDIO", "MCI no pudo reproducir")
            rep.cerrar()
            _soltar_dispositivo_local(disp)
            _apagar_pad_si_desconectado(token)
            return
    t0 = time.time()
    try:
        while not cancelado.is_set():
            g = ganancia_viva["v"]
            try:
                g *= mod_volumen_salida.factor_pc()
            except Exception:
                pass
            inicio_fundido = _reproduccion_local.get("fundido_inicio")
            if inicio_fundido is not None:
                progreso = (time.time() - inicio_fundido) / DURACION_FUNDIDO_LOCAL_SEG
                if progreso >= 1.0:
                    break
                g *= _ganancia_fundido(
                    progreso, _reproduccion_local.get("fundido_db", 0.0))
            rep.volumen(g)
            if time.time() - t0 > 0.4 and rep.modo() in ("stopped", "not ready", ""):
                break
            time.sleep(0.025)
    except Exception as e:
        mod_red.log_conexion("AUDIO", f"error en el reproductor MCI: {e}")
    finally:
        rep.cerrar()
        _soltar_dispositivo_local(disp)
        _apagar_pad_si_desconectado(token)


def _reproducir_local(ruta, token, ganancia_lineal=1.0):
    """Audio local de un pad: miniaudio si está; si falta o falla, el
    reproductor de Windows. Siempre queda registrado en conexion.log."""
    if _reproducir_local_miniaudio(ruta, token, ganancia_lineal):
        return
    if mod_motor_mci.disponible():
        mod_red.log_conexion("AUDIO", "usando el reproductor de Windows (MCI)")
        _reproducir_local_mci(ruta, token, ganancia_lineal)
        return
    _apagar_pad_si_desconectado(token)
    _avisar_sin_audio_local()


def _avisar_sin_audio_local():
    if _aviso_miniaudio["mostrado"]:
        return
    _aviso_miniaudio["mostrado"] = True
    texto = ("No hay motor de audio local: instalá miniaudio "
             "(pip install miniaudio). El sonido sólo saldrá por OBS.")
    mod_red.log_conexion("AUDIO", texto)
    try:
        E.ventana.after(0, lambda: messagebox.showwarning("Sin audio local", texto))
    except Exception:
        pass


def cambiar_escuchar_en_pc(valor):
    """Se llama desde el combobox 'Escuchar acá' del menú de ajustes."""
    E.escuchar_en_pc = (valor == "Sí")

    mod_configuracion.guardar_config_interfaz({"escuchar_en_pc": E.escuchar_en_pc})

    if not E.escuchar_en_pc:
        _detener_local()


def cambiar_nivelar_efectos(valor):
    """Se llama desde el combobox 'Nivelar efectos' del menú de ajustes."""
    E.nivelar_efectos = (valor == "Sí")
    mod_configuracion.guardar_config_interfaz({"nivelar_efectos": E.nivelar_efectos})


def _normalizar_ruta(ruta):
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(ruta)))
    except Exception:
        return ruta


def _en_ui(funcion):
    """Ejecuta 'funcion' en el hilo de Tk. Los messagebox NO se pueden
 abrir desde un hilo de trabajo: se cuelgan y dejan la consola
 trabada."""
    try:
        E.ventana.after(0, funcion)
    except Exception:
        pass


def _falla_envio_obs(indice, token, suena_local, paso, error):
    """Falló una llamada a OBS al disparar un efecto: se loguea, se
 vacía la fuente (para que no quede un archivo/estado a medias que
 trabe a los pads siguientes) y, si no hay audio local que maneje la
 luz, se apaga el pad. Nunca abre diálogos desde el hilo."""
    print(f"No se pudo reproducir el efecto en OBS ({paso}): {error}")
    try:
        mod_red.log_conexion("AUDIO", f"fallo en OBS ({paso}): {error}")
    except Exception:
        pass
    if _sesion_vigente(token):
        _vaciar_fuente_efectos()
        if not suena_local:
            _en_ui(lambda: avisos.emitir("pad_terminado", indice, token))


def _asegurar_filtro_nivel(db):
    """Pone el filtro Gain propio en la fuente de efectos con los dB
    del pad que suena (lo crea si falta). No toca el fader del usuario:
    la compensación vive solo en este filtro."""
    try:
        E.cliente_obs.get_source_filter(C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FILTRO_NIVEL)
    except Exception:
        try:
            E.cliente_obs.create_source_filter(
                C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FILTRO_NIVEL,
                "gain_filter", {"db": 0.0})
        except Exception as e:
            print(f"No se pudo crear el filtro de nivelación: {e}")
            return
    try:
        E.cliente_obs.set_source_filter_settings(
            C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FILTRO_NIVEL,
            {"db": float(db)}, True)
    except Exception as e:
        print(f"No se pudo aplicar la nivelación ({db} dB): {e}")
def _volumen_pad(indice):
    """Volumen propio del pad en dB (0 a -60, relativo al fader de
    efectos) o None si nunca se tocó (ahí manda sólo el fader)."""
    try:
        v = (E.config_soundboard.get(str(indice)) or {}).get("volumen_db")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return max(-60.0, min(6.0, float(v)))
    except Exception:
        pass
    return None


def _db_total_pad(indice, nivel_db):
    """dB que se suman al sonido de un pad: su nivelación (nivel_db) más
    su volumen propio. Viaja en el filtro Gain propio de OBS y en la
    ganancia local; el fader del usuario no se toca, así que sus fundidos
    y su nivel base siguen intactos."""
    vol = _volumen_pad(indice)
    total = float(nivel_db) + (vol if vol is not None else 0.0)
    return total


def _lineal_pad(indice, nivel_db):
    """Ganancia lineal local de un pad (0 si su volumen está en silencio).
    Incluye el volumen general de los parlantes (Ajustes > Audio), que
    sólo afecta a lo que suena en esta PC, nunca a lo que va a OBS."""
    vol = _volumen_pad(indice)
    if vol is not None and vol <= E.UMBRAL_SILENCIO:
        return 0.0
    lineal = mod_nivelacion.lineal_desde_db(_db_total_pad(indice, nivel_db))
    # El volumen de los parlantes NO va acá: el generador de audio lo
    # multiplica en cada trozo (ver _reproducir_local), así se oye en vivo.
    return lineal


def aplicar_volumen_pc_vivo():
    """El volumen general de los parlantes cambió: si hay un efecto
    sonando por la PC, se escucha el cambio en el acto. No toca OBS."""
    try:
        sesion = E._sesion_reproduccion
        indice = sesion.get("indice")
        if indice is None:
            return
        nivel_db = sesion.get("nivel_db")
        if not isinstance(nivel_db, (int, float)):
            nivel_db = 0.0
        viva = _reproduccion_local.get("ganancia_viva")
        if viva is not None:
            viva["v"] = _lineal_pad(indice, nivel_db)
    except Exception as e:
        print(f"No se pudo aplicar el volumen de la PC en vivo: {e}")


_vivo_pad = {"db": None, "indice": None, "token": None, "corriendo": False}
_lock_vivo_pad = threading.Lock()


def _empujar_volumen_pad_obs():
    """Hilo que manda a OBS el último volumen pedido (con coalescencia:
    arrastrando la barra llegan decenas de valores por segundo y sólo
    importa el último)."""
    while True:
        with _lock_vivo_pad:
            db, indice, token = _vivo_pad["db"], _vivo_pad["indice"], _vivo_pad["token"]
            _vivo_pad["db"] = None
            if db is None:
                _vivo_pad["corriendo"] = False
                return
        if E.conectado and _sesion_vigente(token):
            try:
                _asegurar_filtro_nivel(db)
            except Exception as e:
                print(f"No se pudo aplicar el volumen del pad: {e}")


def _aplicar_volumen_pad_vivo(indice):
    """Si el pad está sonando, el volumen nuevo se escucha en el acto:
    en la ganancia local y en el filtro de nivel de OBS."""
    try:
        sesion = E._sesion_reproduccion
        if sesion.get("indice") != indice:
            return
        token = sesion.get("token")
        nivel_db = sesion.get("nivel_db")
        if not isinstance(nivel_db, (int, float)):
            nivel_db = 0.0
        viva = _reproduccion_local.get("ganancia_viva")
        if viva is not None and _reproduccion_local.get("token") == token:
            viva["v"] = _lineal_pad(indice, nivel_db)
        if not E.conectado:
            return
        with _lock_vivo_pad:
            _vivo_pad["db"] = _db_total_pad(indice, nivel_db)
            _vivo_pad["indice"] = indice
            _vivo_pad["token"] = token
            if _vivo_pad["corriendo"]:
                return
            _vivo_pad["corriendo"] = True
        threading.Thread(target=_empujar_volumen_pad_obs, daemon=True).start()
    except Exception as e:
        print(f"No se pudo aplicar el volumen del pad en vivo: {e}")


def establecer_volumen_pad(indice, db, guardar=True):
    """Fija el volumen propio de un pad (0 a -60 dB) y, si está sonando,
    lo aplica en vivo. Con guardar=False no toca el disco (se usa
    mientras se arrastra la barra; al soltar se llama guardar_volumen_pad)."""
    datos = E.config_soundboard.get(str(indice))
    if datos is None:
        return
    try:
        db = max(-60.0, min(6.0, round(float(db) * 2) / 2))
    except Exception:
        return
    datos["volumen_db"] = db
    if guardar:
        guardar_volumen_pad()
    _aplicar_volumen_pad_vivo(indice)


def guardar_volumen_pad():
    try:
        mod_configuracion.guardar_config_soundboard()
    except Exception:
        pass


def _cargar_y_disparar(indice, accion, token):
    datos = E.config_soundboard.get(str(indice))
    if not datos or not datos.get("archivo"):
        return

    # Nivelación (ver audio/nivelacion.py): se mide el pico una sola
    # vez por archivo y se guarda en el pad; si cambió el archivo se
    # vuelve a medir. Con la nivelación apagada se usa 0 dB pero igual
    # se mide y cachea para cuando se prenda.
    ruta = datos["archivo"]
    nivel_db = datos.get("nivel_db")
    if (not isinstance(nivel_db, (int, float))
            or datos.get("nivel_archivo") != ruta
            or datos.get("nivel_version") != mod_nivelacion.NIVEL_VERSION):
        try:
            nivel_db = mod_nivelacion.ganancia_db_para(ruta)
        except Exception:
            nivel_db = 0.0
        datos["nivel_db"] = nivel_db
        datos["nivel_archivo"] = ruta
        datos["nivel_version"] = mod_nivelacion.NIVEL_VERSION
        try:
            mod_configuracion.guardar_config_soundboard()
        except Exception:
            pass
    if not bool(getattr(E, "nivelar_efectos", True)):
        nivel_db = 0.0
    # Volumen propio del pad (clic derecho): se suma a la nivelación.
    # La sesión recuerda la nivelación para poder reaplicar en vivo.
    if _sesion_vigente(token):
        E._sesion_reproduccion["nivel_db"] = nivel_db
    db_total = _db_total_pad(indice, nivel_db)

    # El audio local sale siempre que esté habilitado, haya o no
    # conexión a OBS: es independiente del trigger de OBS de abajo.
    suena_local = bool(getattr(E, "escuchar_en_pc", True))
    if suena_local:
        threading.Thread(
            target=_reproducir_local,
            args=(datos["archivo"], token, _lineal_pad(indice, nivel_db)),
            daemon=True
        ).start()

    if not E.conectado:
        # Sin OBS la sesión queda activa y la luz la maneja el hilo
        # local (se apaga al terminar o con el fundido del 2do clic).
        if not suena_local:
            _en_ui(lambda: messagebox.showwarning(
                "Sin conexión", "Conectate a OBS para poder reproducir los efectos."))
            _en_ui(lambda: avisos.emitir("pad_terminado", indice, token))
        return

    try:
        from consola_obs.obs import cliente as mod_obs_cliente
        programa_permitido = mod_obs_cliente.programa_actual_permitido()
    except Exception:
        programa_permitido = False
    if not programa_permitido:
        # Escena al aire NO permitida: el efecto sale sólo por los
        # parlantes (hilo local ya lanzado, el pad se apaga solo al
        # terminar) y OBS no se toca en absoluto.
        print("Escena al aire no permitida: efecto sólo local, sin tocar OBS.")
        return

    try:
        # Robo de voz: serializa el envío a la fuente compartida. Si el
        # candado está ocupado (otra sesión mandando), se sigue igual
        # tras el timeout: cada escritura re-chequea el token, así que
        # lo peor que pasa son llamadas de más, nunca un pisotón.
        pudo = False
        try:
            pudo = _lock_envio_efecto.acquire(timeout=2.5)
        except Exception:
            pudo = False
        try:
            if _arranque_cancelado(token):
                return
            # La fuente tiene que estar en la escena al aire para sonar:
            # se asegura ahí (sólo ahí, sin tocar otras escenas) justo
            # antes de disparar (import lazy: cliente importa UI).
            try:
                from consola_obs.obs import cliente as mod_obs_cliente
                mod_obs_cliente.asegurar_interna_en_escena_actual(
                    C.NOMBRE_FUENTE_EFECTOS, "ffmpeg_source", C.AJUSTES_FUENTE_EFECTOS)
            except Exception as e:
                print(f"No se pudo asegurar la fuente de efectos en escena: {e}")
            if _arranque_cancelado(token):
                return
            # espera (corto y abortable) para no pisarse el volumen a
            # medias, y recién ahí se fija el nivel base del usuario y
            # se dispara. Sin esto, disparar en medio de un fundido
            # dejaba al sonido nuevo sonando bajito o en silencio
            # (segundo sonido mudo).
            _esperar_fade_o_aborto(token)
            if _arranque_cancelado(token):
                return
            try:
                base = _fade_obs.get("vol_base_db")
                if base is not None:
                    E.cliente_obs.set_input_volume(
                        C.NOMBRE_FUENTE_EFECTOS, vol_db=float(base))
            except Exception as e:
                print(f"No se pudo fijar el volumen base del efecto: {e}")
            # La ruta se traduce si el OBS está en otra PC (Fase 2 música):
            # en la misma PC llega intacta, en otra se antepone la carpeta
            # base configurada. Si la fuente ya tiene un archivo válido
            # para ese OBS (puesto a mano) y lo nuestro no vale allá, no se
            # pisa: se usa el que está. El audio local de abajo siempre usa
            # la ruta de ESTA pc, sin traducir.
            ruta_obs, fijar_archivo = mod_rutas_obs.ruta_para_enviar(
                C.NOMBRE_FUENTE_EFECTOS, datos["archivo"])
            if fijar_archivo:
                if _arranque_cancelado(token):
                    return
                try:
                    E.cliente_obs.set_input_settings(
                        C.NOMBRE_FUENTE_EFECTOS,
                        {
                            "local_file": ruta_obs,
                            "is_local_file": True,
                            "restart_on_activate": False,
                            "close_when_inactive": False,
                        },
                        True
                    )
                except Exception as e:
                    _falla_envio_obs(indice, token, suena_local, "set_input_settings", e)
                    return
            if _arranque_cancelado(token):
                return
            _asegurar_filtro_nivel(db_total)
            if _arranque_cancelado(token):
                return
            try:
                E.cliente_obs.trigger_media_input_action(C.NOMBRE_FUENTE_EFECTOS, accion)
            except Exception as e:
                _falla_envio_obs(indice, token, suena_local, "trigger_media_input_action", e)
                return
        finally:
            try:
                if pudo:
                    _lock_envio_efecto.release()
            except Exception:
                pass
        # En remoto el restart puede llegar antes de que OBS aplique el
        # archivo nuevo (latencia): si no arranca, se re-dispara solo.
        try:
            mod_rutas_obs.reintentar_si_no_arranca(
                C.NOMBRE_FUENTE_EFECTOS,
                lambda: E._sesion_reproduccion.get("token") == token)
        except Exception:
            pass
    except Exception as e:
        print(f"No se pudo reproducir el efecto: {e}")
        _en_ui(lambda: messagebox.showerror("Error", f"No se pudo reproducir el efecto.\n\n{e}"))
        _en_ui(lambda: avisos.emitir("pad_terminado", indice, token))


_cache_duracion = {}


def _cargar_duracion(indice, token, ruta):
    """Lee la duración del audio en un hilo (decodifica el archivo, que
    para efectos cortos tarda milisegundos) y la guarda en la sesión si
    sigue vigente: con eso la barra de progreso del pad avanza al ritmo
    real del sonido, haya o no conexión a OBS."""
    if not ruta:
        return
    try:
        if ruta in _cache_duracion:
            duracion = _cache_duracion[ruta]
        else:
            import miniaudio
            decodificado = miniaudio.decode_file(ruta)
            duracion = len(decodificado.samples) / max(1, decodificado.nchannels) / max(1, decodificado.sample_rate)
            if duracion > 0:
                if len(_cache_duracion) > 200:
                    _cache_duracion.clear()
                _cache_duracion[ruta] = duracion
    except Exception:
        return
    if duracion > 0 and E._sesion_reproduccion.get("token") == token:
        E._sesion_reproduccion["duracion"] = duracion


def _iniciar_reproduccion(indice):
    """Arranca (o reinicia) la reproducción de un pad. Esto SIEMPRE crea
    una sesión nueva, así que si había un fundido en curso de una
    reproducción anterior, ese fundido se va a dar cuenta -por el
    token- de que ya no es el vigente y se va a cancelar solo sin
    tocar este sonido nuevo."""
    try:
        if getattr(E, "_cerrando", False):
            return
    except Exception:
        pass
    # Intento silencioso de auto-detectar la base remota (una vez por
    # sesión): si el OBS ya tiene algún archivo con pinta de assets,
    # se adopta su carpeta. Nunca frena ni avisa: el sonido local
    # siempre sale y al remoto se le manda el mejor esfuerzo.
    try:
        mod_rutas_obs.intentar_aprender_base()
    except Exception:
        pass
    E._sesion_reproduccion["token"] += 1
    token = E._sesion_reproduccion["token"]
    E._sesion_reproduccion["inicio"] = time.time()
    E._sesion_reproduccion["deteniendo"] = False
    E._sesion_reproduccion.pop("deteniendo_desde", None)
    E._sesion_reproduccion["duracion"] = None
    E._sesion_reproduccion["ultimo_estado_obs"] = None
    try:
        ruta = (E.config_soundboard.get(str(indice)) or {}).get("archivo")
    except Exception:
        ruta = None
    E._sesion_reproduccion["archivo"] = ruta
    avisos.emitir("pad_activo", indice)
    threading.Thread(
        target=_cargar_duracion,
        args=(indice, token, ruta),
        daemon=True
    ).start()
    threading.Thread(
        target=_cargar_y_disparar,
        args=(indice, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART", token),
        daemon=True
    ).start()


def _fundido_y_detener(indice, token, duracion=2.0, pasos=20):
    """Baja el volumen de la fuente de efectos desde su nivel actual
    hasta silencio en 'duracion' segundos y, al llegar abajo, detiene
    el medio. Al final (llegue a terminar o se cancele en el camino)
    siempre deja el volumen en el nivel BASE del usuario (nunca en un
    intermedio a medio fundir, que era lo que dejaba todo bajo cuando
    se encadenaban fundidos). El pad se apaga recién en ese momento
    -mientras dura el fundido, el sonido técnicamente sigue activo en
    OBS, así que la luz se mantiene prendida hasta el STOP final."""
    _fade_obs["listo"].clear()
    cadena = _fade_obs.get("activo")
    _fade_obs["activo"] = True
    try:
        return _fundido_y_detener_cuerpo(indice, token, duracion, pasos, cadena)
    except Exception as e:
        # Si el fundido revienta, el pad no puede quedar "deteniendo" (clics
        # ignorados hasta 8 s) ni prendido: se apaga y el registro dice por qué.
        print(f"El fundido del pad {indice} falló ({type(e).__name__}: {e}); se apaga el pad.")
        _en_ui(lambda: avisos.emitir("pad_terminado", indice, token))
    finally:
        _fade_obs["activo"] = False
        _fade_obs["listo"].set()


def _fundido_y_detener_cuerpo(indice, token, duracion, pasos, cadena):
    if not E.conectado:
        # Sin OBS no hay fundido de aquel lado, pero el local sí se
        # desvanece igual; la luz se apaga cuando termina (~2 s).
        if _detener_local(token, fundido=True):
            E.ventana.after(2100, lambda: avisos.emitir("pad_terminado", indice, token))
        else:
            E.ventana.after(0, lambda: avisos.emitir("pad_terminado", indice, token))
        return

    try:
        respuesta = E.cliente_obs.get_input_volume(C.NOMBRE_FUENTE_EFECTOS)
        vol_inicial = mod_obs_eventos._valor(respuesta, "input_volume_db", "inputVolumeDb")
        if vol_inicial is None:
            vol_inicial = 0.0
    except Exception as e:
        print(f"No se pudo leer el volumen para el fundido: {e}")
        vol_inicial = 0.0

    if not cadena:
        # Cabeza de cadena: este nivel es el del usuario y es al que
        # se vuelve siempre (los fundidos encadenados no lo pisan).
        try:
            _fade_obs["vol_base_db"] = float(vol_inicial)
        except Exception:
            pass

    # El fundido local arranca en paralelo al de OBS (misma duración y
    # misma curva en dB, para que se callen juntos sin delay).
    _detener_local(token, fundido=True, db_inicial=vol_inicial)

    intervalo = duracion / pasos
    cancelado = False
    for paso in range(1, pasos + 1):
        if E._sesion_reproduccion.get("token") != token:
            # Mientras fundía se disparó otra reproducción (de este
            # mismo pad o de otro): dejamos el sonido nuevo en paz.
            cancelado = True
            break
        fraccion = paso / pasos
        db = vol_inicial + (E.UMBRAL_SILENCIO - vol_inicial) * fraccion
        try:
            if db <= E.UMBRAL_SILENCIO:
                E.cliente_obs.set_input_volume(C.NOMBRE_FUENTE_EFECTOS, vol_db=-100.0)
            else:
                E.cliente_obs.set_input_volume(C.NOMBRE_FUENTE_EFECTOS, vol_db=db)
        except Exception as e:
            print(f"Error durante el fundido: {e}")
            cancelado = True
            break
        time.sleep(intervalo)

    if not cancelado:
        # Re-chequeo final: el sleep anterior pudo haber dejado pasar
        # una reproducción nueva; sin esto el STOP mataba al sonido
        # nuevo recién arrancado (segundo sonido mudo).
        if E._sesion_reproduccion.get("token") != token:
            cancelado = True
        else:
            try:
                E.cliente_obs.trigger_media_input_action(
                    C.NOMBRE_FUENTE_EFECTOS, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
                )
                # El STOP es async: OBS tarda un pelín en aplicarlo de
                # verdad. Si devolviéramos el volumen ya mismo, hay una
                # ventana breve en la que el sonido -que técnicamente
                # sigue reproduciéndose todavía- se escucha de golpe a
                # volumen normal antes de cortar. Por eso se espera a que
                # OBS confirme que ya se detuvo (o, como red de
                # contención, hasta un segundo) antes de restaurar.
                _esperar_a_que_se_detenga(token)
            except Exception as e:
                print(f"Error deteniendo el efecto tras el fundido: {e}")

    try:
        base = _fade_obs.get("vol_base_db")
        if base is None:
            base = vol_inicial
        E.cliente_obs.set_input_volume(C.NOMBRE_FUENTE_EFECTOS, vol_db=float(base))
    except Exception as e:
        print(f"No se pudo restaurar el volumen tras el fundido: {e}")

    if E._sesion_reproduccion.get("token") == token:
        # La fuente queda en reposo: se vacía para que OBS no
        # reproduzca solo este archivo la próxima vez que se abra.
        _vaciar_fuente_efectos()

    _detener_local(token)
    E.ventana.after(0, lambda: avisos.emitir("pad_terminado", indice, token))


def _esperar_a_que_se_detenga(token, tope_seg=1.0):
    """Sondea el estado real del efecto hasta que OBS confirme que ya
    se detuvo (o hasta 'tope_seg' como red de contención, por si el
    STOP nunca llega a reflejarse en el estado por algún motivo)."""
    limite = time.time() + tope_seg
    while time.time() < limite:
        if E._sesion_reproduccion.get("token") != token:
            # Arrancó otra reproducción mientras esperábamos: ya no
            # tiene sentido seguir esperando a que ESTA se detenga.
            return
        try:
            respuesta = E.cliente_obs.get_media_input_status(C.NOMBRE_FUENTE_EFECTOS)
            estado = mod_obs_eventos._valor(respuesta, "media_state", "mediaState")
        except Exception as e:
            print(f"No se pudo confirmar que el efecto se detuvo: {e}")
            return
        if estado in C.ESTADOS_MEDIA_DETENIDO:
            return
        time.sleep(0.05)


def _vaciar_fuente_efectos():
    """Deja la fuente de efectos sin archivo cargado (local_file="").
    Cada pad deja su audio cargado en la fuente compartida
    Soundboard_Efectos, y si no se vacía, al abrir OBS ese archivo se
    reproduce solo al activarse la escena, aunque la consola ni esté
    abierta. Se llama cada vez que la fuente queda en reposo (fin
    natural, STOP manual, fundido o cierre de la app)."""
    if not E.conectado:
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
        print(f"No se pudo vaciar la fuente de efectos: {e}")


def detener_y_vaciar_efectos():
    """STOP + vaciado best-effort para el cierre de la app: así no queda
    ningún archivo cargado que OBS reproduzca solo al abrirse."""
    _detener_local()
    if not E.conectado:
        return
    try:
        _fade_obs["listo"].wait(timeout=0.5)
        base = _fade_obs.get("vol_base_db")
        if base is not None:
            E.cliente_obs.set_input_volume(
                C.NOMBRE_FUENTE_EFECTOS, vol_db=float(base))
    except Exception:
        pass
    try:
        E.cliente_obs.trigger_media_input_action(
            C.NOMBRE_FUENTE_EFECTOS, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
        )
    except Exception:
        pass
    _vaciar_fuente_efectos()


def decidir_clic_pad(sesion, indice, ahora):
    """Qué hace un clic sobre el pad 'indice': "iniciar", "fundido" o "ignorar".
    Pura (sin hilos ni OBS) para poder probarla. Se decide con HECHOS:

    - pad distinto del activo, o sin sesión          -> iniciar
    - OBS informó que el sonido terminó              -> iniciar (tocar de nuevo)
    - ya hay un fundido en marcha                    -> ignorar (si lleva más del
      tope, quedó colgado: se descarta y se arranca de cero)
    - según el reloj (duración conocida) ya terminó  -> iniciar. OBS puede no
      avisar nunca; sin esto el clic bajaba el volumen de un sonido inexistente
    - el sonido acaba de arrancar (tiempo de espera) -> ignorar
    - si no                                          -> fundido (2.º clic)"""
    if sesion.get("indice") != indice:
        return "iniciar"
    if sesion.get("ultimo_estado_obs") in C.ESTADOS_MEDIA_DETENIDO:
        return "iniciar"
    if sesion.get("deteniendo"):
        desde = sesion.get("deteniendo_desde")
        if desde is None or ahora - desde < _TOPE_DETENIENDO_SEG:
            return "ignorar"
        return "iniciar"
    transcurrido = ahora - (sesion.get("inicio") or 0.0)
    duracion = sesion.get("duracion")
    if duracion and transcurrido > float(duracion) + MARGEN_FIN_POR_RELOJ_SEG:
        return "iniciar"
    if transcurrido < ANTIREBOTE_FUNDIDO_SEG:
        return "ignorar"
    return "fundido"


def reproducir_sonido(indice):
    try:
        datos = E.config_soundboard.get(str(indice)) or {}
    except Exception:
        datos = {}
    if not datos.get("archivo"):
        # Pad vacío: no hay nada que reproducir (y sin esto la sesión
        # quedaba activa con la luz prendida para siempre).
        return
    sesion = E._sesion_reproduccion
    # Ver decidir_clic_pad: mientras se está apagando se ignoran más clics
    # (si no, el spam re-dispara sesiones y el audio se buguea); un 2.º clic
    # apenas arrancó el sonido tampoco hace nada; y si el sonido ya terminó
    # (lo diga OBS o el reloj) el clic arranca de nuevo, nunca baja el volumen.
    accion = decidir_clic_pad(sesion, indice, time.time())
    if accion == "ignorar":
        return
    if accion == "iniciar":
        _iniciar_reproduccion(indice)
        return
    sesion["deteniendo"] = True
    sesion["deteniendo_desde"] = time.time()
    token = sesion["token"]
    threading.Thread(
        target=_fundido_y_detener,
        args=(indice, token),
        daemon=True
    ).start()


def detener_sonido(indice):
    _detener_local()
    if E._sesion_reproduccion.get("indice") == indice:
        E._sesion_reproduccion["token"] += 1
        avisos.emitir("pad_activo", None)
    if not E.conectado:
        return
    token = E._sesion_reproduccion.get("token")
    try:
        E.cliente_obs.trigger_media_input_action(
            C.NOMBRE_FUENTE_EFECTOS, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_STOP"
        )
    except Exception as e:
        print(f"Error deteniendo el efecto: {e}")
    if E._sesion_reproduccion.get("token") == token:
        # Sin reproducción nueva en el medio: se vacía la fuente para
        # que no quede cargado un archivo que OBS reproduciría solo.
        _vaciar_fuente_efectos()


def reiniciar_sonido(indice):
    # El botón de reinicio siempre vuelve a arrancar el sonido desde
    # cero, nunca lo apaga -a diferencia de tocar el pad de nuevo-.
    _iniciar_reproduccion(indice)


def _consultar_estado_reproduccion():
    indice = E._sesion_reproduccion.get("indice")
    if indice is None:
        return
    token = E._sesion_reproduccion.get("token")
    inicio = E._sesion_reproduccion.get("inicio") or 0
    if time.time() - inicio < C.GRACIA_INICIO_REPRODUCCION_SEG:
        return
    try:
        respuesta = E.cliente_obs.get_media_input_status(C.NOMBRE_FUENTE_EFECTOS)
        estado = mod_obs_eventos._valor(respuesta, "media_state", "mediaState")
        dur_ms = mod_obs_eventos._valor(respuesta, "media_duration", "mediaDuration")
    except Exception as e:
        print(f"No se pudo consultar el estado del efecto: {e}")
        return
    if E._sesion_reproduccion.get("token") == token:
        E._sesion_reproduccion["ultimo_estado_obs"] = estado
    # Verificación automática de la base remota: mandamos archivo a
    # otro OBS y tras varios sondeos no hay duración ni reproducción.
    # Solo marca la sospecha (hint del menú + log), nunca frena.
    try:
        if (E._sesion_reproduccion.get("token") == token
                and E._sesion_reproduccion.get("archivo")
                and mod_rutas_obs.obs_en_otra_pc()):
            hay_senal = (estado == "OBS_MEDIA_STATE_PLAYING"
                         or (dur_ms and float(dur_ms) > 0))
            if hay_senal:
                E._base_obs_dudosa = False
                _sospecha_base["token"] = None
                _sospecha_base["rachas"] = 0
            else:
                if _sospecha_base.get("token") == token:
                    _sospecha_base["rachas"] += 1
                else:
                    _sospecha_base["token"] = token
                    _sospecha_base["rachas"] = 1
                if _sospecha_base["rachas"] == _UMBRAL_SOSPECHA_BASE:
                    E._base_obs_dudosa = True
                    try:
                        mod_red.log_conexion(
                            "BASE_OBS",
                            "el OBS remoto no reproduce ni informa duración "
                            "con la base actual (el archivo no existe allá)")
                    except Exception:
                        pass
                    try:
                        refrescar = getattr(E, "refrescar_hint_base_obs", None)
                        if refrescar:
                            refrescar()
                    except Exception:
                        pass
    except Exception:
        pass
    # Respaldo de duración desde OBS (por si el decode local falló):
    # viene en ms. Sólo vale si el archivo que OBS tiene cargado es el
    # de ESTA sesión: si no, sería la duración del efecto anterior
    # todavía en transición. Se queda con la MAYOR (una duración local
    # más corta que la real es lo que cortaba la barra antes de
    # tiempo, con el sonido todavía sonando).
    try:
        if dur_ms and float(dur_ms) > 0:
            if E._sesion_reproduccion.get("token") == token and float(dur_ms) > 0:
                try:
                    info_fx = E.cliente_obs.get_input_settings(C.NOMBRE_FUENTE_EFECTOS)
                    aj_fx = mod_obs_eventos._valor(info_fx, "input_settings", "inputSettings") or {}
                    cargado = mod_obs_eventos._valor(aj_fx, "local_file", "localFile")
                except Exception:
                    cargado = None
                try:
                    esperado = E._sesion_reproduccion.get("archivo")
                    esperado_obs = (mod_rutas_obs.resolver_para_obs(esperado)
                                    if esperado else None)
                    ok = bool(cargado and esperado_obs and _normalizar_ruta(
                        cargado) == _normalizar_ruta(esperado_obs))
                except Exception:
                    ok = False
                if ok:
                    previa = E._sesion_reproduccion.get("duracion") or 0
                    E._sesion_reproduccion["duracion"] = max(float(previa), float(dur_ms) / 1000.0)
    except Exception:
        pass
    if estado in C.ESTADOS_MEDIA_DETENIDO:
        # Una sola lectura terminal puede ser un eco viejo (el RESTART
        # recién mandado todavía no aplicado en OBS): recién a la
        # TERCERA seguida se da por terminado de verdad. Sin esto la
        # luz (y la barra) se cortaban solas con el audio sonando.
        # Igual que en el evento: si lo local sigue sonando, no se mata
        # nada (fuente inactiva en OBS).
        if _local_sigue_sonando(token):
            _fin_confirmado["token"] = None
            _fin_confirmado["rachas"] = 0
            return
        if E._sesion_reproduccion.get("token") == token:
            if _fin_confirmado.get("token") == token:
                _fin_confirmado["rachas"] += 1
            else:
                _fin_confirmado["token"] = token
                _fin_confirmado["rachas"] = 1
            if _fin_confirmado["rachas"] < 3:
                return
            _fin_confirmado["rachas"] = 0
            # Fin natural con la sesión todavía vigente: se vacía la
            # fuente para que ese archivo no suene solo al abrir OBS.
            # Re-chequeo: entre la lectura y acá pudo arrancar un pad
            # nuevo y vaciar le borraría SU archivo (sonido que no
            # suena).
            if E._sesion_reproduccion.get("token") == token:
                _vaciar_fuente_efectos()
        else:
            _fin_confirmado["token"] = None
            _fin_confirmado["rachas"] = 0
            return
        E.ventana.after(0, lambda: avisos.emitir("pad_terminado", indice, token))
    else:
        _fin_confirmado["token"] = None
        _fin_confirmado["rachas"] = 0


def _programar_refresco_reproduccion():
    if E.conectado and E._sesion_reproduccion.get("indice") is not None:
        # Nunca dos consultas a la vez: con OBS lento se apilaban hilos.
        from consola_obs.nucleo import servicio_obs as mod_servicio
        mod_servicio.sondeo_si_libre("estado_pad", _consultar_estado_reproduccion)
    E.ventana.after(C.INTERVALO_REFRESCO_REPRODUCCION_MS, _programar_refresco_reproduccion)
