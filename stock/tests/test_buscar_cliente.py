"""Tests de la etapa 1 que corren sin red, sin key y sin base.

`fusionar` (RRF), la validación de `interpretar` y las funciones puras de
`embeddings`. La búsqueda contra la base y las llamadas al modelo se miden con
`scripts/consultas.py`, no acá.
"""

import json

import pytest

from app.conversacion.buscar_cliente import K_RRF, fusionar
from app.conversacion.embeddings import literal, texto_producto
from app.conversacion.interpretar import EJEMPLOS, validar
from scripts.consultas import cargar as cargar_consultas


def _c(pid, cos=None):
    return {"producto_id": pid, "nombre": f"P{pid}", **({"cos": cos} if cos is not None else {})}


# ---------------------------------------------------------------------------
# fusionar
# ---------------------------------------------------------------------------

def test_rrf_premia_estar_en_las_dos_listas():
    # 2 es segundo en las dos; 1 es primero sólo en la léxica. RRF lo pone
    # arriba a 2: 2/(60+2) > 1/(60+1).
    salida = fusionar([_c(1), _c(2)], [_c(3, 0.9), _c(2, 0.8)])
    assert [c["producto_id"] for c in salida] == [2, 1, 3]
    assert salida[0]["score"] == pytest.approx(2 / (K_RRF + 2), abs=1e-6)
    assert salida[0]["via"] == ["lex", "vec"] and salida[0]["cos"] == 0.8


def test_rrf_con_una_sola_lista_conserva_el_orden():
    salida = fusionar([], [_c(5, 0.5), _c(4, 0.4)])
    assert [(c["producto_id"], c["rank"], c["rank_lex"]) for c in salida] == \
        [(5, 1, None), (4, 2, None)]


def test_rrf_desempata_por_id():
    salida = fusionar([_c(9)], [_c(3, 0.1)])
    assert [c["producto_id"] for c in salida] == [3, 9]


def test_rrf_vacio():
    assert fusionar([], []) == []


# ---------------------------------------------------------------------------
# interpretar.validar
# ---------------------------------------------------------------------------

def test_validar_normaliza_y_descarta_sin_texto():
    crudo = json.dumps({"pedidos": [
        {"texto": " birome  negra ", "tipo": "Birome", "marca": "null", "color": "Negra"},
        {"texto": "", "tipo": "x", "marca": None, "color": None}]})
    pedidos, avisos = validar(crudo)
    assert pedidos == [{"texto": "birome negra", "tipo": "birome", "marca": None,
                        "color": "negra"}]
    assert len(avisos) == 1


def test_validar_lista_vacia_es_valida():
    assert validar('{"pedidos": []}') == ([], [])


def test_validar_sin_json():
    assert validar("no entendí") == (None, ["respuesta sin JSON válido"])


def test_los_ejemplos_no_son_consultas_de_prueba():
    mensajes = {c["mensaje"] for c in cargar_consultas()}
    assert not ({m for m, _ in EJEMPLOS} & mensajes)


# ---------------------------------------------------------------------------
# embeddings, lo puro
# ---------------------------------------------------------------------------

def test_texto_producto_omite_lo_vacio():
    assert texto_producto("CLIP X 100", "clip", None, ["", " broche "]) == \
        "CLIP X 100 · clip · broche"


def test_literal_es_lo_que_acepta_pgvector():
    assert literal([0.5, -1.0, 1e-8]) == "[0.5,-1,1e-08]"
