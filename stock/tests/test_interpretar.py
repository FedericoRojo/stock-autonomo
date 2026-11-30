"""Tests de `interpretar` (etapas 1.3 y 5.3) que corren sin red, sin key y sin base.

La validación con pedidos abiertos, la clave del caché sin abiertos (la del
piso, que no puede cambiar), el armado de los mensajes y lo puro de
`scripts/asignar.py`. El modelo se mide con `scripts/asignar.py`, no acá.
"""

import json

import pytest

from app.conversacion import interpretar as mod
from app.conversacion.interpretar import (EJEMPLOS, EJEMPLOS_ABIERTOS, SISTEMA,
                                          SISTEMA_ABIERTOS, interpretar, mensajes_abiertos,
                                          validar_abiertos)
from scripts.asignar import RUTA, cargar, cumple, puntuar


class PedirFalso:
    def __init__(self, crudo):
        self.crudo, self.llamadas = crudo, []

    def __call__(self, msgs, esquema, nombre, modelo, dir_crudo, firma, **kw):
        self.llamadas.append({"msgs": msgs, "nombre": nombre, "firma": firma, "kw": kw})
        return {"crudo": self.crudo, "latencia_s": 0.3, "cache": False}


@pytest.fixture
def falso(monkeypatch):
    f = PedirFalso('{"pedidos": [{"texto": "cuaderno", "tipo": null, "marca": null, '
                   '"color": null}]}')
    monkeypatch.setattr(mod, "pedir_json", f)
    return f


def _crudo(*partes):
    return json.dumps({"partes": [
        {"pedido": i, "texto": t, "tipo": None, "marca": None, "color": None, **extra}
        for i, t, *rest in partes for extra in [rest[0] if rest else {}]]})


ABIERTOS = [{"texto": "birome negra", "le_dijiste": "Tengo estas opciones:\n1. A\n2. B"},
            {"texto": "cuaderno", "le_dijiste": None}]


# ---------------------------------------------------------------------------
# sin abiertos: la llamada de siempre
# ---------------------------------------------------------------------------

def test_sin_abiertos_la_firma_es_la_del_piso(falso):
    r = interpretar("hola, un cuaderno")
    assert falso.llamadas[0]["firma"] == [SISTEMA, EJEMPLOS, "hola, un cuaderno"]
    assert falso.llamadas[0]["nombre"] == "pedidos"
    assert r["pedidos"][0]["texto"] == "cuaderno" and "partes" not in r


def test_abiertos_vacio_es_sin_abiertos(falso):
    interpretar("hola, un cuaderno", abiertos=[])
    assert falso.llamadas[0]["firma"] == [SISTEMA, EJEMPLOS, "hola, un cuaderno"]


# ---------------------------------------------------------------------------
# con abiertos
# ---------------------------------------------------------------------------

def test_con_abiertos_otra_firma_y_partes(falso):
    falso.crudo = _crudo((2, "el epica azul"))
    r = interpretar("el epica azul", abiertos=ABIERTOS)
    firma = falso.llamadas[0]["firma"]
    assert firma[:2] == [SISTEMA_ABIERTOS, EJEMPLOS_ABIERTOS] and firma[-1] == "el epica azul"
    assert falso.llamadas[0]["nombre"] == "partes"
    assert r["partes"] == [{"pedido": 1, "texto": "el epica azul", "tipo": None,
                            "marca": None, "color": None}]
    assert "pedidos" not in r


def test_la_firma_cambia_con_lo_que_se_le_dijo(falso):
    falso.crudo = _crudo()
    interpretar("la segunda", abiertos=ABIERTOS)
    interpretar("la segunda", abiertos=[ABIERTOS[0], {**ABIERTOS[1], "le_dijiste": "x"}])
    assert falso.llamadas[0]["firma"] != falso.llamadas[1]["firma"]


def test_mensajes_abiertos_numera_desde_1():
    ms = mensajes_abiertos("la segunda", ABIERTOS)
    assert ms[0] == {"role": "system", "content": SISTEMA_ABIERTOS}
    assert len(ms) == 2 * len(EJEMPLOS_ABIERTOS) + 2
    assert json.loads(ms[-1]["content"]) == {"abiertos": [
        {"pedido": 1, "texto": "birome negra", "le_dijiste": "Tengo estas opciones:\n1. A\n2. B"},
        {"pedido": 2, "texto": "cuaderno", "le_dijiste": None}], "mensaje": "la segunda"}


def test_los_ejemplos_abiertos_son_coherentes():
    for abiertos, _, partes in EJEMPLOS_ABIERTOS:
        for p in partes:
            assert p["pedido"] is None or 1 <= p["pedido"] <= len(abiertos)


def test_sin_respuesta(monkeypatch):
    monkeypatch.setattr(mod, "pedir_json", lambda *a, **k: {"crudo": None, "error": "429 x"})
    r = interpretar("la segunda", abiertos=ABIERTOS)
    assert r["partes"] is None and r["avisos"][0] == "429 x"


# ---------------------------------------------------------------------------
# validar_abiertos
# ---------------------------------------------------------------------------

def test_validar_traduce_a_indices_y_nuevos():
    partes, avisos = validar_abiertos(_crudo((1, " la  consul "), (None, "una regla")), 2)
    assert [(p["pedido"], p["texto"]) for p in partes] == [(0, "la consul"), (None, "una regla")]
    assert avisos == []


@pytest.mark.parametrize("pedido", [0, 3, -1, "1", True])
def test_validar_fuera_de_rango_va_como_nuevo(pedido):
    partes, avisos = validar_abiertos(_crudo((pedido, "la consul")), 2)
    assert partes[0]["pedido"] is None and partes[0]["texto"] == "la consul"
    assert "va como nuevo" in avisos[0]


def test_validar_junta_dos_partes_del_mismo_pedido():
    crudo = _crudo((1, "la de aluminio"), (2, "azul", {"color": "azul"}),
                   (1, "la consul", {"marca": "Consul"}))
    partes, avisos = validar_abiertos(crudo, 2)
    assert [(p["pedido"], p["texto"]) for p in partes] == [
        (0, "la de aluminio / la consul"), (1, "azul")]
    assert partes[0]["marca"] == "Consul" and partes[1]["color"] == "azul"
    assert avisos == ["dos partes al pedido 1: se juntan"]


def test_validar_no_junta_los_nuevos():
    partes, _ = validar_abiertos(_crudo((None, "una regla"), (None, "un compás")), 1)
    assert [p["texto"] for p in partes] == ["una regla", "un compás"]


def test_validar_descarta_parte_sin_texto():
    partes, avisos = validar_abiertos(_crudo((1, "  "), (2, "azul")), 2)
    assert [p["texto"] for p in partes] == ["azul"] and "sin texto" in avisos[0]


def test_validar_lista_vacia():
    assert validar_abiertos('{"partes": []}', 2) == ([], [])


@pytest.mark.parametrize("crudo", [None, "", "nada", '{"partes": 1}', '{"pedidos": []}'])
def test_validar_json_roto(crudo):
    assert validar_abiertos(crudo, 2) == (None, ["respuesta sin JSON válido"])


# ---------------------------------------------------------------------------
# scripts/asignar.py, lo puro
# ---------------------------------------------------------------------------

def _p(pedido, texto):
    return {"pedido": pedido, "texto": texto, "tipo": None, "marca": None, "color": None}


def test_cumple_por_palabras_normalizadas():
    assert cumple("CARTULINA ESCOLAR LUMA VERDE PASTEL. 45 X 63 CM", {"contiene": ["Pastel"]})
    assert not cumple("la verde pastel", {"contiene": ["pastel"], "no_contiene": ["verde"]})
    assert not cumple("el de 1000 hojas", {"contiene": ["100"]})


def test_puntuar_todo_bien():
    p = puntuar([{"pedido": 0, "contiene": ["consul"]}, {"pedido": None, "contiene": ["regla"]}],
                [_p(None, "una regla"), _p(0, "la consul")])
    assert p["bien"] == 2 and p["mensaje_ok"] and p["fallas"] == []


def test_puntuar_respuesta_que_sale_como_nuevo():
    p = puntuar([{"pedido": 0, "contiene": ["pastel"]}], [_p(None, "la verde pastel")])
    assert p["a_nuevo"] == 1 and p["bien"] == 0 and p["inventadas"] == 0
    assert not p["mensaje_ok"]


def test_puntuar_pedido_equivocado_y_de_mas():
    p = puntuar([{"pedido": 0, "contiene": ["azul"]}], [_p(1, "azul"), _p(0, "hola")])
    assert p["bien"] == 0 and p["a_nuevo"] == 0 and p["inventadas"] == 2


def test_puntuar_vacio_esperado():
    assert puntuar([], [])["mensaje_ok"]
    assert not puntuar([], [_p(None, "gracias")])["mensaje_ok"]


def test_puntuar_sin_respuesta():
    p = puntuar([{"pedido": 0, "contiene": ["x"]}], None)
    assert p["bien"] == 0 and not p["mensaje_ok"]


def test_el_archivo_de_asignacion_es_coherente():
    ms = cargar(RUTA)
    assert len({m["id"] for m in ms}) == len(ms)
    assert sum(m["origen"] == "extra" for m in ms) >= 4
    for m in ms:
        assert m["abiertos"] and all("texto" in a and "le_dijiste" in a for a in m["abiertos"])
        for e in m["esperado"]:
            assert e["pedido"] is None or 0 <= e["pedido"] < len(m["abiertos"])
            assert e["contiene"]
