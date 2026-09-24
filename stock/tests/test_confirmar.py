"""Tests de `app/confirmar.py`. Contra la base, sin dejar rastro.

Cada test abre su propia conexión, se la pasa a `confirmar(..., cx=cx)` y al
final hace **rollback**. Es exactamente para lo que existe `db.transaccion`:
con `cx` prestada, nada de adentro commitea, así que el test ve todo lo que se
escribió —renglones, alias, stock, log— y después desaparece. El catálogo
sembrado queda como estaba.

El único que no usa `cx` es `test_todo_o_nada`: para probar que una
confirmación que falla a mitad no deja nada, `confirmar()` tiene que ser el
dueño de la transacción. Falla antes de commitear, así que tampoco deja rastro.

Se saltean si no hay base o el catálogo está vacío (`scripts.catalogo`).
"""

from __future__ import annotations

import psycopg
import pytest
from psycopg.rows import dict_row

from app.confirmar import ConfirmacionInvalida, YaConfirmada, confirmar
from app.entorno import DATABASE_URL


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def cx():
    if not DATABASE_URL:
        pytest.skip("sin DATABASE_URL")
    try:
        con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.OperationalError as e:
        pytest.skip(f"sin base: {e}")
    if not con.execute("SELECT 1 FROM producto LIMIT 1").fetchone():
        con.close()
        pytest.skip("catálogo vacío: `python -m scripts.catalogo`")
    try:
        yield con
    finally:
        con.rollback()
        con.close()


@pytest.fixture
def proveedor(cx) -> int:
    return cx.execute("SELECT id FROM proveedor ORDER BY id LIMIT 1").fetchone()["id"]


def _producto(cx, nombre: str) -> dict:
    fila = cx.execute("SELECT id, nombre, stock FROM producto WHERE nombre = %s",
                      (nombre,)).fetchone()
    assert fila is not None, f"el catálogo no tiene {nombre!r}"
    return fila


def _item(descripcion, codigo=None, cantidad=1.0, **extra):
    return {"codigo": codigo, "descripcion": descripcion, "cantidad": cantidad,
            **extra}


def _busquedas(cx, id_subida):
    return cx.execute(
        "SELECT * FROM busqueda WHERE id_subida = %s ORDER BY fila",
        (id_subida,)).fetchall()


# ---------------------------------------------------------------------------
# el camino feliz: nuevo, existente, descartado
# ---------------------------------------------------------------------------

def test_nuevo_existente_y_descartado(cx, proveedor):
    adhesivo = _producto(cx, "ADHESIVO VINILICO STA X 250 GRS.")
    leidos = [
        _item("PRODUCTO DE PRUEBA X 7 UN", codigo="T-1", cantidad=3),
        _item("ADHESIVO VINILICO STA X 250 GRS.", codigo="T-2", cantidad=2),
        _item("FLETE", cantidad=1),
    ]
    renglones = [
        {"fila": 0, "item": leidos[0], "nuevo": {"nombre": "PRODUCTO DE PRUEBA X 7 UN"}},
        {"fila": 1, "item": leidos[1], "producto_id": adhesivo["id"]},
        {"fila": 2, "item": leidos[2], "descartar": True},
    ]

    r = confirmar("t-feliz", proveedor, leidos, renglones, cx=cx)

    assert r == {"id": "t-feliz", "renglones": 3, "nuevos": 1, "descartados": 1,
                 "via_alias": 0, "en_top_k": 1}

    # renglon_factura: los tres, con lo confirmado, y el descartado sin producto
    filas = cx.execute("SELECT fila, descripcion, cantidad, producto_id, confirmado "
                       "FROM renglon_factura WHERE id_subida = 't-feliz' ORDER BY fila"
                       ).fetchall()
    assert [f["fila"] for f in filas] == [0, 1, 2]
    assert filas[1]["producto_id"] == adhesivo["id"]
    assert filas[2]["producto_id"] is None and filas[2]["descripcion"] == "FLETE"
    assert all(f["confirmado"] is not None for f in filas)

    # producto: el nuevo existe con su stock, el existente sumó
    nuevo = _producto(cx, "PRODUCTO DE PRUEBA X 7 UN")
    assert nuevo["stock"] == 3
    assert _producto(cx, adhesivo["nombre"])["stock"] == adhesivo["stock"] + 2

    # alias: uno por renglón con producto y código
    alias = {a["codigo"]: a for a in cx.execute(
        "SELECT codigo, producto_id, campo, origen FROM alias "
        "WHERE proveedor_id = %s AND codigo IN ('T-1', 'T-2')", (proveedor,)).fetchall()}
    assert alias["T-1"]["producto_id"] == nuevo["id"]
    assert alias["T-2"]["producto_id"] == adhesivo["id"]
    assert {a["origen"] for a in alias.values()} == {"confirmacion"}

    # busqueda: una por renglón; el existente estaba primero
    log = _busquedas(cx, "t-feliz")
    assert [b["fila"] for b in log] == [0, 1, 2]
    assert log[1]["elegido"] == adhesivo["id"] and log[1]["rank_elegido"] == 1
    assert log[1]["candidatos"][0]["producto_id"] == adhesivo["id"]
    assert log[0]["rank_elegido"] is None            # nuevo: no estaba en la lista
    assert log[2]["elegido"] is None                 # descartado
    assert log[2]["consulta"] == "FLETE"


# ---------------------------------------------------------------------------
# lo que hace que el log se escriba al confirmar y no al buscar
# ---------------------------------------------------------------------------

def test_el_renglon_2_ve_lo_que_creo_el_1(cx, proveedor):
    a, b = "CINTA DE PRUEBA QQ 20 MM LISO O", "CINTA DE PRUEBA QQ 20 MM LISO B"
    leidos = [_item(a, codigo="Q-1"), _item(b, codigo="Q-2")]
    renglones = [{"fila": 0, "item": leidos[0], "nuevo": {"nombre": a}},
                 {"fila": 1, "item": leidos[1], "nuevo": {"nombre": b}}]

    confirmar("t-secuencia", proveedor, leidos, renglones, cx=cx)

    log = _busquedas(cx, "t-secuencia")
    # Para el 1 no había nada parecido en el catálogo...
    assert all(c["nombre"] != a for c in log[0]["candidatos"])
    # ...y para el 2, el 1 —recién creado, sin commitear— ya es el primero.
    assert log[1]["candidatos"][0]["nombre"] == a
    assert log[1]["rank_elegido"] is None     # y la respuesta correcta era "nuevo"


# ---------------------------------------------------------------------------
# el alias aprende, corta la cascada, y el usuario tiene la última palabra
# ---------------------------------------------------------------------------

def test_el_alias_aprende_y_la_segunda_vez_corta(cx, proveedor):
    nombre = "ARTICULO DE PRUEBA ZZ X 3"
    leidos = [_item(nombre, codigo="Z-9", cantidad=1)]
    confirmar("t-alias-1", proveedor, leidos,
              [{"fila": 0, "item": leidos[0], "nuevo": {"nombre": nombre}}], cx=cx)
    pid = _producto(cx, nombre)["id"]

    # Segunda factura, mismo código, descripción leída distinta: no importa.
    leidos2 = [_item("ARTIC. PRUEBA ZZ", codigo="Z-9", cantidad=5)]
    r = confirmar("t-alias-2", proveedor, leidos2,
                  [{"fila": 0, "item": leidos2[0], "producto_id": pid}], cx=cx)

    assert r["via_alias"] == 1 and r["en_top_k"] == 1
    log = _busquedas(cx, "t-alias-2")[0]
    assert log["via_alias"] and log["candidatos"] == [{
        "producto_id": pid, "nombre": nombre, "trgm": None, "fts": None,
        "jaccard_num": None, "score": None, "via": ["alias"], "rank": 1}]
    assert _producto(cx, nombre)["stock"] == 6


def test_elegir_otro_producto_reasigna_el_alias(cx, proveedor):
    a = cx.execute("SELECT codigo, producto_id FROM alias WHERE proveedor_id = %s "
                   "ORDER BY codigo LIMIT 1", (proveedor,)).fetchone()
    otro = cx.execute("SELECT id FROM producto WHERE id <> %s ORDER BY id LIMIT 1",
                      (a["producto_id"],)).fetchone()["id"]
    leidos = [_item("lo que sea", codigo=a["codigo"])]

    r = confirmar("t-reasignar", proveedor, leidos,
                  [{"fila": 0, "item": leidos[0], "producto_id": otro}], cx=cx)

    assert r["via_alias"] == 1 and r["en_top_k"] == 0   # el alias propuso otra cosa
    ahora = cx.execute("SELECT producto_id, origen FROM alias WHERE proveedor_id = %s "
                       "AND codigo = %s", (proveedor, a["codigo"])).fetchone()
    assert ahora["producto_id"] == otro and ahora["origen"] == "confirmacion"


# ---------------------------------------------------------------------------
# un código, un producto: la factura que trae el mismo artículo dos veces
# ---------------------------------------------------------------------------

def test_dos_filas_del_mismo_codigo_son_un_solo_producto(cx, proveedor):
    """El caso de `factura10`: el emisor cargó el mismo artículo en dos renglones.

    Los dos renglones se guardan tal cual —es lo que decía el papel— pero son un
    solo producto, con el stock sumado y un solo alias. Sin esto quedan dos
    entidades con el mismo nombre, el stock partido entre las dos, y el alias
    apuntando a una sola.
    """
    nombre = "SACAPUNTA DE PRUEBA DUP (573)"
    leidos = [_item(nombre, codigo="DUP-1", cantidad=4),
              _item("OTRA COSA DE PRUEBA", codigo="DUP-2", cantidad=1),
              _item(nombre, codigo="DUP-1", cantidad=2)]
    renglones = [{"fila": 0, "item": leidos[0], "nuevo": {"nombre": nombre}},
                 {"fila": 1, "item": leidos[1], "descartar": True},
                 {"fila": 2, "item": leidos[2], "nuevo": {"nombre": nombre}}]

    r = confirmar("t-dup", proveedor, leidos, renglones, cx=cx)

    # Tres renglones escritos, UN producto creado: `nuevos` cuenta productos.
    assert r["renglones"] == 3 and r["nuevos"] == 1

    productos = cx.execute("SELECT id, stock FROM producto WHERE nombre = %s",
                           (nombre,)).fetchall()
    assert len(productos) == 1
    assert productos[0]["stock"] == 6           # 4 + 2: cada fila suma la suya

    # Las dos filas quedan como estaban en la factura, con sus cantidades
    # originales, apuntando al mismo producto.
    filas = cx.execute("SELECT fila, cantidad, producto_id FROM renglon_factura "
                       "WHERE id_subida = 't-dup' ORDER BY fila").fetchall()
    assert [f["fila"] for f in filas] == [0, 1, 2]
    assert [f["cantidad"] for f in filas] == [4, 1, 2]
    assert filas[0]["producto_id"] == filas[2]["producto_id"] == productos[0]["id"]
    assert filas[1]["producto_id"] is None

    # Un solo alias para el código repetido, sin reasignaciones de por medio.
    alias = cx.execute("SELECT producto_id FROM alias WHERE proveedor_id = %s "
                       "AND codigo = 'DUP-1'", (proveedor,)).fetchall()
    assert len(alias) == 1 and alias[0]["producto_id"] == productos[0]["id"]


def test_el_mismo_codigo_a_destinos_distintos_es_invalido(cx, proveedor):
    """Dos filas del mismo código no pueden ir a dos lados: el alias es uno."""
    a = _producto(cx, "ADHESIVO VINILICO STA X 250 GRS.")
    otro = cx.execute("SELECT id FROM producto WHERE id <> %s ORDER BY id LIMIT 1",
                      (a["id"],)).fetchone()["id"]
    leidos = [_item("X", codigo="SPLIT-1"), _item("X", codigo="SPLIT-1")]

    for segundo in ({"producto_id": otro},
                    {"nuevo": {"nombre": "X DE PRUEBA"}},
                    {"descartar": True}):
        renglones = [{"fila": 0, "item": leidos[0], "producto_id": a["id"]},
                     {"fila": 1, "item": leidos[1], **segundo}]
        with pytest.raises(ConfirmacionInvalida, match=r"\[0, 1\].*SPLIT-1"):
            confirmar("t-split", proveedor, leidos, renglones, cx=cx)
        assert not _busquedas(cx, "t-split")


def test_sin_codigo_no_se_agrupa(cx, proveedor):
    """Dos renglones sin código son dos productos, aunque digan lo mismo.

    No es un descuido: sin código no hay con qué afirmar que son el mismo
    artículo. Juntarlos por descripción es una decisión del usuario, y la toma
    mandando las dos filas al mismo `producto_id`.
    """
    nombre = "SIN CODIGO DE PRUEBA X 1"
    leidos = [_item(nombre), _item(nombre)]
    renglones = [{"fila": 0, "item": leidos[0], "nuevo": {"nombre": nombre}},
                 {"fila": 1, "item": leidos[1], "nuevo": {"nombre": nombre}}]

    r = confirmar("t-sin-codigo", proveedor, leidos, renglones, cx=cx)

    assert r["nuevos"] == 2
    assert len(cx.execute("SELECT id FROM producto WHERE nombre = %s",
                          (nombre,)).fetchall()) == 2


# ---------------------------------------------------------------------------
# lo que no se puede
# ---------------------------------------------------------------------------

def test_no_se_confirma_dos_veces(cx, proveedor):
    leidos = [_item("X", codigo="D-1")]
    renglones = [{"fila": 0, "item": leidos[0], "descartar": True}]
    confirmar("t-dos-veces", proveedor, leidos, renglones, cx=cx)
    with pytest.raises(YaConfirmada):
        confirmar("t-dos-veces", proveedor, leidos, renglones, cx=cx)


@pytest.mark.parametrize("renglones, mensaje", [
    ([{"fila": 0, "item": {}, "descartar": True}], r"faltan \[1\]"),
    ([{"fila": 0, "item": {}, "descartar": True},
      {"fila": 1, "item": {}, "descartar": True},
      {"fila": 2, "item": {}, "descartar": True}], r"sobran \[2\]"),
    ([{"fila": 0, "item": {}, "descartar": True},
      {"fila": 0, "item": {}, "descartar": True}], "repetidas"),
    ([{"fila": 0, "item": {}, "descartar": True},
      {"fila": 1, "item": {}, "producto_id": 1, "descartar": True}], "exactamente una"),
    ([{"fila": 0, "item": {}, "descartar": True},
      {"fila": 1, "item": {}}], "exactamente una"),
])
def test_cuerpo_invalido(cx, proveedor, renglones, mensaje):
    leidos = [_item("A"), _item("B")]
    with pytest.raises(ConfirmacionInvalida, match=mensaje):
        confirmar("t-invalido", proveedor, leidos, renglones, cx=cx)
    assert not _busquedas(cx, "t-invalido")


def test_producto_inexistente(cx, proveedor):
    leidos = [_item("A")]
    with pytest.raises(ConfirmacionInvalida, match="999999"):
        confirmar("t-inexistente", proveedor, leidos,
                  [{"fila": 0, "item": leidos[0], "producto_id": 999999}], cx=cx)


def test_todo_o_nada():
    """Sin `cx`: `confirmar()` es dueño de la transacción y la revierte entera."""
    if not DATABASE_URL:
        pytest.skip("sin DATABASE_URL")
    try:
        con = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    except psycopg.OperationalError as e:
        pytest.skip(f"sin base: {e}")
    # Sin `with con:`: en psycopg 3 el context manager CIERRA la conexión al
    # salir, y acá hace falta mirar la base después de que `confirmar()` falló.
    con.autocommit = True
    try:
        proveedor = con.execute("SELECT id FROM proveedor ORDER BY id LIMIT 1"
                                ).fetchone()["id"]
        nombre = "NUNCA DEBERIA EXISTIR X 1"
        leidos = [_item(nombre, codigo="N-1"), _item("B", codigo="N-2")]
        renglones = [{"fila": 0, "item": leidos[0], "nuevo": {"nombre": nombre}},
                     {"fila": 1, "item": leidos[1], "producto_id": 999999}]

        with pytest.raises(ConfirmacionInvalida):
            confirmar("t-atomico", proveedor, leidos, renglones)

        assert con.execute("SELECT 1 FROM producto WHERE nombre = %s",
                           (nombre,)).fetchone() is None
        assert con.execute("SELECT 1 FROM renglon_factura WHERE id_subida = 't-atomico'"
                           ).fetchone() is None
        assert con.execute("SELECT 1 FROM busqueda WHERE id_subida = 't-atomico'"
                           ).fetchone() is None
    finally:
        con.close()
