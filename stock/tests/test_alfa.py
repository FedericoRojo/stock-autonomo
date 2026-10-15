"""Tests de la etapa 4 (α) que corren sin red y sin base.

4.2: el prompt y las herramientas. Que no traigan pistas del catálogo —ninguna
marca ni tipo de producto de los anotados— y que el esquema sea el estricto
que Groq acepta.

4.3: el agente. El bucle de herramientas con un cliente falso que devuelve
llamadas guionadas, una búsqueda y un stock de mentira (productos que no están
en el catálogo: globos), y `pedir_herramientas` con un cliente OpenAI falso.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.base.llm import _ruta
from app.conversacion.alfa import (ACCIONES_ALFA, FORZAR_CONTESTAR, HERRAMIENTAS,
                                   MAX_BUSQUEDAS, MODELO_ALFA, SISTEMA, Alfa,
                                   validar_contestar)
from app.conversacion.simulacion import validar_respuesta
from scripts.catalogo import DIR_IMAGENES


def _texto_del_modelo() -> str:
    """Todo lo que el modelo lee además de la conversación."""
    return SISTEMA + "\n" + json.dumps(HERRAMIENTAS, ensure_ascii=False)


def test_el_prompt_no_trae_marcas_ni_tipos_del_catalogo():
    anotacion = json.loads((DIR_IMAGENES / "anotacion_productos.json").read_text(encoding="utf-8"))
    familias = json.loads((DIR_IMAGENES / "familias_nuevas.json").read_text(encoding="utf-8"))
    pistas = ({a["marca"] for a in anotacion if a["marca"]} | {a["tipo"] for a in anotacion}
              | {f["familia"] for f in familias})
    texto = _texto_del_modelo()
    encontradas = [p for p in pistas
                   if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", texto, re.IGNORECASE)]
    assert encontradas == []


def _objetos(esquema):
    if isinstance(esquema, dict):
        if esquema.get("type") == "object":
            yield esquema
        for v in esquema.values():
            yield from _objetos(v)
    elif isinstance(esquema, list):
        for v in esquema:
            yield from _objetos(v)


def test_herramientas_con_esquema_estricto():
    assert [h["function"]["name"] for h in HERRAMIENTAS] == ["buscar", "contestar"]
    for h in HERRAMIENTAS:
        assert h["function"]["strict"] is True
        for o in _objetos(h["function"]["parameters"]):
            assert o["additionalProperties"] is False
            assert sorted(o["required"]) == sorted(o["properties"])


def test_las_acciones_son_las_del_contrato():
    from app.conversacion.simulacion import ACCIONES
    accion = HERRAMIENTAS[1]["function"]["parameters"]["properties"]["acciones"]["items"]
    assert tuple(accion["properties"]["accion"]["enum"]) == ACCIONES_ALFA == ACCIONES


# ---------------------------------------------------------------------------
# 4.3: validar `contestar`
# ---------------------------------------------------------------------------

def _args(*acciones, texto="ok"):
    return json.dumps({"texto": texto, "acciones": list(acciones)})


def _accion(pedido=0, accion="preguntar", producto_id=None, opciones=(), disponible=None):
    return {"pedido": pedido, "accion": accion, "producto_id": producto_id,
            "opciones": list(opciones), "disponible": disponible}


def test_validar_contestar_normaliza_al_contrato():
    args, errores = validar_contestar(_args(
        _accion(0, "responder", producto_id=52, disponible=True),
        _accion(1, "listar", opciones=[3, 4]), _accion(2, "preguntar"),
        _accion(3, "no_tenemos"), texto="  hola "))
    assert errores == []
    assert args == {"texto": "hola", "acciones": [
        {"pedido": 0, "accion": "responder", "producto_id": 52, "disponible": True},
        {"pedido": 1, "accion": "listar", "opciones": [3, 4]},
        {"pedido": 2, "accion": "preguntar"}, {"pedido": 3, "accion": "no_tenemos"}]}


@pytest.mark.parametrize("crudo", [
    _args(_accion(accion="vender")),
    _args(_accion(accion="responder", disponible=True)),
    _args(_accion(accion="responder", producto_id=52)),
    _args(_accion(accion="listar", opciones=[3])),
    _args(_accion(accion="listar", opciones=[1, 2, 3, 4, 5])),
    _args(_accion(accion="listar", opciones=[3, 3])),
    _args(_accion(pedido=-1)),
    _args(_accion(pedido=True)),
    _args(_accion(), texto="  "),
    json.dumps({"texto": "ok", "acciones": None}),
    "{no es json",
])
def test_validar_contestar_rechaza(crudo):
    args, errores = validar_contestar(crudo)
    assert args is None and errores


# ---------------------------------------------------------------------------
# 4.3: el bucle de herramientas, con un cliente falso
# ---------------------------------------------------------------------------

# consulta → [(id, nombre)]; stock por id
CATALOGO = {"globo rojo": [(1, "Globo rojo N°9"), (2, "Globo rojo metalizado")],
            "inflador": [(7, "39 | Inflador de mano")]}
STOCK = {1: 3.0, 2: 0.0, 7: 1.0}


def _buscar(pedido, k):
    return [{"producto_id": i, "nombre": n, "score": 1 / r}
            for r, (i, n) in enumerate(CATALOGO.get(pedido["texto"], []), 1)][:k]


def _stock(ids):
    return {i: STOCK[i] for i in ids if i in STOCK}


def _llamada(nombre, id_="c", **args):
    return {"id": id_, "nombre": nombre, "argumentos": json.dumps(args)}


def _sobre(*llamadas, content=None, entrada=100, salida=10):
    return {"mensaje": {"content": content, "tool_calls": list(llamadas)},
            "uso": {"entrada": entrada, "salida": salida}, "latencia_s": 0.5,
            "intentos": 1, "cache": False}


def _contestar(*acciones, texto="listo", id_="k"):
    return _llamada("contestar", id_=id_, texto=texto, acciones=list(acciones))


class Guion:
    """Un cliente falso con la firma de `pedir_herramientas`: devuelve los
    sobres en orden y guarda qué recibió en cada llamada."""

    def __init__(self, *sobres):
        self.sobres, self.vistas = list(sobres), []

    def __call__(self, mensajes, herramientas, tool_choice, modelo, dir_crudo, firma,
                 max_tokens=300):
        self.vistas.append({"mensajes": copy.deepcopy(mensajes), "tool_choice": tool_choice,
                            "firma": copy.deepcopy(firma)})
        return self.sobres.pop(0)


def _alfa(guion):
    return Alfa(llamar_=guion, buscar_=_buscar, stock_=_stock, dir_crudo=None)


HISTORIAL = [{"rol": "cliente", "texto": "hola, tenés globos rojos?"}]


def test_buscar_y_despues_contestar():
    guion = Guion(_sobre(_llamada("buscar", id_="b1", pedido=0, consulta="globo rojo")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=1, disponible=True))))
    r = _alfa(guion)(HISTORIAL)
    assert validar_respuesta(r) == []
    assert (r["texto"], r["llamadas_llm"], r["latencia_s"], r["termina"]) == ("listo", 2, 1.0, False)
    assert r["uso"] == {"entrada": 200, "salida": 20} and r["avisos"] == []
    assert r["busquedas"] == [{"pedido": 0, "consulta": "globo rojo", "ids": [1, 2]}]
    assert r["acciones"] == [{"pedido": 0, "accion": "responder", "producto_id": 1,
                              "disponible": True, "stock": 3.0, "disponible_falso": False,
                              "id_inventado": False,
                              "candidatos": [{"producto_id": 1, "score": 1.0},
                                             {"producto_id": 2, "score": 0.5}]}]
    assert [v["tool_choice"] for v in guion.vistas] == ["auto", "auto"]
    segunda = guion.vistas[1]["mensajes"]
    assert [m["role"] for m in segunda] == ["system", "user", "assistant", "tool"]
    assert segunda[2]["tool_calls"][0]["function"]["name"] == "buscar"
    assert segunda[3]["tool_call_id"] == "b1"
    assert json.loads(segunda[3]["content"]) == [
        {"id": 1, "nombre": "Globo rojo N°9", "stock": 3},
        {"id": 2, "nombre": "Globo rojo metalizado", "stock": 0}]


def test_dos_pedidos_con_sus_candidatos():
    guion = Guion(_sobre(_llamada("buscar", id_="b1", pedido=0, consulta="globo rojo"),
                         _llamada("buscar", id_="b2", pedido=1, consulta="inflador")),
                  _sobre(_contestar(_accion(1, "responder", producto_id=7, disponible=True),
                                    _accion(0, "listar", opciones=[1, 2]))))
    r = _alfa(guion)(HISTORIAL)
    responder, listar = r["acciones"]
    assert [c["producto_id"] for c in responder["candidatos"]] == [7]
    assert [c["producto_id"] for c in listar["candidatos"]] == [1, 2]
    assert listar["ids_inventados"] == [] and listar["opciones"] == [1, 2]
    # las dos búsquedas vuelven en dos mensajes `tool`, y el nombre sin el número de catálogo
    tools = [m for m in guion.vistas[1]["mensajes"] if m["role"] == "tool"]
    assert [t["tool_call_id"] for t in tools] == ["b1", "b2"]
    assert json.loads(tools[1]["content"])[0]["nombre"] == "Inflador de mano"


def test_cuatro_busquedas_y_contestar_forzado():
    buscar = [_sobre(_llamada("buscar", id_=f"b{i}", pedido=0, consulta="globo rojo"))
              for i in range(MAX_BUSQUEDAS)]
    guion = Guion(*buscar, _sobre(_contestar(_accion(0, "preguntar"))))
    r = _alfa(guion)(HISTORIAL)
    assert r["llamadas_llm"] == MAX_BUSQUEDAS + 1 and len(r["busquedas"]) == MAX_BUSQUEDAS
    assert [v["tool_choice"] for v in guion.vistas] == ["auto"] * MAX_BUSQUEDAS + [
        FORZAR_CONTESTAR]
    assert r["avisos"] == []


def test_texto_suelto_y_contestar_forzado():
    guion = Guion(_sobre(content="¡Hola! ¿Qué color?"),
                  _sobre(_contestar(_accion(0, "preguntar"), texto="¿Qué color?")))
    r = _alfa(guion)(HISTORIAL)
    assert validar_respuesta(r) == [] and r["texto"] == "¿Qué color?"
    assert [v["tool_choice"] for v in guion.vistas] == ["auto", FORZAR_CONTESTAR]
    assert guion.vistas[1]["mensajes"][-1] == {"role": "assistant",
                                               "content": "¡Hola! ¿Qué color?"}
    assert len(r["avisos"]) == 1


def test_argumentos_invalidos_dos_veces_rompe_el_contrato():
    guion = Guion(_sobre(_contestar(_accion(0, "listar", opciones=[1]), id_="k1")),
                  _sobre(_contestar(_accion(0, "vender"), id_="k2")))
    r = _alfa(guion)(HISTORIAL)
    assert validar_respuesta(r)            # texto vacío: el bucle corta por error_sistema
    assert r["texto"] == "" and r["acciones"] == [] and r["llamadas_llm"] == 2
    assert len(r["avisos"]) == 2
    assert guion.vistas[1]["tool_choice"] == FORZAR_CONTESTAR
    error = guion.vistas[1]["mensajes"][-1]
    assert error["role"] == "tool" and error["tool_call_id"] == "k1"
    assert "listar" in json.loads(error["content"])["error"][0]


def test_herramienta_desconocida_cuenta_como_falla():
    guion = Guion(_sobre(_llamada("vender", id_="v1", pedido=0)),
                  _sobre(_contestar(_accion(0, "no_tenemos"))))
    r = _alfa(guion)(HISTORIAL)
    assert validar_respuesta(r) == [] and r["avisos"] == ["herramienta desconocida: vender"]
    assert guion.vistas[1]["tool_choice"] == FORZAR_CONTESTAR


def test_sin_respuesta_del_modelo_rompe_el_contrato():
    r = _alfa(Guion({"mensaje": None, "error": "400 tool_use_failed"}))(HISTORIAL)
    assert validar_respuesta(r) and "400" in r["avisos"][0]


def test_id_inventado_y_disponible_falso():
    guion = Guion(_sobre(_llamada("buscar", id_="b1", pedido=0, consulta="globo rojo")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=2, disponible=True),
                                    _accion(1, "responder", producto_id=7, disponible=True),
                                    _accion(2, "listar", opciones=[1, 99]))))
    agotado, inventado, lista = _alfa(guion)(HISTORIAL)["acciones"]
    assert (agotado["stock"], agotado["disponible_falso"], agotado["id_inventado"]) == (
        0.0, True, False)
    # 7 existe y tiene stock, pero ninguna búsqueda lo devolvió
    assert (inventado["disponible_falso"], inventado["id_inventado"]) == (False, True)
    assert inventado["candidatos"] == []
    assert lista["ids_inventados"] == [99]


def test_candidatos_del_turno_anterior_y_mensajes_solo_con_texto():
    guion = Guion(_sobre(_llamada("buscar", id_="b1", pedido=0, consulta="globo rojo")),
                  _sobre(_contestar(_accion(0, "listar", opciones=[1, 2]),
                                    texto="¿1. N°9 o 2. metalizado?")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=2, disponible=False),
                                    texto="El metalizado está agotado.")))
    alfa = _alfa(guion)
    primero = alfa(HISTORIAL)
    historial = HISTORIAL + [{"rol": "sistema", "texto": primero["texto"]},
                             {"rol": "cliente", "texto": "el metalizado"}]
    segundo = alfa(historial)
    assert segundo["busquedas"] == [] and segundo["llamadas_llm"] == 1
    accion = segundo["acciones"][0]
    assert [c["producto_id"] for c in accion["candidatos"]] == [1, 2]
    assert (accion["id_inventado"], accion["disponible_falso"]) == (False, False)
    # A1: el modelo ve sólo los textos, no las búsquedas del turno anterior
    assert guion.vistas[2]["mensajes"][1:] == [
        {"role": "user", "content": "hola, tenés globos rojos?"},
        {"role": "assistant", "content": "¿1. N°9 o 2. metalizado?"},
        {"role": "user", "content": "el metalizado"}]


def test_clave_de_cache():
    def firma(historial):
        guion = Guion(_sobre(_contestar(_accion(0, "preguntar"))))
        _alfa(guion)(historial)
        return guion.vistas[0]["firma"]

    otra = [{"rol": "cliente", "texto": "hola, tenés globos azules?"}]
    assert _ruta(Path("x"), firma(HISTORIAL), MODELO_ALFA) == _ruta(
        Path("x"), firma(list(HISTORIAL)), MODELO_ALFA)
    assert _ruta(Path("x"), firma(HISTORIAL), MODELO_ALFA) != _ruta(
        Path("x"), firma(otra), MODELO_ALFA)
    assert firma(HISTORIAL)[:2] == [SISTEMA, HERRAMIENTAS] and "auto" in firma(HISTORIAL)


# ---------------------------------------------------------------------------
# 4.3: pedir_herramientas, con un cliente OpenAI falso
# ---------------------------------------------------------------------------

def test_pedir_herramientas_arma_el_sobre_y_lo_cachea(tmp_path, monkeypatch):
    from app.base import llm

    pedidos = []

    class Completions:
        def create(self, **kw):
            pedidos.append(kw)
            llamada = SimpleNamespace(id="call_1", function=SimpleNamespace(
                name="buscar", arguments='{"pedido": 0, "consulta": "globo"}'))
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=None,
                                                                 tool_calls=[llamada]))],
                usage=SimpleNamespace(prompt_tokens=640, completion_tokens=40))

    class Cliente:
        chat = SimpleNamespace(completions=Completions())

        def with_options(self, **kw):
            return self

    monkeypatch.setattr(llm, "_cliente", lambda nombre: Cliente())
    args = ([{"role": "user", "content": "hola"}], HERRAMIENTAS, "auto", MODELO_ALFA,
            tmp_path, ["firma"])
    sobre = llm.pedir_herramientas(*args)
    assert sobre["cache"] is False and sobre["uso"] == {"entrada": 640, "salida": 40}
    assert sobre["mensaje"] == {"content": None, "tool_calls": [
        {"id": "call_1", "nombre": "buscar", "argumentos": '{"pedido": 0, "consulta": "globo"}'}]}
    assert pedidos[0]["tool_choice"] == "auto" and pedidos[0]["max_tokens"] == 300
    assert pedidos[0]["extra_body"] == {"reasoning_effort": "none"}
    assert pedidos[0]["model"] == "qwen/qwen3.8-27b"
    # la segunda vez sale del caché, sin llamar
    otra = llm.pedir_herramientas(*args)
    assert otra["cache"] is True and otra["mensaje"] == sobre["mensaje"] and len(pedidos) == 1


# ---------------------------------------------------------------------------
# 7.2: el 400 `tool_use_failed` de Groq, con un cliente OpenAI falso
# ---------------------------------------------------------------------------

def _cliente_que_falla(monkeypatch, cuerpo: dict):
    """Un cliente que siempre contesta un 400 con `cuerpo`, como lo deja el
    SDK en `body` (lo de adentro de `{"error": ...}`). Devuelve las llamadas."""
    import httpx
    import openai

    from app.base import llm

    pedidos = []

    class Completions:
        def create(self, **kw):
            pedidos.append(kw)
            respuesta = httpx.Response(400, request=httpx.Request("POST", "http://groq"))
            raise openai.BadRequestError(cuerpo["message"], response=respuesta, body=cuerpo)

    class Cliente:
        chat = SimpleNamespace(completions=Completions())

        def with_options(self, **kw):
            return self

    monkeypatch.setattr(llm, "_cliente", lambda nombre: Cliente())
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return pedidos


def test_tool_use_failed_es_falla_del_modelo_sin_reintentos_y_cacheada(tmp_path, monkeypatch):
    from app.base import llm

    pedidos = _cliente_que_falla(monkeypatch, {
        "message": "Failed to call a function. Please adjust your prompt.",
        "type": "invalid_request_error", "code": "tool_use_failed",
        "failed_generation": "¡Hola! Sí, tenemos la verde pastel."})
    args = ([{"role": "user", "content": "hola"}], HERRAMIENTAS, "required", MODELO_ALFA,
            tmp_path, ["firma"])
    sobre = llm.pedir_herramientas(*args)
    assert len(pedidos) == 1
    assert sobre["mensaje"] is None and sobre["cache"] is False
    assert sobre["falla_modelo"] == "tool_use_failed"
    assert sobre["texto_fallido"] == "¡Hola! Sí, tenemos la verde pastel."
    assert sobre["error"] == "400 tool_use_failed" and sobre["uso"] is None
    # la segunda vez sale del caché, sin llamar
    otra = llm.pedir_herramientas(*args)
    assert otra["cache"] is True and otra["falla_modelo"] == "tool_use_failed"
    assert len(pedidos) == 1


def test_otro_400_sigue_como_antes_sin_falla_del_modelo_ni_cache(tmp_path, monkeypatch):
    from app.base import llm

    pedidos = _cliente_que_falla(monkeypatch, {
        "message": "tool_choice no válido", "type": "invalid_request_error",
        "code": "invalid_value"})
    args = ([{"role": "user", "content": "hola"}], HERRAMIENTAS, "required", MODELO_ALFA,
            tmp_path, ["firma"])
    sobre = llm.pedir_herramientas(*args)
    assert len(pedidos) == 1
    assert sobre["mensaje"] is None and sobre["error"].startswith("400")
    assert "falla_modelo" not in sobre and not list(tmp_path.iterdir())
