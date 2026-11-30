"""db.py — la conexión a Postgres, y nada más.

No sabe de FastAPI, igual que `subidas.py`, y por la misma razón: el banco que
va a medir la resolución de renglones contra el catálogo importa estas funciones
directo, sin levantar un server. Una medición que necesita HTTP mide también la
latencia del HTTP, que no es lo que se quiere medir.

Tampoco sabe de negocio: acá no hay ninguna query de productos ni de
proveedores. Eso vive en `catalogo.py`. Este módulo contesta una sola pregunta
—cómo se abre y se cierra una conexión— y el día que eso cambie (un pool, otro
driver) hay un solo archivo que tocar.

**Por qué las filas vuelven como `dict` y no como tuplas.** `dict_row` hace que
`fila["nombre"]` funcione en vez de `fila[1]`. La diferencia importa con las
tablas de este esquema: `renglon_factura` tiene quince columnas y un `SELECT *`
indexado por posición se rompe en silencio el día que alguien agregue una
columna en el medio del `CREATE TABLE`.

**Por qué no hay pool.** El server es un FastAPI con endpoints `def` corriendo
en el threadpool, y las queries del catálogo son de milisegundos contra una base
local. Abrir y cerrar por operación cuesta menos que el bug de una conexión que
queda con una transacción abierta. Si algún día molesta, `psycopg_pool` entra
detrás de `conexion()` sin tocar a quien la usa.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Generator

import psycopg
from psycopg.rows import dict_row

from .entorno import DATABASE_URL

__all__ = ["conexion", "transaccion", "SinBaseDeDatos"]


class SinBaseDeDatos(RuntimeError):
    """No hay `DATABASE_URL`, o no se pudo conectar con la que hay."""


@contextmanager
def conexion() -> Generator[psycopg.Connection, None, None]:
    """Una conexión abierta, con las filas como `dict`.

    Es un context manager con transacción: al salir sin excepción hace commit,
    y si algo lanza, rollback. Eso es lo que hace que confirmar una factura
    —escribir el renglón, el alias y el stock— sea todo o nada, que es la razón
    por la que esta app quiere una base relacional y no tres archivos.

    Los dos modos de falla se distinguen a propósito. Que falte la variable es
    un `.env` sin completar; que la conexión sea rechazada es el contenedor
    apagado. Son dos acciones distintas de quien lo está corriendo, y un solo
    mensaje genérico obligaría a probar las dos.
    """
    if not DATABASE_URL:
        raise SinBaseDeDatos(
            "falta DATABASE_URL. Copiá `.env.example` a `.env` — la línea ya "
            "viene con los mismos valores que `docker-compose.yml`."
        )
    try:
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as cx:
            yield cx
    except psycopg.OperationalError as e:
        raise SinBaseDeDatos(
            f"no pude conectarme a la base ({e}). ¿Está levantado el "
            f"contenedor? `docker compose up -d`"
        ) from e


@contextmanager
def transaccion(cx: psycopg.Connection | None = None
                ) -> Generator[psycopg.Connection, None, None]:
    """La conexión que te pasaron, o una nueva que se commitea y cierra sola.

    Es lo que permite que `crear_producto`, `vincular` y `buscar` sirvan en dos
    situaciones sin tener dos versiones: sueltas (el seed, un endpoint de
    proveedores) abren y commitean su propia conexión, como siempre; adentro de
    `confirmar()` reciben la de él y **no commitean** — commitea el dueño al
    salir, o hace rollback de todo si algo lanza en el medio.

    La regla, en una línea: si pasás `cx`, acá no se commitea nada. Es lo que
    hace que confirmar una factura de 44 renglones sea una transacción y no 44,
    y también lo que permite que `buscar()` vea, para el renglón 2, el producto
    que el renglón 1 acaba de crear sin commitear: Postgres no muestra filas de
    una transacción ajena, pero sí las propias.
    """
    if cx is not None:
        yield cx
    else:
        with conexion() as nueva:
            yield nueva
