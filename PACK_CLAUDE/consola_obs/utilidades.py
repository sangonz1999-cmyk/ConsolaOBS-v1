import re
from consola_obs import estado as E
from consola_obs import constantes as C


def medida_actual():
    """Medida del tamaño de ícono elegido (Chico/Mediano/Grande), FIJA
    sin importar el tamaño de la ventana (como el soundboard de Nico:
    pads de tamaño fijo que se reacomodan, nunca se destruyen ni
    re-escalan al redimensionar). Los pads siempre quedan cuadrados. Si
    la ventana es chica, aparecen las barras de desplazamiento."""
    base = C.TAMANOS_ICONO[E.tamano_icono_actual]
    # Factor de alto de tarjeta (Compacto/Normal/Alto/Muy alto): escala
    # el canal y suma el delta al alto total, así el fader, el medidor
    # y las marcas se estiran solos.
    factor_alto = C.ALTOS_TARJETA.get(E.alto_tarjeta_actual, 1.0)
    delta_alto = round(base["fuente_alto_canal"] * (factor_alto - 1.0))
    return {
        "diametro_boton": max(24, base["diametro_boton"]),
        "fuente_boton": max(12, base["fuente_boton"]),
        "pad_ancho": max(70, base["pad_ancho"]),
        "pad_alto": max(70, base["pad_alto"]),
        "diametro_pad_chico": max(16, base["diametro_pad_chico"]),
        "fuente_pad_icono": max(12, base["fuente_pad_icono"]),
        "fuente_pad_texto": max(8, base["fuente_pad_texto"]),
        "fuente_ancho": max(86, base["fuente_ancho"]),
        "fuente_alto": max(270, base["fuente_alto"] + delta_alto),
        "fuente_alto_canal": max(72, round(base["fuente_alto_canal"] * factor_alto)),
        "fuente_ancho_vu": max(8, base["fuente_ancho_vu"]),
        "fuente_nombre": max(10, base["fuente_nombre"]),
    }


# ---------------------------------------------------------------------
# Nombres en N renglones sin cortar palabras por la mitad
# ---------------------------------------------------------------------
_PUNTOS_DE_CORTE = re.compile(r"(?<=[\s_\-.])")


def partir_nombre(texto, medir, ancho_max, max_renglones=2):
    """Arma el texto de un nombre en hasta 'max_renglones' renglones de
    'ancho_max' píxeles. 'medir(texto)' devuelve el ancho en píxeles
    (por ejemplo tkinter.font.Font.measure).

    Se corta sólo en espacios y después de "_", "-" o "." (nombres de
    archivo como "gato-riendo.mp3" o "Soundboard_Efectos"), nunca a mitad
    de palabra salvo que una palabra sola no entre en el renglón. Si al
    final sobra texto, el último renglón termina en "…".

    Devuelve (texto_con_saltos, entro_completo)."""
    texto = " ".join(str(texto or "").split())
    if not texto:
        return "", True
    piezas = [p for p in _PUNTOS_DE_CORTE.split(texto) if p]
    renglones, actual = [], ""
    for pieza in piezas:
        candidato = actual + pieza
        if medir(candidato.rstrip()) <= ancho_max:
            actual = candidato
            continue
        if actual.strip():
            renglones.append(actual.rstrip())
            actual = ""
        pieza = pieza.lstrip()
        # Una pieza sola más ancha que el renglón: se corta por letras.
        while pieza and medir(pieza.rstrip()) > ancho_max:
            corte = len(pieza) - 1
            while corte > 1 and medir(pieza[:corte]) > ancho_max:
                corte -= 1
            renglones.append(pieza[:corte])
            pieza = pieza[corte:]
        actual = pieza
    if actual.strip():
        renglones.append(actual.rstrip())
    if len(renglones) <= max_renglones:
        return "\n".join(renglones), True
    visibles = renglones[:max_renglones]
    ultimo = visibles[-1]
    while ultimo and medir(ultimo.rstrip(" _-.") + "…") > ancho_max:
        ultimo = ultimo[:-1]
    visibles[-1] = (ultimo.rstrip(" _-.") + "…") if ultimo else "…"
    return "\n".join(visibles), False


def nombre_que_entra(texto, familia, tam_max, ancho_max, max_renglones=2, achique_max=2,
                     tam_minimo=7, peso="bold"):
    """Elige tamaño y texto para un nombre: prueba el tamaño normal y
    hasta 'achique_max' puntos menos (nunca debajo de 'tam_minimo'), y
    se queda con el primero en que el nombre entra completo. Si en
    ninguno entra, usa el más chico permitido y recorta con "…". Así
    los nombres no se achican hasta volverse ilegibles.
    Devuelve (tamaño, texto_con_saltos)."""
    import tkinter.font as tkfont
    tam_max = int(tam_max)
    tam_piso = max(tam_minimo, tam_max - achique_max)
    tam_piso = min(tam_piso, tam_max)
    texto_final = texto
    for tam in range(tam_max, tam_piso - 1, -1):
        fuente = tkfont.Font(family=familia, size=tam, weight=peso)
        texto_final, completo = partir_nombre(texto, fuente.measure, ancho_max, max_renglones)
        if completo:
            return tam, texto_final
    return tam_piso, texto_final
