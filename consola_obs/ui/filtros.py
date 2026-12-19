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



def abrir_filtros(nombre):
    """Ventana unificada de filtros estilo OBS.
    Izquierda: lista de filtros (visibilidad, agregar/quitar, orden).
    Derecha: ajustes del filtro seleccionado."""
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
    ventana.configure(bg="#1e1e1e")
    ventana.geometry("860x520")
    ventana.minsize(720, 420)
    try:
        ventana.transient(E.ventana)
    except Exception:
        pass

    estado = {"filtros": [], "seleccionado": None, "sondeo_id": None}

    # Layout principal
    raiz = tk.Frame(ventana, bg="#1e1e1e")
    raiz.pack(fill="both", expand=True, padx=10, pady=10)

    panel_izq = tk.Frame(raiz, bg="#1e1e1e", width=320)
    panel_izq.pack(side="left", fill="y")
    panel_izq.pack_propagate(False)

    panel_der = tk.Frame(raiz, bg="#2a2a2a", highlightbackground="#3a3a3a", highlightthickness=1)
    panel_der.pack(side="left", fill="both", expand=True, padx=(10, 0))

    # --- Izquierda: encabezado + lista + botones ---
    tk.Label(panel_izq, text="Filtros de audio/efecto", bg="#1e1e1e", fg="#d0d0d0",
             font=(E.FUENTE_UI, 9, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

    marco_lista = tk.Frame(panel_izq, bg="#2a2a2a", highlightbackground="#3a3a3a", highlightthickness=1)
    marco_lista.pack(fill="both", expand=True)

    canvas_lista = tk.Canvas(marco_lista, bg="#2a2a2a", highlightthickness=0)
    scroll_lista = ttk.Scrollbar(marco_lista, orient="vertical", command=canvas_lista.yview)
    interior_lista = tk.Frame(canvas_lista, bg="#2a2a2a")
    interior_lista.bind("<Configure>", lambda e: canvas_lista.configure(scrollregion=canvas_lista.bbox("all")))
    win_lista = canvas_lista.create_window((0, 0), window=interior_lista, anchor="nw")
    canvas_lista.bind("<Configure>", lambda e: canvas_lista.itemconfig(win_lista, width=e.width))
    canvas_lista.configure(yscrollcommand=scroll_lista.set)
    canvas_lista.pack(side="left", fill="both", expand=True)
    scroll_lista.pack(side="right", fill="y")
    _habilitar_scroll_con_rueda(canvas_lista)

    # Barra inferior de iconos estilo OBS
    barra = tk.Frame(panel_izq, bg="#1e1e1e")
    barra.pack(fill="x", pady=(6, 0))

    iconos = {}
    for clave, archivo in (("agregar", "agregar.svg"), ("quitar", "trash.svg"),
                           ("arriba", "up.svg"), ("abajo", "down.svg")):
        iconos[clave] = _icono_svg(archivo, 16, "#d7deea")

    def _btn_icono(parent, clave, comando, texto_alt):
        img = iconos.get(clave)
        if img is not None:
            b = tk.Button(parent, image=img, command=comando, bg="#2f2f2f", activebackground="#454545",
                          relief="flat", bd=0, padx=6, pady=4, cursor="hand2")
            b._img = img
        else:
            b = tk.Button(parent, text=texto_alt, command=comando, bg="#2f2f2f", fg="#d7deea",
                          activebackground="#454545", relief="flat", bd=0, padx=8, pady=4, cursor="hand2")
        b.pack(side="left", padx=(0, 4))
        return b

    def _obtener_seleccion():
        return estado.get("seleccionado")

    def _seleccionar(nombre_filtro):
        estado["seleccionado"] = nombre_filtro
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
            messagebox.showerror("Error", f"No se pudo eliminar el filtro.\n\n{e}")
            return
        estado["seleccionado"] = None
        E.ventana.after(120, refrescar)
        mod_obs_eventos._refrescar_ganancia_fuente_en_hilo(nombre)

    def _agregar():
        def _al_crear(nombre_nuevo):
            estado["seleccionado"] = nombre_nuevo
            refrescar()
        _abrir_selector_nuevo_filtro(nombre, al_crear=_al_crear)

    _btn_icono(barra, "agregar", _agregar, "+")
    _btn_icono(barra, "quitar", _eliminar_seleccionado, "-")
    _btn_icono(barra, "arriba", lambda: _mover_filtro(-1), "Arriba")
    _btn_icono(barra, "abajo", lambda: _mover_filtro(1), "Abajo")

    # --- Derecha: editor embebido ---
    encabezado_der = tk.Frame(panel_der, bg="#2a2a2a")
    encabezado_der.pack(fill="x", padx=10, pady=(10, 6))
    tk.Label(encabezado_der, text="Propiedades del filtro", bg="#2a2a2a", fg="#d0d0d0",
             font=(E.FUENTE_UI, 10, "bold")).pack(side="left")
    etiqueta_filtro_sel = tk.Label(encabezado_der, text="", bg="#2a2a2a", fg="#8e9ab3",
                                   font=(E.FUENTE_UI, 9))
    etiqueta_filtro_sel.pack(side="left", padx=(8, 0))

    cuerpo_der = tk.Frame(panel_der, bg="#2a2a2a")
    cuerpo_der.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _limpiar_editor():
        trabajo = estado.get("sondeo_id")
        if trabajo is not None:
            try:
                ventana.after_cancel(trabajo)
            except Exception:
                pass
            estado["sondeo_id"] = None
        for w in cuerpo_der.winfo_children():
            w.destroy()

    def _mostrar_editor(nombre_filtro):
        _limpiar_editor()
        if not nombre_filtro:
            etiqueta_filtro_sel.config(text="")
            tk.Label(cuerpo_der, text="Seleccioná un filtro para ver sus ajustes.",
                     bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 10)).pack(anchor="w", pady=20)
            return
        etiqueta_filtro_sel.config(text=f"- {nombre_filtro}")
        _construir_editor_ajustes_en_frame(cuerpo_der, nombre, nombre_filtro, ventana, estado)

    def _pintar_lista():
        for w in interior_lista.winfo_children():
            w.destroy()
        seleccionado = estado.get("seleccionado")
        if not estado["filtros"]:
            tk.Label(interior_lista, text="No hay filtros en esta fuente.", bg="#2a2a2a", fg="#8e9ab3",
                     font=(E.FUENTE_UI, 9), anchor="w", padx=8, pady=10).pack(fill="x")
            return
        for filtro in estado["filtros"]:
            nf = mod_obs_eventos._valor(filtro, "filter_name", "filterName")
            habilitado = bool(mod_obs_eventos._valor(filtro, "filter_enabled", "filterEnabled"))
            es_sel = (nf == seleccionado)
            fila = tk.Frame(interior_lista, bg=("#3a5a78" if es_sel else "#2a2a2a"))
            fila.pack(fill="x")
            # icono ojo (visibilidad)
            icono_ojo = _icono_svg("visible.svg" if habilitado else "invisible.svg", 16, "#d7deea" if habilitado else "#7a7a7a")
            btn_ojo = tk.Button(fila, image=icono_ojo if icono_ojo else None,
                                text="" if icono_ojo else ("O" if habilitado else "-"),
                                command=lambda n=nf, v=not habilitado: _toggle(n, v),
                                bg=fila["bg"], activebackground="#455a70", relief="flat", bd=0,
                                padx=6, pady=4, cursor="hand2", fg="#d7deea")
            if icono_ojo:
                btn_ojo._img = icono_ojo
            btn_ojo.pack(side="left")
            lbl = tk.Label(fila, text=nf, bg=fila["bg"], fg=("#ffffff" if habilitado else "#9a9a9a"),
                           font=(E.FUENTE_UI, 10), anchor="w", padx=6, pady=6)
            lbl.pack(side="left", fill="x", expand=True)
            # click selecciona
            for w in (fila, lbl):
                w.bind("<Button-1>", lambda e, n=nf: _seleccionar(n))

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
            from consola_obs.obs import cliente as mod_obs_cliente
            filtros = mod_obs_cliente._lista_de(
                E.cliente_obs.get_source_filter_list(nombre), "filters")
        except Exception as e:
            filtros = []
            _limpiar_editor()
            for w in interior_lista.winfo_children():
                w.destroy()
            tk.Label(interior_lista, text=f"No se pudieron leer los filtros.\n\n{e}", bg="#2a2a2a", fg="#ff8a95",
                     wraplength=280, justify="left", padx=8, pady=10).pack(fill="x")
            return
        estado["filtros"] = filtros
        nombres = [mod_obs_eventos._valor(f, "filter_name", "filterName") for f in filtros]
        sel = estado.get("seleccionado")
        if sel not in nombres:
            estado["seleccionado"] = nombres[0] if nombres else None
        _pintar_lista()
        # solo reconstruir editor si cambió la selección o no hay editor
        actual = estado.get("_editor_filtro")
        deseado = estado.get("seleccionado")
        if actual != deseado:
            estado["_editor_filtro"] = deseado
            _mostrar_editor(deseado)
        else:
            # refresco suave: mantener editor (el sondeo interno ya actualiza valores)
            pass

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
    E._dialogo_filtros_abierto["nombre"] = nombre
    E._dialogo_filtros_abierto["refrescar"] = refrescar
    E._dialogo_filtros_abierto["ventana"] = ventana

    refrescar()

def _construir_editor_ajustes_en_frame(contenedor, nombre_fuente, nombre_filtro, ventana_padre, estado):
    """Editor de ajustes embebido en el panel derecho de la ventana unificada."""
    if not E.conectado:
        tk.Label(contenedor, text="Sin conexión a OBS.", bg="#2a2a2a", fg="#ff8a95").pack(anchor="w", pady=10)
        return
    try:
        info = E.cliente_obs.get_source_filter(nombre_fuente, nombre_filtro)
        ajustes = mod_obs_eventos._valor(info, "filter_settings", "filterSettings") or {}
        tipo_filtro = mod_obs_eventos._valor(info, "filter_kind", "filterKind")
    except Exception as e:
        tk.Label(contenedor, text=f"No se pudieron leer los ajustes del filtro.\n\n{e}",
                 bg="#2a2a2a", fg="#ff8a95", wraplength=420, justify="left").pack(anchor="w", pady=10)
        return

    editor = contenedor
    tk.Label(
        editor, text=f"{tipo_filtro}", bg="#2a2a2a", fg="#8e9ab3",
        font=(E.FUENTE_UI, 8), wraplength=420, justify="left"
    ).pack(anchor="w", padx=2, pady=(0, 6))

    marco_scroll = tk.Frame(editor, bg="#2a2a2a")
    marco_scroll.pack(fill="both", expand=True, padx=12)

    canvas_ajustes = tk.Canvas(marco_scroll, bg="#2a2a2a", highlightthickness=0)
    scrollbar_ajustes = ttk.Scrollbar(marco_scroll, orient="vertical", command=canvas_ajustes.yview)
    marco_campos = tk.Frame(canvas_ajustes, bg="#2a2a2a")
    marco_campos.bind(
        "<Configure>", lambda e: canvas_ajustes.configure(scrollregion=canvas_ajustes.bbox("all"))
    )
    id_ventana_campos = canvas_ajustes.create_window((0, 0), window=marco_campos, anchor="nw")
    canvas_ajustes.bind(
        "<Configure>", lambda e: canvas_ajustes.itemconfig(id_ventana_campos, width=e.width)
    )
    canvas_ajustes.configure(yscrollcommand=scrollbar_ajustes.set)
    canvas_ajustes.pack(side="left", fill="both", expand=True)
    scrollbar_ajustes.pack(side="right", fill="y")
    _habilitar_scroll_con_rueda(canvas_ajustes)

    # Nombre de campo -> función que devuelve su valor actual leído del
    # control correspondiente; se arma en el mismo orden en que se van
    # creando los controles, más abajo.
    controles = {}
    # Campos que llegaron con un tipo de dato que no tiene un control
    # simple acá (listas, objetos anidados): se guardan tal cual están
    # y se reenvían sin tocar al aplicar, para no perderlos.
    claves_avanzadas = {}
    # Último valor por campo que ESTE editor le mandó a OBS (o leyó de
    # OBS): sirve para que el sondeo periódico sepa si lo que acaba de
    # leer es un cambio genuino hecho desde OBS, o simplemente el eco
    # de lo que el editor mismo acaba de aplicar.
    valores_conocidos = {}
    # Campo -> True mientras el usuario tiene ese slider agarrado con
    # el mouse: el sondeo no le toca el valor mientras dure el arrastre.
    arrastrando = {}
    # Campo -> función(valor) que actualiza el control en pantalla SIN
    # volver a aplicar nada (para cuando el cambio vino de OBS).
    actualizadores = {}
    # Campo -> Frame (fila) que lo contiene: sirve para poder mostrar
    # u ocultar campos que sólo tienen sentido según el valor de OTRO
    # campo (ver 'visible_si' en el esquema, por ejemplo el Nivel de
    # supresión de Eliminación de ruido, que sólo se usa con Speex).
    filas_por_clave = {}
    # Se reemplaza más abajo por la función real si el filtro tiene
    # esquema fijo con algún campo 'visible_si'; para el resto de los
    # filtros (editor genérico) no hay nada que mostrar/ocultar.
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
            # fuente (ver CAMPOS_GANANCIA_FILTRO): recalcularla al
            # toque para que el medidor de nivel reaccione ya mismo,
            # sin esperar al ciclo de refresco periódico.
            mod_obs_eventos._refrescar_ganancia_fuente_en_hilo(nombre_fuente)

    def _crear_barra(clave, etiqueta_texto, minimo, maximo, paso, sufijo, valor_inicial, es_entero):
        fila = tk.Frame(marco_campos, bg="#2a2a2a")
        fila.pack(fill="x", pady=6)
        filas_por_clave[clave] = fila

        cabecera_campo = tk.Frame(fila, bg="#2a2a2a")
        cabecera_campo.pack(fill="x")
        tk.Label(
            cabecera_campo, text=etiqueta_texto, bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 9)
        ).pack(side="left")
        valor_mostrado_inicial = round(float(valor_inicial)) if es_entero else float(valor_inicial)
        etiqueta_valor = tk.Label(
            cabecera_campo, text=f"{valor_mostrado_inicial:g}{sufijo}", bg="#2a2a2a", fg=E.color_acento_claro() if E.es_moderna() else "#2fd693",
            font=(E.FUENTE_UI, 9, "bold")
        )
        etiqueta_valor.pack(side="right")

        var_num = tk.DoubleVar(value=float(valor_inicial))

        def _al_mover(v, etq=etiqueta_valor, entero=es_entero, sfj=sufijo, clv=clave):
            valor_mostrado = round(float(v)) if entero else float(v)
            etq.config(text=f"{valor_mostrado:g}{sfj}")
            arrastrando[clv] = True
            aplicar()

        def _al_soltar(_evento=None, clv=clave):
            arrastrando[clv] = False

        control_slider = tk.Scale(
            fila, from_=minimo, to=maximo, resolution=paso,
            orient="horizontal", showvalue=False, variable=var_num, command=_al_mover,
            bg=E.color_acento(), fg="white", troughcolor="#181d27",
            highlightthickness=0, activebackground=E.color_acento_claro(), sliderrelief="flat",
            sliderlength=18, width=12
        )
        control_slider.pack(fill="x")
        control_slider.bind("<ButtonRelease-1>", _al_soltar)
        control_slider.bind("<ButtonPress-1>", lambda _e, clv=clave: arrastrando.__setitem__(clv, True))

        tipo_original = int if es_entero else float
        controles[clave] = (lambda var=var_num, t=tipo_original: t(var.get()))
        valores_conocidos[clave] = valor_inicial

        def _actualizar_desde_afuera(v, var=var_num, etq=etiqueta_valor, entero=es_entero, sfj=sufijo):
            var.set(float(v))
            valor_mostrado = round(float(v)) if entero else float(v)
            etq.config(text=f"{valor_mostrado:g}{sfj}")
        actualizadores[clave] = _actualizar_desde_afuera

    def _crear_lista(clave, etiqueta_texto, valor_inicial, opciones_fijas=None):
        fila = tk.Frame(marco_campos, bg="#2a2a2a")
        fila.pack(fill="x", pady=6)
        filas_por_clave[clave] = fila
        tk.Label(
            fila, text=etiqueta_texto, bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 9)
        ).pack(anchor="w")

        # Con 'opciones_fijas' (por ejemplo Preajuste, Detector o
        # Método) se usa esa lista tal cual; sin eso, se trata de la
        # fuente de sidechain, cuyas opciones son dinámicas (las
        # fuentes de audio que haya en la consola en este momento).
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
        combo.pack(fill="x", pady=(2, 0))
        combo.bind("<<ComboboxSelected>>", lambda _e: aplicar())

        controles[clave] = (lambda var=var_combo, m=valor_por_etiqueta, d=valor_por_defecto_desconocido: m.get(var.get(), d))
        valores_conocidos[clave] = valor_inicial

        def _actualizar_desde_afuera(v, var=var_combo, m=etiqueta_por_valor, etqs=etiquetas_opciones):
            var.set(m.get(v, etqs[0]))
        actualizadores[clave] = _actualizar_desde_afuera

    def _crear_archivo(clave, etiqueta_texto, valor_inicial):
        """Campo de ruta de archivo (por ahora, sólo lo usa el
        'plugin_path' de la Extensión VST 2.x): un cuadro de texto de
        sólo lectura con el path elegido más un botón "Examinar..."
        que abre el selector de archivos del sistema operativo -no
        hay forma de saber de antemano qué extensión de archivo de
        plugin usa cada sistema (.dll en Windows, .vst/.vst3 en
        macOS, etc.), así que el selector no filtra por tipo-."""
        fila = tk.Frame(marco_campos, bg="#2a2a2a")
        fila.pack(fill="x", pady=6)
        filas_por_clave[clave] = fila
        tk.Label(
            fila, text=etiqueta_texto, bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 9)
        ).pack(anchor="w")

        marco_campo = tk.Frame(fila, bg="#2a2a2a")
        marco_campo.pack(fill="x", pady=(2, 0))

        var_txt = tk.StringVar(value=valor_inicial or "")
        entrada = tk.Entry(
            marco_campo, textvariable=var_txt, bg="#0f1319", fg="white",
            insertbackground="white", relief="flat", font=(E.FUENTE_UI, 9), state="readonly",
            readonlybackground="#0f1319"
        )
        entrada.pack(side="left", fill="x", expand=True, ipady=3)

        def _examinar():
            elegido = filedialog.askopenfilename(
                parent=editor, title=f"Elegir {etiqueta_texto}"
            )
            if elegido:
                var_txt.set(elegido)
                aplicar()

        tk.Button(
            marco_campo, text="Examinar…", command=_examinar,
            bg="#2d394b", fg="white", relief="flat", font=(E.FUENTE_UI, 8)
        ).pack(side="right", padx=(6, 0))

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
        # mismo filtro (ver 'visible_si' en el esquema): se ocultan o
        # muestran ahora con el valor inicial, y de nuevo cada vez que
        # se aplica un cambio (ver el final de 'aplicar' más abajo),
        # para que reaccionen al toque si el usuario cambia, por
        # ejemplo, el Método de Eliminación de ruido.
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
                    fila_dep.pack(fill="x", pady=6)
                elif not visible and si_mapeada:
                    fila_dep.pack_forget()

        _actualizar_visibilidad_condicional()

        # Ajustes que trajo OBS pero que no forman parte del esquema
        # fijo (por ejemplo, versiones de OBS que le agreguen algún
        # campo nuevo a futuro a estos mismos filtros): se conservan
        # tal cual y se reenvían sin tocar, para no perderlos al
        # aplicar, aunque no tengan un control propio acá.
        claves_conocidas = {c["clave"] for c in esquema}
        for clave, valor in ajustes.items():
            if clave not in claves_conocidas:
                claves_avanzadas[clave] = valor
    else:
        # Filtro sin esquema fijo (croma, VST de terceros, etc.): se
        # arma un control genérico por cada ajuste que haya devuelto
        # OBS, adivinando un rango razonable por el nombre del campo.
        for clave, valor in ajustes.items():
            if isinstance(valor, bool):
                var_bool = tk.BooleanVar(value=valor)
                tk.Checkbutton(
                    marco_campos, text=clave, variable=var_bool, command=aplicar,
                    bg="#2a2a2a", fg="white", activebackground="#10141b", activeforeground="white",
                    selectcolor="#0f1319", font=(E.FUENTE_UI, 9), anchor="w"
                ).pack(fill="x", pady=4)
                controles[clave] = var_bool.get
                valores_conocidos[clave] = valor

            elif isinstance(valor, (int, float)):
                minimo, maximo = _rango_para_campo(clave, valor)
                es_entero = isinstance(valor, int) and not isinstance(valor, bool)
                _crear_barra(clave, clave, minimo, maximo, (1 if es_entero else 0.1), "", valor, es_entero)

            elif isinstance(valor, str):
                fila = tk.Frame(marco_campos, bg="#2a2a2a")
                fila.pack(fill="x", pady=4)
                tk.Label(fila, text=clave, bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 9)).pack(anchor="w")
                var_txt = tk.StringVar(value=valor)
                entrada = tk.Entry(
                    fila, textvariable=var_txt, bg="#0f1319", fg="white",
                    insertbackground="white", relief="flat", font=(E.FUENTE_UI, 9)
                )
                entrada.pack(fill="x", ipady=3)
                entrada.bind("<Return>", aplicar)
                entrada.bind("<FocusOut>", aplicar)
                controles[clave] = var_txt.get
                valores_conocidos[clave] = valor

            else:
                claves_avanzadas[clave] = valor

        if not ajustes:
            tk.Label(
                marco_campos, text="Este filtro no tiene ajustes editables.",
                bg="#2a2a2a", fg="#8e9ab3", font=(E.FUENTE_UI, 9)
            ).pack(pady=20)

    if claves_avanzadas:
        tk.Label(
            marco_campos,
            text=f"({len(claves_avanzadas)} ajuste(s) avanzado(s) no se muestran acá,\n"
                 "pero se conservan tal cual al aplicar.)",
            bg="#2a2a2a", fg="#79859f", font=(E.FUENTE_UI, 7), justify="left"
        ).pack(anchor="w", pady=(12, 0))

    # Las barras y los desplegables ya aplican solos al tocarlos; este
    # botón es sobre todo para confirmar los campos de texto (que no se
    # aplican letra por letra) y, al tocarlo, además cierra la ventana
    # -es la confirmación final de "quedó todo como quiero".
    def _aplicar_y_cerrar():
        aplicar()
        _cerrar_editor()

    tk.Button(
        editor, text="Aplicar", command=_aplicar_y_cerrar,
        bg=E.color_acento(), fg="#131825", relief="flat", font=(E.FUENTE_UI, 9, "bold")
    ).pack(pady=10, ipadx=16, ipady=3)

    # ------------------------------------------------------------------
    # Sincronización EN VIVO desde OBS hacia este editor: OBS-WebSocket
    # avisa con eventos cuando un filtro se crea, se borra, se renombra
    # o se prende/apaga, pero NO cuando cambian sus AJUSTES (no existe
    # ningún evento "SourceFilterSettingsChanged" en el protocolo). La
    # única forma de enterarse de un cambio hecho desde dentro de OBS
    # mientras este editor está abierto es preguntarle a OBS de tanto
    # en tanto. Se hace cada medio segundo, sólo mientras la ventana
    # sigue abierta, y sin pisar el control que el usuario tenga
    # agarrado en ese instante.
    def _sondear_cambios_externos():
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

        # También se recalcula la visibilidad acá, no sólo al aplicar:
        # si el Método de Eliminación de ruido (u otro campo con
        # 'visible_si') se cambió desde DENTRO de OBS mientras este
        # editor estaba abierto, el campo dependiente tiene que
        # mostrarse/ocultarse igual, sin esperar a que el usuario
        # toque algo acá.
        _actualizar_visibilidad_condicional()

        trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)
        estado["sondeo_id"] = trabajo_sondeo["id"]

    def _cerrar_editor():
        if trabajo_sondeo["id"] is not None:
            try:
                editor.after_cancel(trabajo_sondeo["id"])
            except Exception:
                pass
            trabajo_sondeo["id"] = None
        editor.destroy()

    editor.protocol("WM_DELETE_WINDOW", _cerrar_editor)
    trabajo_sondeo["id"] = ventana_padre.after(500, _sondear_cambios_externos)


def _abrir_editor_ajustes_filtro(nombre_fuente, nombre_filtro):
    """Compat: abre ventana propia con el editor de ajustes (fallback)."""
    if not E.conectado:
        return
    win = tk.Toplevel(E.ventana)
    win.title(f"Ajustes - {nombre_filtro}")
    win.configure(bg="#2a2a2a")
    win.geometry("460x560")
    estado_local = {"sondeo_id": None}
    frame = tk.Frame(win, bg="#2a2a2a")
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
