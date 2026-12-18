"""Traducción de rutas de audio para OBS (Fase 2 del plan de música).

El problema: la consola le manda a OBS rutas ABSOLUTAS de SU disco
(`D:\\...\\X.mp3`) y OBS las busca en EL SUYO. En la misma PC
coinciden; en otra PC, no (silencio en el stream aunque el pad se
ilumine y suene local).

La solución: guardar rutas RELATIVAS a assets/ y, solo cuando el OBS
está en otra PC, anteponerle la "carpeta base del OBS" (un ajuste que
se pide una sola vez y queda guardado). Misma PC = ruta directa,
cero cambio de comportamiento.

REGLA DE ORO: NUNCA escribir en una fuente de OBS la ruta local de la
consola. La ruta SIEMPRE se arma con la raíz de la PC de OBS (el
`root` de /info, validado) + la ruta relativa. Si no hay raíz válida
para OBS remoto, NO se escribe nada y se avisa CLARAMENTE.
"""
import os
import re
import threading
from pathlib import PurePosixPath, PureWindowsPath

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import rutas as R
from consola_obs import configuracion as mod_configuracion
from consola_obs import red as mod_red

EXTENSIONES_AUDIO = (".mp3", ".wav", ".ogg", ".flac", ".m4a")
ARCHIVO_DIAGNOSTICO_RUTAS = os.path.join(R.CARPETA_CONFIG, "diagnostico_rutas.txt")


def es_audio(ruta):
    return str(ruta).lower().endswith(EXTENSIONES_AUDIO)


def relativizar(ruta):
    """Devuelve la ruta relativa a assets/ si está adentro (caso
    normal, incluye Musica/...), o relativa a la carpeta de música
    con el prefijo 'Musica' si viviera afuera, o el nombre del
    archivo si está en otro lado (mejor esfuerzo para archivos
    elegidos fuera de assets con el diálogo)."""
    try:
        normal = os.path.normpath(ruta)
        for base, prefijo in (
            (R.CARPETA_ASSETS, ""),
            (R.CARPETA_MUSICA, "Musica"),
        ):
            b = os.path.normpath(base)
            if normal == b or normal.startswith(b + os.sep):
                rel = os.path.relpath(normal, b)
                if rel == ".":
                    return prefijo or rel
                return os.path.join(prefijo, rel) if prefijo else rel
    except Exception:
        pass
    try:
        return os.path.basename(ruta)
    except Exception:
        return ruta


def base_obs():
    """Carpeta assets del lado del OBS (ajuste, '' si no se configuró)."""
    try:
        return (mod_configuracion.cargar_config_interfaz().get("carpeta_base_obs") or "").strip()
    except Exception:
        return ""


def obs_en_otra_pc():
    """True si el OBS conectado está en otra PC (y por ende las rutas
    hay que traducirlas). Sin conexión, False (modo directo seguro)."""
    if not E.conectado:
        return False
    return not mod_red.es_localhost(E.host_conectado or "localhost")


def _es_ruta_absoluta_obs(base):
    """Absoluta en cualquier sistema: /algo (Linux/macOS), D:... o
    D:/... (Windows) o \\\\equipo\\... (red Windows). A propósito no
    se usa os.path.isabs: ese chequea con el sistema LOCAL y acá la
    ruta es del sistema del OBS, que puede ser otro."""
    try:
        b = (base or "").strip()
    except Exception:
        return False
    if not b:
        return False
    if b.startswith("/") or b.startswith("\\"):
        return True
    return bool(re.match(r"^[A-Za-z]:", b))


def _estilo_ruta_obs(base):
    """Detecta el estilo de ruta del OBS: 'posix' (Linux/macOS, empieza
    con /) o 'windows' (letra de unidad o \\\\). Nunca lanza."""
    try:
        b = (base or "").strip()
        if not b:
            return "posix"  # por defecto seguro
        if b.startswith("/"):
            return "posix"
        if b.startswith("\\") or re.match(r"^[A-Za-z]:", b):
            return "windows"
    except Exception:
        pass
    return "posix"


def _unir_ruta_obs(base, relativa):
    """Une base + relativa usando el estilo correcto del OBS (no el de
    la consola). Devuelve ruta con separador '/' (aceptado por OBS en
    ambos sistemas). Nunca lanza; si falla, cae a join simple.

    Si `relativa` es absoluta (empieza con / o \\, o con letra de unidad),
    NO unir: devuelve "" y loguea que el archivo está fuera de assets.
    """
    try:
        rel_raw = str(relativa or "")
        # Detectar si la relativa es absoluta (ruta completa, no dentro de assets)
        # ANTES de normalizar, porque lstrip quitaría el '/' inicial
        if (not rel_raw
                or rel_raw.startswith("/")
                or rel_raw.startswith("\\")
                or re.match(r"^[A-Za-z]:", rel_raw)):
            try:
                mod_red.log_conexion(
                    "BASE_OBS",
                    f"Archivo fuera de assets (relativa absoluta '{relativa}'): no se une a base '{base}'")
            except Exception:
                pass
            return ""
        # Normalizar relativas: quitar separadores iniciales y backslashes
        rel = rel_raw.replace("\\", "/").lstrip("/")
        # Detectar rutas con .. en CUALQUIER segmento (intentan salir de assets)
        if ".." in rel.split("/"):
            try:
                mod_red.log_conexion(
                    "BASE_OBS",
                    f"Archivo fuera de assets (relativa con '..' '{relativa}'): no se une a base '{base}'")
            except Exception:
                pass
            return ""
        estilo = _estilo_ruta_obs(base)
        if estilo == "posix":
            return str(PurePosixPath(base) / rel).replace("\\", "/")
        else:
            return str(PureWindowsPath(base) / rel).replace("\\", "/")
    except Exception:
        # Fallback seguro: normalizar a '/'
        return os.path.join(base, str(relativa).replace("\\", "/")).replace("\\", "/")


def _base_valida_para_obs(base, plataforma):
    """None si la base sirve para ese OBS; si no, el motivo corto."""
    if not base:
        return "está vacía"
    if not _es_ruta_absoluta_obs(base):
        return "no es una ruta absoluta"
    if "linux" in plataforma or "darwin" in plataforma or "mac" in plataforma:
        if not base.startswith("/"):
            return "el OBS está en Linux/macOS y no empieza con /"
    elif "win" in plataforma:
        if not (base.startswith("\\") or re.match(r"^[A-Za-z]:", base)):
            return "el OBS está en Windows y no parece ruta Windows (ej D:\\...)"
    return None


def _plataforma_obs():
    try:
        return str(getattr(E, "plataforma_obs", "") or "").lower()
    except Exception:
        return ""


def motivo_base_obs():
    """Motivo corto si el OBS remoto no tiene base útil; None si todo
    bien (misma PC, sin conexión o base válida). Sin carteles: es para
    el hint del menú. Nunca lanza."""
    try:
        if not E.conectado:
            return None
        try:
            remoto = obs_en_otra_pc()
        except Exception:
            remoto = False
        if not remoto:
            return None
        return _base_valida_para_obs(base_obs(), _plataforma_obs())
    except Exception:
        return None


def _leer_archivo_actual(nombre_fuente):
    """El local_file que la fuente tiene AHORA en OBS ('' si no hay).
    Nunca lanza."""
    try:
        cliente = E.cliente_obs
    except Exception:
        return ""
    if cliente is None:
        return ""
    try:
        respuesta = cliente.get_input_settings(nombre_fuente)
    except Exception:
        return ""
    try:
        ajustes = None
        if isinstance(respuesta, dict):
            ajustes = respuesta.get("input_settings") or respuesta.get("inputSettings")
        else:
            ajustes = getattr(respuesta, "input_settings", None)
        if ajustes is None and not isinstance(respuesta, dict):
            ajustes = getattr(respuesta, "inputSettings", None)
        if isinstance(ajustes, dict):
            return str(ajustes.get("local_file") or "").strip()
    except Exception:
        pass
    return ""


def _aprender_base_de(archivo):
    """Adopta la base desde un archivo con pinta de assets (segmento
    '/assets/') con formato válido para el OBS remoto. Guarda sola.
    Devuelve True si aprendió. Nunca lanza."""
    try:
        normal = str(archivo or "").replace("\\", "/")
    except Exception:
        return False
    if not normal:
        return False
    cortado = normal.lower().rfind("/assets/")
    if cortado < 0:
        return False
    base = normal[:cortado + len("/assets/")]
    if _base_valida_para_obs(base, _plataforma_obs()) is not None:
        return False
    try:
        mod_configuracion.guardar_config_interfaz({"carpeta_base_obs": base})
    except Exception:
        return False
    try:
        campo = getattr(E, "entrada_base_obs", None)
        if campo is not None:
            campo.delete(0, "end")
            campo.insert(0, base)
    except Exception:
        pass
    try:
        E._base_adoptada = True
    except Exception:
        pass
    try:
        mod_red.log_conexion("BASE_OBS", f"aprendida sola: {base}")
    except Exception:
        pass
    try:
        refrescar = getattr(E, "refrescar_hint_base_obs", None)
        if refrescar:
            refrescar()
    except Exception:
        pass
    return True


def intentar_aprender_base():
    """Auto-detecta la base remota desde las fuentes que YA existen en
    el OBS: si alguna tiene cargado un archivo con pinta de assets
    (carpeta 'assets' en la ruta) y con formato válido para el sistema
    de ese OBS, se adopta su carpeta y se guarda sola. Se reintenta en
    cada llamada mientras no haya base, en silencio. Devuelve True si aprendió algo."""
    try:
        if not E.conectado:
            return False
        try:
            remoto = obs_en_otra_pc()
        except Exception:
            remoto = False
        if not remoto:
            return False
        if base_obs():
            return False
        for nombre in (C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FUENTE_MUSICA):
            if _aprender_base_de(_leer_archivo_actual(nombre)):
                return True
        # Ninguna fuente de OBS trae un assets/ aprendible: se le pregunta
        # a la otra PC vinculada (/info) en segundo plano. No bloquea: si
        # responde, la base queda lista para el próximo disparo.
        try:
            from consola_obs.sync import motor as mod_motor_sync
            mod_motor_sync.adoptar_base_en_segundo_plano()
        except Exception:
            pass
        return False
    except Exception:
        return False


def _canonica_base(base):
    """/assets con un solo formato para comparar (dobles barras y
    trailing sobrantes colapsados). Protege raíz '/' , 'D:/' y UNC
    '//equipo'. Nunca lanza."""
    try:
        b = (base or "").strip().replace("\\", "/")
    except Exception:
        return ""
    if not b:
        return ""
    try:
        pref = ""
        resto = b
        if resto.startswith("//"):
            pref, resto = "//", resto[2:]
        while "//" in resto:
            resto = resto.replace("//", "/")
        b = pref + resto
        while (len(b) > 1 and b.endswith("/")
               and b != "/" and not re.match(r"^[A-Za-z]:/$", b)
               and not re.match(r"^//[^/]+$", b)):
            b = b[:-1]
        return b
    except Exception:
        return b


def _igual_base(a, b):
    """True si son la misma carpeta (tolerando \\ vs /, dobles barras
    y mayúsculas en rutas Windows). Nunca lanza."""
    try:
        ca, cb = _canonica_base(a), _canonica_base(b)
        if ca == cb:
            return True
        if re.match(r"^[A-Za-z]:", ca) and re.match(r"^[A-Za-z]:", cb):
            return ca.lower() == cb.lower()
        return False
    except Exception:
        return False


def _normalizar_base(base):
    """Quita espacios y barras finales (sin tocar la raíz '/' o 'D:/').
    Nunca lanza."""
    try:
        return _canonica_base(base)
    except Exception:
        try:
            return (base or "").strip()
        except Exception:
            return ""


def adoptar_base_desde_sync(raiz_remota, archivos_remotos=None, ruta_real_obs=None):
    """Adopta la carpeta assets del otro lado (la que reporta el sync
    por /info: el abspath de donde sirve, sea .exe, .py o mini) como
    Carpeta OBS, y la guarda. Es lo que hace que con solo sincronizar
    la ruta se detecte sola, sin importar dónde se descomprimió el
    .zip ni el sistema (Windows/Linux/macOS).

    Sólo adopta si la raíz es absoluta, con pinta de carpeta assets y
    compatible con la plataforma del OBS (si se conoce). Si el OBS está
    en esta misma PC no hace nada (la base no se usa). Si ya era la
    misma, tampoco toca nada. Actualiza el campo de Conexión y el hint.
    Devuelve True si la cambió. Nunca lanza.

    ANTES DE GUARDAR se verifica la raíz (ver `verificar_raiz_sync`):
    `/info` dice dónde el SERVIDOR SIRVE, no dónde OBS lee. Si OBS ya
    tiene un local_file real que apunta a otra carpeta, o si la lista
    de `/files` no coincide con nuestros assets, se avisa, se escribe
    `config/diagnostico_rutas.txt` y NO se guarda nada."""
    try:
        base = _normalizar_base(raiz_remota)
    except Exception:
        return False
    if not base:
        return False
    if not _es_ruta_absoluta_obs(base):
        try:
            mod_red.log_conexion("BASE_OBS",
                                 f"sync reportó una raíz no absoluta ({base}): no se adopta")
        except Exception:
            pass
        return False
    try:
        cola = base.replace("\\", "/").rstrip("/").split("/")[-1].lower()
    except Exception:
        cola = ""
    if cola != "assets":
        try:
            mod_red.log_conexion("BASE_OBS",
                                 f"sync reportó raíz sin pinta de assets ({base}): no se adopta")
        except Exception:
            pass
        return False
    try:
        plataforma = _plataforma_obs()
    except Exception:
        plataforma = ""
    if plataforma and _base_valida_para_obs(base, plataforma) is not None:
        try:
            mod_red.log_conexion("BASE_OBS",
                                 f"sync reportó {base} pero no vale para ese OBS ({plataforma}): no se adopta")
        except Exception:
            pass
        return False
    try:
        if getattr(E, "conectado", False) and not obs_en_otra_pc():
            mod_red.log_conexion("BASE_OBS",
                                 f"OBS en esta misma PC ({E.host_conectado}): {base} no hace falta")
            return False
    except Exception:
        pass
    try:
        actual = _normalizar_base(base_obs())
    except Exception:
        actual = ""
    if _igual_base(actual, base):
        return False
    # Verificación nueva: /info NO es garantía de que ahí lea OBS.
    ok, motivo = verificar_raiz_sync(base, archivos_remotos, ruta_real_obs)
    if not ok:
        try:
            mod_red.log_conexion(
                "BASE_OBS",
                f"sync reportó {base} pero NO se adopta: {motivo}. "
                f"Ver config/diagnostico_rutas.txt")
        except Exception:
            pass
        try:
            escribir_diagnostico_rutas(
                root_info=base, ruta_real_obs=ruta_real_obs,
                verificado=False, motivo=motivo)
        except Exception:
            pass
        return False
    try:
        mod_configuracion.guardar_config_interfaz({"carpeta_base_obs": base})
    except Exception:
        return False
    try:
        E._base_obs_dudosa = False
    except Exception:
        pass
    try:
        campo = getattr(E, "entrada_base_obs", None)
        if campo is not None:
            campo.delete(0, "end")
            campo.insert(0, base)
    except Exception:
        pass
    try:
        mod_red.log_conexion("BASE_OBS", f"detectada sola por sync: {base}")
    except Exception:
        pass
    try:
        refrescar = getattr(E, "refrescar_hint_base_obs", None)
        if refrescar:
            refrescar()
    except Exception:
        pass
    return True


def resolver_para_obs(ruta_local):
    """Ruta tal como hay que mandársela a OBS en set_input_settings:
    directa si misma PC (o sin base configurada), traducida
    (base_obs + relativa) si el OBS está en otra PC. Siempre con
    barras '/' (las acepta OBS en Windows y son obligatorias en
    Linux; por eso se normalizan AMBOS separadores: la base remota
    puede venir con el estilo del otro sistema).

    REGLA: Si el OBS es remoto y NO hay base válida configurada,
    devuelve "" (vacío) para NO escribir la ruta local de la consola.
    El caller debe manejar el caso vacío y avisar al usuario. Nunca lanza."""
    try:
        if not ruta_local:
            return ruta_local
        if not obs_en_otra_pc():
            # Misma PC: ruta directa con separador estándar
            return str(ruta_local).replace("\\", "/")
        # OBS remoto: NECESITAMOS base válida
        base = base_obs()
        if not base:
            # SIN base configurada para OBS remoto: NO devolvemos la ruta local
            # (sería D:/... en un Linux y no sonaría nada). Devolvemos vacío
            # para que el caller avise al usuario.
            return ""
        if not _es_ruta_absoluta_obs(base):
            # Base inválida: no es absoluta
            try:
                mod_red.log_conexion(
                    "BASE_OBS",
                    f"Carpeta OBS guardada ('{base}') no es una ruta absoluta: no se escribe nada")
            except Exception:
                pass
            return ""
        # Validar que la base coincida con la plataforma del OBS remoto
        motivo = _base_valida_para_obs(base, _plataforma_obs())
        if motivo:
            try:
                mod_red.log_conexion(
                    "BASE_OBS",
                    f"Carpeta OBS guardada ('{base}') no sirve para el OBS remoto ({motivo}): no se escribe nada")
            except Exception:
                pass
            return ""
        rel = relativizar(ruta_local)
        return _unir_ruta_obs(base, rel)
    except Exception:
        return ""


def _base_de_local_file(archivo):
    """Saca la carpeta .../assets/ de un local_file (el que OBS tiene
    cargado de verdad). '' si no tiene pinta de assets. Nunca lanza."""
    try:
        normal = str(archivo or "").replace("\\", "/")
        cortado = normal.lower().rfind("/assets/")
        if cortado < 0:
            return ""
        return normal[:cortado + len("/assets/")]
    except Exception:
        return ""


def base_real_desde_obs():
    """La base que OBS ESTÁ USANDO, leída del local_file de sus fuentes
    internas ('' si no hay ninguna). Es la fuente de verdad: `/info`
    dice dónde el servidor de sync SIRVE, que puede no ser donde OBS
    lee los medios. Nunca lanza."""
    try:
        for nombre in (C.NOMBRE_FUENTE_EFECTOS, C.NOMBRE_FUENTE_MUSICA):
            base = _base_de_local_file(_leer_archivo_actual(nombre))
            if base:
                return base
    except Exception:
        pass
    return ""


def _primer_audio_local():
    """Un audio conocido de nuestros assets (para el diagnóstico).
    Nunca lanza."""
    try:
        for carpeta in (R.CARPETA_SONIDOS_PAD, R.CARPETA_MUSICA, R.CARPETA_ASSETS):
            if not os.path.isdir(carpeta):
                continue
            for nombre in sorted(os.listdir(carpeta)):
                ruta = os.path.join(carpeta, nombre)
                if os.path.isfile(ruta) and es_audio(ruta):
                    return ruta
    except Exception:
        pass
    return ""


def _existe_en_assets_local(nombres):
    """True si AL MENOS UN nombre de `/files` existe bajo nuestros
    assets. Después de un sync ambos lados son espejo: si no coincide
    ni uno, la raíz reportada no es la de nuestros sonidos. Nunca lanza."""
    try:
        raiz = os.path.abspath(R.CARPETA_ASSETS)
        for nombre in list(nombres or [])[:400]:
            rel = str(nombre or "").replace("\\", "/").strip("/")
            if not rel or rel.startswith("..") or "\\" in rel:
                continue
            if os.path.isfile(os.path.join(raiz, *rel.split("/"))):
                return True
    except Exception:
        pass
    return False


def verificar_raiz_sync(raiz_remota, archivos_remotos=None, ruta_real_obs=None):
    """(ok, motivo) para la raíz que vino en `/info`.

    Reglas (documentadas aquí para no repetir el error):
      1. Si OBS ya tiene un local_file real, la base debe coincidir con
         la raíz reportada; si no, el servidor sirve OTRA carpeta y
         adoptarla dejaría el stream mudo.
      2. Si hay lista de `/files`, al menos un archivo conocido debe
         existir bajo nuestros assets (el espejo local).
    `ruta_real_obs=None` se resuelve solo leyendo OBS. Nunca lanza."""
    try:
        if not raiz_remota:
            return False, "la raíz reportada está vacía"
        base = _normalizar_base(raiz_remota)
        if not _es_ruta_absoluta_obs(base):
            return False, "la raíz reportada no es absoluta"
    except Exception:
        return False, "no se pudo leer la raíz reportada"
    if ruta_real_obs is None:
        try:
            ruta_real_obs = base_real_desde_obs()
        except Exception:
            ruta_real_obs = ""
    if ruta_real_obs:
        real = _normalizar_base(ruta_real_obs)
        if not _igual_base(base, real):
            return (False, f"el OBS está leyendo de {real}, no de {base} "
                           "(el servidor de sync sirve otra carpeta)")
    if archivos_remotos:
        if not _existe_en_assets_local(archivos_remotos):
            return (False, "ningún archivo de /files existe en nuestros assets "
                           "(la otra PC no está sirviendo esta carpeta)")
    return True, ""


def escribir_diagnostico_rutas(nombre_fuente=None, ruta_local=None, root_info="",
                               ruta_real_obs="", verificado=None, motivo=""):
    """Deja en config/diagnostico_rutas.txt las TRES rutas del MISMO
    sonido para compararlas a simple vista:
      (a) la que le mandamos a OBS,
      (b) la que reportó /info,
      (c) la real en la PC del OBS (local_file del propio OBS, o la
          esperada armando root + relativa).
    Incluye: estilo de ruta detectado, si coincide con carpeta local de la consola.
    Se sobreescribe en cada verificación. Nunca lanza."""
    try:
        import datetime
        nombre_fuente = nombre_fuente or C.NOMBRE_FUENTE_EFECTOS
        if not ruta_local:
            ruta_local = _primer_audio_local()
        rel = relativizar(ruta_local) if ruta_local else "(sin archivo local de ejemplo)"
        enviada = resolver_para_obs(ruta_local) if ruta_local else "(sin archivo local)"
        root = str(root_info or "").strip() or "(sin respuesta /info)"
        if not ruta_real_obs:
            actual = _leer_archivo_actual(nombre_fuente)
            if actual:
                ruta_real_obs = actual
            elif root_info and ruta_local:
                ruta_real_obs = (str(root_info).replace("\\", "/").rstrip("/")
                                 + "/" + str(rel).replace("\\", "/"))
            else:
                ruta_real_obs = "(OBS no reporta local_file)"
        estado = "sin verificar"
        if verificado is True:
            estado = "OK (coinciden)"
        elif verificado is False:
            estado = "NO coincide: no se guardó la Carpeta OBS"
        # Detectar estilo de ruta del root
        estilo = _estilo_ruta_obs(root) if root != "(sin respuesta /info)" else "desconocido"
        # Aviso si root coincide con carpeta local de la consola (misma PC)
        aviso_misma_pc = ""
        try:
            local_assets = os.path.abspath(R.CARPETA_ASSETS).replace("\\", "/")
            root_norm = root.replace("\\", "/").rstrip("/")
            if root_norm and root_norm == local_assets:
                aviso_misma_pc = "  ⚠ AVISO: root de /info coincide con la carpeta assets LOCAL de esta consola. ¿Estás probando en una sola PC?"
        except Exception:
            pass
        lineas = [
            "Diagnóstico de rutas OBS (mismo sonido en las 3 líneas)",
            f"Fecha: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Fuente OBS: {nombre_fuente}",
            f"Relativa en assets: {rel}",
            f"Estilo de ruta detectado (OBS): {estilo}",
            "",
            f"(a) Ruta ENVIADA a OBS : {enviada}",
            f"(b) root de /info       : {root}",
            f"(c) Ruta REAL en PC OBS : {ruta_real_obs}",
            "",
            f"Resultado: {estado}",
        ]
        if aviso_misma_pc:
            lineas.append(aviso_misma_pc)
        if motivo:
            lineas.append(f"Motivo: {motivo}")
        with open(ARCHIVO_DIAGNOSTICO_RUTAS, "w", encoding="utf-8") as f:
            f.write("\n".join(lineas) + "\n")
    except Exception:
        pass


def probar_ruta_base(base=None, archivos_remotos=None):
    """(ok, mensaje) del botón 'Probar ruta'. No escribe la config:
    sólo comprueba que la ruta sea absoluta, válida para la plataforma
    del OBS y que coincida con lo que OBS está usando (si lo dice).
    Deja el diagnóstico en disco para comparar las 3 rutas. Nunca lanza."""
    try:
        texto = base if base is not None else base_obs()
        candidata = _normalizar_base(texto)
        if not candidata:
            return False, "Poné una Carpeta OBS antes de probarla."
        if not _es_ruta_absoluta_obs(candidata):
            return False, f"{candidata}: no es una ruta absoluta (ej D:/... o /home/...)."
        motivo = _base_valida_para_obs(candidata, _plataforma_obs())
        if motivo:
            return False, f"{candidata}: {motivo}."
        real = base_real_desde_obs()
        ok, motivo = verificar_raiz_sync(candidata, archivos_remotos, real)
        try:
            escribir_diagnostico_rutas(
                root_info=candidata, ruta_real_obs=real,
                verificado=ok, motivo=motivo)
        except Exception:
            pass
        if not ok:
            return False, f"No coincide ({motivo}). Ver config/diagnostico_rutas.txt."
        return (True, f"Ruta coherente: {candidata}. "
                      "Compará las 3 rutas en config/diagnostico_rutas.txt.")
    except Exception as e:
        return False, f"No se pudo probar: {e}"


def ruta_para_enviar(nombre_fuente, ruta_local):
    """(ruta, hay_que_fijar): qué mandar al OBS para esa fuente.
    En remoto, si la fuente YA tiene un archivo válido para el sistema
    del OBS (ej lo pusiste a mano con Examinar) y lo que calcularíamos
    nosotros es inválido allá (típico: sin base saldría D:/... en un
    Linux), NO se pisa: se usa el que ya está (y se aprende la base de
    él). Si lo nuestro vale, se fija como siempre.

    Si no hay base válida para OBS remoto, devuelve ("", False) y
    registra aviso en log_conexion para que la UI lo muestre. Nunca lanza."""
    try:
        if not E.conectado:
            return ruta_local, True
        try:
            remoto = obs_en_otra_pc()
        except Exception:
            remoto = False
        if not remoto:
            return resolver_para_obs(ruta_local), True
        # OBS remoto
        plataforma = _plataforma_obs()
        nuestra = resolver_para_obs(ruta_local)
        if not nuestra:
            # SIN base válida: no escribimos nada y avisamos
            try:
                mod_red.log_conexion(
                    "BASE_OBS",
                    "OBS remoto sin Carpeta OBS válida: no se puede armar ruta para '{}'. "
                    "Sincronizá o poné la ruta a mano en Ajustes -> Conexión -> Carpeta OBS.".format(nombre_fuente))
            except Exception:
                pass
            return "", False
        actual = _leer_archivo_actual(nombre_fuente)
        if (actual
                and _base_valida_para_obs(actual, plataforma) is None
                and _base_valida_para_obs(nuestra, plataforma) is not None):
            _aprender_base_de(actual)
            return actual, False
        return nuestra, True
    except Exception:
        try:
            return resolver_para_obs(ruta_local), True
        except Exception:
            return "", False


def reintentar_si_no_arranca(nombre_fuente, sigue_vigente, espera_seg=2.5):
    """Hilo: si el OBS remoto no arranca el medio (ni PLAYING ni ENDED
    ni duración en ~espera_seg), manda un RESTART más y lo anota en el
    log. Cubre la carrera set→restart en enlaces con latencia (el
    restart llegaba antes de que OBS aplicara el archivo y era
    silencio). En misma PC no hace nada. Nunca lanza."""
    def _hilo():
        try:
            import time as _t
            fin = _t.time() + espera_seg
            while _t.time() < fin:
                try:
                    if not sigue_vigente():
                        return
                    respuesta = E.cliente_obs.get_media_input_status(nombre_fuente)
                except Exception:
                    return
                estado = None
                dur = 0
                try:
                    if isinstance(respuesta, dict):
                        estado = respuesta.get("media_state") or respuesta.get("mediaState")
                        dur = respuesta.get("media_duration") or respuesta.get("mediaDuration") or 0
                    else:
                        estado = getattr(respuesta, "media_state", None)
                        dur = getattr(respuesta, "media_duration", 0) or 0
                except Exception:
                    pass
                try:
                    hay = (estado == "OBS_MEDIA_STATE_PLAYING"
                           or estado == "OBS_MEDIA_STATE_ENDED"
                           or (dur and float(dur) > 0))
                except Exception:
                    hay = False
                if hay:
                    return
                _t.sleep(0.3)
            try:
                if not sigue_vigente():
                    return
                E.cliente_obs.trigger_media_input_action(
                    nombre_fuente, "OBS_WEBSOCKET_MEDIA_INPUT_ACTION_RESTART")
            except Exception:
                return
            try:
                mod_red.log_conexion("BASE_OBS",
                                     f"re-disparo a '{nombre_fuente}' por falta de arranque")
            except Exception:
                pass
        except Exception:
            pass
    try:
        if not E.conectado:
            return
        try:
            remoto = obs_en_otra_pc()
        except Exception:
            remoto = False
        if not remoto:
            return
        threading.Thread(target=_hilo, daemon=True).start()
    except Exception:
        pass
