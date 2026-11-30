"""Tests de la etapa 5.2 (filtrar candidatos) que corren sin red, sin key y sin base.

La validación de la respuesta, la traducción de 1..n a `producto_id`, la clave
del caché, `unir` y lo puro de `scripts/filtrar.py`. El modelo se mide con
`scripts/filtrar.py`, no acá.
"""

import json

import pytest

from app.conversacion import filtrar as mod
from app.conversacion.filtrar import EJEMPLOS, SEPARADOR, filtrar, mensajes, unir, validar
from scripts.filtrar import asociar, destino, tramo


def _c(*ids):
    return [{"producto_id": i, "nombre": f"PRODUCTO {i}"} for i in ids]


# ---------------------------------------------------------------------------
# validar
# ---------------------------------------------------------------------------

def test_validar_traduce_ids_locales():
    assert validar('{"encajan": [1, 3]}', [40, 41, 42]) == ([40, 42], [])


def test_validar_devuelve_en_el_orden_de_la_busqueda():
    assert validar('{"encajan": [3, 1]}', [40, 41, 42])[0] == [40, 42]


def test_validar_lista_vacia():
    assert validar('{"encajan": []}', [40, 41]) == ([], [])


def test_validar_descarta_fuera_de_rango_con_aviso():
    encajan, avisos = validar('{"encajan": [0, 2, 3, 41]}', [40, 41])
    assert encajan == [41]
    assert len(avisos) == 3 and all("fuera" in a for a in avisos)


def test_validar_descarta_repetidos_con_aviso():
    encajan, avisos = validar('{"encajan": [2, 2]}', [40, 41])
    assert encajan == [41]
    assert avisos == ["id repetido: 2"]


def test_validar_descarta_lo_que_no_es_entero():
    encajan, avisos = validar('{"encajan": ["1", true, 1.5, 1]}', [40])
    assert encajan == [40]
    assert len(avisos) == 3


@pytest.mark.parametrize("crudo", [None, "", "no sé", '{"encajan": 3}', '[1, 2]',
                                   '{"otra": [1]}'])
def test_validar_json_roto_o_sin_lista(crudo):
    assert validar(crudo, [40]) == (None, ["respuesta sin JSON válido"])


# ---------------------------------------------------------------------------
# unir y el prompt
# ---------------------------------------------------------------------------

def test_unir_acumula_en_orden_y_limpia_espacios():
    assert unir(["cartulina  verde", " la verde pastel ", "", "  "]) == \
        f"cartulina verde{SEPARADOR}la verde pastel"


def test_los_ejemplos_son_coherentes():
    for _, prods, encajan in EJEMPLOS:
        assert set(encajan) <= set(range(1, len(prods) + 1))
        assert all("GLOBO" in p["nombre"] or "SERPENTINA" in p["nombre"] for p in prods)


def test_mensajes_mandan_ids_locales_y_no_producto_id():
    ms = mensajes("cuaderno", _c(36, 37))
    assert ms[0]["role"] == "system" and len(ms) == 2 * len(EJEMPLOS) + 2
    ultimo = json.loads(ms[-1]["content"])
    assert ultimo == {"pedido": "cuaderno", "productos": [
        {"id": 1, "nombre": "PRODUCTO 36"}, {"id": 2, "nombre": "PRODUCTO 37"}]}


# ---------------------------------------------------------------------------
# filtrar, con pedir_json falso
# ---------------------------------------------------------------------------

class PedirFalso:
    def __init__(self, crudo):
        self.crudo, self.llamadas = crudo, []

    def __call__(self, msgs, esquema, nombre, modelo, dir_crudo, firma, **kw):
        self.llamadas.append({"firma": firma, "modelo": modelo, "kw": kw})
        return {"crudo": self.crudo, "latencia_s": 0.4, "cache": False}


@pytest.fixture
def falso(monkeypatch):
    f = PedirFalso('{"encajan": [2]}')
    monkeypatch.setattr(mod, "pedir_json", f)
    return f


def test_filtrar_devuelve_producto_id(falso):
    r = filtrar("cuaderno", _c(36, 37, 38))
    assert r["encajan"] == [37]
    assert r["latencia_s"] == 0.4 and r["cache"] is False and r["avisos"] == []


def test_filtrar_sin_candidatos_no_llama(falso):
    assert filtrar("cuaderno", [])["encajan"] == []
    assert falso.llamadas == []


def test_filtrar_sin_respuesta(falso, monkeypatch):
    monkeypatch.setattr(mod, "pedir_json", lambda *a, **k: {"crudo": None, "error": "429 x"})
    r = filtrar("cuaderno", _c(36))
    assert r["encajan"] is None
    assert r["avisos"][0] == "429 x"


def test_la_clave_del_cache_no_depende_del_producto_id(falso):
    a = _c(36, 37)
    b = [{**c, "producto_id": c["producto_id"] + 50} for c in a]   # mismos nombres
    filtrar("cuaderno", a)
    filtrar("cuaderno", b)
    filtrar("cuaderno rojo", a)
    f1, f2, f3 = (x["firma"] for x in falso.llamadas)
    assert f1 == f2 and f1 != f3
    assert f1[:2] == [mod.SISTEMA, EJEMPLOS]


# ---------------------------------------------------------------------------
# scripts/filtrar.py, lo puro
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("n,esperado", [(0, "0"), (1, "1"), (2, "2–4"), (4, "2–4"),
                                         (5, "5+"), (10, "5+")])
def test_tramo(n, esperado):
    assert tramo(n) == esperado


def test_destino():
    assert destino(5, [5]) == "solo"
    assert destino(5, [4, 5]) == "lista"
    assert destino(5, [1, 2, 3, 4, 5]) == "5+"
    assert destino(5, [4]) == "perdido"
    assert destino(5, []) == "perdido"
    assert destino(5, None) == "perdido"


def test_asociar_al_primer_pedido_que_lo_trae():
    pedidos = [{"top": _c(1, 2)}, {"top": _c(3, 45)}, {"top": _c(45)}]
    assert asociar(45, pedidos) == 1
    assert asociar(99, pedidos) is None
