"""Tests de la etapa 7 (α2) que corren sin red y sin base.

7.3: el prompt (el de α con 4 cambios), las herramientas, la salida de
`buscar` en líneas, el historial A2 entre turnos, la compactación de los
pedidos cerrados, `required` y `tool_use_failed`. Con el mismo cliente falso,
la misma búsqueda y el mismo stock de mentira que `test_alfa.py` (globos).
"""

from __future__ import annotations

import json
import re
from functools import reduce
from pathlib import Path

from app.base.llm import _ruta
from app.conversacion.alfa import (FORZAR_CONTESTAR, HERRAMIENTAS, MAX_BUSQUEDAS, MODELO_ALFA,
                                   SISTEMA)
from app.conversacion.alfa2 import (CAMBIOS_SISTEMA, ENVIADO, HERRAMIENTAS_ALFA2, SISTEMA_ALFA2,
                                    Alfa2, lineas)
from app.conversacion.simulacion import validar_respuesta
from scripts.catalogo import DIR_IMAGENES
from tests.test_alfa import Guion, _accion, _buscar, _contestar, _llamada, _objetos, _sobre, _stock

HISTORIAL = [{"rol": "cliente", "texto": "hola, tenés globos rojos e inflador?"}]


def _alfa2(guion):
    return Alfa2(llamar_=guion, buscar_=_buscar, stock_=_stock, dir_crudo=None)


def _buscar_(id_, pedido, consulta):
    return _llamada("buscar", id_=id_, pedido=pedido, consulta=consulta)


def _ids_de_llamadas(mensajes):
    return [c["id"] for m in mensajes for c in m.get("tool_calls") or []]


def _ids_de_resultados(mensajes):
    return [m["tool_call_id"] for m in mensajes if m["role"] == "tool"]


# ---------------------------------------------------------------------------
# el prompt y las herramientas
# ---------------------------------------------------------------------------

def test_el_prompt_es_el_de_alfa_con_sus_4_cambios():
    # el 2 y el 3 del plan van en un solo reemplazo, después de las herramientas
    assert len(CAMBIOS_SISTEMA) == 3
    for viejo, nuevo in CAMBIOS_SISTEMA:
        assert SISTEMA.count(viejo) == 1 and SISTEMA_ALFA2.count(nuevo) == 1
    # deshaciendo los cambios vuelve a ser el de α, palabra por palabra
    assert reduce(lambda t, c: t.replace(c[1], c[0]), CAMBIOS_SISTEMA, SISTEMA_ALFA2) == SISTEMA
    for frase in ("uno por línea: id | nombre | stock",
                  "Respondé siempre llamando a una herramienta",
                  "sus búsquedas se borran", "si dice AGOTADO"):
        assert frase in SISTEMA_ALFA2


def test_el_prompt_no_trae_marcas_ni_tipos_del_catalogo():
    anotacion = json.loads((DIR_IMAGENES / "anotacion_productos.json").read_text(encoding="utf-8"))
    familias = json.loads((DIR_IMAGENES / "familias_nuevas.json").read_text(encoding="utf-8"))
    pistas = ({a["marca"] for a in anotacion if a["marca"]} | {a["tipo"] for a in anotacion}
              | {f["familia"] for f in familias})
    texto = SISTEMA_ALFA2 + "\n" + json.dumps(HERRAMIENTAS_ALFA2, ensure_ascii=False)
    assert [p for p in pistas
            if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", texto, re.IGNORECASE)] == []


def test_herramientas_iguales_a_alfa_salvo_la_descripcion_de_buscar():
    for h in HERRAMIENTAS_ALFA2:
        assert h["function"]["strict"] is True
        for o in _objetos(h["function"]["parameters"]):
            assert o["additionalProperties"] is False
            assert sorted(o["required"]) == sorted(o["properties"])
    buscar, contestar = HERRAMIENTAS_ALFA2
    assert "id | nombre | stock" in buscar["function"]["description"]
    assert "AGOTADO" in buscar["function"]["description"]
    assert buscar["function"]["parameters"] == HERRAMIENTAS[0]["function"]["parameters"]
    assert contestar == HERRAMIENTAS[1]
    assert "id | nombre" not in HERRAMIENTAS[0]["function"]["description"]   # α no cambió


# ---------------------------------------------------------------------------
# la salida de `buscar`
# ---------------------------------------------------------------------------

def test_buscar_devuelve_lineas_con_agotado_y_nombre_visible():
    guion = Guion(_sobre(_buscar_("b1", 0, "globo rojo"), _buscar_("b2", 1, "inflador")),
                  _sobre(_contestar(_accion(0, "preguntar"))))
    _alfa2(guion)(HISTORIAL)
    tools = [m for m in guion.vistas[1]["mensajes"] if m["role"] == "tool"]
    assert tools[0]["content"] == "1 | Globo rojo N°9 | 3\n2 | Globo rojo metalizado | AGOTADO"
    assert tools[1]["content"] == "7 | Inflador de mano | 1"   # sin el "39 | " de catálogo


def test_lineas_sin_resultados_y_stock_con_decimales():
    assert lineas([]) == "sin resultados"
    assert lineas([{"id": 3, "nombre": "Cinta", "stock": 2.5}]) == "3 | Cinta | 2.5"


# ---------------------------------------------------------------------------
# el historial A2
# ---------------------------------------------------------------------------

def test_el_historial_sigue_entre_turnos_y_el_cliente_entra_una_vez():
    guion = Guion(_sobre(_buscar_("b1", 0, "globo rojo")),
                  _sobre(_contestar(_accion(0, "listar", opciones=[1, 2]), id_="k1",
                                    texto="¿1. N°9 o 2. metalizado?")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=1, disponible=True),
                                    id_="k2", texto="El N°9 está disponible.")))
    alfa2 = _alfa2(guion)
    primero = alfa2(HISTORIAL)
    historial = HISTORIAL + [{"rol": "sistema", "texto": primero["texto"]},
                                    {"rol": "cliente", "texto": "el N°9"}]
    segundo = alfa2(historial)
    assert validar_respuesta(segundo) == [] and segundo["busquedas"] == []
    vistos = guion.vistas[2]["mensajes"]
    assert [m["role"] for m in vistos] == ["system", "user", "assistant", "tool",
                                           "assistant", "tool", "user"]
    assert vistos[0]["content"] == SISTEMA_ALFA2
    assert [m["content"] for m in vistos if m["role"] == "user"] == [
        "hola, tenés globos rojos e inflador?", "el N°9"]
    # el texto del sistema no entra como mensaje aparte: ya está en el `contestar`
    assert all(m["content"] != primero["texto"] for m in vistos)
    assert vistos[3]["content"].startswith("1 | Globo rojo N°9")
    assert vistos[5] == {"role": "tool", "tool_call_id": "k1", "content": ENVIADO}
    assert alfa2.n_historial == 3


def test_contestar_valido_lleva_su_resultado_y_lo_que_sigue_no_se_ejecuta():
    guion = Guion(_sobre(_contestar(_accion(0, "preguntar"), id_="k1"),
                         _buscar_("b9", 0, "globo rojo")))
    alfa2 = _alfa2(guion)
    r = alfa2(HISTORIAL)
    assert validar_respuesta(r) == [] and r["busquedas"] == []
    assert r["avisos"] == ["buscar después de contestar: no se ejecutó"]
    # cada llamada tiene su resultado: la transcripción sigue válida
    assert _ids_de_llamadas(alfa2.mensajes) == _ids_de_resultados(alfa2.mensajes) == ["k1", "b9"]
    assert json.loads(alfa2.mensajes[-1]["content"]) == {"error": "el turno ya terminó"}


# ---------------------------------------------------------------------------
# `required` y el tope de búsquedas
# ---------------------------------------------------------------------------

def test_required_por_defecto_y_contestar_forzado_despues_de_4_busquedas():
    buscar = [_sobre(_buscar_(f"b{i}", 0, "globo rojo")) for i in range(MAX_BUSQUEDAS)]
    guion = Guion(*buscar, _sobre(_contestar(_accion(0, "preguntar"))))
    r = _alfa2(guion)(HISTORIAL)
    assert r["llamadas_llm"] == MAX_BUSQUEDAS + 1 and r["avisos"] == []
    assert [v["tool_choice"] for v in guion.vistas] == ["required"] * MAX_BUSQUEDAS + [
        FORZAR_CONTESTAR]


# ---------------------------------------------------------------------------
# la compactación
# ---------------------------------------------------------------------------

def _dos_pedidos(*acciones):
    """Un turno: busca el pedido 0 y el 1 en un mismo mensaje y contesta."""
    guion = Guion(_sobre(_buscar_("b0", 0, "globo rojo"), _buscar_("b1", 1, "inflador")),
                  _sobre(_contestar(*acciones, id_="k1")))
    alfa2 = _alfa2(guion)
    return alfa2, alfa2(HISTORIAL)


def test_responder_borra_las_busquedas_de_su_pedido_y_deja_las_del_otro():
    alfa2, r = _dos_pedidos(_accion(0, "responder", producto_id=1, disponible=True),
                            _accion(1, "preguntar"))
    assert r["estado"] == {"compactados": [{"pedido": 0, "busquedas": 1}]}
    assert "compactados" not in json.dumps(r["avisos"])
    # del mensaje con dos búsquedas se pierde sólo la del 0
    assert _ids_de_llamadas(alfa2.mensajes) == _ids_de_resultados(alfa2.mensajes) == ["b1", "k1"]
    assert alfa2.pedido_de == {"b1": 1}
    # el cliente y el `contestar` quedan
    assert [m["role"] for m in alfa2.mensajes] == ["system", "user", "assistant", "tool",
                                                   "assistant", "tool"]


def test_no_tenemos_borra_y_un_mensaje_sin_llamadas_desaparece():
    guion = Guion(_sobre(_buscar_("b0", 0, "globo rojo")),
                  _sobre(_contestar(_accion(0, "no_tenemos"), id_="k1")))
    alfa2 = _alfa2(guion)
    r = alfa2(HISTORIAL)
    assert r["estado"] == {"compactados": [{"pedido": 0, "busquedas": 1}]}
    assert [m["role"] for m in alfa2.mensajes] == ["system", "user", "assistant", "tool"]
    assert _ids_de_llamadas(alfa2.mensajes) == ["k1"]


def test_listar_y_preguntar_no_borran():
    alfa2, r = _dos_pedidos(_accion(0, "listar", opciones=[1, 2]), _accion(1, "preguntar"))
    assert "estado" not in r
    assert _ids_de_llamadas(alfa2.mensajes) == ["b0", "b1", "k1"]


def test_compacta_las_busquedas_de_turnos_anteriores_del_mismo_pedido():
    guion = Guion(_sobre(_buscar_("b0", 0, "globo rojo")),
                  _sobre(_contestar(_accion(0, "listar", opciones=[1, 2]), id_="k1")),
                  _sobre(_buscar_("b0bis", 0, "globo rojo")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=1, disponible=True),
                                    id_="k2")))
    alfa2 = _alfa2(guion)
    alfa2(HISTORIAL)
    r = alfa2(HISTORIAL + [{"rol": "sistema", "texto": "listo"},
                                  {"rol": "cliente", "texto": "el N°9"}])
    assert r["estado"] == {"compactados": [{"pedido": 0, "busquedas": 2}]}
    assert _ids_de_llamadas(alfa2.mensajes) == _ids_de_resultados(alfa2.mensajes) == ["k1", "k2"]


def test_id_de_una_busqueda_compactada_no_cuenta_como_inventado():
    guion = Guion(_sobre(_buscar_("b0", 0, "globo rojo")),
                  _sobre(_contestar(_accion(0, "responder", producto_id=1, disponible=True),
                                    id_="k1")),
                  _sobre(_contestar(_accion(1, "responder", producto_id=2, disponible=False),
                                    id_="k2")))
    alfa2 = _alfa2(guion)
    alfa2(HISTORIAL)
    r = alfa2(HISTORIAL + [{"rol": "sistema", "texto": "listo"},
                                  {"rol": "cliente", "texto": "y el metalizado?"}])
    accion = r["acciones"][0]
    assert (accion["id_inventado"], accion["disponible_falso"]) == (False, False)


# ---------------------------------------------------------------------------
# `tool_use_failed` y las fallas
# ---------------------------------------------------------------------------

FALLA = {"mensaje": None, "falla_modelo": "tool_use_failed",
         "texto_fallido": "¡Hola! Sí, tenemos globos.", "error": "400 tool_use_failed",
         "uso": None, "latencia_s": 0.3, "cache": False}


def test_tool_use_failed_avisa_y_fuerza_contestar():
    guion = Guion(FALLA, _sobre(_contestar(_accion(0, "preguntar"))))
    r = _alfa2(guion)(HISTORIAL)
    assert validar_respuesta(r) == [] and r["llamadas_llm"] == 2 and r["latencia_s"] == 0.8
    assert r["avisos"] == ["tool_use_failed: ¡Hola! Sí, tenemos globos."]
    assert [v["tool_choice"] for v in guion.vistas] == ["required", FORZAR_CONTESTAR]
    # el texto fallido no entra en la transcripción
    assert len(guion.vistas[1]["mensajes"]) == 2


def test_la_segunda_falla_corta_el_turno_y_no_es_del_proveedor():
    from app.conversacion.alfa import AVISO_SIN_RESPUESTA
    r = _alfa2(Guion(FALLA, FALLA))(HISTORIAL)
    assert validar_respuesta(r) and r["texto"] == "" and len(r["avisos"]) == 2
    assert not any(a.startswith(AVISO_SIN_RESPUESTA) for a in r["avisos"])


def test_sin_respuesta_del_proveedor_sigue_como_en_alfa():
    from app.conversacion.alfa import AVISO_SIN_RESPUESTA
    r = _alfa2(Guion({"mensaje": None, "error": "429 sin resolver"}))(HISTORIAL)
    assert validar_respuesta(r) and r["avisos"][0].startswith(AVISO_SIN_RESPUESTA)


# ---------------------------------------------------------------------------
# la clave del caché
# ---------------------------------------------------------------------------

def test_clave_de_cache():
    def firma(historial):
        guion = Guion(_sobre(_contestar(_accion(0, "preguntar"))))
        _alfa2(guion)(historial)
        return guion.vistas[0]["firma"]

    otra = [{"rol": "cliente", "texto": "hola, tenés globos azules?"}]
    assert firma(HISTORIAL)[:2] == [SISTEMA_ALFA2, HERRAMIENTAS_ALFA2]
    assert "required" in firma(HISTORIAL)
    assert _ruta(Path("x"), firma(HISTORIAL), MODELO_ALFA) == _ruta(
        Path("x"), firma(list(HISTORIAL)), MODELO_ALFA)
    assert _ruta(Path("x"), firma(HISTORIAL), MODELO_ALFA) != _ruta(
        Path("x"), firma(otra), MODELO_ALFA)
    assert Alfa2().dir_crudo.parts[-2:] == ("alfa2", "crudo")
