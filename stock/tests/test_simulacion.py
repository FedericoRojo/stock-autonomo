"""Tests de la etapa 3.3: el guion, el bucle y el sistema piso. Sin red.

`resueltos`, el contrato y el piso se prueban sin base, con dependencias
falsas. El bucle escribe en el registro: va contra la base, dentro de una
transacción que termina en rollback, y se saltea si no hay base. Las llamadas
al modelo se miden con `scripts/simular.py`, no acá.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg.rows import dict_row

from app.base.entorno import DATABASE_URL
from app.conversacion import registro
from app.conversacion.simulacion import (bucle, nombre_visible, resueltos, sistema_piso,
                                         validar_respuesta)
from scripts.preparar_etapa3 import ddl_etapa3

# ---------------------------------------------------------------------------
# puras
# ---------------------------------------------------------------------------


def _resp(pid, disponible=True):
    return {"accion": "responder", "producto_id": pid, "disponible": disponible}


def test_resueltos_por_producto_respondido():
    objetivos = [{"producto_id": 55}, {"producto_id": 30}]
    assert resueltos(objetivos, []) == [False, False]
    assert resueltos(objetivos, [_resp(52)]) == [False, False]
    assert resueltos(objetivos, [_resp(52), _resp(55, disponible=False)]) == [True, False]
    assert resueltos(objetivos, [{"accion": "listar", "opciones": [55, 52]}]) == [False, False]


def test_resueltos_inexistente_con_no_tenemos():
    objetivos = [{"producto_id": None}]
    assert resueltos(objetivos, [_resp(61)]) == [False]
    assert resueltos(objetivos, [{"accion": "no_tenemos"}]) == [True]


def test_resueltos_no_tenemos_no_resuelve_un_producto_que_existe():
    assert resueltos([{"producto_id": 57}], [{"accion": "no_tenemos"}]) == [False]


def test_validar_respuesta_del_sistema():
    assert validar_respuesta({"texto": "Tengo X", "acciones": [{"pedido": 0, **_resp(1)}]}) == []
    assert validar_respuesta({"texto": "", "acciones": []})
    assert validar_respuesta({"texto": "x", "acciones": [{"accion": "vender"}]})
    assert validar_respuesta({"texto": "x", "acciones": [{"accion": "responder",
                                                          "producto_id": 1}]})
    assert validar_respuesta({"texto": "x", "acciones": [{"accion": "listar"}]})
    assert validar_respuesta(None)


def test_nombre_visible():
    assert nombre_visible("39 | Molde Silicona - Flor Margarita (3 unidades)") == \
        "Molde Silicona - Flor Margarita (3 unidades)"
    assert nombre_visible("ADHESIVO UHU UNIVERSAL X 20 ML.") == "ADHESIVO UHU UNIVERSAL X 20 ML"


# ---------------------------------------------------------------------------
# sistema piso, con interpretar / buscar / stock falsos
# ---------------------------------------------------------------------------

def _piso(pedidos, candidatos, stock):
    return sistema_piso(
        [{"rol": "cliente", "texto": "hola, necesito cartulina verde y una birome"}],
        interpretar_=lambda m: {"pedidos": pedidos, "latencia_s": 16.7, "avisos": []},
        buscar_=lambda p, k: candidatos[p["texto"]],
        stock_=lambda ids: {i: stock[i] for i in ids})


def _c(pid, nombre, score=0.03):
    return {"producto_id": pid, "nombre": nombre, "score": score}


def test_piso_responde_el_primero_con_disponibilidad():
    r = _piso([{"texto": "cartulina verde", "tipo": "cartulina", "marca": None, "color": "verde"},
               {"texto": "birome", "tipo": None, "marca": None, "color": None}],
              {"cartulina verde": [_c(52, "CARTULINA VERDE OSCURO."), _c(55, "CARTULINA PASTEL")],
               "birome": [_c(30, "BOLIGRAFO BIC")]},
              {52: 10, 30: 0})
    assert validar_respuesta(r) == []
    assert r["texto"].splitlines() == [
        "Tengo CARTULINA VERDE OSCURO, disponible.",
        "Tengo BOLIGRAFO BIC, pero está agotado en este momento."]
    a0, a1 = r["acciones"]
    assert (a0["accion"], a0["producto_id"], a0["disponible"]) == ("responder", 52, True)
    assert [c["producto_id"] for c in a0["candidatos"]] == [52, 55]
    assert a0["slots"] == {"tipo": "cartulina", "marca": None, "color": "verde"}
    assert (a1["producto_id"], a1["disponible"], a1["stock"]) == (30, False, 0)
    assert r["termina"] is True and r["llamadas_llm"] == 1 and r["latencia_s"] == 16.7


def test_piso_sin_pedidos_busca_el_mensaje_entero():
    mensaje = "hola, necesito cartulina verde y una birome"
    r = _piso(None, {mensaje: [_c(52, "CARTULINA")]}, {52: 10})
    assert r["acciones"][0]["texto"] == mensaje


def test_piso_sin_candidatos_dice_que_no_lo_encontro():
    r = _piso([{"texto": "auriculares"}], {"auriculares": []}, {})
    assert r["acciones"][0]["accion"] == "no_tenemos"
    assert validar_respuesta(r) == []


# ---------------------------------------------------------------------------
# bucle, contra la base y con rollback
# ---------------------------------------------------------------------------

@pytest.fixture
def cx():
    if not DATABASE_URL:
        pytest.skip("sin DATABASE_URL")
    try:
        con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.OperationalError as e:
        pytest.skip(f"sin base: {e}")
    try:
        con.execute(ddl_etapa3())
        yield con
    finally:
        con.rollback()
        con.close()


CASO = {"id": "test", "mensajes": ["hola, necesito cartulina verde", "la verde pastel"],
        "objetivos": [{"producto_id": 55, "agotado": True, "descripcion": None}]}


def _guionado(*respuestas):
    """Un sistema falso que contesta en orden; repite la última si se acaban.
    Guarda los historiales que vio."""
    vistos = []

    def sistema(historial):
        vistos.append(historial)
        return respuestas[min(len(vistos), len(respuestas)) - 1]
    sistema.vistos = vistos
    return sistema


PREGUNTA = {"texto": "¿De qué verde?", "acciones": [{"pedido": 0, "accion": "preguntar"}],
            "llamadas_llm": 1, "latencia_s": 2.0}


def _responde(pid, termina=False, disponible=False):
    return {"texto": f"Tengo {pid}", "acciones": [{"pedido": 0, **_resp(pid, disponible)}],
            "llamadas_llm": 1, "latencia_s": 2.0, "termina": termina}


def test_bucle_resuelve_en_el_segundo_turno_y_anota_todo(cx):
    sistema = _guionado(PREGUNTA, _responde(55))
    r = bucle(CASO, sistema, nombre_sistema="falso", corrida="test", cx=cx)
    assert (r["motivo"], r["turnos_sistema"], r["resueltos"]) == ("resuelto", 2, [True])
    assert (r["llamadas_llm"], r["latencia_s"]) == (2, 4.0)
    assert sistema.vistos[1][-1] == {"rol": "cliente", "texto": "la verde pastel"}
    conv = registro.leer(r["conversacion_id"], cx=cx)
    assert [t["rol"] for t in conv["turnos"]] == ["cliente", "sistema", "cliente", "sistema"]
    assert [t["detalle"].get("guion") for t in conv["turnos"] if t["rol"] == "cliente"] == [0, 1]
    assert conv["turnos"][3]["detalle"]["acciones"][0]["producto_id"] == 55
    assert conv["cerrada"] is not None and conv["caso"] == "test"


def test_bucle_sin_guion_si_el_sistema_no_acierta(cx):
    r = bucle(CASO, _guionado(_responde(52)), nombre_sistema="falso", cx=cx)
    assert (r["motivo"], r["turnos_sistema"], r["resueltos"]) == ("sin_guion", 2, [False])


def test_bucle_termino_sistema(cx):
    r = bucle(CASO, _guionado(_responde(52, termina=True)), nombre_sistema="falso", cx=cx)
    assert (r["motivo"], r["turnos_sistema"]) == ("termino_sistema", 1)


def test_bucle_max_turnos(cx):
    caso = {**CASO, "mensajes": [f"mensaje {i}" for i in range(10)]}
    r = bucle(caso, _guionado(PREGUNTA), nombre_sistema="falso", max_turnos=3, cx=cx)
    assert (r["motivo"], r["turnos_sistema"]) == ("max_turnos", 3)


def test_bucle_varios_objetivos_resuelto_solo_con_todos(cx):
    caso = {**CASO, "mensajes": ["birome y juego de mesa", "la bic", "uno de cartas"],
            "objetivos": [{"producto_id": 30, "agotado": False, "descripcion": None},
                          {"producto_id": None, "agotado": False,
                           "descripcion": "un juego de mesa"}]}
    no_hay = {"texto": "No tenemos juegos", "acciones": [{"pedido": 1, "accion": "no_tenemos"}]}
    r = bucle(caso, _guionado(_responde(30), no_hay), nombre_sistema="falso", cx=cx)
    assert (r["motivo"], r["turnos_sistema"], r["resueltos"]) == ("resuelto", 2, [True, True])


def test_bucle_guarda_busquedas_uso_y_avisos(cx):
    extra = {"busquedas": [{"pedido": 0, "consulta": "cartulina", "ids": [55]}],
             "uso": {"entrada": 900, "salida": 60}, "avisos": ["texto sin llamar a contestar"]}
    roto = {"texto": "", "acciones": [], **extra}
    r = bucle(CASO, _guionado({**_responde(52), **extra}, roto), nombre_sistema="falso", cx=cx)
    assert r["motivo"] == "error_sistema"
    turnos = registro.leer(r["conversacion_id"], cx=cx)["turnos"]
    for t in (turnos[1], turnos[3]):
        assert {k: t["detalle"][k] for k in extra} == extra
    assert turnos[3]["detalle"]["errores"]


def test_bucle_sistema_que_rompe_el_contrato(cx):
    r = bucle(CASO, lambda h: {"texto": "x", "acciones": [{"accion": "vender"}]},
              nombre_sistema="falso", cx=cx)
    assert (r["motivo"], r["turnos_sistema"]) == ("error_sistema", 0)
    turnos = registro.leer(r["conversacion_id"], cx=cx)["turnos"]
    assert turnos[-1]["detalle"]["errores"]
