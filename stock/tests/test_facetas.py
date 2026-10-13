"""Tests de la etapa 2 (facetas) que corren sin red, sin key y sin base.

`separacion`, `sin_separar`, la validación de la respuesta del LLM, la línea de
base desde columnas, el puntaje de una familia y los archivos de casos. Las
llamadas al modelo se miden con `scripts/facetas.py`, no acá.
"""

import json

import pytest

from app.conversacion.facetas import (EJEMPLO, MAX_FACETAS, de_columnas, entrada, separacion,
                         sin_separar, validar)
from scripts.facetas import (RUTA_CONSULTAS, RUTA_FAMILIAS, _coincide, aceptados_seed,
                             puntuar)


def _p(pid, nombre="X", **kw):
    return {"producto_id": pid, "nombre": nombre, **kw}


# ---------------------------------------------------------------------------
# separacion
# ---------------------------------------------------------------------------

def test_separacion_todos_distintos_deja_uno():
    assert separacion({1: "a", 2: "b", 3: "c"}) == 1


def test_separacion_todos_iguales_deja_todos():
    assert separacion({1: "a", 2: "a", 3: "a"}) == 3


def test_separacion_cuenta_los_sin_valor_en_todas_las_respuestas():
    # a, a, b, None. Buscado a (2 de 4): quedan 2 a + 1 None = 3.
    # Buscado b (1 de 4): 1 + 1 = 2. Buscado None (1 de 4): quedan los 4.
    assert separacion({1: "a", 2: "a", 3: "b", 4: None}) == pytest.approx((2 * 3 + 2 + 4) / 4)


def test_separacion_vacia():
    assert separacion({}) == 0


# ---------------------------------------------------------------------------
# sin_separar
# ---------------------------------------------------------------------------

def test_sin_separar_un_vacio_no_separa():
    facs = [{"nombre": "color", "valores": {1: "rojo", 2: None, 3: "azul"}}]
    assert sin_separar(facs, [1, 2, 3]) == [(1, 2), (2, 3)]


def test_sin_separar_combina_facetas():
    facs = [{"nombre": "figura", "valores": {1: "cilindro", 2: "cilindro", 3: "rosa"}},
            {"nombre": "medida", "valores": {1: "12x6", 2: "12x8", 3: None}}]
    assert sin_separar(facs, [1, 2, 3]) == []


# ---------------------------------------------------------------------------
# validar
# ---------------------------------------------------------------------------

def _crudo(*facetas):
    return json.dumps({"facetas": [
        {"nombre": n, "valores": [{"id": i, "valor": v} for i, v in vals]}
        for n, vals in facetas]})


def test_validar_mapea_ids_locales_y_completa_con_none():
    facs, avisos = validar(_crudo(("Color", [(1, " Rojo "), (3, "AZUL")])), [99, 100, 101])
    assert facs == [{"nombre": "color", "valores": {99: "rojo", 100: None, 101: "azul"}}]
    assert avisos == []


def test_validar_ignora_ids_ajenos_y_repetidos():
    facs, avisos = validar(_crudo(("color", [(1, "rojo"), (1, "verde"), (7, "azul"),
                                              (2, "azul")])), [10, 20])
    assert facs[0]["valores"] == {10: "rojo", 20: "azul"}
    assert any("repetido" in a for a in avisos) and any("fuera" in a for a in avisos)


def test_validar_descarta_facetas_que_no_separan_y_repetidas():
    facs, avisos = validar(_crudo(("marca", [(1, "x"), (2, "x")]),
                                  ("color", [(1, "rojo"), (2, "null")]),
                                  ("medida", [(1, "8x8"), (2, "12x8")]),
                                  ("medida", [(1, "a"), (2, "b")])), [1, 2])
    assert [f["nombre"] for f in facs] == ["medida"]
    assert len(avisos) == 3


def test_validar_corta_en_max_facetas():
    muchas = [(f"f{i}", [(1, "a"), (2, "b")]) for i in range(MAX_FACETAS + 2)]
    facs, _ = validar(_crudo(*muchas), [1, 2])
    assert len(facs) == MAX_FACETAS


def test_validar_sin_json():
    assert validar("no sé", [1]) == (None, ["respuesta sin JSON válido"])


def test_el_ejemplo_del_prompt_es_valido():
    ej_in, ej_out = EJEMPLO
    facs, avisos = validar(json.dumps(ej_out), [p["id"] for p in ej_in])
    assert len(facs) == 3 and avisos == []


# ---------------------------------------------------------------------------
# entrada y línea de base
# ---------------------------------------------------------------------------

def test_entrada_usa_ids_locales_y_solo_columnas_cargadas():
    ps = [_p(99, "BASE EQ", marca="EQ", color=None, contenido_valor=200, contenido_unidad="ml"),
          _p(5, "OTRA")]
    assert entrada(ps) == [{"id": 1, "nombre": "BASE EQ", "marca": "EQ", "contenido": "200 ml"},
                           {"id": 2, "nombre": "OTRA"}]


def test_de_columnas_arma_facetas_que_separan():
    ps = [_p(1, tipo="cuaderno", marca="EPICA", color="azul",
             contenido_valor=48, contenido_unidad="hojas"),
          _p(2, tipo="cuaderno", marca="EPICA", color="rojo",
             contenido_valor=48, contenido_unidad="hojas")]
    assert de_columnas(ps) == [{"nombre": "color", "valores": {1: "azul", 2: "rojo"}}]


# ---------------------------------------------------------------------------
# puntuar una familia
# ---------------------------------------------------------------------------

def test_puntuar_elige_la_faceta_que_mas_coincide_con_cada_eje():
    fam = {"familia": "moldes", "ejes": ["figura", "medida"], "miembros": [
        {"id": 1, "nombre": "a", "valores": {"figura": ["cilindro"], "medida": ["12x6"]}},
        {"id": 2, "nombre": "b", "valores": {"figura": ["cilindro"], "medida": ["12x8"]}},
        {"id": 3, "nombre": "c", "valores": {"figura": ["rosa", "rosas"], "medida": [None]}}]}
    facs = [{"nombre": "forma", "valores": {1: "cilindro", 2: "cilindro", 3: "rosas"}},
            {"nombre": "tamaño", "valores": {1: "12 x 6", 2: "12x7", 3: None}}]
    r = puntuar(fam, facs)
    assert r["separada"] is True
    assert r["por_eje"]["figura"]["faceta"] == "forma"
    # "12 x 6" vale por "12x6"; "12x7" no es "12x8": error para revisar a ojo.
    assert (r["aciertos"], r["total"]) == (5, 6)
    assert r["por_eje"]["medida"]["errores"] == [(2, "12x7", ["12x8"])]


@pytest.mark.parametrize("valor, aceptados, esperado", [
    ("cr 1220", ["CR1220"], True),               # sin contar espacios
    ("18 mm", ["18 mm x 50 m"], True),           # sus palabras están en el aceptado
    ("tomate", ["tomate loco raton"], True),
    ("paleta de helado", ["paleta helado"], True),  # al revés también
    ("2 hojas", ["12 hojas"], False),            # por palabras enteras
    ("verde", ["azul"], False),
    ("verde", [None, "azul"], False),
    (None, [None, "vela"], True),
    (None, ["vela"], False),
])
def test_coincide(valor, aceptados, esperado):
    assert _coincide(valor, aceptados) is esperado


def test_aceptados_seed_suma_los_otros_atributos_que_distinguen():
    p600 = {"atributos": {"modelo": "600", "capacidad": "22 hojas", "color": "negro"}}
    p480 = {"atributos": {"modelo": "480", "capacidad": "12 hojas", "color": "negro",
                          "medida": "10 cm"}}
    # El color vale lo mismo en los dos y la medida la anotó uno solo: no distinguen.
    assert aceptados_seed(p600, "modelo", [p600, p480]) == ["600", "22 hojas"]
    assert aceptados_seed(p480, "modelo", [p600, p480]) == ["480", "12 hojas"]


def test_puntuar_sin_facetas():
    fam = {"familia": "f", "ejes": ["color"], "miembros": [
        {"id": 1, "nombre": "a", "valores": {"color": ["azul"]}},
        {"id": 2, "nombre": "b", "valores": {"color": [None]}}]}
    r = puntuar(fam, [])
    assert r["separada"] is False and (r["aciertos"], r["total"]) == (1, 2)


# ---------------------------------------------------------------------------
# los archivos de casos
# ---------------------------------------------------------------------------

def test_familias_nuevas_bien_formadas():
    fams = json.loads(RUTA_FAMILIAS.read_text(encoding="utf-8"))
    assert fams
    for f in fams:
        ids = [m["id"] for m in f["miembros"]]
        assert len(ids) == len(set(ids)) >= 2, f["familia"]
        for m in f["miembros"]:
            assert set(m["valores"]) == set(f["ejes"]), (f["familia"], m["id"])
            assert all(isinstance(v, list) and v for v in m["valores"].values())


def test_consultas_facetas_bien_formadas():
    cs = json.loads(RUTA_CONSULTAS.read_text(encoding="utf-8"))
    textos = [c["texto"] for c in cs]
    assert textos and len(textos) == len(set(textos)) and all(t.strip() for t in textos)
