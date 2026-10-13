"""catalogo.py — las entidades durables: proveedores y productos.

Funciones planas: no saben de FastAPI, igual que `subidas.py`. El endpoint es un
llamador, no el dueño. El otro llamador —el que justifica la decisión— es el
banco que va a medir la resolución de renglones contra el catálogo: una
medición que tenga que levantar un server mide también el HTTP, que no es lo que
se quiere medir.

**Por qué `proveedor` es una tabla y no el `str` que hoy recibe el formulario.**
Porque es la mitad de la clave con la que se reconoce un producto ya visto:
`(proveedor_id, codigo) → producto_id`. Con texto libre, "uju", "UJU" y "Uju "
son tres proveedores, el alias guardado bajo uno no se encuentra bajo los otros,
y el sistema vuelve a preguntar por un producto que ya conocía. No hay error
visible: simplemente no aprende.

`clave` es la defensa contra eso, y es prestada — `clave()` de
`nucleo/texto.py`, la misma que usa la comparación contra el ground truth.
Colapsa mayúsculas, acentos y puntuación, así que las tres variantes de arriba
chocan contra el UNIQUE y dan 409 en vez de crear filas nuevas.

Lo que NO resuelve es "Dist. X" contra "Distribuidora X": son claves distintas y
para la base son dos proveedores. Eso lo resuelve `listProveedor()` — que el usuario
elija de una lista en vez de tipear. La normalización ataja el error de tipeo;
la lista ataja el de criterio.
"""

from __future__ import annotations

from nucleo.texto import clave

from ..base.db import conexion, transaccion
from .normalizar import normalizar, numeros

__all__ = ["ProveedorDuplicado", "listProveedor", "newProveedor", "proveedorByID",
           "crear_producto", "fijar_alias_texto", "atributos_de",
           "producto_por_id", "vincular", "reasignar"]


class ProveedorDuplicado(Exception):
    """Ya hay un proveedor con esa `clave`. Trae el que ya existía."""

    def __init__(self, existente: dict) -> None:
        super().__init__(
            f"ya existe un proveedor con esa clave: "
            f"{existente['nombre']!r} (id {existente['id']})"
        )
        self.existente = existente


def listProveedor() -> list[dict]:
    """Todos los proveedores, por nombre.

    Ordenados por `clave` y no por `nombre`: con `nombre`, Postgres ordena por
    la collation de la base y "TodoJuguetes" cae antes que "ale" porque las
    mayúsculas van primero. La lista es para que un humano encuentre el
    proveedor, así que se ordena por la forma normalizada.
    """
    with conexion() as cx:
        return cx.execute(
            "SELECT id, nombre, clave, creado FROM proveedor ORDER BY clave"
        ).fetchall()


def newProveedor(nombre: str) -> dict:
    """Un proveedor nuevo. Lanza `ProveedorDuplicado` si la clave ya está.

    Se intenta el INSERT y se mira el resultado, en vez de consultar primero si
    existe: entre el SELECT y el INSERT puede entrar otra request y crear la
    misma fila, y ahí el INSERT fallaría igual pero con un `UniqueViolation`
    crudo. El `ON CONFLICT ... DO NOTHING` + `RETURNING` devuelve la fila cuando
    insertó y nada cuando chocó, que es exactamente la pregunta que hay que
    contestar, en una sola ida a la base.
    """
    k = clave(nombre)
    if not k:
        # `clave()` deja sólo letras y dígitos: un nombre de puros símbolos o
        # espacios colapsa a "". Sin esto, el primero entra con clave vacía y
        # el segundo choca contra el UNIQUE con un 409 incomprensible.
        raise ValueError("el nombre tiene que tener al menos una letra o dígito")

    with conexion() as cx:
        fila = cx.execute(
            "INSERT INTO proveedor (nombre, clave) VALUES (%s, %s) "
            "ON CONFLICT (clave) DO NOTHING "
            "RETURNING id, nombre, clave, creado",
            (nombre.strip(), k),
        ).fetchone()
        if fila is not None:
            return fila

        existente = cx.execute(
            "SELECT id, nombre, clave, creado FROM proveedor WHERE clave = %s",
            (k,),
        ).fetchone()
    raise ProveedorDuplicado(existente)


def proveedorByID(proveedor_id: int) -> dict | None:
    """El proveedor, o `None` si no existe.

    `None` y no una excepción: quien llama ya tiene que decidir qué significa
    que no esté. Para `POST /facturas` es un 400 —el cliente mandó un id que no
    existe—; para `GET /facturas/{id}` sería una inconsistencia interna, porque
    ese id salió de un `meta.json` que lo guardó cuando sí existía.
    """
    with conexion() as cx:
        return cx.execute(
            "SELECT id, nombre, clave, creado FROM proveedor WHERE id = %s",
            (proveedor_id,),
        ).fetchone()


# ---------------------------------------------------------------------------
# producto
# ---------------------------------------------------------------------------

def _texto(v) -> str | None:
    """Un atributo de texto como se guarda: sin espacios de más, vacío → NULL."""
    if not isinstance(v, str):
        return None
    v = " ".join(v.split())
    return v or None


def crear_producto(nombre: str, atributos: dict | None = None,
                   origen: str | None = None, cx=None) -> dict:
    """Un producto nuevo a partir de su nombre. Devuelve la fila.

    Es la única puerta de entrada a `producto`, y ésa es la razón de que exista:
    `nombre_norm` y `numeros` salen de `normalizar.py` acá y en ningún otro
    lado, así que la regla "una sola función para los dos lados" —lo guardado y
    la consulta pasan por lo mismo— se cumple por construcción. El seed del
    catálogo (`scripts/catalogo.py`) y `confirmar()` entran por acá.

    No deduplica, a propósito. Dos llamadas con el mismo nombre dan dos
    productos: decidir si un renglón es un producto que ya existe es trabajo de
    `buscar()` y del usuario en la pantalla, no de un INSERT.

    `atributos` es `{tipo, marca, color, contenido: {valor, unidad} | None}`,
    ya validado (`esquemas.Atributos` o el seed). `origen` dice quién los
    escribió ('confirmacion' o 'seed') y queda NULL si no vino ninguno: un
    producto sin atributos no tiene de dónde haberlos sacado.

    `cx`: la conexión de quien llama, para entrar en su transacción. Ver
    `db.transaccion`. Sin `cx`, abre y commitea la suya.
    """
    nombre = nombre.strip()
    if not normalizar(nombre):
        raise ValueError("el nombre tiene que tener al menos una letra o dígito")

    a = atributos or {}
    contenido = a.get("contenido") or {}
    fila = {
        "tipo": _texto(a.get("tipo")), "marca": _texto(a.get("marca")),
        "color": _texto(a.get("color")),
        "contenido_valor": contenido.get("valor"),
        "contenido_unidad": contenido.get("unidad"),
    }
    fila["atributos_origen"] = origen if any(
        v is not None for v in fila.values()) else None

    with transaccion(cx) as cx:
        return cx.execute(
            "INSERT INTO producto (nombre, nombre_norm, numeros, tipo, marca, "
            "color, contenido_valor, contenido_unidad, atributos_origen) "
            "VALUES (%(nombre)s, %(norm)s, %(numeros)s, %(tipo)s, %(marca)s, "
            "%(color)s, %(contenido_valor)s, %(contenido_unidad)s, "
            "%(atributos_origen)s) "
            "RETURNING id, nombre, nombre_norm, numeros, stock, creado",
            {"nombre": nombre, "norm": normalizar(nombre),
             "numeros": numeros(nombre), **fila},
        ).fetchone()


def fijar_alias_texto(producto_id: int, alias: list[str], cx=None) -> None:
    """Los nombres coloquiales del producto, y el `texto_busqueda` que sale de ellos.

    `alias_texto` es lo que el cliente dice y la factura no ("plasticola").
    `texto_busqueda` es `normalizar(nombre + marca + alias)`, y es lo que lee
    la columna generada `fts`: con eso el full-text encuentra "plasticola".
    Se calcula acá y no en SQL por la misma regla que `nombre_norm`: una sola
    `normalizar()` para lo guardado y para la consulta.

    OJO: `fts` lo usa también `buscar()` para las facturas, así que esto le
    cambia el índice a las dos búsquedas. Medido con `scripts.evaluar` antes y
    después de sembrar los alias (etapa 1.1).
    """
    alias = [a for a in (_texto(x) for x in alias) if a]
    with transaccion(cx) as cx:
        fila = cx.execute("SELECT nombre, marca FROM producto WHERE id = %s",
                          (producto_id,)).fetchone()
        if fila is None:
            raise LookupError(f"no hay un producto con id {producto_id}")
        texto = normalizar(" ".join([fila["nombre"], fila["marca"] or "", *alias]))
        cx.execute("UPDATE producto SET alias_texto = %s, texto_busqueda = %s, "
                   "actualizado = now() WHERE id = %s",
                   (alias, texto, producto_id))


def atributos_de(ids: list[int], cx=None) -> dict[int, dict | None]:
    """`producto_id → {tipo, marca, color, contenido}` para una lista de ids.

    `None` para un producto que no tiene ninguno. Una sola consulta para
    todos los candidatos de una factura: es lo que se agrega a lo que devolvió
    `buscar()` sin meterlo en `buscar()`, que no los usa para ordenar ni los
    tiene que llevar al log.
    """
    if not ids:
        return {}
    with transaccion(cx) as cx:
        filas = cx.execute(
            "SELECT id, tipo, marca, color, contenido_valor, contenido_unidad "
            "FROM producto WHERE id = ANY(%s)",
            (list(set(ids)),),
        ).fetchall()
    salida = {}
    for f in filas:
        contenido = ({"valor": float(f["contenido_valor"]),
                      "unidad": f["contenido_unidad"]}
                     if f["contenido_valor"] is not None else None)
        attrs = {"tipo": f["tipo"], "marca": f["marca"], "color": f["color"],
                 "contenido": contenido}
        salida[f["id"]] = attrs if any(v is not None for v in attrs.values()) else None
    return salida


def producto_por_id(producto_id: int, cx=None) -> dict | None:
    """El producto, o `None` si no existe. Mismo criterio que `proveedorByID`."""
    with transaccion(cx) as cx:
        return cx.execute(
            "SELECT id, nombre, nombre_norm, numeros, stock, creado, actualizado "
            "FROM producto WHERE id = %s",
            (producto_id,),
        ).fetchone()


def vincular(proveedor_id: int, codigo: str, producto_id: int,
             *, campo: str, origen: str, factor: int = 1, cx=None) -> None:
    """Escribe el alias `(proveedor, codigo) → producto`. Es la fila que aprende.

    `campo` dice de qué columna del renglón salió el código ('codigo' o
    'codigo_proveedor'); `origen`, quién lo escribió ('confirmacion' o 'seed').
    Ninguno de los dos se usa para buscar: existen para poder medir después.
    `factor` es cuántas unidades de stock trae una unidad facturada con este
    código (ver `alias.factor` en `schema.sql`). 1 por defecto: el seed no
    sabe cómo se vende cada cosa.

    Si la clave ya existe, deja pasar el `UniqueViolation` de psycopg en vez de
    pisarla: que un código apunte a dos productos es exactamente la
    inconsistencia que la PK está para impedir, y quien llama tiene que
    enterarse. Reasignar un código es `reasignar()`, un UPDATE explícito.
    """
    with transaccion(cx) as cx:
        cx.execute(
            "INSERT INTO alias (proveedor_id, codigo, producto_id, campo, origen, "
            "factor) VALUES (%s, %s, %s, %s, %s, %s)",
            (proveedor_id, codigo, producto_id, campo, origen, factor),
        )


def reasignar(proveedor_id: int, codigo: str, producto_id: int,
              *, campo: str, origen: str, factor: int, cx=None) -> None:
    """Un alias que ya existía cambia de producto, de factor, o de los dos.

    Otro producto es lo que pasa cuando el paso 1 de `buscar()` resolvió por
    alias y el usuario eligió otra cosa igual: el alias estaba mal, o el
    proveedor reusó el código. Otro factor, cuando el proveedor cambió el
    envase. En los dos casos el usuario que confirma mirando la pantalla tiene
    la última palabra, y el alias lo sigue. `creado` se pisa porque es la fecha
    de esta decisión, no de la anterior.

    `factor` es obligatorio acá y no en `vincular`: con un default, quien
    reasignara el producto sin pensar en el factor lo devolvería a 1 en
    silencio.

    Cambiar el factor no toca el stock: lo que ya entró, entró con el factor
    de su momento, y queda escrito en su `renglon_factura`.

    Es un UPDATE aparte y no un `ON CONFLICT DO UPDATE` en `vincular` para que
    pisar un alias sea siempre una decisión de quien llama, nunca un efecto
    secundario de un INSERT que chocó.
    """
    with transaccion(cx) as cx:
        cx.execute(
            "UPDATE alias SET producto_id = %s, campo = %s, origen = %s, "
            "factor = %s, creado = now() "
            "WHERE proveedor_id = %s AND codigo = %s",
            (producto_id, campo, origen, factor, proveedor_id, codigo),
        )
