"""Tests de `scripts/alias.py`. Corren sin red y sin key.

Lo que se prueba es lo que no depende del modelo: que un alias que sólo repite
el nombre no entre, que un lote desalineado no le asigne a un producto los
alias de otro, y que los ejemplos del prompt no filtren palabras de las
consultas de prueba — que es lo que haría inútil la medición de la etapa 1.
"""

import json

from scripts import alias as al
from scripts.consultas import cargar as cargar_consultas
from app.catalogo.normalizar import normalizar


def _crudo(*productos: dict) -> str:
    return json.dumps({"productos": list(productos)}, ensure_ascii=False)


def _p(i, nombre="ADHESIVO VINILICO STA X 250 GRS.", tipo="adhesivo vinílico"):
    return {"id": i, "nombre": nombre, "tipo": tipo, "marca": None}


# ---------------------------------------------------------------------------
# limpiar
# ---------------------------------------------------------------------------

def test_limpiar_normaliza_y_deduplica():
    assert al.limpiar(["Plasticola", " plasticola ", "cola  vinílica"],
                      "ADHESIVO VINILICO STA X 250 GRS.", "adhesivo vinílico") \
        == ["plasticola", "cola vinílica"]


def test_limpiar_descarta_lo_que_ya_dice_el_nombre():
    # "adhesivo" y "vinilico adhesivo" no agregan nada: todas sus palabras
    # están en el nombre o el tipo.
    assert al.limpiar(["adhesivo", "vinílico adhesivo"],
                      "ADHESIVO VINILICO STA X 250 GRS.", "adhesivo vinílico") == []


def test_limpiar_descarta_nulos_y_no_strings_y_corta_en_el_maximo():
    crudo = [None, "", "null", 3, "a1", "a2", "a3", "a4"]
    assert al.limpiar(crudo, "X", "y") == ["a1", "a2", "a3"]


def test_limpiar_con_algo_que_no_es_lista():
    assert al.limpiar("plasticola", "X", "y") == []


# ---------------------------------------------------------------------------
# validar
# ---------------------------------------------------------------------------

def test_validar_lote_completo():
    ok, faltan, avisos = al.validar([_p(0), _p(1)], _crudo(
        {"id": 0, "alias": ["plasticola"]}, {"id": 1, "alias": []}))
    assert ok == {0: ["plasticola"], 1: []} and faltan == [] and avisos == []


def test_validar_id_no_pedido_y_duplicado():
    ok, faltan, avisos = al.validar([_p(0), _p(1)], _crudo(
        {"id": 0, "alias": ["a"]}, {"id": 0, "alias": ["b"]}, {"id": 7, "alias": []}))
    assert ok == {} and sorted(faltan) == [0, 1]
    assert any("no pedido" in a for a in avisos) and any("2 veces" in a for a in avisos)


def test_validar_sin_json():
    ok, faltan, avisos = al.validar([_p(0)], "no sé")
    assert ok == {} and faltan == [0] and avisos == ["respuesta sin JSON válido"]


# ---------------------------------------------------------------------------
# los ejemplos no filtran las consultas
# ---------------------------------------------------------------------------

def test_los_ejemplos_no_usan_palabras_de_las_consultas_coloquiales():
    """Si un ejemplo del prompt enseñara "birome", el acierto en la consulta
    coloquial sería por construcción. Se controla contra los mensajes
    `coloquial` y `semántica`, que son los que los alias pueden resolver."""
    consultas = [c for c in cargar_consultas()
                 if c["dificultad"] in ("coloquial", "semántica")]
    vacias = {"hola", "tenes", "busco", "una", "algo", "para", "que", "necesito", "y",
              "un", "el", "la", "de", "del", "se", "cuando"}
    prohibidas = {w for c in consultas for w in normalizar(c["mensaje"]).split()} - vacias
    en_ejemplos = {w for p, alias in al.EJEMPLOS for a in alias
                   for w in normalizar(a).split()}
    assert not (en_ejemplos & prohibidas), en_ejemplos & prohibidas
