"""El panel web tiene que entrar COMPLETO en un dock chico de OBS (~285x205 px).

Antes el contenido medía ~270 px de alto, estaba centrado con height:100% y los
botones tenían overflow:hidden: al no entrar, los botones se aplastaban hasta 0 px
(el cartel "Archivos al día" quedaba como una tira verde finita) y desaparecía la
línea de la ruta.

Qué se hizo (y qué se prueba acá, sin navegador):
  1. medidas que se achican solas con el alto (media queries);
  2. los hijos no se achican (flex:none) y se centra con márgenes automáticos;
  3. textos largos acotados (hint 3 líneas, detail 1) con el texto completo en el tooltip;
  4. red de seguridad: ajustar() reduce la escala (hasta 70 %) si aun así no entra.

La medición de verdad (sin cortes en 10 estados x varios tamaños) se hizo con un
Chromium real; estas pruebas protegen que esas reglas no se pierdan.

Correr con:  python -m pytest -q tests
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sync_server_mini as M  # noqa: E402

HTML = M.PANEL_HTML


def _css():
    return re.search(r"<style>(.*?)</style>", HTML, re.S).group(1)


def _js():
    return re.search(r"<script>(.*)</script>", HTML, re.S).group(1)


class TestDisposicion:
    def test_el_contenedor_no_fuerza_el_alto_ni_centra_con_justify(self):
        regla = re.search(r"\.wrap\{([^}]*)\}", _css()).group(1)
        assert "min-height:100%" in regla
        assert "height:100%" not in regla.replace("min-height:100%", "")
        assert "justify-content:center" not in regla      # cortaba la parte de arriba

    def test_los_hijos_no_se_achican(self):
        assert re.search(r"\.wrap>\*\{flex:none\}", _css())

    def test_se_centra_con_margenes_automaticos(self):
        css = _css()
        assert ".wrap>:first-child{margin-top:auto}" in css
        assert ".wrap>:last-child{margin-bottom:auto}" in css

    def test_ya_no_exige_260_px_de_ancho(self):
        assert "min-width:260px" not in _css()

    def test_los_botones_chicos_pueden_achicarse_en_vez_de_desbordar(self):
        mini = re.search(r"\.mini\{([^}]*)\}", _css()).group(1)
        assert "flex:0 1 auto" in mini and "min-width:0" in mini
        assert "text-overflow:ellipsis" in mini


class TestCompactacion:
    def test_hay_cortes_por_alto_para_docks_chicos(self):
        css = _css()
        m300 = re.search(r"@media \(max-height:300px\)\{:root\{([^}]*)\}", css)
        m225 = re.search(r"@media \(max-height:225px\)\{:root\{([^}]*)\}", css)
        assert m300 and m225

        def valor(texto, var):
            return int(re.search(r"--%s:(\d+)px" % var, texto).group(1))
        base = re.search(r":root\{([^}]*)\}", css).group(1)
        # cada corte es MÁS chico que el anterior
        for var in ("py", "gap", "big-h", "btn-h"):
            assert valor(m225.group(1), var) <= valor(m300.group(1), var) <= valor(base, var)
        assert valor(m225.group(1), "big-h") < valor(base, "big-h")

    def test_en_docks_muy_bajos_se_oculta_la_ruta(self):
        assert re.search(r"@media \(max-height:\d+px\)\{#route\{display:none\}\}", _css())

    def test_los_elementos_usan_las_medidas_variables(self):
        css = _css()
        assert "min-height:var(--big-h)" in css
        assert "height:var(--btn-h)" in css
        assert "height:var(--mini-h)" in css

    def test_textos_largos_acotados(self):
        css = _css()
        assert "-webkit-line-clamp:3" in css
        assert re.search(r"#detail\{[^}]*text-overflow:ellipsis", css)

    def test_el_texto_completo_queda_en_el_tooltip(self):
        js = _js()
        assert '$("hint").title=hint' in js
        assert '$("detail").title=det' in js
        assert "m.title=tip||txt" in js


class TestRedDeSeguridad:
    def test_ajustar_existe_y_se_llama_al_pintar_y_sin_conexion(self):
        js = _js()
        assert "function ajustar()" in js
        cuerpo_pintar = js[js.index("function pintar(s)"):js.index("function sinConexion()")]
        assert "ajustar();" in cuerpo_pintar
        cuerpo_sin = js[js.index("function sinConexion()"):js.index("async function tick()")]
        assert "ajustar();" in cuerpo_sin

    def test_ajustar_nunca_lanza(self):
        """Un error dentro de pintar() lo agarra tick() y muestra 'Servidor de sync
        sin respuesta': ajustar() tiene que tragarse sus propios errores."""
        js = _js()
        cuerpo = js[js.index("function ajustar()"):js.index("addEventListener")]
        assert "try{" in cuerpo and "}catch(e){}" in cuerpo

    def test_se_reajusta_al_cambiar_el_tamano_del_dock(self):
        assert 'addEventListener("resize",ajustar)' in _js()

    def test_la_escala_minima_es_razonable(self):
        k = float(re.search(r"const ESCALA_MIN=([0-9.]+)", _js()).group(1))
        assert 0.5 <= k <= 0.9            # no ilegible, pero sí un margen real

    def test_con_la_escala_no_queda_scroll(self):
        js = _js()
        assert 'overflowY="hidden"' in js and 'transform="scale("' in js


@pytest.mark.skipif(shutil.which("node") is None, reason="no hay node")
def test_el_javascript_del_panel_es_sintacticamente_valido():
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(_js())
        ruta = f.name
    try:
        r = subprocess.run(["node", "--check", ruta], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
    finally:
        os.unlink(ruta)
