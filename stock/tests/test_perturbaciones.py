"""Tests de los cambios de identidad (`CAMBIOS`) y de lo que `--familias` de
`scripts/evaluar.py` deduce de la anotación.

Puros salvo el último, que compara la anotación contra el catálogo sembrado y
se saltea sin base, como los de `test_buscar.py`.
"""

from __future__ import annotations

import pytest

from app.base.db import SinBaseDeDatos, conexion
from scripts.evaluar import (auc, cargar_anotacion, cargar_rubros, clase, eje,
                             grupos)
from scripts.perturbaciones import PERTURBACIONES, cambiar_color, cambiar_numero


# --- cambiar_color ------------------------------------------------------------

@pytest.mark.parametrize("entrada, esperado", [
    ("BOLIGRAFO TRAMA ONO GRIS RT 1 MM TINTA NEGRA",
     "BOLIGRAFO TRAMA ONO CELESTE RT 1 MM TINTA NEGRA"),   # sólo el primero
    ("TINTA NEGRA", "TINTA BLANCA"),                         # conserva el género
    ("TINTA AMARILLA", "TINTA VIOLETA"),                     # invariable: sin género
    ("cartulina azul", "cartulina rojo"),                    # minúsculas
    ("MARRON", "AZUL"),                                      # cíclico
])
def test_cambiar_color(entrada, esperado):
    assert cambiar_color(entrada) == esperado


def test_cambiar_color_sin_color_no_cambia():
    # BLANC truncado no es un color: la regla es por palabra entera.
    s = "MARCADOR UNI POSCA PC-5M BRUSH PTA PINCEL BLANC"
    assert cambiar_color(s) == s


def test_cambiar_color_salto():
    assert cambiar_color("ROSA", salto=2) == "CELESTE"
    assert cambiar_color("ROSA", salto=2) == cambiar_color("ROSA", salto=2)


# --- cambiar_numero -----------------------------------------------------------

@pytest.mark.parametrize("entrada, salto, esperado", [
    ("ADHESIVO VINILICO STA X 250 GRS.", 1, "ADHESIVO VINILICO STA X 500 GRS."),
    ("ADHESIVO VINILICO STA X 250 GRS.", 2, "ADHESIVO VINILICO STA X 750 GRS."),
    ("ETIQUETA 21,4 MM", 1, "ETIQUETA 42,8 MM"),             # coma decimal
    ("PILA VINNIC CR 1220", 1, "PILA VINNIC CR 2440"),
    ("X250GRS", 1, "X500GRS"),                               # pegado a letras
])
def test_cambiar_numero(entrada, salto, esperado):
    assert cambiar_numero(entrada, salto) == esperado


def test_cambiar_numero_sin_numero_no_cambia():
    assert cambiar_numero("SQUISHY TOMATE LOCO RATON") == "SQUISHY TOMATE LOCO RATON"


def test_los_cambios_no_son_perturbaciones():
    # Si un cambio entrara en PERTURBACIONES, la suite de positivos contaría
    # como acierto confirmar la variante equivocada.
    assert cambiar_color not in PERTURBACIONES.values()
    assert cambiar_numero not in PERTURBACIONES.values()


# --- auc ----------------------------------------------------------------------

def test_auc():
    assert auc([2.0, 3.0], [0.5, 1.0]) == 1.0
    assert auc([1.0, 1.0], [1.0, 1.0]) == 0.5
    assert auc([0.0], [1.0]) == 0.0
    assert auc([], [1.0]) is None


# --- la anotación -------------------------------------------------------------

@pytest.fixture(scope="module")
def anotacion() -> list[dict]:
    return cargar_anotacion()


def test_anotacion_bien_formada(anotacion):
    nombres = [a["nombre"] for a in anotacion]
    assert len(nombres) == len(set(nombres)), "nombres repetidos"
    for a in anotacion:
        assert a["tipo"], a["nombre"]
        assert isinstance(a["atributos"], dict), a["nombre"]
        assert "?" not in str(a), f"quedó una duda sin resolver: {a['nombre']}"


def test_grupos_deducidos(anotacion):
    hermanas, otra = grupos(anotacion)
    cartulinas = [a["nombre"] for a in anotacion if a["tipo"] == "cartulina"]
    assert len(cartulinas) == 4
    assert hermanas[cartulinas[0]] == set(cartulinas[1:])

    # Sin marca cuenta como marca: los cinco squishy son hermanos.
    squishy = [a["nombre"] for a in anotacion if a["tipo"] == "squishy"]
    assert all(len(hermanas[s]) == len(squishy) - 1 for s in squishy)

    # El Edding 400 es permanente, no para pizarra: ni hermana ni otra marca.
    e400 = "MARCADOR EDDING 400 NEGRO (PTA FINA PERMANENTE)"
    assert e400 not in hermanas and e400 not in otra
    e360 = "MARCADOR EDDING 360 P/PIZARRA NEGRO"
    assert otra[e360] == {"MARCADOR PELIKAN 741 P/PIZARRA NEGRO"}

    # Misma marca, otra línea (Giotto Maxi / Maxi Neón): ninguna de las dos.
    maxi = "LAPICES DE CERA GIOTTO MAXI X 12 COLORES"
    assert maxi not in hermanas and maxi not in otra


def test_eje(anotacion):
    por = {a["nombre"]: a for a in anotacion}
    k600, k480 = "PERFORADORA KANGARO 600 (22 HJS)", "PERFORADORA KANGARO 480 (12 HJS)"
    assert eje(por[k600], por[k480]) == "modelo"      # modelo le gana a capacidad
    sta = [n for n in por if n.startswith("ADHESIVO VINILICO STA")]
    assert eje(por[sta[0]], por[sta[1]]) == "contenido"
    # Sólo la paleta tiene medida: los squishy difieren en la figura.
    squishy = [por[n] for n in por if por[n]["tipo"] == "squishy"]
    assert all(eje(s, *(o for o in squishy if o is not s)) == "figura"
               for s in squishy)


def test_todo_tipo_tiene_rubro(anotacion):
    rubros = cargar_rubros()
    sin_rubro = sorted({a["tipo"] for a in anotacion} - set(rubros))
    assert not sin_rubro, f"tipos sin rubro en imagenes/rubros.json: {sin_rubro}"


def test_clase():
    rubros = {"cartulina": "papeles", "papel madera": "papeles",
              "pila AAA": "pilas y linternas"}
    cartulina = {"tipo": "cartulina"}
    assert clase(cartulina, {"tipo": "cartulina"}, rubros) == "relacionado"
    assert clase(cartulina, {"tipo": "papel madera"}, rubros) == "cercano"
    assert clase(cartulina, {"tipo": "pila AAA"}, rubros) == "basura"
    assert clase(cartulina, None, rubros) == "sin anotar"


def test_anotacion_esta_en_el_catalogo(anotacion):
    # Si el ground truth cambia y la anotación no, `--familias` perdería casos
    # en silencio. Mismo espíritu que `scripts.db check`.
    try:
        with conexion() as cx:
            en_base = {r["nombre"] for r in cx.execute("SELECT nombre FROM producto")}
    except SinBaseDeDatos as e:
        pytest.skip(f"sin base: {e}")
    if not en_base:
        pytest.skip("catálogo vacío: `python -m scripts.catalogo`")
    faltan = [a["nombre"] for a in anotacion if a["nombre"] not in en_base]
    assert not faltan, f"anotados pero no en el catálogo: {faltan}"
