"""Tests de la etapa 6.3: `simular.py --ver --origen chat` y su resumen.

El resumen, los argumentos y la impresión van sin base, con conversaciones
armadas a mano en la forma de `registro.leer()`. La selección de los chats va
contra la base, dentro de una transacción que termina en rollback, y se
saltea si no hay base (como los tests del registro).
"""

from __future__ import annotations

import contextlib
from datetime import datetime

import psycopg
import pytest
from psycopg.rows import dict_row

from app.base.entorno import DATABASE_URL
from app.conversacion import registro
from scripts import simular
from scripts.preparar_etapa3 import ddl_etapa3
from scripts.simular import _leer_chats, main, resumen_chats


def _respuesta(acciones, total, llamadas=2, uso=(900, 40), avisos=()):
    return {"rol": "sistema", "texto": "…", "llamadas_llm": llamadas, "latencia_s": 1.0,
            "detalle": {"acciones": acciones, "termina": False, "latencia_total_s": total,
                        "uso": {"entrada": uso[0], "salida": uso[1], "sin_uso": 0},
                        "avisos": list(avisos)}}


def _chat(cid, *respuestas):
    turnos = []
    for r in respuestas:
        turnos += [{"rol": "cliente", "texto": "hola", "llamadas_llm": 0, "latencia_s": None,
                    "detalle": None}, r]
    return {"id": cid, "sistema": "beta:groq:qwen/qwen3.8-27b", "caso": None, "corrida": None,
            "objetivos": None, "creada": datetime(2026, 10, 8, 15, 32), "turnos": turnos}


LISTA = {"pedido": 0, "accion": "listar", "opciones": [55, 56],
         "candidatos": [{"producto_id": 55}, {"producto_id": 56}]}
RESPONDE = {"pedido": 0, "accion": "responder", "producto_id": 56, "disponible": True,
            "stock": 10, "candidatos": [{"producto_id": 56}]}
ROTO = {"rol": "sistema", "texto": "x", "llamadas_llm": 0, "latencia_s": None,
        "detalle": {"errores": ["acción inválida"], "latencia_total_s": 0.3}}


# ---------------------------------------------------------------------------
# el resumen
# ---------------------------------------------------------------------------

def test_resumen_de_los_chats():
    convs = [_chat(1, _respuesta([LISTA], 2.1), _respuesta([RESPONDE], 1.3)),
             _chat(2, _respuesta([RESPONDE], 6.8, llamadas=3, uso=(1500, 30),
                                 avisos=["filtrar: algo"]))]
    r = resumen_chats(convs)
    assert (r["conversaciones"], r["respuestas"]) == (2, 3)
    assert (r["latencia_mediana"], r["latencia_maxima"]) == (2.1, 6.8)
    assert r["llamadas"] == 3.5                                    # (2 + 2 + 3) / 2
    assert (r["tokens_entrada"], r["tokens_salida"]) == (1650, 55)  # (1800 + 1500) / 2, (80 + 30) / 2
    assert (r["ids_inventados"], r["disponibles_falsos"]) == (0, 0)
    assert (r["errores_contrato"], r["avisos"]) == (0, 1)


def test_resumen_cuenta_controles_y_errores_sin_su_latencia():
    inventado = {**RESPONDE, "id_inventado": True, "disponible_falso": True}
    r = resumen_chats([_chat(1, _respuesta([inventado], 1.0), ROTO)])
    assert (r["ids_inventados"], r["disponibles_falsos"], r["errores_contrato"]) == (1, 1, 1)
    assert (r["respuestas"], r["latencia_maxima"]) == (1, 1.0)   # el turno roto no cuenta


def test_resumen_sin_conversaciones():
    r = resumen_chats([])
    assert (r["respuestas"], r["latencia_mediana"], r["llamadas"]) == (0, None, None)


# ---------------------------------------------------------------------------
# los argumentos
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [
    ["--ver"],                                          # sin corrida ni origen
    ["--informe"],
    ["--ver", "--origen", "chat", "--corrida", "beta-3"],
    ["--informe", "--origen", "chat"],
    ["--ver", "--corrida", "beta-3", "--desde", "2026-10-08"],
])
def test_argumentos_invalidos(argv):
    with pytest.raises(SystemExit) as e:
        main(argv)
    assert e.value.code == 2


# ---------------------------------------------------------------------------
# la impresión, sin base
# ---------------------------------------------------------------------------

def test_ver_chat_sin_objetivos_imprime_turnos_y_resumen(monkeypatch, capsys):
    convs = [_chat(845, _respuesta([LISTA], 2.1), _respuesta([RESPONDE], 1.3))]
    vistos = {}

    def leer(cx, desde):
        vistos["desde"] = desde
        return convs

    monkeypatch.setattr(simular, "conexion", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(simular, "_leer_chats", leer)
    monkeypatch.setattr(simular, "_nombres", lambda cx, ids: {55: "VERDE OSCURO",
                                                              56: "VERDE PASTEL"})
    assert main(["--ver", "--origen", "chat", "--desde", "2026-10-08"]) == 0
    salida = capsys.readouterr().out
    assert vistos["desde"] == "2026-10-08"
    assert "=== chat · conversación 845 · beta:groq:qwen/qwen3.8-27b · 08/10 15:32" in salida
    assert "objetivo" not in salida
    assert "56 VERDE PASTEL" in salida
    assert "2.1 s en total" in salida
    assert "mediana 1.7 s, máximo 2.1 s" in salida


def test_ver_chat_vacio(monkeypatch, capsys):
    monkeypatch.setattr(simular, "conexion", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(simular, "_leer_chats", lambda cx, desde: [])
    assert main(["--ver", "--origen", "chat"]) == 1
    assert "no hay conversaciones del chat" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# la selección, contra la base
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


def test_leer_chats_solo_los_del_chat_y_desde(cx):
    chat = registro.abrir("beta:test", origen="chat", cx=cx)
    simulada = registro.abrir("beta:test", corrida="test-ver-chat", caso="c01", objetivos=[],
                              cx=cx)
    ids = [c["id"] for c in _leer_chats(cx)]
    assert chat in ids and simulada not in ids
    assert ids == sorted(ids)
    assert chat not in [c["id"] for c in _leer_chats(cx, "2999-01-01")]
