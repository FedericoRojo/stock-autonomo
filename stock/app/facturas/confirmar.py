"""confirmar.py — el camino de escritura. La razón de que haya una base.

El usuario vio la tabla que leyó el modelo, dijo qué renglón es qué producto
—uno del catálogo, uno nuevo, o ninguno— y eso se guarda: el renglón como
hecho histórico, el alias que aprende, el stock que se acumula, y el log de
qué había propuesto la búsqueda. **Todo o nada**: una factura de 44 renglones
es una transacción, no 44. Si el renglón 30 falla, no queda nada de los 29
anteriores, y el usuario reintenta la factura entera.

Qué escribe, por renglón y en este orden
----------------------------------------
1. `busqueda`         lo que `buscar()` hubiera propuesto en este instante, y
                      dónde quedó lo que el usuario eligió.
2. `renglon_factura`  lo que el usuario confirmó (puede diferir de lo leído:
                      la pantalla existe para corregir).
3. `producto`         si es nuevo, se crea; si tiene producto, `stock +=
                      cantidad × factor`.
4. `alias`            `(proveedor, codigo) → producto × factor`, para que la
                      próxima vez este renglón no llegue al texto y el factor
                      ya venga.

El log se escribe ACÁ y no cuando el frontend pidió candidatos, y no es un
detalle. Corre `buscar()` de nuevo, en orden, sobre la misma conexión: el
renglón 2 ve el producto que el renglón 1 acaba de crear sin commitear. Eso
hace que el log sea una función pura de (estado de la base, factura, orden)
—reproducible, que es lo que el banco necesita— y captura algo que el log
"de lo que se vio" no puede: cuando el renglón `LISO B` se confirma como
nuevo, el log dice que el sistema hubiera puesto `LISO O` (recién creado)
primero, y que la respuesta correcta era "nuevo". Ese falso positivo en el
top-1 es dato para la curva de aprendizaje. Que el usuario no lo haya visto
en pantalla no importa: la métrica es sobre el ranking del sistema contra la
verdad, no sobre qué le mostraron.

Dos entradas, no una
--------------------
`leidos` es lo que el modelo leyó (el `doc` guardado); `renglones` es lo que
el usuario confirmó. La búsqueda que se loguea corre sobre lo LEÍDO —es lo que
el sistema tenía— y el renglón y el alias se escriben con lo CONFIRMADO —es la
verdad—. Si el modelo leyó `ADRESIVO` y el usuario lo corrigió, el log tiene
que decir que la búsqueda corrió con `ADRESIVO`; si no, la medición
sobreestima al sistema.

Sobre el alias: si el paso 1 de `buscar()` resolvió por alias y el usuario
eligió otro producto, el alias estaba mal (o el proveedor reusó el código) y
se reasigna. Quien confirma mirando la pantalla tiene la última palabra.

Un código, un producto
----------------------
Una factura puede traer el mismo artículo en dos renglones —el emisor lo cargó
en dos tandas, o dos veces por error— y los dos renglones se guardan tal cual,
porque `renglon_factura` es lo que decía el papel. Lo que NO puede pasar es que
esos dos renglones terminen en dos productos: el alias es
`(proveedor, codigo) → un producto`, así que el segundo `reasignar()` pisaría al
primero y el stock quedaría partido entre dos entidades con el mismo nombre.

Por eso hay dos reglas acá, las dos sobre el código **confirmado**, que es el
que se escribe en el alias:

- `_validar` rechaza que las filas de un mismo código vayan a destinos
  distintos. Es un error del cliente, no algo para resolver adivinando.
- `confirmar` crea el producto una sola vez por código: la segunda fila del
  grupo reusa el `producto_id` que creó la primera, en la misma transacción.

El stock no necesita nada especial: cada fila suma su propia cantidad sobre el
mismo producto, así que dos renglones de 1 dan 2 solos.

El factor
---------
`cantidad` es la que dice el papel y se guarda así; lo que entra al stock es
`cantidad × factor`, donde el factor es cuántas unidades de venta trae una
unidad facturada (`FOLIO X 100 UND` × 3 → 300 folios, si se venden sueltos).
Viene en cada renglón, 1 si no se dice, y lo decide el usuario: el contenido
del envase NO sirve de multiplicador (`CUADERNO X 48 HJS` × 8 son 8
cuadernos), así que acá no se deduce nada.

El factor multiplica sólo lo que entra: `stock = stock + cantidad × factor`.
Lo que ya había no se recalcula nunca, aunque el factor del alias cambie —
lo que entró, entró con el factor de su momento, y queda escrito en su
`renglon_factura`. Como el alias, el factor es por código: dos filas del
mismo código con factores distintos son un error (`_destino`).
"""

from __future__ import annotations

from collections import Counter

from psycopg.types.json import Jsonb

from nucleo.esquema import CAMPOS_ITEM

from ..base.db import transaccion
from ..catalogo import catalogo
from ..catalogo.buscar import PESOS, buscar
from ..catalogo.normalizar import normalizar

__all__ = ["ConfirmacionInvalida", "YaConfirmada", "confirmar",
           "esta_confirmada"]


class ConfirmacionInvalida(ValueError):
    """El cuerpo de la confirmación no cierra. El mensaje dice qué."""


class YaConfirmada(Exception):
    """Esta subida ya tiene renglones confirmados. No se confirma dos veces."""


def esta_confirmada(id_subida: str, cx=None) -> bool:
    """`estado` deja de ser flujo de control y pasa a ser un dato: ¿hay filas?"""
    with transaccion(cx) as cx_:
        return cx_.execute(
            "SELECT 1 FROM renglon_factura WHERE id_subida = %s LIMIT 1",
            (id_subida,),
        ).fetchone() is not None


def _destino(r: dict) -> tuple:
    """A dónde va este renglón, como algo comparable entre filas.

    Dos filas del mismo código tienen que coincidir en esto. `nuevo` se compara
    por el nombre ya normalizado —el mismo criterio con el que `crear_producto`
    va a guardar `nombre_norm`— para que "SACAPUNTA DELI OSO" y
    "sacapunta  deli oso" cuenten como la misma decisión y no como un conflicto.
    """
    if r.get("descartar"):
        return ("descartar",)
    # El factor también: el alias es uno por código y guarda uno solo, así que
    # dos filas con factores distintos dejarían al alias con el de la última.
    if r.get("nuevo"):
        # Los atributos también: el producto se crea una sola vez, con los de
        # la primera fila, así que dos filas que pidieran atributos distintos
        # perderían una de las dos en silencio.
        return ("nuevo", normalizar(r["nuevo"].get("nombre") or ""),
                _firma_atributos(r["nuevo"].get("atributos")), _factor(r))
    return ("producto", r.get("producto_id"), _factor(r))


def _factor(r: dict) -> int:
    """El factor del renglón; 1 si no vino. `_validar` ya vio que es válido."""
    return r.get("factor", 1)


def _firma_atributos(a: dict | None) -> tuple:
    """Los atributos como algo comparable, sin mayúsculas ni espacios de más."""
    a = a or {}
    c = a.get("contenido") or {}
    firma = (*(" ".join((a.get(k) or "").split()).lower()
               for k in ("tipo", "marca", "color")),
             c.get("valor"), c.get("unidad"))
    # Sin atributos y con todos vacíos es la misma decisión.
    return firma if any(firma) else ()


def _validar(leidos: list[dict], renglones: list[dict]) -> None:
    """Cada fila leída, decidida exactamente una vez y de una sola manera."""
    filas = [r.get("fila") for r in renglones]
    repetidas = sorted({f for f in filas if filas.count(f) > 1})
    if repetidas:
        raise ConfirmacionInvalida(f"filas repetidas: {repetidas}")
    esperadas = set(range(len(leidos)))
    faltan, sobran = sorted(esperadas - set(filas)), sorted(set(filas) - esperadas)
    if faltan or sobran:
        raise ConfirmacionInvalida(
            f"la factura tiene {len(leidos)} renglones (filas 0..{len(leidos) - 1})"
            + (f"; faltan {faltan}" if faltan else "")
            + (f"; sobran {sobran}" if sobran else ""))
    for r in renglones:
        acciones = [r.get("producto_id") is not None, bool(r.get("nuevo")),
                    bool(r.get("descartar"))]
        if sum(acciones) != 1:
            raise ConfirmacionInvalida(
                f"fila {r['fila']}: tiene que ser exactamente una de "
                f"producto_id / nuevo / descartar")
        if not isinstance(r.get("item"), dict):
            raise ConfirmacionInvalida(f"fila {r['fila']}: falta `item`")
        # `bool` es subclase de `int` en Python: sin excluirlo, `True` pasaría
        # como factor 1.
        factor = r.get("factor", 1)
        if not isinstance(factor, int) or isinstance(factor, bool) or factor < 1:
            raise ConfirmacionInvalida(
                f"fila {r['fila']}: el factor tiene que ser un entero >= 1, "
                f"no {factor!r}")

    # Las filas que comparten código son el mismo artículo, y el alias que las
    # va a resolver la próxima vez es uno solo. Que vayan a destinos distintos
    # no es algo para arreglar adivinando cuál gana: es que la pantalla las
    # mostró como dos decisiones cuando son una.
    #
    # Las filas sin código no se agrupan. No hay con qué afirmar que dos
    # descripciones parecidas son el mismo artículo, y eso lo decide el usuario
    # mandando las dos al mismo `producto_id`.
    por_codigo: dict[str, list[dict]] = {}
    for r in renglones:
        codigo = r["item"].get("codigo")
        if codigo:
            por_codigo.setdefault(codigo, []).append(r)
    for codigo, grupo in por_codigo.items():
        if len({_destino(r) for r in grupo}) > 1:
            filas = sorted(r["fila"] for r in grupo)
            raise ConfirmacionInvalida(
                f"las filas {filas} comparten el código '{codigo}' y fueron a "
                f"destinos distintos: son el mismo artículo, y el alias "
                f"(proveedor, código) sólo puede apuntar a un producto")


def _asegurar_alias(cx, proveedor_id: int, codigo: str | None,
                    producto_id: int, factor: int, campo: str) -> None:
    """El alias apunta a `producto_id` con `factor` al salir, haya o no
    existido antes. Si ya estaba igual, no se toca: ni `creado` ni `origen`."""
    if not codigo:
        return
    actual = cx.execute(
        "SELECT producto_id, factor FROM alias "
        "WHERE proveedor_id = %s AND codigo = %s",
        (proveedor_id, codigo),
    ).fetchone()
    if actual is None:
        catalogo.vincular(proveedor_id, codigo, producto_id, campo=campo,
                          origen="confirmacion", factor=factor, cx=cx)
    elif (actual["producto_id"], actual["factor"]) != (producto_id, factor):
        catalogo.reasignar(proveedor_id, codigo, producto_id, campo=campo,
                           origen="confirmacion", factor=factor, cx=cx)


_INSERT_RENGLON = (
    "INSERT INTO renglon_factura (id_subida, proveedor_id, fila, "
    + ", ".join(CAMPOS_ITEM)
    + ", producto_id, confirmado, factor, atributos_propuestos) "
    + "VALUES (%s, %s, %s, "
    + ", ".join(["%s"] * len(CAMPOS_ITEM))
    + ", %s, now(), %s, %s)"
)

_INSERT_BUSQUEDA = (
    "INSERT INTO busqueda (id_subida, fila, consulta, proveedor_id, codigo, "
    "via_alias, candidatos, elegido, rank_elegido) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


def confirmar(id_subida: str, proveedor_id: int, leidos: list[dict],
              renglones: list[dict], k: int = 5,
              pesos: dict[str, float] = PESOS, cx=None,
              propuestos: list[dict | None] | None = None) -> dict:
    """Confirma una factura entera. Devuelve un resumen de lo que escribió.

    `leidos`: los items del `doc`, en orden (lo que el modelo leyó).
    `renglones`: uno por fila, con la forma

        {"fila": 3, "item": {...CAMPOS_ITEM...}, "factor": 100,
         "producto_id": 12 | "nuevo": {"nombre": "...", "atributos": {...}}
                           | "descartar": True}

    exactamente una de las tres. `descartar` deja el renglón como hecho
    histórico sin producto (un flete, una línea que no es mercadería): existió
    en la factura, no entra al stock.

    `factor` es opcional (1): cuántas unidades de stock trae una unidad
    facturada. Entra `cantidad × factor`, y queda en el alias para la próxima.
    En un descartado se ignora y se guarda 1.

    Los atributos de `nuevo` se guardan en el producto creado, como los dejó
    el usuario. Con `producto_id` no se toca el producto: se queda con los
    atributos que ya tenía. `propuestos`, por fila, es lo que el LLM había
    propuesto (`None` si nada); va a `renglon_factura` para medir después
    cuánto corrigió el usuario. El banco no lo pasa.

    En el resumen, `nuevos` cuenta **productos creados**, no renglones marcados
    como nuevos: dos filas del mismo código que se confirman como nuevo son un
    solo producto y suman uno, no dos. Los renglones escritos siguen siendo
    tantos como filas tiene la factura.

    Lanza `YaConfirmada` si la subida ya tiene renglones y
    `ConfirmacionInvalida` si el cuerpo no cierra. En los dos casos no se
    escribió nada. `cx` es para entrar en una transacción ajena (los tests, que
    hacen rollback); sin `cx`, ésta es la transacción.
    """
    _validar(leidos, renglones)
    n = Counter()
    # `codigo → producto_id` de los que esta confirmación creó. Vive en la
    # llamada y no en la base a propósito: que dos FACTURAS distintas traigan el
    # mismo código es lo que resuelve el alias, con el catálogo entero delante.
    # Acá la pregunta es más chica: dentro de esta factura, este código ya tiene
    # producto.
    nuevos_por_codigo: dict[str, int] = {}

    with transaccion(cx) as cx_:
        if esta_confirmada(id_subida, cx_):
            raise YaConfirmada(f"la subida '{id_subida}' ya está confirmada")

        for r in sorted(renglones, key=lambda r: r["fila"]):
            fila, item = r["fila"], r["item"]
            leido = leidos[fila] or {}
            consulta = leido.get("descripcion") or ""
            codigo_leido = leido.get("codigo")

            # Lo que el sistema hubiera propuesto, con la base como está AHORA
            # (incluidos los renglones anteriores de esta misma factura).
            propuesta = buscar(consulta, proveedor_id, codigo_leido, k, pesos,
                               cx=cx_)

            factor = _factor(r)
            if r.get("descartar"):
                producto_id, factor = None, 1
                n["descartados"] += 1
            elif r.get("nuevo"):
                # Si otra fila de esta misma factura ya creó el producto para
                # este código, ésta lo reusa. `_validar` ya garantizó que las
                # dos pedían el mismo nombre, así que no hay nada que elegir.
                codigo_confirmado = item.get("codigo")
                producto_id = nuevos_por_codigo.get(codigo_confirmado or "")
                if producto_id is None:
                    producto_id = catalogo.crear_producto(
                        r["nuevo"]["nombre"], r["nuevo"].get("atributos"),
                        origen="confirmacion", cx=cx_)["id"]
                    n["nuevos"] += 1
                    if codigo_confirmado:
                        nuevos_por_codigo[codigo_confirmado] = producto_id
            else:
                producto_id = r["producto_id"]
                if catalogo.producto_por_id(producto_id, cx=cx_) is None:
                    raise ConfirmacionInvalida(
                        f"fila {fila}: no hay ningún producto con id {producto_id}")

            rank = None
            if producto_id is not None:
                rank = next((c["rank"] for c in propuesta["candidatos"]
                             if c["producto_id"] == producto_id), None)
            n["via_alias"] += propuesta["via_alias"]
            n["en_top_k"] += rank is not None

            cx_.execute(_INSERT_BUSQUEDA, (
                id_subida, fila, consulta, proveedor_id, codigo_leido,
                propuesta["via_alias"], Jsonb(propuesta["candidatos"]),
                producto_id, rank))

            propuesta_attrs = (propuestos[fila]
                               if propuestos and fila < len(propuestos) else None)
            cx_.execute(_INSERT_RENGLON, (
                id_subida, proveedor_id, fila,
                *[item.get(c) for c in CAMPOS_ITEM],
                producto_id, factor,
                Jsonb(propuesta_attrs) if propuesta_attrs is not None else None))

            if producto_id is not None:
                # Sólo lo que entra se multiplica; el stock que ya estaba, no.
                cx_.execute(
                    "UPDATE producto SET stock = stock + %s * %s, "
                    "actualizado = now() WHERE id = %s",
                    (item.get("cantidad") or 0, factor, producto_id))
                # El alias sale de lo CONFIRMADO: si el usuario corrigió el
                # código, el corregido es el que la próxima factura va a traer.
                codigo, cod_prov = item.get("codigo"), item.get("codigo_proveedor")
                _asegurar_alias(cx_, proveedor_id, codigo, producto_id, factor,
                                "codigo")
                if cod_prov and cod_prov != codigo:
                    _asegurar_alias(cx_, proveedor_id, cod_prov, producto_id,
                                    factor, "codigo_proveedor")
            n["renglones"] += 1

    return {"id": id_subida, "renglones": n["renglones"], "nuevos": n["nuevos"],
            "descartados": n["descartados"], "via_alias": n["via_alias"],
            "en_top_k": n["en_top_k"]}
