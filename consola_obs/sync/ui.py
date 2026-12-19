"""UI del sync bidireccional: sección en el menú Ajustes + ventana de log.

Todo corre en hilos daemon para no congelar la interfaz. Si algo de
Tk falla, no se rompe el resto del programa (todo va en try/except).
"""
import threading
import tkinter as tk
from tkinter import messagebox

from consola_obs import estado as E
from consola_obs import constantes as C
from consola_obs import red as mod_red
from consola_obs.sync import configuracion as cfg_sync
from consola_obs.sync import descubrir as mod_descubrir
from consola_obs.sync import motor as motor_sync
from consola_obs.sync import servidor as srv_sync


def iniciar_servidor(log=None):
    """Levanta el servidor de sync al arrancar (hilo daemon) y asegura
    la regla de firewall del puerto. Nunca lanza."""
    def _log(msg):
        try:
            if log:
                log(msg)
            else:
                mod_red.log_conexion("SYNC", msg)
        except Exception:
            pass

    try:
        cfg = cfg_sync.cargar()
        raiz = cfg.get("carpeta_local") or ""
        puerto = int(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO)
        key = cfg_sync.obtener_api_key(cfg)
    except Exception as e:
        _log(f"Sync: config inválida ({e}).")
        return False
    try:
        import os
        if not os.path.isdir(raiz):
            _log(f"Sync: no existe la carpeta local ({raiz}).")
            return False
    except Exception:
        return False
    try:
        ok_fw, admin_fw, msg_fw = mod_red.asegurar_regla_firewall(puerto)
        _log(f"Sync: firewall puerto {puerto}: {msg_fw}")
        if admin_fw:
            _log("Sync: para crear la regla de firewall, abrí el programa "
                 "como administrador una vez y apretá Sincronizar.")
    except Exception:
        pass
    # Se pasa una FUNCIÓN (no la clave): si la clave cambia con el programa
    # abierto, el servidor la toma al instante. (`key` arriba solo asegura
    # que exista una guardada.)
    ok = srv_sync.iniciar_en_hilo(raiz, puerto, cfg_sync.clave_vigente, log=_log)
    # Escucha de discovery/pairing en LAN (hilo aparte): así la otra PC
    # nos encuentra y puede pedir vinculación. No frena nada si falla.
    try:
        mod_descubrir.iniciar_escucha(puerto, False, al_par=_al_pedido_vinculo,
                                      log=_log)
    except Exception:
        pass
    return ok


def _al_pedido_vinculo(ip, msg, pto=None):
    """Llega un pedido de vinculación (hilo de red): se pregunta en la
    UI. Al aceptar se adopta SU clave y se guarda su IP (una sola vez)."""
    try:
        E.ventana.after(0, lambda: _preguntar_vinculo(ip, msg, pto))
    except Exception:
        pass


def _preguntar_vinculo(ip, msg, pto=None):
    try:
        host = str((msg or {}).get("host") or ip)
        key = str((msg or {}).get("key") or "")
        if not key:
            return
        if not messagebox.askyesno(
                "Vinculación",
                f"La PC '{host}' ({ip}) quiere vincularse para sincronizar.\n\n"
                "Al aceptar se adopta SU clave (vale para las dos) y queda "
                "guardada: es una sola vez.\n\n¿Aceptar?"):
            mod_descubrir.rechazar_vinculo(ip, pto)
            return
        cfg_sync.guardar({"api_key": key, "ip_remota": ip})
        try:
            E.entrada_sync_ip.delete(0, "end")
            E.entrada_sync_ip.insert(0, ip)
            E.etiqueta_sync_estado.config(
                text=f"Vinculada con {host} ✓ (clave guardada)", fg="#2fd693")
        except Exception:
            pass
        mod_descubrir.responder_vinculo(ip, pto)
        mod_red.log_conexion("SYNC", f"vinculada con {host} ({ip})")
    except Exception:
        pass


def _agregar_log(texto_widget, linea):
    try:
        texto_widget.config(state="normal")
        texto_widget.insert("end", linea.rstrip() + "\n")
        texto_widget.see("end")
        texto_widget.config(state="disabled")
    except Exception:
        pass


def abrir_ventana_log():
    """Ventana con el registro de la sincronización. Una sola a la vez."""
    try:
        existente = getattr(E, "_ventana_sync_log", None)
        if existente is not None:
            try:
                existente.lift()
                return existente
            except Exception:
                pass
        win = tk.Toplevel(E.ventana, bg=C.COLOR_MENU_FONDO)
        win.title("Sincronización con la otra PC")
        win.geometry("560x380")
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass
        texto = tk.Text(win, bg="#0e1219", fg="#c3cee5", relief="flat",
                        font=(E.FUENTE_UI, 9), state="disabled")
        texto.pack(fill="both", expand=True, padx=10, pady=10)
        E._ventana_sync_log = win

        def _al_cerrar():
            try:
                E._ventana_sync_log = None
            except Exception:
                pass
            try:
                win.destroy()
            except Exception:
                pass
        win.protocol("WM_DELETE_WINDOW", _al_cerrar)
        return win
    except Exception:
        return None


def _log_a_ventana(linea):
    try:
        win = getattr(E, "_ventana_sync_log", None)
        if win is None:
            return
        for hijo in win.winfo_children():
            if isinstance(hijo, tk.Text):
                E.ventana.after(0, lambda h=hijo, l=linea: _agregar_log(h, l))
                return
    except Exception:
        pass


def _ip_parece_clave(texto):
    """True si el campo IP trae pinta de clave (token largo sin puntos:
    el error típico de pegar la clave donde va la IP). Pura."""
    try:
        t = (texto or "").strip()
        if not t or t.lower() == "localhost":
            return False
        if t.startswith("http://") or t.startswith("https://"):
            return True
        return "." not in t and ":" not in t and len(t) > 20
    except Exception:
        return False


COLOR_SINCRONIZANDO = "#ffb84d"
PUNTOS_INTERVALO_MS = 450


def texto_con_puntos(base, paso):
    """'Sincronizando' + 0..3 puntos según el paso (aparecen de a uno y vuelven
    a desaparecer). Siempre del mismo largo (rellena con espacios) para que el
    texto no 'salte' al animarse. Pura."""
    n = int(paso) % 4
    return base + "." * n + " " * (3 - n)


def animar_puntos(base="Sincronizando", color=COLOR_SINCRONIZANDO,
                  intervalo_ms=PUNTOS_INTERVALO_MS):
    """Anima los puntos de la etiqueta de estado mientras dura una tarea.
    Va con after() en el hilo de la UI (no abre hilos ni bloquea). Devuelve
    detener(). Se frena sola si otra parte del programa cambia el texto de la
    etiqueta (no le pisa un resultado) o si algo de Tk falla. Nunca lanza."""
    est = {"vivo": True, "paso": 1, "id": None, "ultimo": None}

    def _tick():
        if not est["vivo"]:
            return
        try:
            if est["ultimo"] is not None and \
                    E.etiqueta_sync_estado.cget("text") != est["ultimo"]:
                est["vivo"] = False      # otro cambió el texto: no se pisa
                return
            texto = texto_con_puntos(base, est["paso"])
            est["paso"] += 1
            E.etiqueta_sync_estado.config(text=texto, fg=color)
            est["ultimo"] = texto
            est["id"] = E.ventana.after(intervalo_ms, _tick)
        except Exception:
            est["vivo"] = False

    def detener():
        est["vivo"] = False
        try:
            if est["id"] is not None:
                E.ventana.after_cancel(est["id"])
        except Exception:
            pass
        est["id"] = None

    _tick()
    return detener


def _iniciar_puntos():
    """Arranca la animación (frena una anterior si había: nunca dos a la vez)."""
    _detener_puntos()
    try:
        E._detener_puntos_sync = animar_puntos("Sincronizando")
    except Exception:
        E._detener_puntos_sync = None


def _latido_sync(activo):
    """Le avisa al latido si hay un sync en curso (no compara archivos en
    paralelo) y, al terminar, le pide comparar de nuevo. Nunca lanza."""
    try:
        from consola_obs.sync import latido as mod_latido
        lat = mod_latido.instancia()
        lat.sync_en_curso(activo)
        if not activo:
            lat.pedir_chequeo()
    except Exception:
        pass


def _detener_puntos():
    """Frena la animación. Se llama ANTES de escribir el texto final."""
    _latido_sync(False)
    try:
        detener = getattr(E, "_detener_puntos_sync", None)
        E._detener_puntos_sync = None
        if detener:
            detener()
    except Exception:
        pass


def sincronizar_ahora():
    """Handler del botón: guarda IP/puerto, abre el log y sincroniza
    en hilo daemon (la UI nunca se congela)."""
    try:
        ip = (E.entrada_sync_ip.get() or "").strip()
        if _ip_parece_clave(ip):
            messagebox.showwarning(
                "Revisá el campo",
                "Eso que pegaste en 'PC remota' parece la CLAVE, no la IP.\n\n"
                "En 'PC remota' va la IP de la otra PC (ej: 192.168.1.53).\n"
                "La clave no se escribe: con las 2 PCs abiertas usá 🔗 VINCULAR.")
            return
        puerto_txt = (E.entrada_sync_puerto.get() or "").strip() or str(cfg_sync.PUERTO_POR_DEFECTO)
        try:
            puerto = int(puerto_txt)
        except ValueError:
            messagebox.showerror("Puerto inválido", "El puerto de sync debe ser un número.")
            return
        cfg_sync.guardar({"ip_remota": ip, "puerto": puerto})
        try:
            E.boton_sync.config(state="disabled", text="SINCRONIZANDO…")
        except Exception:
            pass
        _iniciar_puntos()
        _latido_sync(True)
        abrir_ventana_log()
        _log_a_ventana(f"--- Sync con {ip}:{puerto} ---")
    except Exception as e:
        try:
            messagebox.showerror("Sync", f"No se pudo iniciar: {e}")
        except Exception:
            pass
        return

    def _correr():
        def _log(linea):
            _log_a_ventana(linea)
            try:
                mod_red.log_conexion("SYNC", linea)
            except Exception:
                pass
        # Definida ANTES de usarse: si planificar() falla, esta función tiene
        # que existir (antes se definía después y la pantalla quedaba trabada
        # en "Sincronizando…" con el botón deshabilitado).
        def _terminar_con_error(mensaje):
            _detener_puntos()
            try:
                E.boton_sync.config(state="normal", text="🔄 SINCRONIZAR CON LA OTRA PC")
                E.etiqueta_sync_estado.config(text="No se pudo.", fg="#ff5d6c")
                messagebox.showwarning("Sincronización", mensaje)
            except Exception:
                pass

        try:
            plan, ctx = motor_sync.planificar(log=_log)
        except Exception as e:
            plan, ctx = None, str(e)
        if plan is None:
            try:
                E.ventana.after(0, lambda: _terminar_con_error(ctx))
            except Exception:
                pass
            return

        # Los borrados se confirman SIEMPRE (nada se borra solo): Sí =
        # todo, No = sólo copiar lo nuevo.
        incluir_borrados = True
        n_borrar = len(plan["borrar_local"]) + len(plan["borrar_remoto"])
        if n_borrar:
            import threading as _th
            hecho, resp = _th.Event(), {"si": False}

            def _preguntar():
                try:
                    r = messagebox.askyesno(
                        "Confirmar borrados",
                        f"El sync va a BORRAR {n_borrar} archivo(s) que faltan "
                        f"del otro lado ({len(plan['borrar_local'])} acá, "
                        f"{len(plan['borrar_remoto'])} allá).\n\n"
                        "¿Borrar también?\n"
                        "Sí = todo / No = sólo copiar lo nuevo.")
                    resp["si"] = bool(r)
                except Exception:
                    resp["si"] = False
                hecho.set()
            try:
                E.ventana.after(0, _preguntar)
                hecho.wait()
            except Exception:
                resp["si"] = False
            incluir_borrados = resp["si"]
            if incluir_borrados:
                _log(f"Sync: borrados confirmados ({n_borrar}).")
            else:
                _log(f"Sync: se saltean {n_borrar} borrados (sólo copiar).")
        try:
            ok, resumen = motor_sync.ejecutar(plan, ctx, incluir_borrados, log=_log)
        except Exception as e:
            ok, resumen = False, {"errores": [str(e)]}
        # Si bajaron audios nuevos, se convierten en pads solos (igual
        # que al arrancar): si no, el archivo llega pero el pad recién
        # aparece al reiniciar.
        try:
            if (resumen or {}).get("bajados"):
                from consola_obs.ui import soundboard as mod_ui_soundboard
                E.ventana.after(
                    0, lambda: mod_ui_soundboard.detectar_sonidos_carpeta(avisar=False))
                _log("Sync: buscando pads nuevos entre lo bajado…")
        except Exception:
            pass

        def _terminar():
            _detener_puntos()
            try:
                E.boton_sync.config(state="normal", text="🔄 SINCRONIZAR CON LA OTRA PC")
            except Exception:
                pass
            # La Carpeta OBS pudo detectarse sola con la raíz remota:
            # se refresca el campo de Conexión para que se vea.
            try:
                from consola_obs.audio import rutas_obs as mod_rutas_obs
                campo = getattr(E, "entrada_base_obs", None)
                if campo is not None:
                    base = mod_rutas_obs.base_obs()
                    campo.delete(0, "end")
                    if base:
                        campo.insert(0, base)
            except Exception:
                pass
            try:
                if ok:
                    E.etiqueta_sync_estado.config(text="Sincronizado ✓", fg="#2fd693")
                else:
                    E.etiqueta_sync_estado.config(text="Con errores (ver registro)", fg="#ff5d6c")
            except Exception:
                pass
            try:
                errores = (resumen or {}).get("errores") or []
                if errores and not ok and not (resumen or {}).get("subidos") \
                        and not (resumen or {}).get("bajados"):
                    messagebox.showwarning("Sincronización", "\n".join(errores[:4]))
            except Exception:
                pass
        try:
            E.ventana.after(0, _terminar)
        except Exception:
            pass

    threading.Thread(target=_correr, daemon=True).start()


def abrir_firewall_sync():
    """Botón firewall de la sección sync (igual criterio que el de OBS)."""
    try:
        puerto_txt = (E.entrada_sync_puerto.get() or "").strip() or str(cfg_sync.PUERTO_POR_DEFECTO)
        puerto = int(puerto_txt)
    except ValueError:
        messagebox.showerror("Puerto inválido", "El puerto de sync debe ser un número.")
        return
    ok, necesita_admin, mensaje = mod_red.asegurar_regla_firewall(puerto)
    if ok:
        messagebox.showinfo("Firewall", mensaje)
    elif necesita_admin:
        messagebox.showwarning(
            "Hace falta administrador",
            f"{mensaje}\n\nCerrá el programa y abrilo con 'Ejecutar como "
            f"administrador', apretá SINCRONIZAR una vez, y listo.\n"
            f"(Puerto {puerto} TCP entrante).")
    else:
        messagebox.showerror("Firewall", mensaje)


def buscar_pcs_ahora():
    """Busca PCs con el programa abierto en la red (hilo) y completa la
    IP: 1 hallada → directo; varias → lista para elegir."""
    try:
        cfg = cfg_sync.cargar()
        puerto = int(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO)
    except Exception:
        puerto = cfg_sync.PUERTO_POR_DEFECTO
    try:
        E.etiqueta_sync_estado.config(text="Buscando PCs en la red…", fg="#ffb84d")
    except Exception:
        pass

    def _correr():
        halladas = mod_descubrir.buscar_pcs(puerto)

        def _terminar():
            try:
                if not halladas:
                    E.etiqueta_sync_estado.config(
                        text="Nada encontrado (misma red, programa abierto, firewall).",
                        fg="#ffb84d")
                    messagebox.showinfo(
                        "Buscar PCs",
                        "No se encontró ninguna PC con el programa abierto.\n\n"
                        "Revisá: misma WiFi/red, programa abierto en la otra PC, "
                        "y firewall (puerto 4456).")
                    return
                if len(halladas) == 1:
                    _usar_pc(halladas[0])
                    return
                _elegir_pc(halladas)
            except Exception:
                pass
        try:
            E.ventana.after(0, _terminar)
        except Exception:
            pass

    threading.Thread(target=_correr, daemon=True).start()


def _usar_pc(info):
    """Completa la IP hallada y avisa (la clave va por VINCULAR)."""
    try:
        E.entrada_sync_ip.delete(0, "end")
        E.entrada_sync_ip.insert(0, info.get("ip", ""))
        cfg_sync.guardar({"ip_remota": info.get("ip", "")})
        E.etiqueta_sync_estado.config(
            text=f"PC hallada: {info.get('host', '')} ({info.get('ip', '')}). "
                 "Falta la clave: usá 🔗 VINCULAR.",
            fg="#ffb84d")
    except Exception:
        pass


def _elegir_pc(halladas):
    try:
        win = tk.Toplevel(E.ventana)
    except Exception:
        return
    win.title("Elegí la otra PC")
    win.configure(bg=C.COLOR_MENU_FONDO)
    try:
        win.attributes("-topmost", True)
    except Exception:
        pass
    tk.Label(win, text="PCs encontradas en tu red:",
             bg=C.COLOR_MENU_FONDO, fg=C.COLOR_MENU_TEXTO,
             font=(E.FUENTE_UI, 9)).pack(anchor="w", padx=14, pady=(12, 4))
    lista = tk.Listbox(win, bg="#0e1219", fg="white", relief="flat",
                       highlightthickness=1, highlightbackground="#2b3548",
                       font=(E.FUENTE_UI, 10), exportselection=False)
    for info in halladas:
        etiqueta = f"{info.get('host', '?')}  ({info.get('ip', '?')})"
        if info.get("mini"):
            etiqueta += "  [mini]"
        lista.insert("end", etiqueta)
    lista.pack(fill="both", expand=True, padx=14, pady=4)
    lista.selection_set(0)

    def _aceptar():
        try:
            sel = lista.curselection()
            info = halladas[sel[0]] if sel else halladas[0]
        except Exception:
            info = halladas[0]
        try:
            win.destroy()
        except Exception:
            pass
        _usar_pc(info)

    tk.Button(win, text="USAR ESTA PC", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
              activebackground="#2f3a4d", activeforeground="white",
              relief="flat", bd=0, pady=6, font=(E.FUENTE_UI, 9, "bold"),
              cursor="hand2", command=_aceptar).pack(fill="x", padx=14, pady=(4, 12))


def vincular_ahora():
    """Pide vinculación a la IP del campo (hilo): la otra PC pregunta
    una vez, acepta, adopta nuestra clave y listo para siempre."""
    try:
        ip = (E.entrada_sync_ip.get() or "").strip()
        if not ip:
            messagebox.showinfo(
                "Vincular",
                "Primero buscá la otra PC con 🔍 BUSCAR PCS (o escribí su IP).")
            return
        if _ip_parece_clave(ip):
            messagebox.showwarning(
                "Revisá el campo",
                "Eso parece la CLAVE, no la IP. Buscá la PC con 🔍 BUSCAR PCS.")
            return
        try:
            if ip in set(mod_red.obtener_todas_ips_locales()):
                messagebox.showwarning(
                    "Es tu propia IP",
                    "Esa IP es ESTA misma PC: vincularte con vos misma no sirve. "
                    "Buscá la otra con 🔍 BUSCAR PCS.")
                return
        except Exception:
            pass
        try:
            E.etiqueta_sync_estado.config(
                text=f"Pidiendo vinculación a {ip}… (aceptá allá)", fg="#ffb84d")
        except Exception:
            pass
        cfg = cfg_sync.cargar()
        key = cfg_sync.obtener_api_key(cfg)
        puerto = int(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO)
    except Exception as e:
        try:
            messagebox.showerror("Vincular", f"No se pudo iniciar: {e}")
        except Exception:
            pass
        return

    def _correr():
        ok, motivo = mod_descubrir.pedir_vinculo(ip, key, puerto)

        def _terminar():
            try:
                if ok:
                    # planificar() lee la IP de la config guardada: si se escribió
                    # a mano en el campo, hay que guardarla antes de comprobar.
                    cfg_sync.guardar({"ip_remota": ip})
                    E.etiqueta_sync_estado.config(text="Vinculada ✓", fg="#2fd693")
                    _comprobar_tras_vinculo()
                else:
                    E.etiqueta_sync_estado.config(text="No se pudo vincular.", fg="#ff5d6c")
                    messagebox.showwarning("Vincular", motivo)
            except Exception:
                pass
        try:
            E.ventana.after(0, _terminar)
        except Exception:
            pass

    threading.Thread(target=_correr, daemon=True).start()


def resumen_plan(plan):
    """'Archivos: N por subir, M por bajar' a partir del plan de planificar().
    Pura (solo cuenta; no toca nada)."""
    return "Archivos: %d por subir, %d por bajar" % (
        len((plan or {}).get("subir") or []), len((plan or {}).get("bajar") or []))


def iniciar_verificacion_ultima_pc():
    """Al abrir el programa: verifica en segundo plano que la última PC usada
    siga en línea y completa la Carpeta OBS si faltaba. El proceso de vincular
    se hace una sola vez; desde ahí es automático. Nunca lanza."""
    def _escribir(texto, color):
        try:
            actual = E.etiqueta_sync_estado.cget("text")
            permitido = (actual == getattr(E, "_sync_texto_auto", None)
                         or actual == getattr(E, "_sync_texto_inicial", None))
            if not permitido:
                return          # el usuario ya hizo otra cosa: no se pisa
            E.etiqueta_sync_estado.config(text=texto, fg=color)
            E._sync_texto_auto = texto
        except Exception:
            pass

    def _poner(texto, color):
        try:
            E.ventana.after(0, lambda: _escribir(texto, color))
        except Exception:
            pass

    def _al_estado(r):
        ip, base = r.get("ip", ""), r.get("base", "")
        est = r.get("estado")
        if est == "en_linea":
            extra = f" · Carpeta OBS: {base}" if base else ""
            _poner(f"Última PC ({ip}): en línea ✓ (verificada ahora){extra}", "#2fd693")
            try:
                E.ventana.after(0, _refrescar_campo_base_obs)
            except Exception:
                pass
        elif est == "clave_invalida":
            _poner(f"Última PC ({ip}) rechazó la clave: usá 🔗 VINCULAR otra vez.",
                   "#ff5d6c")
        elif est == "sin_respuesta":
            _poner(f"Última PC ({ip}): sin respuesta todavía (¿prendida y con el "
                   "programa abierto?)", "#ffb84d")

    def _correr():
        def _log(m):
            try:
                mod_red.log_conexion("SYNC", m)
            except Exception:
                pass
        try:
            motor_sync.verificar_ultima_conexion(log=_log, al_estado=_al_estado)
        except Exception:
            pass

    try:
        E._sync_texto_inicial = E.etiqueta_sync_estado.cget("text")
    except Exception:
        pass
    threading.Thread(target=_correr, daemon=True).start()


def _refrescar_campo_base_obs():
    """Muestra en Ajustes → Conexión la Carpeta OBS guardada. Hilo de UI."""
    try:
        from consola_obs.audio import rutas_obs as mod_rutas_obs
        campo = getattr(E, "entrada_base_obs", None)
        if campo is not None:
            base = mod_rutas_obs.base_obs()
            campo.delete(0, "end")
            if base:
                campo.insert(0, base)
        refrescar = getattr(E, "refrescar_hint_base_obs", None)
        if refrescar:
            refrescar()
    except Exception:
        pass


def _comprobar_tras_vinculo():
    """Tras un VINCULAR exitoso: planificar() en hilo (SOLO LECTURA: no copia ni
    borra nada) y mostrar cuántos archivos quedan por subir / bajar."""
    def _poner(texto, color):
        try:
            E.ventana.after(0, lambda: E.etiqueta_sync_estado.config(text=texto, fg=color))
        except Exception:
            pass

    def _log(linea):
        try:
            mod_red.log_conexion("SYNC", linea)
        except Exception:
            pass

    def _correr():
        # El panel del OBS verifica el vínculo pidiéndole /ping A ESTA PC con la
        # clave: si acá no contesta nuestro servidor o no acepta la clave, allá
        # saldrá "Sin respuesta" aunque acá diga Vinculada. Se prueba lo mismo.
        aviso, huella = "", ""
        try:
            cfg = cfg_sync.cargar()
            puerto = int(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO)
            clave = cfg_sync.clave_vigente()
            huella = cfg_sync.huella(clave)
            est, det = motor_sync.autoprueba_servidor_local(puerto, clave)
            if est == "clave":
                aviso = (f"⚠ Esta PC no acepta su propia clave en el puerto {puerto} "
                         "(¿otra copia del programa abierta?): cerrá copias extra y reiniciá")
            elif est == "sin_servidor":
                aviso = (f"⚠ El servidor de esta PC no responde en el puerto {puerto} "
                         "(¿falta fastapi/uvicorn o el puerto está ocupado?): el panel del OBS dirá "
                         "'sin respuesta'")
            elif est == "otro":
                aviso = f"⚠ El servidor de esta PC contestó algo raro ({det})"
            _log(f"Sync: autoprueba del servidor local (puerto {puerto}, clave {huella}): "
                 f"{est} {det}".rstrip())
        except Exception:
            pass
        extra = (" · " + aviso) if aviso else ""
        marca = (" (clave " + huella + ")") if huella else ""
        try:
            plan, ctx = motor_sync.planificar(log=_log)
        except Exception as e:
            _log(f"Sync: no se pudo comprobar archivos tras vincular: {e}")
            _poner("Vinculada ✓" + marca + " · no se pudo comprobar archivos (ver registro)" + extra,
                   "#ffb84d")
            return
        # La otra PC ya reportó dónde están sus assets (/info): se adopta
        # como Carpeta OBS ahora, sin esperar a un sync completo.
        base = ""
        try:
            motor_sync.adoptar_base_de_ctx(ctx, log=_log)
            from consola_obs.audio import rutas_obs as mod_rutas_obs
            base = mod_rutas_obs.base_obs()
        except Exception:
            pass
        try:
            E.ventana.after(0, _refrescar_campo_base_obs)
        except Exception:
            pass
        if base:
            _poner("Vinculada ✓" + marca + " · " + resumen_plan(plan) + " · Carpeta OBS: " + base
                   + extra, "#ffb84d" if aviso else "#2fd693")
        else:
            _poner("Vinculada ✓" + marca + " · " + resumen_plan(plan) +
                   " · ⚠ Carpeta OBS sin detectar (ver registro)" + extra, "#ffb84d")

    try:
        E.etiqueta_sync_estado.config(text="Vinculada ✓ · comprobando archivos…", fg="#2fd693")
    except Exception:
        pass
    threading.Thread(target=_correr, daemon=True).start()


def mostrar_clave():
    """Diálogo de clave: la muestra para copiarla, y deja PEGAR la de
    la otra PC (caso mini-server, que no puede aprobar vinculación).
    Al guardar rige para sincronizar; para recibir con la nueva hay que
    reiniciar el programa (el server la tomó al arrancar)."""
    try:
        actual = cfg_sync.obtener_api_key()
    except Exception as e:
        try:
            messagebox.showerror("Sync", f"No se pudo leer la clave: {e}")
        except Exception:
            pass
        return
    try:
        win = tk.Toplevel(E.ventana)
    except Exception:
        return
    win.title("Clave de sincronización")
    win.configure(bg=C.COLOR_MENU_FONDO)
    try:
        win.attributes("-topmost", True)
    except Exception:
        pass
    tk.Label(
        win, text="Las 2 PCs usan LA MISMA clave.\nPegá acá la de la otra PC "
                  "(mini: la de sync.key) y guardá.",
        bg=C.COLOR_MENU_FONDO, fg=C.COLOR_MENU_TEXTO,
        font=(E.FUENTE_UI, 9), justify="left",
    ).pack(anchor="w", padx=14, pady=(12, 4))
    entrada = tk.Entry(win, bg="#0e1219", fg="white", insertbackground="white",
                       relief="flat", highlightthickness=1,
                       highlightbackground="#2b3548", font=(E.FUENTE_UI, 10))
    entrada.pack(fill="x", padx=14, pady=4, ipady=5)
    try:
        entrada.insert(0, actual)
    except Exception:
        pass
    fila = tk.Frame(win, bg=C.COLOR_MENU_FONDO)
    fila.pack(fill="x", padx=14, pady=(4, 12))

    def _copiar():
        try:
            E.ventana.clipboard_clear()
            E.ventana.clipboard_append(entrada.get().strip())
        except Exception:
            pass

    def _guardar():
        try:
            nueva = (entrada.get() or "").strip()
        except Exception:
            nueva = ""
        if not nueva:
            try:
                messagebox.showwarning("Clave", "Pegá una clave primero.")
            except Exception:
                pass
            return
        try:
            cfg_sync.guardar({"api_key": nueva})
            E.etiqueta_sync_estado.config(
                text="Clave actualizada ✓ (para recibir reiniciá el programa).",
                fg="#2fd693")
        except Exception:
            pass
        try:
            win.destroy()
        except Exception:
            pass

    tk.Button(fila, text="📋 COPIAR", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
              activebackground="#2f3a4d", activeforeground="white",
              relief="flat", bd=0, pady=6, font=(E.FUENTE_UI, 9, "bold"),
              cursor="hand2", command=_copiar).pack(
                  side="left", fill="x", expand=True, padx=(0, 4))
    tk.Button(fila, text="💾 GUARDAR", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
              activebackground="#2f3a4d", activeforeground="white",
              relief="flat", bd=0, pady=6, font=(E.FUENTE_UI, 9, "bold"),
              cursor="hand2", command=_guardar).pack(
                  side="left", fill="x", expand=True, padx=(4, 0))


def construir_seccion_sync(padre=None):
    """Agrega la sección SINCRONIZACIÓN a su pestaña de Ajustes. La llama
    app.py al armar la ventana; si algo falla, no frena el arranque."""
    from consola_obs.ui import cabecera as mod_ui_cabecera

    base = padre if padre is not None else E.barra
    cfg = cfg_sync.cargar()

    # Raíz que se sincroniza en ESTA pc (siempre la carpeta assets de
    # donde corre este programa: el .exe y el .py usan carpetas
    # distintas si están en lugares distintos, cada uno con sus propios
    # archivos y su propia config).
    try:
        E.etiqueta_sync_raiz = tk.Label(
            base,
            text=f"Carpeta local: {cfg.get('carpeta_local', '')}",
            bg=C.COLOR_MENU_FONDO, fg="#8fa0bd", font=(E.FUENTE_UI, 8),
            wraplength=420, justify="left",
        )
        E.etiqueta_sync_raiz.pack(fill="x", padx=16, pady=(0, 2))
    except Exception:
        pass

    E.entrada_sync_ip = mod_ui_cabecera._entrada_menu(
        mod_ui_cabecera._fila_menu("PC remota", padre=base))
    E.entrada_sync_ip.insert(0, cfg.get("ip_remota", ""))
    E.entrada_sync_puerto = mod_ui_cabecera._entrada_menu(
        mod_ui_cabecera._fila_menu("Puerto", padre=base))
    E.entrada_sync_puerto.insert(0, str(cfg.get("puerto") or cfg_sync.PUERTO_POR_DEFECTO))
    mod_ui_cabecera._ayuda_menu(
        base, "Con las 2 PCs abiertas: 🔍 BUSCAR PCS y después 🔗 VINCULAR "
              "(la clave viaja sola y queda guardada: es una sola vez). "
              "A mano: IP de la otra PC + puerto 4456 + la misma clave "
              "en ambas (🔑 VER CLAVE).")

    E.etiqueta_sync_estado = tk.Label(
        base,
        text="Copia efectos, imágenes y música entre tus 2 PCs (misma WiFi/red).",
        bg=C.COLOR_MENU_FONDO, fg="#8fa0bd", font=(E.FUENTE_UI, 8),
        wraplength=420, justify="left",
    )
    E.etiqueta_sync_estado.pack(fill="x", padx=16, pady=(0, 2))

    E.boton_sync = tk.Button(
        base, text="🔄 SINCRONIZAR CON LA OTRA PC", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
        activebackground="#2f3a4d", activeforeground="white",
        relief="flat", bd=0, pady=7, font=(E.FUENTE_UI, 9, "bold"), cursor="hand2",
        command=sincronizar_ahora
    )
    E.boton_sync.pack(fill="x", padx=16, pady=(6, 2))
    mod_ui_cabecera._ayuda_menu(
        base, "Sólo Sondidos_pad + Imagenes_pad + Musica (lo demás no se toca). "
              "Lo nuevo viaja, lo borrado se confirma antes, y en conflictos "
              "gana esta PC. Al terminar, la Carpeta OBS (Conexión) se completa "
              "sola con la ruta de assets de la otra PC: ya no hay que escribirla a mano.")

    fila = tk.Frame(base, bg=C.COLOR_MENU_FONDO)
    fila.pack(fill="x", padx=16, pady=(4, 2))
    tk.Button(
        fila, text="🔍 BUSCAR PCS", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
        activebackground="#2f3a4d", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=buscar_pcs_ahora
    ).pack(side="left", fill="x", expand=True, padx=(0, 4))
    tk.Button(
        fila, text="🔗 VINCULAR", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
        activebackground="#2f3a4d", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=vincular_ahora
    ).pack(side="left", fill="x", expand=True, padx=(4, 0))

    fila2 = tk.Frame(base, bg=C.COLOR_MENU_FONDO)
    fila2.pack(fill="x", padx=16, pady=(4, 2))
    tk.Button(
        fila2, text="🛡 FIREWALL", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
        activebackground="#2f3a4d", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=abrir_firewall_sync
    ).pack(side="left", fill="x", expand=True, padx=(0, 4))
    tk.Button(
        fila2, text="🔑 VER CLAVE", bg="#242d3d", fg=C.COLOR_MENU_TEXTO,
        activebackground="#2f3a4d", activeforeground="white",
        relief="flat", bd=0, pady=5, font=(E.FUENTE_UI, 8, "bold"), cursor="hand2",
        command=mostrar_clave
    ).pack(side="left", fill="x", expand=True, padx=(4, 0))
