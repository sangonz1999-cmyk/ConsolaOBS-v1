"""Piezas pintadas con Pillow: degradados, sombras, brillos y bordes
suavizados (todo se dibuja al cuádruple y se reduce, así nada se ve
pixelado).

Tk no tiene fondos transparentes ni degradados: una etiqueta siempre
pinta un rectángulo liso detrás de su texto. Por eso las zonas con
degradado (cabecera, barras de título, botones, chip de conexión) se
arman como un Canvas con una imagen de fondo y el texto encima como
ítem del canvas.

Si Pillow no está, cada pieza cae a un dibujo plano con primitivas de
Tk: el programa funciona igual, sólo que sin los efectos.
"""
import tkinter as tk
import tkinter.font as tkfont

from consola_obs.compat import HAY_PILLOW, Image, ImageDraw, ImageFilter, ImageTk
from consola_obs import estado as E
from consola_obs import constantes as C

S = 4  # supersampling


# ---------------------------------------------------------------------
# Colores
# ---------------------------------------------------------------------
def rgb(color):
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def hex_de(rgb_):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb_[:3])


def mezclar(a, b, t):
    ra, rb = rgb(a), rgb(b)
    return hex_de(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def aclarar(color, t):
    return mezclar(color, "#ffffff", t)


def oscurecer(color, t):
    return mezclar(color, "#000000", t)


# ---------------------------------------------------------------------
# Imágenes base
# ---------------------------------------------------------------------
def degradado_vertical(ancho, alto, arriba, abajo):
    """Imagen RGB con degradado de arriba hacia abajo."""
    columna = Image.new("RGB", (1, max(1, alto)))
    a, b = rgb(arriba), rgb(abajo)
    for y in range(alto):
        t = y / max(1, alto - 1)
        columna.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)))
    return columna.resize((max(1, ancho), max(1, alto)))


def degradado_horizontal(ancho, alto, izquierda, derecha, alfa_izq=255, alfa_der=255):
    fila = Image.new("RGBA", (max(1, ancho), 1))
    a, b = rgb(izquierda), rgb(derecha)
    for x in range(ancho):
        t = x / max(1, ancho - 1)
        fila.putpixel((x, 0), tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
                      + (int(alfa_izq + (alfa_der - alfa_izq) * t),))
    return fila.resize((max(1, ancho), max(1, alto)))


def placa(ancho, alto, radio, arriba, abajo, borde=None, brillo=0.0, grosor_borde=1):
    """Rectángulo redondeado RGBA con degradado vertical, borde fino y un
    filo de luz arriba (como un botón físico iluminado desde arriba)."""
    W, H = max(1, ancho) * S, max(1, alto) * S
    vacio = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    mascara = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mascara).rounded_rectangle([0, 0, W - 1, H - 1], radius=radio * S, fill=255)
    img = Image.composite(degradado_vertical(W, H, arriba, abajo).convert("RGBA"), vacio, mascara)
    if brillo:
        # Filo de luz: contorno claro sólo en la mitad de arriba.
        luz = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(luz).rounded_rectangle(
            [S, S, W - 1 - S, H - 1 - S], radius=max(1, radio - 1) * S,
            outline=(255, 255, 255, int(255 * brillo)), width=S)
        mitad = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mitad).rectangle([0, 0, W, int(H * 0.5)], fill=255)
        img.alpha_composite(Image.composite(luz, vacio, mitad))
    if borde:
        ImageDraw.Draw(img).rounded_rectangle(
            [0, 0, W - 1, H - 1], radius=radio * S,
            outline=rgb(borde) + (255,), width=grosor_borde * S)
    return img.resize((max(1, ancho), max(1, alto)), Image.LANCZOS)


def sombra(ancho, alto, radio, desenfoque=6, alfa=150, color="#000000"):
    """Sombra difusa (RGBA) de un rectángulo redondeado de ancho x alto,
    con margen alrededor para el desenfoque. Devuelve (imagen, margen)."""
    margen = desenfoque * 2 + 2
    W, H = ancho + 2 * margen, alto + 2 * margen
    mascara = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mascara).rounded_rectangle(
        [margen, margen, margen + ancho - 1, margen + alto - 1], radius=radio, fill=alfa)
    mascara = mascara.filter(ImageFilter.GaussianBlur(desenfoque))
    img = Image.new("RGBA", (W, H), rgb(color) + (0,))
    img.putalpha(mascara)
    return img, margen


def resplandor(ancho, alto, radio, color, desenfoque=6, alfa=90):
    return sombra(ancho, alto, radio, desenfoque, alfa, color)


def pegar_con_sombra(fondo, pieza, x, y, radio, desenfoque=5, alfa=140, dy=2):
    """Pega 'pieza' (RGBA) en 'fondo' (RGBA) con una sombra suave debajo."""
    s, m = sombra(pieza.width, pieza.height, radio, desenfoque, alfa)
    fondo.alpha_composite(s, (x - m, y - m + dy))
    fondo.alpha_composite(pieza, (x, y))


def a_tk(img):
    return ImageTk.PhotoImage(img)


# ---------------------------------------------------------------------
# Texto sobre canvas (con proxy compatible con Label.config)
# ---------------------------------------------------------------------
class TextoEnCanvas:
    """Se comporta como una etiqueta de Tk (config/configure/cget/bind)
    pero es un ítem de texto de un Canvas: así puede ir sobre un fondo
    con degradado. 'bg' se ignora (no hay fondo propio)."""

    def __init__(self, canvas, item, sombra_item=None):
        self.canvas = canvas
        self.item = item
        self.sombra_item = sombra_item

    def config(self, **kw):
        cambios = {}
        if "text" in kw:
            cambios["text"] = kw["text"]
        if "fg" in kw:
            cambios["fill"] = kw["fg"]
        if "font" in kw:
            cambios["font"] = kw["font"]
        if cambios:
            self.canvas.itemconfig(self.item, **cambios)
            if self.sombra_item is not None:
                cambios.pop("fill", None)
                if cambios:
                    self.canvas.itemconfig(self.sombra_item, **cambios)
        if "cursor" in kw:
            self.canvas.config(cursor=kw["cursor"])

    configure = config

    def cget(self, clave):
        if clave == "text":
            return self.canvas.itemcget(self.item, "text")
        if clave == "fg":
            return self.canvas.itemcget(self.item, "fill")
        return ""

    def bind(self, secuencia, funcion, add=None):
        return self.canvas.tag_bind(self.item, secuencia, funcion, add)

    def winfo_exists(self):
        try:
            return self.canvas.winfo_exists()
        except Exception:
            return False


def texto_con_sombra(canvas, x, y, texto, fuente, color="white", anchor="w", tags=()):
    """Texto con una sombra de 1 px debajo (le da cuerpo sobre los
    degradados). Devuelve un TextoEnCanvas."""
    sombra_id = canvas.create_text(x + 1, y + 1, text=texto, font=fuente,
                                   fill="#0b0e14", anchor=anchor, tags=tags)
    item = canvas.create_text(x, y, text=texto, font=fuente, fill=color, anchor=anchor, tags=tags)
    return TextoEnCanvas(canvas, item, sombra_id)


# ---------------------------------------------------------------------
# Barra de título de panel
# ---------------------------------------------------------------------
ICONO_MENU = "menu"      # valor de 'icono' que dibuja las tres líneas simétricas
LADO_ICONO_MENU = 28


def imagen_icono_menu(fondo, color="#dfe6f3", hover=False, lado=LADO_ICONO_MENU):
    """Icono de menú: tres barras IGUALES (mismo largo y grosor, extremos
    redondeados) separadas parejo y centradas en un cuadrado. Se dibuja a
    4x y se reduce, así queda suave y exactamente simétrico en vertical y
    horizontal. Con hover=True lleva un fondo redondeado más claro."""
    S = 4
    W = lado * S
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if hover:
        d.rounded_rectangle([0, 0, W - 1, W - 1], radius=6 * S,
                            fill=rgb(mezclar(fondo, "#ffffff", 0.14)) + (255,))
    # Coordenadas ENTERAS e inclusivas, simétricas respecto del centro
    # (a un lado x, al otro W-1-x): con decimales Pillow redondea cada
    # borde por su cuenta y el icono salía torcido.
    largo, grosor, separacion = 14 * S, 2 * S, 6 * S
    x0 = (W - largo) // 2
    x1 = W - 1 - x0
    for k in (-1, 0, 1):
        y0 = W // 2 + k * separacion - grosor // 2
        d.rounded_rectangle([x0, y0, x1, y0 + grosor - 1], radius=grosor // 2,
                            fill=rgb(color) + (255,))
    return img.resize((lado, lado), Image.LANCZOS)


class BarraTitulo(tk.Canvas):
    """Barra de título de panel con degradado, filo de luz arriba, línea
    de acento abajo que se desvanece hacia la derecha y franja de acento
    a la izquierda."""

    ALTO = 40

    def __init__(self, padre, texto, icono=None, al_icono=None):
        super().__init__(padre, height=self.ALTO, highlightthickness=0, bd=0,
                         bg=E.color_barra_titulo(), cursor="fleur")
        self._foto = None
        self._ancho = 0
        self._fondo_id = self.create_image(0, 0, anchor="nw")
        x = 18
        self.icono = None
        self._icono_img = None
        if icono == ICONO_MENU:
            base = E.color_barra_titulo()
            cy = self.ALTO // 2
            if HAY_PILLOW:
                normal = a_tk(imagen_icono_menu(base))
                resaltado = a_tk(imagen_icono_menu(base, "#ffffff", hover=True))
                self._icono_img = (normal, resaltado)      # referencias (Tk no las retiene)
                item = self.create_image(16, cy, anchor="w", image=normal, tags=("icono",))
                if al_icono is not None:
                    self.tag_bind("icono", "<Enter>", lambda e, i=item, f=resaltado: self.itemconfig(i, image=f))
                    self.tag_bind("icono", "<Leave>", lambda e, i=item, f=normal: self.itemconfig(i, image=f))
            else:
                for k in (-1, 0, 1):
                    self.create_line(22, cy + k * 6, 38, cy + k * 6, width=2, fill="#dfe6f3",
                                     capstyle="round", tags=("icono",))
            x = 16 + LADO_ICONO_MENU + 12
            if al_icono is not None:
                self.tag_bind("icono", "<ButtonPress-1>", al_icono)
                self.tag_bind("icono", "<Enter>", lambda e: self.config(cursor="hand2"), "+")
                self.tag_bind("icono", "<Leave>", lambda e: self.config(cursor="fleur"), "+")
        elif icono:
            self.icono = texto_con_sombra(self, x, self.ALTO // 2, icono,
                                          (E.FUENTE_UI, 12, "bold"), tags=("icono",))
            x += 26
            if al_icono is not None:
                self.tag_bind("icono", "<ButtonPress-1>", al_icono)
                self.tag_bind("icono", "<Enter>", lambda e: self.config(cursor="hand2"))
                self.tag_bind("icono", "<Leave>", lambda e: self.config(cursor="fleur"))
        self.titulo = texto_con_sombra(self, x, self.ALTO // 2, texto,
                                       (E.FUENTE_UI, 11, "bold"), tags=("titulo",))
        self.bind("<Configure>", self._repintar)

    def sobre_icono(self):
        try:
            return "icono" in self.gettags("current")
        except Exception:
            return False

    def _repintar(self, event=None):
        ancho = max(1, self.winfo_width())
        if ancho == self._ancho:
            return
        self._ancho = ancho
        if not HAY_PILLOW:
            self.config(bg=E.color_barra_titulo())
            return
        base = E.color_barra_titulo()
        acento = E.color_acento()
        # Plana: color liso y una línea de acento de 2 px abajo (sin
        # degradados ni filo de luz).
        img = Image.new("RGBA", (ancho, self.ALTO), rgb(base) + (255,))
        d = ImageDraw.Draw(img)
        d.line([(0, self.ALTO - 3), (ancho, self.ALTO - 3)], fill=rgb(mezclar(base, "#ffffff", 0.06)) + (255,))
        d.rectangle([0, self.ALTO - 2, ancho, self.ALTO], fill=rgb(acento) + (255,))
        d.rectangle([0, 0, 3, self.ALTO - 3], fill=rgb(acento) + (255,))
        self._foto = a_tk(img)
        self.itemconfig(self._fondo_id, image=self._foto)
        self.tag_lower(self._fondo_id)


# ---------------------------------------------------------------------
# Botón con relieve
# ---------------------------------------------------------------------
class BotonPintado(tk.Canvas):
    """Botón con degradado, borde, filo de luz y sombra; se aclara al
    pasar el mouse y se hunde al apretarlo."""

    def __init__(self, padre, texto, comando, primario=False, alto=36, fondo_padre=None):
        self._fondo_padre = fondo_padre or E.color_fondo_panel()
        super().__init__(padre, height=alto + 6, highlightthickness=0, bd=0,
                         bg=self._fondo_padre, cursor="hand2")
        self._texto = texto
        self._comando = comando
        self._primario = primario
        self._alto = alto
        self._estado = "normal"
        self._foto = None
        self._ancho = 0
        self._img_id = self.create_image(0, 0, anchor="nw")
        self._txt = texto_con_sombra(self, 0, 0, texto, (E.FUENTE_UI, 9, "bold"), anchor="center")
        self.bind("<Configure>", lambda e: self._repintar(forzar=False))
        self.bind("<Enter>", lambda e: self._cambiar("hover"))
        self.bind("<Leave>", lambda e: self._cambiar("normal"))
        self.bind("<ButtonPress-1>", lambda e: self._cambiar("apretado"))
        self.bind("<ButtonRelease-1>", self._soltar)

    def _soltar(self, event):
        dentro = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._cambiar("hover" if dentro else "normal")
        if dentro and self._comando:
            self._comando()

    def _cambiar(self, estado):
        self._estado = estado
        self._repintar(forzar=True)

    def _colores(self):
        if self._primario:
            base = E.color_acento()
            color_texto = "white"
        else:
            base = "#232a36" if E.es_moderna() else "#1d2431"
            color_texto = "#d9e0ec"
        if self._estado == "hover":
            base = aclarar(base, 0.08)
        elif self._estado == "apretado":
            base = oscurecer(base, 0.10)
        return base, color_texto

    def _repintar(self, forzar=False):
        ancho = max(1, self.winfo_width())
        if not forzar and ancho == self._ancho:
            return
        self._ancho = ancho
        base, color_texto = self._colores()
        if HAY_PILLOW:
            # Plano: relleno liso con un borde fino un poco más claro.
            lienzo = Image.new("RGBA", (ancho, self._alto + 6), rgb(self._fondo_padre) + (255,))
            pieza = placa(ancho - 4, self._alto, 5, base, base,
                          borde=aclarar(base, 0.14 if not self._primario else 0.25))
            lienzo.alpha_composite(pieza, (2, 2))
            self._foto = a_tk(lienzo)
            self.itemconfig(self._img_id, image=self._foto)
        else:
            self.config(bg=base)
        self._txt.config(fg=color_texto)
        self.coords(self._txt.item, ancho / 2, self._alto / 2 + 2)
        self.coords(self._txt.sombra_item, ancho / 2, self._alto / 2 + 2)
        # Sin sombra de texto: modernos = texto liso.
        self.itemconfig(self._txt.sombra_item, state="hidden")


# ---------------------------------------------------------------------
# Chip de estado de conexión
# ---------------------------------------------------------------------
class ChipEstado(tk.Canvas):
    """Pastilla de estado: LED con resplandor + texto, sobre el recorte
    del fondo de la cabecera. Acepta config(highlightbackground=...) del
    código viejo sin dibujar un borde de Tk (el color lo da el estado)."""

    ANCHO, ALTO = 176, 40

    def __init__(self, padre):
        super().__init__(padre, width=self.ANCHO, height=self.ALTO, highlightthickness=0,
                         bd=0, cursor="hand2", bg=E.color_cabecera_arriba())
        self._texto = "DESCONECTADO"
        self._color = "#ff5d6c"
        self._fondo = None
        self._foto = None
        self._hover = False
        self._img_id = self.create_image(0, 0, anchor="nw")
        self._txt = self.create_text(44, self.ALTO // 2, anchor="w", text=self._texto,
                                     fill=self._color, font=(E.FUENTE_UI, 9, "bold"))
        tk.Canvas.bind(self, "<Enter>", lambda e: self._set_hover(True), "+")
        tk.Canvas.bind(self, "<Leave>", lambda e: self._set_hover(False), "+")

    def _set_hover(self, valor):
        self._hover = valor
        self.repintar()

    def config(self, cnf=None, **kw):
        kw.pop("highlightbackground", None)
        if cnf or kw:
            return tk.Canvas.config(self, cnf, **kw)

    configure = config

    def fijar(self, texto=None, color=None, fuente=None):
        if texto is not None:
            # "● RECONECTANDO… (intento 3)" -> "RECONECTANDO…": el chip es
            # de ancho fijo y el número de intento no aporta.
            limpio = texto.replace("●", "").split("(")[0].strip()
            self._texto = limpio
            self.itemconfig(self._txt, text=self._texto)
        if color is not None:
            self._color = color
        if fuente is not None:
            self.itemconfig(self._txt, font=fuente)
        self.repintar()

    def fijar_fondo(self, recorte_pil):
        self._fondo = recorte_pil
        self.repintar()

    def repintar(self):
        if not HAY_PILLOW or self._fondo is None:
            tk.Canvas.config(self, bg=E.color_cabecera_arriba())
            self.itemconfig(self._txt, fill=self._color)
            return
        lienzo = self._fondo.convert("RGBA").copy()
        w, h = self.ANCHO - 12, self.ALTO - 10
        x, y = 6, 5
        # Pastilla plana, oscura, con un borde fino del color del estado.
        pieza = placa(w, h, h // 2, "#10141a", "#10141a",
                      borde=mezclar(self._color, "#10141a", 0.55 if not self._hover else 0.30))
        lienzo.alpha_composite(pieza, (x, y))
        # LED liso con un halo muy suave.
        cx, cy = x + 18, self.ALTO // 2
        halo, mh = resplandor(8, 8, 4, self._color, desenfoque=3, alfa=110)
        lienzo.alpha_composite(halo, (cx - 4 - mh, cy - 4 - mh))
        led = Image.new("RGBA", (10 * S, 10 * S), (0, 0, 0, 0))
        ImageDraw.Draw(led).ellipse([0, 0, 10 * S - 1, 10 * S - 1], fill=rgb(self._color) + (255,))
        lienzo.alpha_composite(led.resize((10, 10), Image.LANCZOS), (cx - 5, cy - 5))
        self._foto = a_tk(lienzo)
        self.itemconfig(self._img_id, image=self._foto)
        self.itemconfig(self._txt, fill=aclarar(self._color, 0.2))
        self.coords(self._txt, x + 32, cy)


class ProxyEstado:
    """E.estado: el código de conexión le hace config(text=..., fg=...)
    como si fuera una etiqueta; acá se traduce al ChipEstado."""

    def __init__(self, chip):
        self.chip = chip

    def config(self, **kw):
        self.chip.fijar(texto=kw.get("text"), color=kw.get("fg"), fuente=kw.get("font"))

    configure = config

    def cget(self, clave):
        if clave == "text":
            return self.chip._texto
        if clave == "fg":
            return self.chip._color
        return ""

    def bind(self, secuencia, funcion, add=None):
        return self.chip.bind(secuencia, funcion, add)

    def pack(self, *a, **k):
        return None


# ---------------------------------------------------------------------
# Cabecera
# ---------------------------------------------------------------------
def fondo_cabecera(ancho, alto):
    """Fondo de la cabecera (RGBA): un degradado casi imperceptible (3 %)
    y una línea de acento fina abajo."""
    arriba, abajo = E.color_cabecera_arriba(), E.color_cabecera_abajo()
    acento = E.color_acento()
    img = degradado_vertical(ancho, alto, arriba, abajo).convert("RGBA")
    d = ImageDraw.Draw(img)
    d.rectangle([0, alto - 2, ancho, alto], fill=rgb(acento) + (255,))
    return img


def logo_cabecera(lado=48):
    """Logo: cuadrado liso del color de acento, esquinas sutiles y barras
    de ecualizador blancas."""
    acento = E.color_acento()
    lienzo = Image.new("RGBA", (lado + 16, lado + 16), (0, 0, 0, 0))
    pieza = placa(lado, lado, 9, acento, acento)
    d = ImageDraw.Draw(pieza)
    alturas = (0.36, 0.62, 0.86, 0.50, 0.72)
    ancho_barra = 4
    separacion = 7
    x0 = lado / 2 - (len(alturas) - 1) * separacion / 2
    for k, a in enumerate(alturas):
        h = lado * 0.62 * a
        cx = x0 + k * separacion
        d.rounded_rectangle([cx - ancho_barra / 2, lado / 2 - h / 2, cx + ancho_barra / 2, lado / 2 + h / 2],
                            radius=2, fill=(255, 255, 255, 240))
    lienzo.alpha_composite(pieza, (8, 6))
    return lienzo


def boton_redondo(lado, hover=False, abierto=False):
    """Base del botón de Ajustes: placa lisa con un borde fino."""
    base = "#232a36" if not hover else "#2d3644"
    borde = E.color_acento() if abierto else aclarar(base, 0.14)
    return placa(lado, lado, 8, base, base, borde=borde)


def ancho_texto(texto, fuente):
    try:
        return tkfont.Font(font=fuente).measure(texto)
    except Exception:
        return len(texto) * 8


# ---------------------------------------------------------------------
# Barra de tiempo del reproductor
# ---------------------------------------------------------------------
MARGEN_BARRA = 9  # lugar a cada lado para que la perilla no se corte


def imagen_barra_tiempo(ancho, alto, frac, acento, grosor=6):
    """Pista gruesa con puntas redondas, avance con degradado y una
    perilla blanca con sombra y aro de acento. Se dibuja al cuádruple y se
    reduce (LANCZOS): los bordes quedan lisos a cualquier tamaño."""
    W, H = max(1, ancho), max(1, alto)
    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x0 = MARGEN_BARRA * S
    x1 = (W - MARGEN_BARRA) * S
    cy = H * S // 2
    g = grosor * S
    # Pista hundida.
    d.rounded_rectangle([x0, cy - g // 2, x1, cy + g // 2], radius=g // 2, fill=(40, 47, 60, 255))
    frac = max(0.0, min(1.0, frac))
    hasta = x0 + (x1 - x0) * frac
    if frac > 0:
        ancho_av = max(g, int(hasta - x0))
        relleno = Image.new("RGBA", (ancho_av, g), rgb(acento) + (255,))
        mascara = Image.new("L", (ancho_av, g), 0)
        ImageDraw.Draw(mascara).rounded_rectangle([0, 0, ancho_av - 1, g - 1], radius=g // 2, fill=255)
        img.paste(relleno, (int(x0), cy - g // 2), mascara)
    # Perilla.
    r = 7 * S
    cx = int(x0 + (x1 - x0) * frac)
    sombra_img = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sombra_img).ellipse([cx - r, cy - r + 2 * S, cx + r, cy + r + 2 * S], fill=(0, 0, 0, 170))
    sombra_img = sombra_img.filter(ImageFilter.GaussianBlur(2 * S))
    img = Image.alpha_composite(img, sombra_img)
    d = ImageDraw.Draw(img)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(246, 248, 252, 255))
    return img.resize((W, H), Image.LANCZOS)
