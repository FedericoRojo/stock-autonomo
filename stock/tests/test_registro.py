"""Tests de la etapa 3.2: el registro de conversaciones y `preparar_etapa3`.

Los de `registro.py` van contra la base y no dejan rastro: cada test aplica el
DDL de la etapa 3 adentro de su propia transacción (en Postgres el DDL también
se deshace) y termina con rollback. Así corren igual antes y después de
`python -m scripts.preparar_etapa3`. Se saltean si no hay base.

Los de `preparar_etapa3` no necesitan base: miran que el DDL salga de
`schema.sql` y que los agotados salgan de los casos.
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg.rows import dict_row

from app.base.entorno import DATABASE_URL
from app.conversacion.registro import abrir, anotar, cerrar, leer
from scripts.preparar_etapa3 import FIN, INICIO, agotados, ddl_etapa3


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


# ---------------------------------------------------------------------------
# registro
# ---------------------------------------------------------------------------

def test_una_conversacion_entera_se_lee_en_orden(cx):
    objetivos = [{"producto_id": 55, "agotado": True, "descripcion": None}]
    cid = abrir("piso", corrida="test", caso="c03-b", objetivos=objetivos, cx=cx)
    assert anotar(cid, "cliente", "hola, necesito cartulina verde", cx=cx) == 1
    detalle = [{"pedido": 0, "accion": "responder", "producto_id": 52, "disponible": True}]
    assert anotar(cid, "sistema", "Tengo la verde oscuro", detalle=detalle,
                  llamadas_llm=1, latencia_s=17.9, cx=cx) == 2
    assert anotar(cid, "cliente", "no, la pastel", detalle={"por_objetivo": ["rechaza"]},
                  cx=cx) == 3
    cerrar(cid, cx=cx)

    conv = leer(cid, cx=cx)
    assert conv["sistema"] == "piso" and conv["caso"] == "c03-b"
    assert conv["objetivos"] == objetivos
    assert conv["cerrada"] is not None
    assert [t["n"] for t in conv["turnos"]] == [1, 2, 3]
    assert [t["rol"] for t in conv["turnos"]] == ["cliente", "sistema", "cliente"]
    assert conv["turnos"][1]["detalle"] == detalle
    assert conv["turnos"][1]["llamadas_llm"] == 1
    assert conv["turnos"][0]["detalle"] is None


def test_los_turnos_se_numeran_por_conversacion(cx):
    a = abrir("piso", cx=cx)
    b = abrir("piso", cx=cx)
    anotar(a, "cliente", "uno", cx=cx)
    anotar(a, "sistema", "dos", cx=cx)
    assert anotar(b, "cliente", "otra", cx=cx) == 1


def test_cerrar_dos_veces_deja_la_primera(cx):
    cid = abrir("piso", cx=cx)
    cerrar(cid, cx=cx)
    primera = leer(cid, cx=cx)["cerrada"]
    cerrar(cid, cx=cx)
    assert leer(cid, cx=cx)["cerrada"] == primera


def test_leer_una_que_no_existe(cx):
    assert leer(-1, cx=cx) is None


def test_rol_y_origen_invalidos():
    with pytest.raises(ValueError):
        anotar(1, "dueño", "x")
    with pytest.raises(ValueError):
        abrir("piso", origen="whatsapp")


# ---------------------------------------------------------------------------
# preparar_etapa3
# ---------------------------------------------------------------------------

def test_ddl_sale_de_schema_y_es_idempotente():
    ddl = ddl_etapa3()
    assert "CREATE TABLE IF NOT EXISTS conversacion" in ddl
    assert "CREATE TABLE IF NOT EXISTS turno" in ddl
    assert "CREATE INDEX IF NOT EXISTS conversacion_corrida" in ddl
    assert "CREATE TABLE producto" not in ddl
    assert ddl_etapa3(ddl + f"\n{FIN}").count("IF NOT EXISTS IF NOT EXISTS") == 0


def test_ddl_sin_marcas_falla():
    with pytest.raises(ValueError):
        ddl_etapa3("CREATE TABLE x (id int);")
    with pytest.raises(ValueError):
        ddl_etapa3(f"{INICIO}\n{INICIO}\n{FIN}")


def test_agotados_salen_de_los_casos():
    assert agotados() == [55, 57]
