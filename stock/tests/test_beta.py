"""Tests de β (etapa 5.4) que corren sin red, sin key y sin base.

Todas las dependencias de `Beta` son falsas: un catálogo de juguete, una
búsqueda por la primera palabra, un filtro por palabras clave, facetas desde una
tabla y el stock desde un dict. Lo que se prueba es la decisión del código, no
los modelos (eso se midió en 5.1 a 5.3). Además: `uso` y `completar_uso` en
`pedir_json`, con un cliente falso, y `beta` en `simular.py`.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.base import llm
from app.conversacion.beta import (MAX_LISTA, Beta, redactar_lista_de_opciones, redactar_no_tenemos,
                                   redactar_pregunta_por_faceta, redactar_respuesta_con_disponibilidad)
from app.conversacion.filtrar import SEPARADOR
from app.conversacion.simulacion import validar_respuesta
from scripts.simular import SISTEMAS, controles, elegir, nombre_sistema, preguntas

CATALOGO = {
    1: "CARTULINA VERDE OSCURO", 2: "CARTULINA VERDE PASTEL",
    3: "CUADERNO ROJO A4", 4: "CUADERNO AZUL A4", 5: "CUADERNO VERDE A4",
    6: "CUADERNO ROJO A5", 7: "CUADERNO AZUL A5", 8: "CUADERNO VERDE A5",
    9: "BIROME NEGRA", 10: "GOMA DE BORRAR", 11: "BIROME AZUL",
}
ATRIBUTOS = {3: ("rojo", "a4"), 4: ("azul", "a4"), 5: ("verde", "a4"),
             6: ("rojo", "a5"), 7: ("azul", "a5"), 8: ("verde", "a5")}
STOP = {"la", "el", "los", "las", "una", "uno", "un", "de", "que", "sea", "y"}
USO = {"entrada": 100, "salida": 5}


def _llamada(**kw):
    return {"avisos": [], "latencia_s": 0.5, "cache": False, "uso": dict(USO), **kw}


def _palabras(texto):
    return [w for w in texto.lower().replace(",", " ").split() if w not in STOP]


def buscar(pedido, k):
    """La primera palabra del texto; si no aparece en ningún nombre, la goma (la
    vectorial siempre trae algo)."""
    primera = _palabras(pedido["texto"].split(SEPARADOR)[0])[0]
    ids = [i for i, n in CATALOGO.items() if primera in n.lower()] or [10]
    return [{"producto_id": i, "nombre": CATALOGO[i], "score": 1.0} for i in ids][:k]


def filtrar(texto, candidatos, **kw):
    """Quedan los que tienen todas las palabras del primer texto, y las de los
    siguientes que aparezcan en algún candidato (las demás se ignoran, como
    "nomás")."""
    primero, *resto = texto.split(SEPARADOR)
    nombres = {c["producto_id"]: c["nombre"].lower() for c in candidatos}
    claves = _palabras(primero) + [w for t in resto for w in _palabras(t)
                                   if any(w in n for n in nombres.values())]
    return _llamada(encajan=[i for i, n in nombres.items() if all(w in n for w in claves)])


def facetas(productos, **kw):
    ids = [p["producto_id"] for p in productos]
    return _llamada(facetas=[
        {"nombre": "color", "valores": {i: ATRIBUTOS.get(i, (None, None))[0] for i in ids}},
        {"nombre": "medida", "valores": {i: ATRIBUTOS.get(i, (None, None))[1] for i in ids}}])


class Interpretar:
    """Responde según el mensaje, de un guion; anota con qué abiertos lo llamaron.
    `tipos` da el tipo de cada parte por su texto (sin tipos, todas en None)."""

    def __init__(self, guion: dict, tipos: dict | None = None):
        self.guion, self.tipos, self.llamadas = guion, tipos or {}, []

    def __call__(self, mensaje, abiertos=None, **kw):
        self.llamadas.append({"mensaje": mensaje, "abiertos": abiertos})
        r = self.guion[mensaje]
        if abiertos:
            return _llamada(partes=None if r is None else [
                {"pedido": i, "texto": t, "tipo": self.tipos.get(t), "marca": None, "color": None}
                for i, t in r])
        return _llamada(pedidos=None if r is None else [
            {"texto": t, "tipo": self.tipos.get(t), "marca": None, "color": None} for t in r])


def _beta(guion, stock=None, tipos=None, **kw):
    stock = stock if stock is not None else {}
    deps = {"interpretar_": Interpretar(guion, tipos), "buscar_": buscar, "filtrar_": filtrar,
            "facetas_": facetas,
            "stock_": lambda ids: {i: stock.get(i, 10.0) for i in ids},
            "productos_": lambda ids: {i: {"producto_id": i, "nombre": CATALOGO[i]}
                                       for i in ids}}
    deps.update(kw)
    return Beta(**deps)


def _turno(b, mensaje):
    r = b([{"rol": "cliente", "texto": mensaje}])
    assert validar_respuesta(r) == []
    return r


def _acc(r):
    return [(a["pedido"], a["accion"]) for a in r["acciones"]]


# ---------------------------------------------------------------------------
# la acción según la cantidad
# ---------------------------------------------------------------------------

def test_cero_es_no_tenemos_y_termina():
    b = _beta({"auriculares": ["auriculares"]})
    r = _turno(b, "auriculares")
    assert _acc(r) == [(0, "no_tenemos")] and r["termina"]
    assert r["texto"] == "No tenemos auriculares."


def test_uno_es_responder_con_stock():
    r = _turno(_beta({"goma": ["goma"]}, stock={10: 3.0}), "goma")
    a = r["acciones"][0]
    assert (a["accion"], a["producto_id"], a["disponible"], a["stock"]) == \
        ("responder", 10, True, 3.0)
    assert r["texto"] == "Tengo GOMA DE BORRAR, disponible." and r["termina"]


def test_agotado_sale_del_stock():
    r = _turno(_beta({"goma": ["goma"]}, stock={10: 0.0}), "goma")
    assert r["acciones"][0]["disponible"] is False
    assert r["texto"] == "Tengo GOMA DE BORRAR, pero está agotado en este momento."


def test_de_dos_a_cuatro_se_lista():
    r = _turno(_beta({"cartulina verde": ["cartulina verde"]}), "cartulina verde")
    a = r["acciones"][0]
    assert a["accion"] == "listar" and a["opciones"] == [1, 2] and not r["termina"]
    assert r["texto"] == redactar_lista_de_opciones(["CARTULINA VERDE OSCURO", "CARTULINA VERDE PASTEL"])


def test_cinco_o_mas_pregunta_la_faceta_que_mas_separa():
    r = _turno(_beta({"cuaderno": ["cuaderno"]}), "cuaderno")
    a = r["acciones"][0]
    # color deja 2 de 6 en promedio; medida, 3
    assert (a["accion"], a["faceta"], a["valores"]) == ("preguntar", "color",
                                                        ["rojo", "azul", "verde"])
    assert [c["producto_id"] for c in a["candidatos"]] == [3, 4, 5, 6, 7, 8]
    assert r["texto"] == "¿Qué color buscás? Tengo rojo, azul, verde."


# ---------------------------------------------------------------------------
# entre turnos
# ---------------------------------------------------------------------------

def test_la_respuesta_filtra_los_guardados_sin_buscar_de_nuevo():
    b = _beta({"cartulina verde": ["cartulina verde"], "la pastel": [(0, "la pastel")]})
    _turno(b, "cartulina verde")
    r = _turno(b, "la pastel")
    assert b.interpretar_.llamadas[1]["abiertos"][0]["texto"] == "cartulina verde"
    assert b.interpretar_.llamadas[1]["abiertos"][0]["le_dijiste"].startswith("Tengo estas")
    assert r["busquedas"] == []
    assert (r["acciones"][0]["accion"], r["acciones"][0]["producto_id"]) == ("responder", 2)
    assert r["acciones"][0]["texto"] == f"cartulina verde{SEPARADOR}la pastel"


def test_si_no_queda_ninguno_busca_de_nuevo():
    b = _beta({"cartulina verde": ["cartulina verde"], "x": [(0, "oscuro pastel")]})
    _turno(b, "cartulina verde")
    r = _turno(b, "x")
    # ninguna cartulina es oscuro y pastel a la vez: se busca de nuevo con el texto
    # acumulado, que trae las mismas, y tampoco encaja ninguna
    assert len(r["busquedas"]) == 1
    assert any("búsqueda nueva" in a for a in r["avisos"])
    assert _acc(r) == [(0, "no_tenemos")]


def test_pregunta_que_no_achica_faceta_siguiente_y_despues_lista():
    b = _beta({"cuaderno": ["cuaderno"], "nomás": [(0, "nomás")], "ni idea": [(0, "ni idea")]})
    r1 = _turno(b, "cuaderno")
    r2 = _turno(b, "nomás")
    r3 = _turno(b, "ni idea")
    assert r1["acciones"][0]["faceta"] == "color"
    assert r2["acciones"][0]["faceta"] == "medida"
    assert r3["acciones"][0]["accion"] == "listar"
    assert r3["acciones"][0]["opciones"] == [3, 4, 5, 6][:MAX_LISTA]
    assert any("ninguna faceta nueva" in a for a in r3["avisos"])
    conv = {"turnos": [{"rol": "sistema", "detalle": {"acciones": r["acciones"]}}
                       for r in (r1, r2, r3)]}
    assert preguntas(conv) == (2, 2)   # las dos dejaron los mismos 6


def test_la_respuesta_a_la_pregunta_achica():
    b = _beta({"cuaderno": ["cuaderno"], "rojo": [(0, "rojo")], "a5": [(0, "a5")]})
    _turno(b, "cuaderno")
    r2 = _turno(b, "rojo")
    assert r2["acciones"][0]["accion"] == "listar" and r2["acciones"][0]["opciones"] == [3, 6]
    r3 = _turno(b, "a5")
    assert r3["acciones"][0]["producto_id"] == 6 and r3["termina"]


# ---------------------------------------------------------------------------
# varios pedidos
# ---------------------------------------------------------------------------

def test_una_pregunta_por_mensaje_y_lo_resuelto_va_junto():
    b = _beta({"m1": ["cartulina verde", "birome", "goma"]})
    r = _turno(b, "m1")
    # goma: 1 → responde; cartulina (2) y birome (2) necesitan lista: va sólo la cartulina
    assert _acc(r) == [(0, "listar"), (2, "responder")]
    assert b.pedidos[1].esperando_turno and not b.pedidos[1].le_dijiste


def test_el_que_espera_recibe_su_accion_aunque_no_lo_nombren():
    b = _beta({"m1": ["cartulina verde", "birome"], "la pastel": [(0, "la pastel")]})
    _turno(b, "m1")
    r = _turno(b, "la pastel")
    assert _acc(r) == [(0, "responder"), (1, "listar")]
    assert r["acciones"][1]["opciones"] == [9, 11]
    assert not r["termina"]


def test_el_que_cambio_y_espera_no_se_pierde():
    b = _beta({"m1": ["cartulina verde", "cuaderno"],
               "m2": [(0, "cartulina"), (1, "cuaderno")],
               "m3": [(0, "la pastel")]})
    _turno(b, "m1")                  # lista cartulinas; cuaderno espera
    _turno(b, "m2")                  # nada achica: lista cartulinas otra vez; cuaderno espera
    assert b.pedidos[1].esperando_turno
    r = _turno(b, "m3")
    assert _acc(r) == [(0, "responder"), (1, "preguntar")]


def test_los_ids_de_pedido_son_estables():
    b = _beta({"m1": ["goma", "cartulina verde"], "la oscuro": [(0, "la oscuro")]})
    r1 = _turno(b, "m1")
    assert _acc(r1) == [(0, "responder"), (1, "listar")]
    r2 = _turno(b, "la oscuro")
    # el único abierto es el pedido 1; interpretar lo ve como 0 de los abiertos
    assert [a["texto"] for a in b.interpretar_.llamadas[1]["abiertos"]] == ["cartulina verde"]
    assert _acc(r2) == [(1, "responder")] and r2["acciones"][0]["producto_id"] == 1
    assert r2["termina"]


def test_parte_nueva_a_mitad_de_conversacion():
    b = _beta({"cartulina verde": ["cartulina verde"],
               "m2": [(0, "la pastel"), (None, "goma")]})
    _turno(b, "cartulina verde")
    r = _turno(b, "m2")
    assert _acc(r) == [(0, "responder"), (1, "responder")]
    assert [a["producto_id"] for a in r["acciones"]] == [2, 10]


# ---------------------------------------------------------------------------
# bordes
# ---------------------------------------------------------------------------

def test_interpretar_sin_respuesta_sin_abiertos_usa_el_mensaje():
    b = _beta({"goma de borrar": None})
    r = _turno(b, "goma de borrar")
    assert r["acciones"][0]["producto_id"] == 10
    assert any("el mensaje entero" in a for a in r["avisos"])


def test_interpretar_sin_respuesta_con_abiertos_va_a_lo_pendiente():
    b = _beta({"m1": ["cartulina verde", "birome"], "la pastel": None})
    _turno(b, "m1")
    r = _turno(b, "la pastel")
    assert r["acciones"][0]["pedido"] == 0 and r["acciones"][0]["producto_id"] == 2


def test_filtrar_sin_respuesta_se_queda_con_lo_que_tenia():
    def filtrar_roto(texto, candidatos, **kw):
        return _llamada(encajan=None, avisos=["429 x"])
    r = _turno(_beta({"cartulina verde": ["cartulina verde"]}, filtrar_=filtrar_roto),
               "cartulina verde")
    assert r["acciones"][0]["opciones"] == [1, 2]
    assert any("filtrar sin respuesta" in a for a in r["avisos"])
    assert "filtrar: 429 x" in r["avisos"]


def test_facetas_sin_respuesta_lista_los_primeros():
    r = _turno(_beta({"cuaderno": ["cuaderno"]},
                     facetas_=lambda prods, **kw: _llamada(facetas=None)), "cuaderno")
    assert r["acciones"][0]["accion"] == "listar"
    assert r["acciones"][0]["opciones"] == [3, 4, 5, 6]


def test_nada_nuevo_repite_lo_pendiente():
    b = _beta({"cartulina verde": ["cartulina verde"], "gracias": []})
    r1 = _turno(b, "cartulina verde")
    r2 = _turno(b, "gracias")
    assert r2["texto"] == r1["texto"] and _acc(r2) == [(0, "listar")]
    assert r2["llamadas_llm"] == 1   # sólo interpretar


def test_mensaje_sin_productos_al_principio():
    r = _turno(_beta({"hola": []}), "hola")
    assert r["acciones"] == [] and not r["termina"]


# ---------------------------------------------------------------------------
# controles, llamadas, tokens y estado
# ---------------------------------------------------------------------------

def test_ningun_id_fuera_de_las_busquedas():
    b = _beta({"m1": ["cartulina verde", "goma"], "la pastel": [(0, "la pastel")]})
    convs = []
    for m in ("m1", "la pastel"):
        r = _turno(b, m)
        convs.append({"rol": "sistema", "detalle": {"acciones": r["acciones"]}})
        for a in r["acciones"]:
            ids = [a.get("producto_id"), *(a.get("opciones") or [])]
            assert {i for i in ids if i is not None} <= b.ids_devueltos_por_busquedas
    assert controles({"turnos": convs}) == (0, 0)


def test_llamadas_uso_y_estado():
    b = _beta({"cuaderno": ["cuaderno"]})
    r = _turno(b, "cuaderno")
    assert r["estado"]["llamadas"] == {"interpretar": 1, "filtrar": 1, "facetas": 1}
    assert r["llamadas_llm"] == 3 and r["latencia_s"] == 1.5
    assert r["uso"] == {"entrada": 300, "salida": 15, "sin_uso": 0}
    p = r["estado"]["pedidos"][0]
    assert p["candidatos"] == [3, 4, 5, 6, 7, 8] and p["preguntadas"] == ["color"]
    assert p["le_dijiste"] == r["texto"] and not p["cerrado"]


def test_las_llamadas_sin_uso_se_cuentan():
    def sin_uso(texto, candidatos, **kw):
        return {**filtrar(texto, candidatos), "uso": None}
    r = _turno(_beta({"goma": ["goma"]}, filtrar_=sin_uso), "goma")
    assert r["uso"] == {"entrada": 100, "salida": 5, "sin_uso": 1}


def test_pasa_modelo_y_completar_uso():
    vistos = []

    def filtrar_espia(texto, candidatos, **kw):
        vistos.append(kw)
        return filtrar(texto, candidatos)
    _turno(_beta({"goma": ["goma"]}, filtrar_=filtrar_espia, modelo="groq:x"), "goma")
    assert vistos == [{"modelo": "groq:x", "completar_uso": True}]


def test_plantillas():
    assert redactar_respuesta_con_disponibilidad("39 | MOLDE ROSA.", True) == "Tengo MOLDE ROSA, disponible."
    assert redactar_no_tenemos("auriculares") == "No tenemos auriculares."
    assert redactar_lista_de_opciones(["A.", "B"]) == "Tengo estas opciones:\n1. A\n2. B\n¿Cuál querés?"
    assert redactar_pregunta_por_faceta("color", ["rojo", "azul"]) == "¿Qué color buscás? Tengo rojo, azul."
    assert redactar_lista_de_opciones(["A.", "B"], "cartulina") == \
        "Tengo estas opciones de cartulina:\n1. A\n2. B\n¿Cuál querés?"
    assert redactar_pregunta_por_faceta("color", ["rojo", "azul"], "cuaderno") == \
        "¿Qué color de cuaderno buscás? Tengo rojo, azul."


# ---------------------------------------------------------------------------
# la pregunta y la lista nombran el pedido (22/10/2026, después de beta-3)
# ---------------------------------------------------------------------------

def test_la_pregunta_nombra_el_pedido_despues_de_una_respuesta():
    b = _beta({"m1": ["goma", "cuaderno"]}, tipos={"goma": "goma", "cuaderno": "cuaderno"})
    r = _turno(b, "m1")
    assert _acc(r) == [(0, "responder"), (1, "preguntar")]
    assert r["texto"] == ("Tengo GOMA DE BORRAR, disponible.\n"
                          "¿Qué color de cuaderno buscás? Tengo rojo, azul, verde.")


def test_el_que_esperaba_recibe_su_pregunta_con_el_tipo():
    b = _beta({"m1": ["cartulina verde", "cuaderno"], "la pastel": [(0, "la pastel")]},
              tipos={"cartulina verde": "cartulina", "cuaderno": "cuaderno"})
    r1 = _turno(b, "m1")
    assert _acc(r1) == [(0, "listar")]
    assert r1["texto"].startswith("Tengo estas opciones de cartulina:\n")
    r2 = _turno(b, "la pastel")
    assert _acc(r2) == [(0, "responder"), (1, "preguntar")]
    assert r2["texto"] == ("Tengo CARTULINA VERDE PASTEL, disponible.\n"
                           "¿Qué color de cuaderno buscás? Tengo rojo, azul, verde.")


# ---------------------------------------------------------------------------
# pedir_json: uso y completar_uso
# ---------------------------------------------------------------------------

class ClienteFalso:
    def __init__(self):
        self.llamadas = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def with_options(self, **kw):
        return self

    def create(self, **kw):
        self.llamadas += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=f'{{"n": {self.llamadas}}}'))],
            usage=SimpleNamespace(prompt_tokens=50, completion_tokens=7))


@pytest.fixture
def cliente(monkeypatch):
    c = ClienteFalso()
    monkeypatch.setattr(llm, "_cliente", lambda nombre: c)
    return c


def _pedir(tmp_path, **kw):
    return llm.pedir_json([], {"type": "object"}, "x", "modelo-x", tmp_path, ["f"], **kw)


def test_pedir_json_guarda_el_uso(tmp_path, cliente):
    s = _pedir(tmp_path)
    assert s["uso"] == {"entrada": 50, "salida": 7} and not s["cache"]
    assert _pedir(tmp_path)["uso"] == {"entrada": 50, "salida": 7}
    assert cliente.llamadas == 1


def _viejo(tmp_path):
    ruta = llm._ruta(tmp_path, ["f"], "modelo-x")
    ruta.write_text(json.dumps({"modelo": "modelo-x", "crudo": '{"n": 0}', "latencia_s": 9.0}),
                    encoding="utf-8")
    return ruta


def test_completar_uso_repite_solo_para_medir(tmp_path, cliente):
    ruta = _viejo(tmp_path)
    s = _pedir(tmp_path, completar_uso=True)
    assert s["crudo"] == '{"n": 0}' and s["latencia_s"] == 9.0 and s["cache"]
    assert s["uso"] == {"entrada": 50, "salida": 7}
    assert json.loads(ruta.read_text(encoding="utf-8"))["uso"] == {"entrada": 50, "salida": 7}
    _pedir(tmp_path, completar_uso=True)
    assert cliente.llamadas == 1


def test_sin_completar_uso_no_llama(tmp_path, cliente):
    _viejo(tmp_path)
    s = _pedir(tmp_path)
    assert s["crudo"] == '{"n": 0}' and "uso" not in s and cliente.llamadas == 0


# ---------------------------------------------------------------------------
# simular.py
# ---------------------------------------------------------------------------

def test_beta_en_simular():
    from app.conversacion.beta import MODELO_BETA
    uno, otro = SISTEMAS["beta"](None), SISTEMAS["beta"](None)
    assert isinstance(uno, Beta) and uno is not otro
    assert SISTEMAS["beta"]("groq:otro").modelo == "groq:otro"
    assert nombre_sistema("beta", None) == f"beta:{MODELO_BETA}"


def test_informe_solo():
    casos = [{"id": "a", "mitad": True}, {"id": "b"}, {"id": "c", "mitad": True}]
    convs = [{"caso": "a"}, {"caso": "b"}, {"caso": "c"}]
    assert elegir(convs, casos, solo={"b"}) == [{"caso": "b"}]
    assert elegir(convs, casos) == [{"caso": "a"}, {"caso": "c"}]
    assert elegir(convs, casos, todos=True) == convs
