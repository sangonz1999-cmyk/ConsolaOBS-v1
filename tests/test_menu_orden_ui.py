"""Icono de menú (tres líneas simétricas) y menús de ordenar/mostrar
de FUENTES DE AUDIO y EFECTOS DE SONIDO."""
import tkinter as tk

import pytest

from consola_obs import estado as E
from consola_obs.ui import menu_moderno as MM
from consola_obs.ui import pintura as P
from consola_obs.ui import tarjeta_fuente as TF


# ---------------------------------------------------------- el icono
def _alfa(hover):
    import numpy as np
    return np.array(P.imagen_icono_menu("#1b2230", hover=hover).split()[3])


@pytest.mark.parametrize("hover", [False, True])
def test_icono_simetrico_arriba_abajo_e_izquierda_derecha(hover):
    a = _alfa(hover)
    assert (a == a[::-1, :]).all(), "no es simétrico arriba/abajo"
    assert (a == a[:, ::-1]).all(), "no es simétrico izquierda/derecha"


def test_icono_son_tres_barras_iguales():
    a = _alfa(False)
    filas = (a > 128).any(axis=1)
    bandas, previa = [], False
    for y, activa in enumerate(filas):
        if activa and not previa:
            bandas.append([y, y])
        elif activa:
            bandas[-1][1] = y
        previa = activa
    assert len(bandas) == 3
    grosores = {b[1] - b[0] for b in bandas}
    assert len(grosores) == 1                       # las tres con el mismo grosor
    huecos = [bandas[1][0] - bandas[0][1], bandas[2][0] - bandas[1][1]]
    assert huecos[0] == huecos[1]                   # separadas parejo
    largos = {int((a[y] > 128).sum()) for y in (b[0] + 1 for b in bandas)}
    assert len(largos) == 1                         # y del mismo largo


# ---------------------------------------------------------- Tk
@pytest.fixture
def raiz(monkeypatch):
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no hay pantalla disponible para Tk")
    monkeypatch.setattr(E, "ventana", r, raising=False)
    monkeypatch.setattr(E, "FUENTE_UI", "TkDefaultFont", raising=False)
    from consola_obs.ui import dibujo
    dibujo._cache_svg.clear()      # las imágenes de Tk son de UNA raíz; cada test crea la suya
    yield r
    MM.cerrar()
    dibujo._cache_svg.clear()
    r.destroy()


def test_barra_de_titulo_dibuja_el_icono_y_abre_el_menu(raiz):
    llamadas = []
    barra = P.BarraTitulo(raiz, "EFECTOS DE SONIDO", icono=P.ICONO_MENU,
                          al_icono=lambda e: llamadas.append(e))
    barra.pack(fill="x")
    raiz.update()
    items = barra.find_withtag("icono")
    assert len(items) == 1 and barra.type(items[0]) == "image"
    assert barra.tag_bind("icono", "<ButtonPress-1>")            # el clic está enganchado
    # el título arranca a la derecha del icono, sin pisarlo
    x_icono = barra.bbox(items[0])[2]
    assert barra.bbox(barra.titulo.item)[0] > x_icono


def _etiquetas(panel_cuerpo):
    return [w for fila in panel_cuerpo.winfo_children() for w in
            ([fila] if isinstance(fila, tk.Label) else fila.winfo_children())
            if isinstance(w, tk.Label)]


def test_menu_amplio_letra_grande_titulos_y_ancho(raiz):
    menu = MM.MenuModerno(0, 0, amplio=True)
    menu.titulo("Ordenar por")
    menu.nota("Se aplican de arriba hacia abajo.")
    menu.item(None, "Alfabético", "Alfabético", lambda: None)
    raiz.update()
    etiquetas = {w.cget("text").strip(): w for w in _etiquetas(menu.cuerpo)}
    assert etiquetas["ORDENAR POR"].cget("font").endswith("bold") or "bold" in str(etiquetas["ORDENAR POR"].cget("font"))
    assert "10" in str(etiquetas["Alfabético"].cget("font"))
    assert menu.cuerpo.winfo_reqwidth() >= MM.ANCHO_MINIMO_AMPLIO
    menu.popup.destroy()


def test_menu_normal_no_cambia(raiz):
    menu = MM.MenuModerno(0, 0)
    menu.item(None, "Renombrar…", "Renombrar…", lambda: None)
    raiz.update()
    etiqueta = [w for w in _etiquetas(menu.cuerpo) if w.cget("text").strip() == "Renombrar…"][0]
    assert "9" in str(etiqueta.cget("font"))
    assert menu.cuerpo.winfo_reqwidth() < MM.ANCHO_MINIMO_AMPLIO
    menu.popup.destroy()


def test_menu_de_fuentes_tiene_titulos_y_textos_claros(monkeypatch):
    capturado = []

    class Menu:
        def __init__(self):
            self.items = []

        def titulo(self, t): self.items.append(("titulo", t))
        def nota(self, t): self.items.append(("nota", t))
        def separador(self): self.items.append(("sep", ""))
        def item(self, svg, texto, respaldo=None, comando=None, **_k): self.items.append(("item", texto))

    def abrir(_e, construir, **kw):
        m = Menu()
        construir(m)
        capturado.append((m.items, kw))

    monkeypatch.setattr(TF.menu_moderno, "abrir", abrir)
    TF._abrir_menu_orden_fuentes(object())
    items, kw = capturado[0]
    assert kw.get("amplio") is True
    tipos = [k for k, _t in items]
    assert tipos[:2] == ["titulo", "nota"] and items[0][1] == "Ordenar por"
    textos = [t for k, t in items if k == "item"]
    assert "Volver al orden manual" in textos
    assert "Fuentes ocultas" in textos and "Fuentes de otras escenas (en gris)" in textos
    assert [t for k, t in items if k == "titulo"] == ["Ordenar por", "Mostrar"]
    assert not any(s in t for t in textos for s in ("↩", "☑", "☐"))
