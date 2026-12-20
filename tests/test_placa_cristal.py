"""Placa de cristal (diseño A1) de los pads del tema Moderna.

Pedido: fondo MUY transparente (el color sólo en el reflejo diagonal) y sin
el neón de abajo. Se prueba sobre la imagen PIL, sin ventana.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytest.importorskip("PIL")
from consola_obs.ui import dibujo as D  # noqa: E402

L = 150


def _alfa(img, x, y):
    return img.getpixel((x, y))[3]


def test_cuerpo_casi_transparente_con_color():
    img = D._imagen_placa_cristal(L, L, "#ff3b30", True, False, False, "#ff3b30", False)
    assert img.size == (L, L)
    assert _alfa(img, L // 2, L // 2) < 40          # centro: se ve el panel a través
    assert _alfa(img, L // 2, 3) > 150              # el borde sí es bien visible


def test_sin_neon_abajo():
    """Franja de abajo, justo dentro del borde: tan transparente como el
    centro (antes era una línea de luz opaca)."""
    img = D._imagen_placa_cristal(L, L, "#00e676", True, False, False, "#00e676", False)
    franja = max(_alfa(img, x, L - 12) for x in range(L // 3, 2 * L // 3))
    assert franja < 40


def test_el_color_fuerte_esta_en_el_reflejo_arriba_a_la_derecha():
    r = D._imagen_reflejo_cristal(L, L, "#00e5ff", fuerte=True)
    esquina, centro, abajo_izq = _alfa(r, L - 20, 22), _alfa(r, L // 2, L // 2), _alfa(r, 20, L - 20)
    assert esquina > 60
    assert esquina > centro and abajo_izq == 0


def test_reflejo_mas_opaco_y_con_el_color_mas_puro():
    """Antes el reflejo era 46/150 y se aclaraba 12% hacia blanco: se veía
    lavado. Ahora se nota más el color del pad."""
    r = D._imagen_reflejo_cristal(L, L, "#00e5ff", fuerte=True)
    px = r.getpixel((L - 20, 22))
    assert px[3] > 110                      # antes daba ~60 en ese punto
    assert px[0] < 40 and px[1] > 200 and px[2] > 230   # cian casi puro


def test_borde_mantiene_el_color_saturado_del_pad():
    """Antes el borde se aclaraba 55% hacia blanco y todos los pads se
    veían del mismo pastel. Ahora manda el color elegido."""
    img = D._imagen_placa_cristal(L, L, "#ff3b30", True, False, False, "#ff3b30", False)
    r, g, b, a = img.getpixel((L // 2, 3))
    assert a == 255
    assert r > 200 and g < 120 and b < 120          # rojo, no rosa lavado


@pytest.mark.parametrize("c1,c2", [("#ff3b30", "#00e676"), ("#2979ff", "#ffd600")])
def test_pads_de_distinto_color_se_diferencian_de_un_vistazo(c1, c2):
    def borde(color):
        img = D._imagen_placa_cristal(L, L, color, True, False, False, color, False)
        return img.getpixel((L // 2, 3))[:3]

    distancia = sum(abs(a - b) for a, b in zip(borde(c1), borde(c2)))
    assert distancia > 250                          # con el 55% de blanco daba ~120


def test_icono_play_toma_el_color_del_pad():
    """El triángulo tampoco puede ser casi blanco: debe teñirse del color
    del pad para ayudar a distinguirlo."""
    img = D._imagen_icono_play(120, 120, "#ff3b30", True)
    px = img.load()
    pix = [px[x, y][:3] for y in range(120) for x in range(120) if px[x, y][3] > 200]
    assert pix
    assert sum(1 for r, g, b in pix if r > g + 60 and r > b + 60) > len(pix) / 3


def test_reflejo_mas_tenue_sobre_miniatura():
    fuerte = D._imagen_reflejo_cristal(L, L, "#ff0000", fuerte=True)
    tenue = D._imagen_reflejo_cristal(L, L, "#ff0000", fuerte=False)
    assert _alfa(tenue, L - 20, 22) < _alfa(fuerte, L - 20, 22)


def test_reflejo_no_se_sale_de_la_cara():
    r = D._imagen_reflejo_cristal(L, L, "#ff0000")
    assert _alfa(r, 0, 0) == 0 and _alfa(r, L - 1, 0) == 0 and _alfa(r, L - 1, L - 1) == 0


def test_sonando_se_ilumina_mas_que_en_reposo():
    reposo = D._imagen_placa_cristal(L, L, "#2979ff", True, False, False, None, False)
    suena = D._imagen_placa_cristal(L, L, "#2979ff", True, False, False, None, True)
    assert _alfa(suena, L // 2, 12) > _alfa(reposo, L // 2, 12)


def test_icono_del_pad_vacio_centro_visual():
    """El triángulo se centraba por su caja y se veía corrido a la
    izquierda (su baricentro cae mw/3 a la izquierda). Ahora el centro
    visual cae en el centro real del pad."""
    L = 120
    img = D._imagen_icono_play(L, L, "#55637d", False)
    px = img.load()
    pts = [(x, y) for y in range(L) for x in range(L) if px[x, y][3] > 200]
    assert pts
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    assert abs(cx - L / 2) < 2
    assert abs(cy - L / 2) < 2


def test_geometria_unica_y_cara_dentro_del_borde():
    g, r, caja, rc = D.geometria_cristal(L, L)
    assert caja[0] == caja[1] == 1 + g and caja[2] == L - 1 - g
    assert rc == max(1, r - g)


def test_la_cara_de_soundboard_usa_la_misma_geometria():
    pytest.importorskip("tkinter")
    from consola_obs.ui import soundboard as SB
    _g, _r, caja, rc = D.geometria_cristal(120, 120)
    assert SB._geometria_cara_moderna(120, 120) == (caja, rc)


@pytest.mark.parametrize("w,h", [(24, 24), (60, 90), (200, 200)])
def test_tamanos_raros_no_fallan(w, h):
    assert D._imagen_placa_cristal(w, h).size == (max(24, w), max(24, h))
    assert D._imagen_reflejo_cristal(w, h, "#123456").size == (max(24, w), max(24, h))
    assert D._imagen_icono_play(w, h, "#123456", False).size == (max(24, w), max(24, h))
