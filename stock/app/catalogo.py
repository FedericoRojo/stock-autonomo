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
para la base son dos proveedores. Eso lo resuelve `listar()` — que el usuario
elija de una lista en vez de tipear. La normalización ataja el error de tipeo;
la lista ataja el de criterio.
"""

from __future__ import annotations

from nucleo.texto import clave

from .db import conexion, transaccion
from .normalizar import normalizar, numeros

__all__ = ["ProveedorDuplicado", "listar", "crear", "por_id",
           "crear_producto", "producto_por_id", "vincular", "reasignar"]


class ProveedorDuplicado(Exception):
    """Ya hay un proveedor con esa `clave`. Trae el que ya existía."""

    def __init__(self, existente: dict) -> None:
        super().__init__(
            f"ya existe un proveedor con esa clave: "
            f"{existente['nombre']!r} (id {existente['id']})"
        )
        self.existente = existente


def listar() -> list[dict]:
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


def crear(nombre: str) -> dict:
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


def por_id(proveedor_id: int) -> dict | None:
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

def crear_producto(nombre: str, cx=None) -> dict:
    """Un producto nuevo a partir de su nombre. Devuelve la fila.

    Es la única puerta de entrada a `producto`, y ésa es la razón de que exista:
    `nombre_norm` y `numeros` salen de `normalizar.py` acá y en ningún otro
    lado, así que la regla "una sola función para los dos lados" —lo guardado y
    la consulta pasan por lo mismo— se cumple por construcción. El seed del
    catálogo (`scripts/catalogo.py`) y `confirmar()` entran por acá.

    No deduplica, a propósito. Dos llamadas con el mismo nombre dan dos
    productos: decidir si un renglón es un producto que ya existe es trabajo de
    `buscar()` y del usuario en la pantalla, no de un INSERT.

    `cx`: la conexión de quien llama, para entrar en su transacción. Ver
    `db.transaccion`. Sin `cx`, abre y commitea la suya.
    """
    nombre = nombre.strip()
    if not normalizar(nombre):
        raise ValueError("el nombre tiene que tener al menos una letra o dígito")

    with transaccion(cx) as cx:
        return cx.execute(
            "INSERT INTO producto (nombre, nombre_norm, numeros) "
            "VALUES (%s, %s, %s) "
            "RETURNING id, nombre, nombre_norm, numeros, stock, creado",
            (nombre, normalizar(nombre), numeros(nombre)),
        ).fetchone()


def producto_por_id(producto_id: int, cx=None) -> dict | None:
    """El producto, o `None` si no existe. Mismo criterio que `por_id`."""
    with transaccion(cx) as cx:
        return cx.execute(
            "SELECT id, nombre, nombre_norm, numeros, stock, creado, actualizado "
            "FROM producto WHERE id = %s",
            (producto_id,),
        ).fetchone()


def vincular(proveedor_id: int, codigo: str, producto_id: int,
             *, campo: str, origen: str, cx=None) -> None:
    """Escribe el alias `(proveedor, codigo) → producto`. Es la fila que aprende.

    `campo` dice de qué columna del renglón salió el código ('codigo' o
    'codigo_proveedor'); `origen`, quién lo escribió ('confirmacion' o 'seed').
    Ninguno de los dos se usa para buscar: existen para poder medir después.

    Si la clave ya existe, deja pasar el `UniqueViolation` de psycopg en vez de
    pisarla: que un código apunte a dos productos es exactamente la
    inconsistencia que la PK está para impedir, y quien llama tiene que
    enterarse. Reasignar un código es `reasignar()`, un UPDATE explícito.
    """
    with transaccion(cx) as cx:
        cx.execute(
            "INSERT INTO alias (proveedor_id, codigo, producto_id, campo, origen) "
            "VALUES (%s, %s, %s, %s, %s)",
            (proveedor_id, codigo, producto_id, campo, origen),
        )


def reasignar(proveedor_id: int, codigo: str, producto_id: int,
              *, campo: str, origen: str, cx=None) -> None:
    """Un alias que ya existía pasa a apuntar a otro producto.

    Es lo que pasa cuando el paso 1 de `buscar()` resolvió por alias y el
    usuario eligió otra cosa igual: el alias estaba mal, o el proveedor reusó
    el código. El usuario que confirma mirando la pantalla tiene la última
    palabra, y el alias lo sigue. `creado` se pisa porque es la fecha de esta
    decisión, no de la anterior.

    Es un UPDATE aparte y no un `ON CONFLICT DO UPDATE` en `vincular` para que
    pisar un alias sea siempre una decisión de quien llama, nunca un efecto
    secundario de un INSERT que chocó.
    """
    with transaccion(cx) as cx:
        cx.execute(
            "UPDATE alias SET producto_id = %s, campo = %s, origen = %s, "
            "creado = now() WHERE proveedor_id = %s AND codigo = %s",
            (producto_id, campo, origen, proveedor_id, codigo),
        )
