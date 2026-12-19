import tkinter as tk

from tkinter import filedialog, messagebox, ttk

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs.obs import eventos as mod_obs_eventos


def _habilitar_scroll_con_rueda(canvas):
    """Deja que la rueda del mouse desplace un Canvas con scroll
    vertical -Windows/macOS mandan el evento "<MouseWheel>" (con
    'delta'); Linux/X11 manda "<Button-4>"/"<Button-5>" en su lugar-,
    sólo mientras el cursor esté arriba de ESE canvas puntual, para no
    pisarle el scroll a otra ventana que esté abierta al mismo tiempo.
    Sin esto, la única forma de bajar en una lista larga (como el
    selector de "Agregar filtro", que ya tiene 11 opciones) era
    arrastrar a mano la scrollbar fina de al lado, algo fácil de no
    notar -y entonces parecer que a la lista "le faltan" filtros que
    en realidad sólo están más abajo-."""
    def _con_rueda(evento):
        if getattr(evento, "num", None) == 4:
            canvas.yview_scroll(-1, "units")
        elif getattr(evento, "num", None) == 5:
            canvas.yview_scroll(1, "units")
        else:
            canvas.yview_scroll(-1 if evento.delta > 0 else 1, "units")

    def _al_entrar(_evento):
        canvas.bind_all("<MouseWheel>", _con_rueda)
        canvas.bind_all("<Button-4>", _con_rueda)
        canvas.bind_all("<Button-5>", _con_rueda)

    def _al_salir(_evento):
        canvas.unbind_all("<MouseWheel>")
        canvas.unbind_all("<Button-4>")
        canvas.unbind_all("<Button-5>")

    canvas.bind("<Enter>", _al_entrar)
    canvas.bind("<Leave>", _al_salir)


def _filtros_de_sonido_disponibles(tipos_que_ofrece_obs):
    """Cruza el catálogo fijo de arriba con lo que esta instancia de OBS
    realmente tiene registrado (cliente_obs.get_source_filter_kind_list),
    para no ofrecer un filtro que esa versión de OBS no trae. Devuelve
    una lista de (nombre, ícono, kind_real_a_usar)."""
    disponibles = set(tipos_que_ofrece_obs)
    opciones = []
    for nombre, icono, kinds_posibles in E.FILTROS_DE_SONIDO_PERMITIDOS:
        kind_real = next((k for k in kinds_posibles if k in disponibles), None)
        if kind_real:
            opciones.append((nombre, icono, kind_real))
    return opciones




def _icono_svg(nombre, lado=16, color="#d7deea"):
    """Carga un SVG desde assets/iconos y lo tiñe a un color sólido."""
    try:
        from consola_obs.ui import dibujo as mod_ui_dibujo
        from consola_obs import rutas as R
        from consola_obs.compat import HAY_PILLOW, Image, ImageTk
        import os
        import pymupdf
        if not HAY_PILLOW:
            return mod_ui_dibujo._imagen_svg_menu(nombre, lado)
        ruta = os.path.join(R.CARPETA_ICONOS, nombre)
        if not os.path.isfile(ruta):
            return mod_ui_dibujo._imagen_svg_menu(nombre, lado)
        doc = pymupdf.open(ruta)
        page = doc[0]
        zoom = 256 / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True)
        img = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
        try:
            doc.close()
        except Exception:
            pass
        try:
            caja = img.getbbox()
        except Exception:
            caja = None
        if caja:
            aire = max(4, int(256 * 0.04))
            x0 = max(0, caja[0] - aire); y0 = max(0, caja[1] - aire)
            x1 = min(img.width, caja[2] + aire); y1 = min(img.height, caja[3] + aire)
            if x1 > x0 and y1 > y0:
                img = img.crop((x0, y0, x1, y1))
        costado = max(img.width, img.height) or 1
        lienzo = Image.new("RGBA", (costado, costado), (0, 0, 0, 0))
        lienzo.alpha_composite(img, ((costado - img.width) // 2, (costado - img.height) // 2))
        c = color.lstrip('#')
        r, g, b = tuple(int(c[i:i+2], 16) for i in (0, 2, 4))
        lienzo.putdata([(r, g, b, a) for (_r, _g, _b, a) in lienzo.getdata()])
        return ImageTk.PhotoImage(lienzo.resize((lado, lado), Image.LANCZOS))
    except Exception:
        try:
            from consola_obs.ui import dibujo as mod_ui_dibujo
            return mod_ui_dibujo._imagen_svg_menu(nombre, lado)
        except Exception:
            return None
def _valor_obs_o_defecto(ajustes, clave, defecto):
    """El valor que trajo OBS para esa clave si está presente (incluso
    si es 0, False o ""), o si no, el valor por defecto del esquema."""
    if clave in ajustes and ajustes[clave] is not None:
        return ajustes[clave]
    return defecto


def _valores_equivalentes(a, b):
    """Compara dos valores de ajuste tolerando el redondeo de punto
    flotante que puede introducir el viaje de ida y vuelta por JSON,
    para no hacer "temblar" una barra por una diferencia de milésimas
    que en realidad no cambió nada."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) < 1e-4
    return a == b


def _construir_opciones_sidechain():
    """Fuentes que se pueden elegir como "Fuente de atenuación/
    reducción" (sidechain) de un compresor: las mismas fuentes de
    audio que ya están en la consola, más "Ninguno" primero -tal como
    hace el desplegable equivalente dentro de OBS."""
    opciones = [("Ninguno", "none")]
    for nombre_fuente_disp in sorted(E.fuentes.keys()):
        opciones.append((nombre_fuente_disp, nombre_fuente_disp))
    return opciones


def _rango_para_campo(clave, valor):
    """Adivina un rango razonable (mínimo, máximo) para la barra
    deslizante de un campo de ajuste de filtro, según su nombre."""
    clave_baja = clave.lower()
    for patron, rango in E.RANGOS_CAMPOS_FILTRO:
        if patron in clave_baja:
            return rango
    if isinstance(valor, float) and 0 <= valor <= 1:
        return (0.0, 1.0)
    if isinstance(valor, bool):
        return (0, 1)
    amplitud = max(10, abs(valor) * 2)
    minimo = -amplitud if valor < 0 else 0
    return (minimo, amplitud)


def _abrir_selector_nuevo_filtro(nombre_fuente, al_crear=None):
    """Ventana simple para elegir QUÉ filtro agregar, sólo con los
    filtros de audio que le sirven a un sonidista (ver
    FILTROS_DE_SONIDO_PERMITIDOS), con nombre entendible e ícono por
    tipo, tal como el menú "+" de la lista de filtros dentro de OBS. Al
    confirmar, crea el filtro en OBS con la configuración por defecto
    que trae ese tipo y, si se pasó 'al_crear', lo llama con el nombre
    final del filtro (para, por ejemplo, abrirle el editor de ajustes en
    el acto)."""
    if not E.conectado:
        return

    try:
        respuesta_tipos = E.cliente_obs.get_source_filter_kind_list()
        tipos = mod_obs_eventos._valor(respuesta_tipos, "source_filter_kinds", "sourceFilterKinds") or []
    except Exception as e:
        messagebox.showerror(
            "Error",
            f"No se pudo obtener la lista de tipos de filtro disponibles.\n\n{e}"
        )
        return

    opciones = _filtros_de_sonido_disponibles(tipos)

    if not opciones:
        messagebox.showinfo(
            "Sin filtros disponibles",
            "Esta versión de OBS no informó ninguno de los filtros de audio esperados."
        )
        return

    nombre_por_kind = {kind: nombre for nombre, _icono, kind in opciones}
    icono_por_kind = {kind: icono for nombre, icono, kind in opciones}

    selector = tk.Toplevel(E.ventana)
    selector.title("Agregar filtro")
    selector.configure(bg="#10141b")
    selector.geometry("360x540")
    selector.transient(E.ventana)
    selector.grab_set()

    tk.Label(
        selector, text=f"Nuevo filtro para: {nombre_fuente}", bg="#10141b", fg="white",
        font=(E.FUENTE_UI, 11, "bold"), wraplength=330, justify="left"
    ).pack(anchor="w", padx=12, pady=(12, 2))

    tk.Label(
        selector, text="Elegí el tipo de filtro:", bg="#10141b", fg="#8e9ab3",
        font=(E.FUENTE_UI, 9)
    ).pack(anchor="w", padx=12, pady=(4, 4))

    marco_scroll = tk.Frame(selector, bg="#10141b")
    marco_scroll.pack(fill="both", expand=True, padx=12)

    canvas_tipos = tk.Canvas(marco_scroll, bg="#10141b", highlightthickness=0)
    scrollbar_tipos = ttk.Scrollbar(marco_scroll, orient="vertical", command=canvas_tipos.yview)
    marco_lista_tipos = tk.Frame(canvas_tipos, bg="#10141b")
    marco_lista_tipos.bind(
        "<Configure>", lambda e: canvas_tipos.configure(scrollregion=canvas_tipos.bbox("all"))
    )
    id_ventana_tipos = canvas_tipos.create_window((0, 0), window=marco_lista_tipos, anchor="nw")
    canvas_tipos.bind(
        "<Configure>", lambda e: canvas_tipos.itemconfig(id_ventana_tipos, width=e.width)
    )
    canvas_tipos.configure(yscrollcommand=scrollbar_tipos.set)
    canvas_tipos.pack(side="left", fill="both", expand=True)
    scrollbar_tipos.pack(side="right", fill="y")
    _habilitar_scroll_con_rueda(canvas_tipos)

    primer_kind = opciones[0][2]
    var_tipo_elegido = tk.StringVar(value=primer_kind)

    for nombre_amigable, icono, kind in opciones:
        tk.Radiobutton(
            marco_lista_tipos, text=f"{icono}  {nombre_amigable}", value=kind,
            variable=var_tipo_elegido, bg="#10141b", fg="white",
            activebackground="#10141c", activeforeground="white",
            selectcolor="#0f1319", font=(E.FUENTE_UI, 10), anchor="w",
            justify="left", indicatoron=True, padx=6, pady=5
        ).pack(fill="x")

    marco_nombre = tk.Frame(selector, bg="#10141b")
    marco_nombre.pack(fill="x", padx=12, pady=(8, 4))
    tk.Label(
        marco_nombre, text="Nombre del filtro:", bg="#10141b", fg="#8e9ab3", font=(E.FUENTE_UI, 9)
    ).pack(anchor="w")
    var_nombre_filtro = tk.StringVar(value=nombre_por_kind[primer_kind])
    entrada_nombre_filtro = tk.Entry(
        marco_nombre, textvariable=var_nombre_filtro, bg="#0f1319", fg="white",
        insertbackground="white", relief="flat", font=(E.FUENTE_UI, 9)
    )
    entrada_nombre_filtro.pack(fill="x", ipady=3)

    _ultimo_sugerido = {"texto": var_nombre_filtro.get()}

    def _al_cambiar_tipo(*_ignorar):
        # Si el usuario no tocó el nombre a mano (sigue siendo el nombre
        # sugerido para el tipo anterior), lo actualiza solo al nuevo
        # tipo elegido; si ya lo editó, lo respeta tal cual.
        sugerido_nuevo = nombre_por_kind[var_tipo_elegido.get()]
        if var_nombre_filtro.get().strip() == _ultimo_sugerido["texto"]:
            var_nombre_filtro.set(sugerido_nuevo)
        _ultimo_sugerido["texto"] = sugerido_nuevo

    var_tipo_elegido.trace_add("write", _al_cambiar_tipo)

    etiqueta_error = tk.Label(
        selector, text="", bg="#10141b", fg="#ff8a95", font=(E.FUENTE_UI, 8),
        wraplength=330, justify="left"
    )
    etiqueta_error.pack(fill="x", padx=12)

    def _confirmar():
        nombre_filtro = var_nombre_filtro.get().strip()
        if not nombre_filtro:
            etiqueta_error.config(text="Poné un nombre para el filtro.")
            return
        try:
            from consola_obs.obs import cliente as mod_obs_cliente
            filtros_actuales = mod_obs_cliente._lista_de(
                E.cliente_obs.get_source_filter_list(nombre_fuente), "filters")
        except Exception:
            filtros_actuales = []
        nombres_existentes = {
            mod_obs_eventos._valor(f, "filter_name", "filterName") for f in filtros_actuales
        }
        nombre_final = nombre_filtro
        contador = 2
        while nombre_final in nombres_existentes:
            nombre_final = f"{nombre_filtro} {contador}"
            contador += 1

        try:
            E.cliente_obs.create_source_filter(nombre_fuente, nombre_final, var_tipo_elegido.get())
        except Exception as e:
            etiqueta_error.config(text=f"No se pudo crear el filtro.\n{e}")
            return

        selector.destroy()
        if al_crear:
            E.ventana.after(150, lambda: al_crear(nombre_final))

    marco_botones = tk.Frame(selector, bg="#10141b")
    marco_botones.pack(fill="x", padx=12, pady=10)

    tk.Button(
        marco_botones, text="Cancelar", command=selector.destroy,
        bg="#252c38", fg="white", relief="flat", font=(E.FUENTE_UI, 9)
    ).pack(side="right", padx=(6, 0))

    tk.Button(
        marco_botones, text="Agregar", command=_confirmar,
        bg=E.color_acento(), fg="#131825", relief="flat", font=(E.FUENTE_UI, 9, "bold")
    ).pack(side="right", ipadx=8)

    entrada_nombre_filtro.focus_set()
    entrada_nombre_filtro.select_range(0, "end")
    entrada_nombre_filtro.bind("<Return>", lambda e: _confirmar())



# ---------------------------------------------------------------------
# Estilo "OBS" de la ventana de filtros: paleta y controles propios
# (barra deslizante con perilla, caja numérica con flechas, barra de
# desplazamiento fina). Sólo dibujo: no tocan nada de OBS.
# ---------------------------------------------------------------------
OBS_BG = "#1b1d29"
OBS_PANEL = "#252839"
OBS_BOTON = "#2f3347"
OBS_BOTON_HOVER = "#3b4058"
OBS_SEL = "#2b4fc1"
OBS_SEL_BORDE = "#d9e0ff"
OBS_TEXTO = "#e8ebf4"
OBS_TEXTO_TENUE = "#9aa3bd"
OBS_PISTA = "#3b4056"
OBS_AZUL = "#4a6fe3"
OBS_CAJA = "#2f3347"
ANCHO_ETIQUETA_AJUSTE = 165


def _escala():
    """Escala de pantalla respecto de 96 ppp (1.0 a 100 %). Los márgenes y
    tamaños de esta ventana se multiplican por esto, igual que en OBS."""
    try:
        return max(1.0, min(2.5, E.ventana.winfo_fpixels("1i") / 96.0))
    except Exception:
        return 1.0


def _px(n):
    return int(round(n * _escala()))


def _familia_obs():
    """Tipografía de OBS (Open Sans) si está disponible; si no, la de la app."""
    try:
        from consola_obs.ui import ventana as mod_ui_ventana
        familia = mod_ui_ventana._resolver_familia_tipografia("Tipografia de obs")
        if familia:
            return familia
    except Exception:
        pass
    return E.FUENTE_UI


def _f(tam=10, *estilo):
    """Fuente (familia, tamaño, estilo) de esta ventana: la misma que usa OBS."""
    return (_familia_obs(), tam) + tuple(estilo)


def _decimales_de_paso(paso):
    texto = f"{float(paso):.6f}".rstrip("0")
    return len(texto.split(".")[1]) if "." in texto else 0


def _formatear_valor(valor, decimales, sufijo=""):
    """4.0 -> '4,00' (coma decimal, como OBS en español) + sufijo."""
    return f"{float(valor):.{decimales}f}".replace(".", ",") + sufijo


def _parsear_valor(texto, sufijo=""):
    """Inverso de _formatear_valor; acepta coma o punto. Lanza
    ValueError si el texto no es un número."""
    t = str(texto).strip()
    s = sufijo.strip()
    if s and t.endswith(s):
        t = t[:-len(s)]
    return float(t.strip().replace(",", "."))


def _ajustar_a_paso(valor, minimo, maximo, paso):
    valor = min(max(float(valor), minimo), maximo)
    if paso and paso > 0:
        valor = minimo + round((valor - minimo) / paso) * paso
        valor = min(max(valor, minimo), maximo)
    return round(valor, _decimales_de_paso(paso) + 2)


def _hover(widget, normal, resaltado):
    widget.bind("<Enter>", lambda _e: widget.config(bg=resaltado), "+")
    widget.bind("<Leave>", lambda _e: widget.config(bg=normal), "+")


def _boton_icono(padre, imagen, comando, texto_alt, ancho=30, alto=28):
    """Botón cuadrado con el icono chico y centrado: queda mucho aire
    alrededor, como los botones de la lista de filtros de OBS."""
    if imagen is not None:
        b = tk.Button(padre, image=imagen, command=comando, width=ancho, height=alto,
                      bg=OBS_BOTON, activebackground=OBS_BOTON_HOVER, relief="flat",
                      bd=0, highlightthickness=0, takefocus=0, cursor="hand2")
        b._img = imagen
    else:
        b = tk.Button(padre, text=texto_alt, command=comando, width=3,
                      bg=OBS_BOTON, fg=OBS_TEXTO, activebackground=OBS_BOTON_HOVER,
                      activeforeground=OBS_TEXTO, relief="flat", bd=0,
                      highlightthickness=0, takefocus=0, cursor="hand2",
                      font=_f(10))
    _hover(b, OBS_BOTON, OBS_BOTON_HOVER)
    return b


def _boton_texto(padre, texto, comando):
    b = tk.Button(padre, text=texto, command=comando, bg=OBS_BOTON, fg=OBS_TEXTO,
                  activebackground=OBS_BOTON_HOVER, activeforeground=OBS_TEXTO,
                  relief="flat", bd=0, highlightthickness=0, takefocus=0,
                  padx=_px(18), pady=_px(4), cursor="hand2", font=_f(10))
    _hover(b, OBS_BOTON, OBS_BOTON_HOVER)
    return b


def _rgb(color):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _imagen_slider(ancho, alto, x, margen, perilla_w, perilla_h, pista):
    """Igual que _dibujar_slider_pil pero como PhotoImage de Tk (None si
    no hay Pillow)."""
    try:
        from PIL import ImageTk
        img = _dibujar_slider_pil(ancho, alto, x, margen, perilla_w, perilla_h, pista)
        return ImageTk.PhotoImage(img) if img is not None else None
    except Exception:
        return None


def _dibujar_slider_pil(ancho, alto, x, margen, perilla_w, perilla_h, pista):
    """Pista + tramo azul + perilla blanca en forma de píldora, dibujados
    a 4x y reducidos (bordes suaves, como OBS). None si no hay Pillow."""
    try:
        from PIL import Image, ImageDraw
        S = 4
        img = Image.new("RGBA", (ancho * S, alto * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cy = alto * S / 2
        h = pista * S / 2
        x0, x1 = margen * S, (ancho - margen) * S
        d.rounded_rectangle((x0, cy - h, x1, cy + h), radius=h, fill=_rgb(OBS_PISTA) + (255,))
        d.rounded_rectangle((x0, cy - h, max(x * S, x0 + 1), cy + h), radius=h,
                            fill=_rgb(OBS_AZUL) + (255,))
        pw, ph = perilla_w * S / 2, perilla_h * S / 2
        d.rounded_rectangle((x * S - pw, cy - ph, x * S + pw, cy + ph), radius=ph,
                            fill=(255, 255, 255, 255))
        return img.resize((ancho, alto), Image.LANCZOS)
    except Exception:
        return None


class _SliderOBS(tk.Canvas):
    """Barra delgada con la parte llena en azul y perilla blanca
    redondeada. 'comando(valor)' se llama sólo cuando el USUARIO la
    mueve; set() actualiza sin avisar (para cambios que vienen de OBS)."""
    RADIO = 10
    PERILLA = (20, 12)      # ancho x alto de la perilla (a 100 % de escala)

    def __init__(self, padre, minimo, maximo, paso, valor, bg=OBS_BG):
        super().__init__(padre, height=_px(28), bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.RADIO = _px(self.PERILLA[0]) // 2
        self._foto = None
        self.minimo, self.maximo, self.paso = float(minimo), float(maximo), float(paso)
        self._valor = _ajustar_a_paso(valor, self.minimo, self.maximo, self.paso)
        self.comando = None
        self.al_presionar = None
        self.al_soltar = None
        self.bind("<Configure>", lambda _e: self._dibujar())
        self.bind("<ButtonPress-1>", self._presionar)
        self.bind("<B1-Motion>", self._mover)
        self.bind("<ButtonRelease-1>", self._soltar)

    def get(self):
        return self._valor

    def set(self, valor):
        self._valor = _ajustar_a_paso(valor, self.minimo, self.maximo, self.paso)
        self._dibujar()

    def _util(self):
        return max(self.winfo_width() - 2 * self.RADIO, 1)

    def _x_de_valor(self, v):
        rango = self.maximo - self.minimo
        frac = 0.0 if rango == 0 else (v - self.minimo) / rango
        return self.RADIO + frac * self._util()

    def _valor_de_x(self, x):
        frac = min(max((x - self.RADIO) / self._util(), 0.0), 1.0)
        return self.minimo + frac * (self.maximo - self.minimo)

    def _dibujar(self):
        self.delete("all")
        ancho = self.winfo_width()
        if ancho <= 2 * self.RADIO:
            return
        alto = self.winfo_height() or _px(28)
        x = self._x_de_valor(self._valor)
        foto = _imagen_slider(ancho, alto, x, self.RADIO, _px(self.PERILLA[0]), _px(self.PERILLA[1]),
                              max(2, _px(4)))
        if foto is not None:
            self._foto = foto
            self.create_image(0, 0, image=foto, anchor="nw")
            return
        # Sin Pillow: el mismo dibujo con formas de Tk (sin suavizado).
        cy = alto / 2
        pista = max(2, _px(4))
        pw, ph = _px(self.PERILLA[0]) / 2, _px(self.PERILLA[1]) / 2
        self.create_line(self.RADIO, cy, ancho - self.RADIO, cy, fill=OBS_PISTA, width=pista, capstyle="round")
        self.create_line(self.RADIO, cy, x, cy, fill=OBS_AZUL, width=pista, capstyle="round")
        self.create_line(x - pw + ph, cy, x + pw - ph, cy, fill="#ffffff", width=ph * 2, capstyle="round")

    def _presionar(self, evento):
        if self.al_presionar:
            self.al_presionar()
        self._mover(evento)

    def _mover(self, evento):
        v = _ajustar_a_paso(self._valor_de_x(evento.x), self.minimo, self.maximo, self.paso)
        if v != self._valor:
            self._valor = v
            self._dibujar()
            if self.comando:
                self.comando(v)

    def _soltar(self, _evento):
        if self.al_soltar:
            self.al_soltar()


class _CajaNumerica(tk.Frame):
    """Cuadro oscuro con el valor exacto (y su unidad) y dos flechitas
    arriba/abajo, como los de OBS. Se puede escribir el número."""

    def __init__(self, padre, minimo, maximo, paso, sufijo, valor):
        super().__init__(padre, bg=OBS_CAJA, bd=0, highlightthickness=0)
        self.minimo, self.maximo, self.paso = float(minimo), float(maximo), float(paso)
        self.sufijo = sufijo
        self.decimales = _decimales_de_paso(paso)
        self.comando = None
        self._valor = _ajustar_a_paso(valor, self.minimo, self.maximo, self.paso)
        self.var = tk.StringVar(value=_formatear_valor(self._valor, self.decimales, sufijo))
        self.entrada = tk.Entry(
            self, textvariable=self.var, width=8, bg=OBS_CAJA, fg=OBS_TEXTO,
            insertbackground=OBS_TEXTO, relief="flat", bd=0, highlightthickness=0,
            font=_f(10), justify="left")
        self.entrada.pack(side="left", padx=(_px(10), _px(4)), pady=_px(3))
        flechas = tk.Frame(self, bg=OBS_CAJA)
        flechas.pack(side="right", fill="y", padx=(0, _px(3)))
        self._flechas = []
        for sentido, archivo, puntos in ((1, "up.svg", (5, 8, 9, 4, 13, 8)),
                                         (-1, "down.svg", (5, 4, 9, 8, 13, 4))):
            c = tk.Canvas(flechas, width=_px(20), height=_px(15), bg=OBS_CAJA,
                          highlightthickness=0, cursor="hand2")
            c.pack(side="top", fill="y", expand=True)
            img = _icono_svg(archivo, _px(9), OBS_TEXTO)
            if img is not None:
                self._flechas.append(img)
                c.create_image(_px(10), _px(7), image=img)
            else:
                c.create_line(*puntos, fill=OBS_TEXTO, width=2)
            c.bind("<Button-1>", lambda _e, s=sentido: self._paso(s))
        self.entrada.bind("<Return>", self._confirmar)
        self.entrada.bind("<FocusOut>", self._confirmar)
        self.entrada.bind("<Up>", lambda _e: self._paso(1))
        self.entrada.bind("<Down>", lambda _e: self._paso(-1))

    def get(self):
        return self._valor

    def set(self, valor):
        self._valor = _ajustar_a_paso(valor, self.minimo, self.maximo, self.paso)
        self.var.set(_formatear_valor(self._valor, self.decimales, self.sufijo))

    def _confirmar(self, _evento=None):
        try:
            v = _parsear_valor(self.var.get(), self.sufijo)
        except ValueError:
            self.var.set(_formatear_valor(self._valor, self.decimales, self.sufijo))
            return
        self._cambiar(v)

    def _paso(self, sentido):
        self._cambiar(self._valor + sentido * self.paso)

    def _cambiar(self, v):
        v = _ajustar_a_paso(v, self.minimo, self.maximo, self.paso)
        cambio = v != self._valor
        self._valor = v
        self.var.set(_formatear_valor(v, self.decimales, self.sufijo))
        if cambio and self.comando:
            self.comando(v)


class _BarraFina(tk.Canvas):
    """Barra de desplazamiento vertical fina, oscura y plana. Se
    muestra sólo cuando el contenido NO entra (compatible con
    yscrollcommand)."""

    def __init__(self, padre, comando, antes=None, bg=OBS_PANEL):
        super().__init__(padre, width=8, bg=bg, highlightthickness=0, bd=0)
        self._comando = comando
        self._antes = antes
        self._lo, self._hi = 0.0, 1.0
        self._visible = False
        self._agarre = None
        self.bind("<Configure>", lambda _e: self._dibujar())
        self.bind("<ButtonPress-1>", self._presionar)
        self.bind("<B1-Motion>", self._mover)

    def set(self, lo, hi):
        self._lo, self._hi = float(lo), float(hi)
        necesaria = self._lo > 0.0 or self._hi < 1.0
        if necesaria and not self._visible:
            self._visible = True
            opciones = dict(side="right", fill="y", padx=(2, 0))
            if self._antes is not None:
                opciones["before"] = self._antes
            self.pack(**opciones)
        elif not necesaria and self._visible:
            self._visible = False
            self.pack_forget()
        self._dibujar()

    def _dibujar(self):
        self.delete("all")
        alto = self.winfo_height()
        if alto <= 1 or not self._visible:
            return
        y0, y1 = self._lo * alto, self._hi * alto
        self.create_line(4, y0 + 3, 4, max(y1 - 3, y0 + 4), fill="#4a506b", width=6, capstyle="round")

    def _presionar(self, evento):
        alto = max(self.winfo_height(), 1)
        y0, y1 = self._lo * alto, self._hi * alto
        if y0 <= evento.y <= y1:
            self._agarre = evento.y - y0
        else:
            self._agarre = (y1 - y0) / 2
            self._mover(evento)

    def _mover(self, evento):
        alto = max(self.winfo_height(), 1)
        frac = (evento.y - (self._agarre or 0)) / alto
        self._comando("moveto", min(max(frac, 0.0), 1.0))


def _nombre_libre(nombre_fuente, base):
    """'Compresor' -> 'Compresor' si no existe en la fuente, o
    'Compresor 2', 'Compresor 3'... como hace OBS."""
    try:
        from consola_obs.obs import cliente as mod_obs_cliente
        existentes = mod_obs_cliente._lista_de(
            E.cliente_obs.get_source_filter_list(nombre_fuente), "filters")
    except Exception:
        existentes = []
    usados = {mod_obs_eventos._valor(f, "filter_name", "filterName") for f in existentes}
    final, n = base, 2
    while final in usados:
        final = f"{base} {n}"
        n += 1
    return final


def _crear_filtro_directo(nombre_fuente, nombre_amigable, kind, al_crear=None):
    """Crea el filtro en OBS con la configuración por defecto de su
    tipo, sin ventana intermedia (igual que el menú '+' de OBS)."""
    nombre_final = _nombre_libre(nombre_fuente, nombre_amigable)
    try:
        E.cliente_obs.create_source_filter(nombre_fuente, nombre_final, kind)
    except Exception as e:
        messagebox.showerror("Error", f"No se pudo crear el filtro.\n\n{e}")
        return None
    if al_crear:
        E.ventana.after(150, lambda: al_crear(nombre_final))
    return nombre_final


def _mostrar_menu_tipos_filtro(nombre_fuente, ancla, al_crear=None):
    """Despliega, justo debajo del botón '+', la lista de tipos de
    filtro (sólo texto, una opción por línea). Al elegir uno se crea
    directamente: no hay ventana emergente aparte."""
    if not E.conectado:
        return
    try:
        respuesta = E.cliente_obs.get_source_filter_kind_list()
        tipos = mod_obs_eventos._valor(respuesta, "source_filter_kinds", "sourceFilterKinds") or []
    except Exception as e:
        messagebox.showerror(
            "Error", f"No se pudo obtener la lista de tipos de filtro disponibles.\n\n{e}")
        return
    opciones = _filtros_de_sonido_disponibles(tipos)
    if not opciones:
        messagebox.showinfo(
            "Sin filtros disponibles",
            "Esta versión de OBS no informó ninguno de los filtros de audio esperados.")
        return

    def _construir(m):
        for nombre_amigable, _icono, kind in opciones:
            m.item(None, nombre_amigable, nombre_amigable,
                   lambda n=nombre_amigable, k=kind: _crear_filtro_directo(nombre_fuente, n, k, al_crear))

    from types import SimpleNamespace
    from consola_obs.ui import menu_moderno
    x0, y0 = ancla.winfo_rootx(), ancla.winfo_rooty()
    x1, y1 = x0 + ancla.winfo_width(), y0 + ancla.winfo_height()
    ubicacion = SimpleNamespace(x_root=x1, y_root=y0)
    # Compacto (poco interlineado, como el menú de OBS) y pegado al costado
    # del botón: nunca lo tapa (si no entra abajo, crece hacia arriba).
    menu_moderno.abrir(ubicacion, _construir, compacto=True, ancla=(x0, y0, x1, y1))


def abrir_filtros(nombre):
    """Ventana unificada de filtros estilo OBS.
    Izquierda: lista de filtros (visibilidad, agregar/quitar, orden).
    Derecha: ajustes del filtro seleccionado, aplicados al instante."""
    if not E.conectado:
        messagebox.showwarning("Sin conexión", "Conectate a OBS para ver los filtros.")
        return

    ventana_previa = E._dialogo_filtros_abierto.get("ventana")
    if ventana_previa is not None:
        try:
            ventana_previa.destroy()
        except Exception:
            pass
        E._dialogo_filtros_abierto["nombre"] = None
        E._dialogo_filtros_abierto["refrescar"] = None
        E._dialogo_filtros_abierto["ventana"] = None

    ventana = tk.Toplevel(E.ventana)
    ventana.title(f"Filtros para '{nombre}'")
    ventana.configure(bg=OBS_BG)
    ventana.geometry(f"{_px(780)}x{_px(410)}")
    ventana.minsize(_px(700), _px(370))
    try:
        ventana.transient(E.ventana)
    except Exception:
        pass

    # "_editor_filtro": qué filtro tiene armado el panel derecho (el
    # valor inicial es un centinela para que se dibuje aunque no haya
    # ningún filtro y aparezca el mensaje de "Seleccioná un filtro").
    estado = {"filtros": [], "seleccionado": None, "sondeo_id": None,
              "_editor_filtro": "\0sin-armar", "_iconos": {}}

    def _icono(archivo, lado, color=OBS_TEXTO):
        clave = (archivo, lado, color)
        if clave not in estado["_iconos"]:
            estado["_iconos"][clave] = _icono_svg(archivo, lado, color)
        return estado["_iconos"][clave]

    # Rejilla de 2 columnas x 3 filas con márgenes generosos (como OBS):
    #   fila 0: título "Filtros de audio" (la derecha queda vacía para que
    #           la lista y los ajustes empiecen a la misma altura)
    #   fila 1: lista de filtros | ajustes del filtro elegido
    #   fila 2: + borrar subir bajar | Por defecto ... Cerrar (misma altura)
    margen = _px(18)
    raiz = tk.Frame(ventana, bg=OBS_BG)
    raiz.pack(fill="both", expand=True, padx=margen, pady=(_px(14), margen))
    raiz.grid_columnconfigure(0, minsize=_px(210))
    raiz.grid_columnconfigure(1, weight=1)
    raiz.grid_rowconfigure(1, weight=1)

    cabecera = tk.Frame(raiz, bg=OBS_BG, height=_px(26))
    cabecera.grid(row=0, column=0, sticky="ew")
    cabecera.pack_propagate(False)
    tk.Label(cabecera, text="Filtros de audio", bg=OBS_BG, fg=OBS_TEXTO,
             font=_f(10), anchor="w").pack(side="left", anchor="s", pady=(0, _px(4)))

    panel_izq = tk.Frame(raiz, bg=OBS_BG)
    panel_izq.grid(row=1, column=0, sticky="nsew")
    marco_lista = tk.Frame(panel_izq, bg=OBS_PANEL)
    marco_lista.pack(fill="both", expand=True)

    cuerpo_der = tk.Frame(raiz, bg=OBS_BG)
    cuerpo_der.grid(row=1, column=1, sticky="nsew", padx=(margen, 0))

    # --- Fila de abajo: la misma altura a los dos lados ---
    alto_fila = _px(32)
    barra = tk.Frame(raiz, bg=OBS_BG, height=alto_fila)
    barra.grid(row=2, column=0, sticky="ew", pady=(_px(10), 0))
    barra.pack_propagate(False)
    pie = tk.Frame(raiz, bg=OBS_BG, height=alto_fila)
    pie.grid(row=2, column=1, sticky="ew", padx=(margen, 0), pady=(_px(10), 0))
    pie.pack_propagate(False)

    canvas_lista = tk.Canvas(marco_lista, bg=OBS_PANEL, highlightthickness=0, width=1, height=1)
    interior_lista = tk.Frame(canvas_lista, bg=OBS_PANEL)
    interior_lista.bind("<Configure>", lambda e: canvas_lista.configure(scrollregion=canvas_lista.bbox("all")))
    win_lista = canvas_lista.create_window((0, 0), window=interior_lista, anchor="nw")
    canvas_lista.bind("<Configure>", lambda e: canvas_lista.itemconfig(win_lista, width=e.width))
    canvas_lista.pack(side="left", fill="both", expand=True)
    scroll_lista = _BarraFina(marco_lista, canvas_lista.yview, antes=canvas_lista, bg=OBS_PANEL)
    canvas_lista.configure(yscrollcommand=scroll_lista.set)
    _habilitar_scroll_con_rueda(canvas_lista)

    def _obtener_seleccion():
        return estado.get("seleccionado")

    def _seleccionar(nombre_filtro):
        estado["seleccionado"] = nombre_filtro
        estado["_editor_filtro"] = nombre_filtro
        _pintar_lista()
        _mostrar_editor(nombre_filtro)

    def _mover_filtro(delta):
        nf = _obtener_seleccion()
        if not nf:
            return
        nombres = [mod_obs_eventos._valor(f, "filter_name", "filterName") for f in estado["filtros"]]
        if nf not in nombres:
            return
        i = nombres.index(nf)
        j = i + delta
        if j < 0 or j >= len(nombres):
            return
        try:
            fn = getattr(E.cliente_obs, "set_source_filter_index", None)
            if fn is None:
                messagebox.showinfo(
                    "No disponible",
                    "Esta versión del cliente OBS no soporta reordenar filtros por API.",
                    parent=ventana,
                )
                return
            fn(nombre, nf, j)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo mover el filtro.\n\n{e}", parent=ventana)
            return
        E.ventana.after(120, refrescar)

    def _eliminar_seleccionado():
        nf = _obtener_seleccion()
        if not nf:
            return
        if not messagebox.askyesno("Eliminar filtro", f"¿Eliminar el filtro '{nf}'?", parent=ventana):
            return
        try:
            E.cliente_obs.remove_source_filter(nombre, nf)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo eliminar el filtro.\n\n{e}", parent=ventana)
            return
        estado["seleccionado"] = None
        E.ventana.after(120, refrescar)
        mod_obs_eventos._refrescar_ganancia_fuente_en_hilo(nombre)

    def _agregar(ancla):
        def _al_crear(nombre_nuevo):
            estado["seleccionado"] = nombre_nuevo
            refrescar()
        _mostrar_menu_tipos_filtro(nombre, ancla, al_crear=_al_crear)

    lado_icono = _px(14)
    ancho_b, alto_b = _px(30), _px(28)
    btn_agregar = _boton_icono(barra, _icono("agregar.svg", lado_icono),
                               lambda: _agregar(btn_agregar), "+", ancho_b, alto_b)
    btn_agregar.pack(side="left", padx=(0, _px(4)))
    for archivo, comando, alt in (("trash.svg", _eliminar_seleccionado, "-"),
                                  ("up.svg", lambda: _mover_filtro(-1), "Arriba"),
                                  ("down.svg", lambda: _mover_filtro(1), "Abajo")):
        _boton_icono(barra, _icono(archivo, lado_icono), comando, alt,
                     ancho_b, alto_b).pack(side="left", padx=(0, _px(4)))

    # --- Derecha: editor embebido (sin títulos extra) ---
    def _limpiar_editor():
        trabajo = estado.get("sondeo_id")
        if trabajo is not None:
            try:
                ventana.after_cancel(trabajo)
            except Exception:
                pass
            estado["sondeo_id"] = None
        cuerpo_der._restaurar_defectos = None
        for w in cuerpo_der.winfo_children():
            w.destroy()

    def _mostrar_editor(nombre_filtro):
        _limpiar_editor()
        if not nombre_filtro:
            tk.Label(cuerpo_der, text="Seleccioná un filtro para ver sus ajustes.",
                     bg=OBS_BG, fg=OBS_TEXTO_TENUE, font=_f(10)).pack(anchor="w", pady=20, padx=4)
            return
        _construir_editor_ajustes_en_frame(cuerpo_der, nombre, nombre_filtro, ventana, estado)

    def _por_defecto():
        restaurar = getattr(cuerpo_der, "_restaurar_defectos", None)
        if restaurar:
            restaurar()

    _boton_texto(pie, "Por defecto", _por_defecto).pack(side="left")
    _boton_texto(pie, "Cerrar", lambda: cerrar()).pack(side="right")

    def _pintar_lista():
        for w in interior_lista.winfo_children():
            w.destroy()
        seleccionado = estado.get("seleccionado")
        if not estado["filtros"]:
            tk.Label(interior_lista, text="No hay filtros en esta fuente.", bg=OBS_PANEL,
                     fg=OBS_TEXTO_TENUE, font=_f(10), anchor="w",
                     padx=10, pady=10).pack(fill="x")
            return
        for orden, filtro in enumerate(estado["filtros"]):
            nf = mod_obs_eventos._valor(filtro, "filter_name", "filterName")
            habilitado = bool(mod_obs_eventos._valor(filtro, "filter_enabled", "filterEnabled"))
            es_sel = (nf == seleccionado)
            fondo = OBS_SEL if es_sel else OBS_PANEL
            fila = tk.Frame(interior_lista, bg=fondo, highlightthickness=1,
                            highlightbackground=(OBS_SEL_BORDE if es_sel else OBS_PANEL))
            fila.pack(fill="x", padx=_px(4), pady=(_px(4) if orden == 0 else _px(1), 0))
            img = _icono("visible.svg" if habilitado else "invisible.svg", _px(16),
                         OBS_TEXTO if habilitado else OBS_TEXTO_TENUE)
            if img is not None:
                ojo = tk.Label(fila, image=img, bg=fondo, cursor="hand2", padx=0, pady=_px(2))
                ojo._img = img
            else:
                ojo = tk.Label(fila, text=("O" if habilitado else "-"), bg=fondo, fg=OBS_TEXTO,
                               cursor="hand2", padx=0, pady=_px(2))
            ojo.pack(side="left", padx=(_px(14), _px(6)))
            lbl = tk.Label(fila, text=nf, bg=fondo, fg=(OBS_TEXTO if habilitado else OBS_TEXTO_TENUE),
                           font=_f(10), anchor="w", padx=_px(2), pady=_px(3))
            lbl.pack(side="left", fill="x", expand=True)
            for w in (fila, lbl):
                w.bind("<Button-1>", lambda e, n=nf: _seleccionar(n))
            ojo.bind("<Button-1>", lambda e, n=nf, v=not habilitado: _toggle(n, v))

    def _toggle(nombre_filtro, habilitar):
        try:
            E.cliente_obs.set_source_filter_enabled(nombre, nombre_filtro, habilitar)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo cambiar el filtro.\n\n{e}", parent=ventana)
            return
        E.ventana.after(80, refrescar)
        mod_obs_eventos._refrescar_ganancia_fuente_en_hilo(nombre)

    def refrescar():
        try:
            if not ventana.winfo_exists():
                return
        except Exception:
            return
        try:
            from consola_obs.obs import cliente as mod_obs_cliente
            filtros = mod_obs_cliente._lista_de(
                E.cliente_obs.get_source_filter_list(nombre), "filters")
        except Exception as e:
            _limpiar_editor()
            for w in interior_lista.winfo_children():
                w.destroy()
            tk.Label(interior_lista, text=f"No se pudieron leer los filtros.\n\n{e}", bg=OBS_PANEL,
                     fg="#ff8a95", wraplength=220, justify="left", padx=10, pady=10).pack(fill="x")
            estado["_editor_filtro"] = "\0sin-armar"
            return
        estado["filtros"] = filtros
        nombres = [mod_obs_eventos._valor(f, "filter_name", "filterName") for f in filtros]
        sel = estado.get("seleccionado")
        if sel not in nombres:
            estado["seleccionado"] = nombres[0] if nombres else None
        _pintar_lista()
        # Sólo se reconstruye el editor si cambió el filtro elegido: un
        # refresco por eventos de OBS no debe cortar un slider en uso.
        deseado = estado.get("seleccionado")
        if estado.get("_editor_filtro") != deseado:
            estado["_editor_filtro"] = deseado
            _mostrar_editor(deseado)

    def cerrar():
        trabajo = estado.get("sondeo_id")
        if trabajo is not None:
            try:
                ventana.after_cancel(trabajo)
            except Exception:
                pass
            estado["sondeo_id"] = None
        if E._dialogo_filtros_abierto.get("nombre") == nombre:
            E._dialogo_filtros_abierto["nombre"] = None
            E._dialogo_filtros_abierto["refrescar"] = None
            E._dialogo_filtros_abierto["ventana"] = None
        try:
            ventana.destroy()
        except Exception:
            pass

    ventana.protocol("WM_DELETE_WINDOW", cerrar)
    ventana.bind("<Escape>", lambda _e: cerrar())
    E._dialogo_filtros_abierto["nombre"] = nombre
    E._dialogo_filtros_abierto["refrescar"] = refrescar
    E._dialogo_filtros_abierto["ventana"] = ventana

    refrescar()


def _construir_editor_ajustes_en_frame(contenedor, nombre_fuente, nombre_filtro, ventana_padre, estado):
    """Editor de ajustes embebido en el panel derecho de la ventana
    unificada. Cada ajuste es una fila: nombre a la izquierda, barra
    deslizante en el medio y, a la derecha, la caja con el número
    exacto y sus flechitas. Todo se aplica a OBS al instante."""
    editor = contenedor
    if not E.conectado:
        tk.Label(contenedor, text="Sin conexión a OBS.", bg=OBS_BG, fg="#ff8a95").pack(anchor="w", pady=10)
        return
    try:
        info = E.cliente_obs.get_source_filter(nombre_fuente, nombre_filtro)
        ajustes = mod_obs_eventos._valor(info, "filter_settings", "filterSettings") or {}
        tipo_filtro = mod_obs_eventos._valor(info, "filter_kind", "filterKind")
    except Exception as e:
        tk.Label(contenedor, text=f"No se pudieron leer los ajustes del filtro.\n\n{e}",
                 bg=OBS_BG, fg="#ff8a95", wraplength=420, justify="left").pack(anchor="w", pady=10)
        return

    marco_scroll = tk.Frame(editor, bg=OBS_BG)
    marco_scroll.pack(fill="both", expand=True)

    canvas_ajustes = tk.Canvas(marco_scroll, bg=OBS_BG, highlightthickness=0, width=1, height=1)
    marco_campos = tk.Frame(canvas_ajustes, bg=OBS_BG)
    marco_campos.bind(
        "<Configure>", lambda e: canvas_ajustes.configure(scrollregion=canvas_ajustes.bbox("all"))
    )
    id_ventana_campos = canvas_ajustes.create_window((0, 0), window=marco_campos, anchor="nw")
    canvas_ajustes.bind(
        "<Configure>", lambda e: canvas_ajustes.itemconfig(id_ventana_campos, width=e.width)
    )
    canvas_ajustes.pack(side="left", fill="both", expand=True)
    scrollbar_ajustes = _BarraFina(marco_scroll, canvas_ajustes.yview, antes=canvas_ajustes, bg=OBS_BG)
    canvas_ajustes.configure(yscrollcommand=scrollbar_ajustes.set)
    _habilitar_scroll_con_rueda(canvas_ajustes)

    # Nombre de campo -> función que devuelve su valor actual leído del
    # control correspondiente.
    controles = {}
    # Campos con un tipo de dato sin control simple (listas, objetos
    # anidados): se guardan tal cual y se reenvían sin tocar al aplicar.
    claves_avanzadas = {}
    # Último valor por campo que ESTE editor le mandó a OBS (o leyó de
    # OBS): permite distinguir un cambio genuino hecho desde OBS del eco
    # de lo que el editor mismo acaba de aplicar.
    valores_conocidos = {}
    # Campo -> True mientras el usuario tiene ese slider agarrado.
    arrastrando = {}
    # Campo -> función(valor) que actualiza el control SIN reaplicar.
    actualizadores = {}
    # Campo -> Frame (fila): para mostrar/ocultar campos con 'visible_si'.
    filas_por_clave = {}
    _actualizar_visibilidad_condicional = lambda: None

    trabajo_sondeo = {"id": None}

    def aplicar(*_ignorar):
        nuevos_ajustes = dict(claves_avanzadas)
        for clave, obtener in controles.items():
            try:
                nuevos_ajustes[clave] = obtener()
            except Exception:
                pass
        valores_conocidos.update(nuevos_ajustes)
        try:
            E.cliente_obs.set_source_filter_settings(nombre_fuente, nombre_filtro, nuevos_ajustes, True)
        except Exception as e:
            print(f"No se pudieron aplicar los ajustes del filtro '{nombre_filtro}': {e}")
            return
        _actualizar_visibilidad_condicional()
        if tipo_filtro in C.CAMPOS_GANANCIA_FILTRO:
            # Este filtro puede estar cambiando la ganancia extra de la
            # fuente: recalcularla al toque para que el medidor reaccione.
            mod_obs_eventos._refrescar_ganancia_fuente_en_hilo(nombre_fuente)

    def _fila_base(clave, etiqueta_texto):
        fila = tk.Frame(marco_campos, bg=OBS_BG)
        fila.pack(fill="x", pady=(0, _px(8)))
        fila.grid_columnconfigure(0, minsize=_px(ANCHO_ETIQUETA_AJUSTE))
        fila.grid_columnconfigure(1, weight=1)
        filas_por_clave[clave] = fila
        tk.Label(
            fila, text=etiqueta_texto, bg=OBS_BG, fg=OBS_TEXTO, font=_f(10),
            anchor="e", justify="right", wraplength=_px(ANCHO_ETIQUETA_AJUSTE) - 8
        ).grid(row=0, column=0, sticky="e", padx=(0, 10))
        return fila

    def _crear_barra(clave, etiqueta_texto, minimo, maximo, paso, sufijo, valor_inicial, es_entero):
        fila = _fila_base(clave, etiqueta_texto)
        slider = _SliderOBS(fila, minimo, maximo, paso, valor_inicial, bg=OBS_BG)
        slider.grid(row=0, column=1, sticky="ew")
        caja = _CajaNumerica(fila, minimo, maximo, paso, sufijo, valor_inicial)
        caja.grid(row=0, column=2, padx=(10, 0))

        def _desde_slider(v, clv=clave):
            caja.set(v)
            aplicar()

        def _desde_caja(v, clv=clave):
            slider.set(v)
            aplicar()

        slider.comando = _desde_slider
        caja.comando = _desde_caja
        slider.al_presionar = lambda clv=clave: arrastrando.__setitem__(clv, True)
        slider.al_soltar = lambda clv=clave: arrastrando.__setitem__(clv, False)

        tipo_original = int if es_entero else float
        controles[clave] = (lambda s=slider, t=tipo_original: t(s.get()))
        valores_conocidos[clave] = valor_inicial

        def _actualizar_desde_afuera(v, s=slider, c=caja):
            s.set(float(v))
            c.set(float(v))
        actualizadores[clave] = _actualizar_desde_afuera

    def _crear_lista(clave, etiqueta_texto, valor_inicial, opciones_fijas=None):
        fila = _fila_base(clave, etiqueta_texto)
        # Con 'opciones_fijas' (Preajuste, Detector, Método...) se usa esa
        # lista; sin eso, es la fuente de sidechain (opciones dinámicas).
        opciones = opciones_fijas if opciones_fijas is not None else _construir_opciones_sidechain()
        etiquetas_opciones = [o[0] for o in opciones]
        etiqueta_por_valor = {v: e for e, v in opciones}
        valor_por_etiqueta = {e: v for e, v in opciones}
        valor_por_defecto_desconocido = opciones[0][1] if opciones else "none"

        var_combo = tk.StringVar(value=etiqueta_por_valor.get(valor_inicial, etiquetas_opciones[0]))
        combo = ttk.Combobox(
            fila, textvariable=var_combo, values=etiquetas_opciones,
            state="readonly", style="Discreta.TCombobox"
        )
        combo.grid(row=0, column=1, columnspan=2, sticky="ew")
        combo.bind("<<ComboboxSelected>>", lambda _e: aplicar())

        controles[clave] = (lambda var=var_combo, m=valor_por_etiqueta, d=valor_por_defecto_desconocido: m.get(var.get(), d))
        valores_conocidos[clave] = valor_inicial

        def _actualizar_desde_afuera(v, var=var_combo, m=etiqueta_por_valor, etqs=etiquetas_opciones):
            var.set(m.get(v, etqs[0]))
        actualizadores[clave] = _actualizar_desde_afuera

    def _crear_archivo(clave, etiqueta_texto, valor_inicial):
        """Campo de ruta de archivo (por ahora sólo el 'plugin_path' de
        la Extensión VST 2.x): cuadro de sólo lectura + 'Examinar...'."""
        fila = _fila_base(clave, etiqueta_texto)
        var_txt = tk.StringVar(value=valor_inicial or "")
        entrada = tk.Entry(
            fila, textvariable=var_txt, bg=OBS_CAJA, fg=OBS_TEXTO,
            insertbackground=OBS_TEXTO, relief="flat", bd=0, highlightthickness=0,
            font=_f(10), state="readonly", readonlybackground=OBS_CAJA
        )
        entrada.grid(row=0, column=1, sticky="ew", ipady=7)

        def _examinar():
            elegido = filedialog.askopenfilename(
                parent=editor, title=f"Elegir {etiqueta_texto}"
            )
            if elegido:
                var_txt.set(elegido)
                aplicar()

        _boton_texto(fila, "Examinar…", _examinar).grid(row=0, column=2, padx=(10, 0))

        controles[clave] = var_txt.get
        valores_conocidos[clave] = valor_inicial

        def _actualizar_desde_afuera(v, var=var_txt):
            var.set(v or "")
        actualizadores[clave] = _actualizar_desde_afuera

    esquema = E.ESQUEMA_FILTROS_CONOCIDOS.get(tipo_filtro)

    if esquema:
        for campo in esquema:
            clave = campo["clave"]
            valor_inicial = _valor_obs_o_defecto(ajustes, clave, campo["defecto"])
            if campo["tipo"] == "lista":
                _crear_lista(clave, campo["etiqueta"], valor_inicial, campo.get("opciones"))
            elif campo["tipo"] == "archivo":
                _crear_archivo(clave, campo["etiqueta"], valor_inicial)
            else:
                _crear_barra(
                    clave, campo["etiqueta"], campo["minimo"], campo["maximo"],
                    campo["paso"], campo["sufijo"], valor_inicial, campo["tipo"] == "int"
                )

        # Campos que sólo se muestran según el valor de otro campo del
        # mismo filtro (ver 'visible_si' en el esquema).
        def _actualizar_visibilidad_condicional():
            for campo_dep in esquema:
                condicion = campo_dep.get("visible_si")
                if not condicion:
                    continue
                clave_ctrl, valor_esperado = condicion
                fila_dep = filas_por_clave.get(campo_dep["clave"])
                obtener_ctrl = controles.get(clave_ctrl)
                if fila_dep is None or obtener_ctrl is None:
                    continue
                try:
                    visible = obtener_ctrl() == valor_esperado
                except Exception:
                    visible = True
                si_mapeada = bool(fila_dep.winfo_ismapped())
                if visible and not si_mapeada:
                    fila_dep.pack(fill="x", pady=(0, 10))
                elif not visible and si_mapeada:
                    fila_dep.pack_forget()

        _actualizar_visibilidad_condicional()

        # Ajustes de OBS fuera del esquema fijo: se conservan y se
        # reenvían sin tocar, para no perderlos al aplicar.
        claves_conocidas = {c["clave"] for c in esquema}
        for clave, valor in ajustes.items():
            if clave not in claves_conocidas:
                claves_avanzadas[clave] = valor

        def _restaurar_defectos():
            """Botón 'Por defecto': vuelve cada ajuste al valor por
            defecto del esquema (no toca la ruta del plugin VST)."""
            for campo in esquema:
                if campo["tipo"] == "archivo":
                    continue
                actualizador = actualizadores.get(campo["clave"])
                if actualizador:
                    actualizador(campo["defecto"])
            aplicar()

        contenedor._restaurar_defectos = _restaurar_defectos
    else:
        # Filtro sin esquema fijo (croma, VST de terceros, etc.): se
        # arma un control genérico por cada ajuste que haya devuelto OBS.
        for clave, valor in ajustes.items():
            if isinstance(valor, bool):
                var_bool = tk.BooleanVar(value=valor)
                tk.Checkbutton(
                    marco_campos, text=clave, variable=var_bool, command=aplicar,
                    bg=OBS_BG, fg=OBS_TEXTO, activebackground=OBS_BG, activeforeground=OBS_TEXTO,
                    selectcolor=OBS_CAJA, font=_f(10), anchor="w"
                ).pack(fill="x", pady=(0, 10))
                controles[clave] = var_bool.get
                valores_conocidos[clave] = valor

            elif isinstance(valor, (int, float)):
                minimo, maximo = _rango_para_campo(clave, valor)
                es_entero = isinstance(valor, int) and not isinstance(valor, bool)
                _crear_barra(clave, clave, minimo, maximo, (1 if es_entero else 0.1), "", valor, es_entero)

            elif isinstance(valor, str):
                fila = _fila_base(clave, clave)
                var_txt = tk.StringVar(value=valor)
                entrada = tk.Entry(
                    fila, textvariable=var_txt, bg=OBS_CAJA, fg=OBS_TEXTO,
                    insertbackground=OBS_TEXTO, relief="flat", bd=0, highlightthickness=0,
                    font=_f(10)
                )
                entrada.grid(row=0, column=1, columnspan=2, sticky="ew", ipady=7)
                entrada.bind("<Return>", aplicar)
                entrada.bind("<FocusOut>", aplicar)
                controles[clave] = var_txt.get
                valores_conocidos[clave] = valor

            else:
                claves_avanzadas[clave] = valor

        if not ajustes:
            tk.Label(
                marco_campos, text="Este filtro no tiene ajustes editables.",
                bg=OBS_BG, fg=OBS_TEXTO_TENUE, font=_f(10)
            ).pack(pady=20)

    if claves_avanzadas:
        tk.Label(
            marco_campos,
            text=f"({len(claves_avanzadas)} ajuste(s) avanzado(s) no se muestran acá,\n"
                 "pero se conservan tal cual al aplicar.)",
            bg=OBS_BG, fg=OBS_TEXTO_TENUE, font=_f(8), justify="left"
        ).pack(anchor="w", pady=(6, 0))

    # ------------------------------------------------------------------
    # Sincronización EN VIVO desde OBS hacia este editor: OBS-WebSocket
    # no avisa cuando cambian los AJUSTES de un filtro, así que mientras
    # el editor está abierto se le pregunta a OBS cada medio segundo, sin
    # pisar el control que el usuario tenga agarrado en ese instante.
    def _sondear_cambios_externos():
        try:
            if not marco_campos.winfo_exists():
                return
        except Exception:
            return
        if not E.conectado:
            trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)
            estado["sondeo_id"] = trabajo_sondeo["id"]
            return
        try:
            info_actual = E.cliente_obs.get_source_filter(nombre_fuente, nombre_filtro)
            ajustes_actuales = mod_obs_eventos._valor(info_actual, "filter_settings", "filterSettings") or {}
        except Exception:
            trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)
            estado["sondeo_id"] = trabajo_sondeo["id"]
            return

        for clave, actualizador in actualizadores.items():
            if arrastrando.get(clave):
                continue
            defecto = next((c["defecto"] for c in esquema if c["clave"] == clave), None) if esquema else None
            valor_actual = _valor_obs_o_defecto(ajustes_actuales, clave, defecto)
            if valor_actual is None:
                continue
            if not _valores_equivalentes(valores_conocidos.get(clave), valor_actual):
                valores_conocidos[clave] = valor_actual
                actualizador(valor_actual)

        # Si el Método de Eliminación de ruido (u otro campo con
        # 'visible_si') cambió DENTRO de OBS, el campo dependiente tiene
        # que mostrarse/ocultarse igual.
        _actualizar_visibilidad_condicional()

        trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)
        estado["sondeo_id"] = trabajo_sondeo["id"]

    trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)
    estado["sondeo_id"] = trabajo_sondeo["id"]


def _abrir_editor_ajustes_filtro(nombre_fuente, nombre_filtro):
    """Compat: abre ventana propia con el editor de ajustes (fallback)."""
    if not E.conectado:
        return
    win = tk.Toplevel(E.ventana)
    win.title(f"Ajustes - {nombre_filtro}")
    win.configure(bg=OBS_BG)
    win.geometry("460x560")
    estado_local = {"sondeo_id": None}
    frame = tk.Frame(win, bg=OBS_BG)
    frame.pack(fill="both", expand=True, padx=10, pady=10)
    _construir_editor_ajustes_en_frame(frame, nombre_fuente, nombre_filtro, win, estado_local)

    def _cerrar():
        sid = estado_local.get("sondeo_id")
        if sid:
            try:
                win.after_cancel(sid)
            except Exception:
                pass
        try:
            win.destroy()
        except Exception:
            pass

    win.protocol("WM_DELETE_WINDOW", _cerrar)
