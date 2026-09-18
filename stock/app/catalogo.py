"""catalogo.py — las entidades durables. Hoy, los proveedores.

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

from .db import conexion

__all__ = ["ProveedorDuplicado", "listar", "crear", "por_id"]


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
