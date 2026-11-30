"""db.py — armar, sembrar y revisar la base.

    python -m scripts.db reset     borra todo y vuelve a crear, con seed
    python -m scripts.db seed      sólo el seed, idempotente
    python -m scripts.db check     qué hay: extensiones, tablas, conteos

El catálogo de prueba (los 68 productos del ground truth) se siembra aparte,
con `python -m scripts.catalogo`, y no forma parte de `reset`: ver ese módulo.

`reset` es total y no incremental, y ésa es la decisión de fondo del módulo. No
hay migraciones porque durante la tesis el esquema va a cambiar seguido y no hay
datos de producción que preservar; lo que tiene que sobrevivir a un reset es el
seed, que está versionado en `db/`. Cuando exista un catálogo etiquetado a mano,
ese etiquetado se vuelve otro archivo de seed y no filas sueltas en una base.

Lo que compra ese "total": cada corrida del banco arranca de un estado conocido.
La medición de la resolución es secuencial —confirmar escribe aliases, así que
la quinta factura se resuelve mejor que la primera— y eso sólo es reproducible
si el punto de partida es siempre el mismo.

**El seed calcula las claves en Python, no las trae escritas.** `proveedor.clave`
es lo que devuelve `clave()` de `nucleo/texto.py`, y si el seed las trajera
literales en un .sql habría dos definiciones de la misma cosa: el día que
`clave()` cambie, las sembradas quedarían viejas y `POST /proveedores` con un
nombre ya sembrado insertaría un duplicado en vez de dar 409. Por eso los
nombres viven en `db/proveedores.json` —que es el dato— y la derivación pasa
por la misma función que usa el server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from nucleo.esquema import CAMPOS_ITEM
from nucleo.texto import clave

from app.base.db import SinBaseDeDatos, conexion

# La consola de Windows es cp1252 y los mensajes de error de Postgres vienen en
# el locale del servidor: un "la autentificación falló" con acentos hace que el
# `print` del error tire UnicodeEncodeError y tape el error real con un
# traceback del encoding. `replace` prefiere un carácter feo antes que perder el
# mensaje que explica qué pasó.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DIR_DB = Path(__file__).resolve().parent.parent / "db"
RUTA_ESQUEMA = DIR_DB / "schema.sql"
RUTA_PROVEEDORES = DIR_DB / "proveedores.json"

TABLAS = ["proveedor", "producto", "alias", "renglon_factura", "busqueda",
          "conversacion", "turno"]
EXTENSIONES = ["pg_trgm", "vector"]


# ---------------------------------------------------------------------------
# Las acciones
# ---------------------------------------------------------------------------

def reset() -> None:
    """Borra el schema entero y lo vuelve a crear desde `schema.sql`.

    `DROP SCHEMA public CASCADE` y no `DROP TABLE` uno por uno: así se van
    también los índices, las secuencias de los `GENERATED AS IDENTITY` y
    cualquier cosa que haya quedado de un esquema anterior. Borrar tabla por
    tabla deja restos del esquema viejo, que es exactamente el tipo de estado
    sucio que este comando existe para evitar.

    Las extensiones se recrean porque viven en el schema que se acaba de tirar:
    los `CREATE EXTENSION` están arriba de `schema.sql`.
    """
    with conexion() as cx:
        cx.execute("DROP SCHEMA IF EXISTS public CASCADE")
        cx.execute("CREATE SCHEMA public")
        cx.execute(RUTA_ESQUEMA.read_text(encoding="utf-8"))
    print(f"esquema recreado desde {RUTA_ESQUEMA.name}")
    seed()


def seed() -> None:
    """Los datos mínimos versionados. Hoy, los proveedores reales.

    Idempotente por el `ON CONFLICT (clave) DO NOTHING`: correrlo sobre una base
    ya sembrada no hace nada y no falla, así que `reset` puede llamarlo sin
    preguntar y vos podés correrlo suelto después de agregar un nombre al .json.
    """
    nombres = json.loads(RUTA_PROVEEDORES.read_text(encoding="utf-8"))
    with conexion() as cx:
        for nombre in nombres:
            cx.execute(
                "INSERT INTO proveedor (nombre, clave) VALUES (%s, %s) "
                "ON CONFLICT (clave) DO NOTHING",
                (nombre, clave(nombre)),
            )
        n = cx.execute("SELECT count(*) AS n FROM proveedor").fetchone()["n"]
    print(f"seed: {len(nombres)} proveedores del .json, {n} en la base")


def check() -> None:
    """Qué hay realmente: extensiones, tablas, conteos y el contrato de items.

    El último chequeo es el que importa y es el que nadie se acuerda de hacer a
    mano: las columnas de items de `renglon_factura` espejan `CAMPOS_ITEM` de
    `nucleo/esquema.py`. Es el mismo gesto que `_verificar()` en `esquemas.py`,
    por la misma razón — que la fuente de verdad siga siendo una sola y que la
    desincronización rompa fuerte en vez de aparecer como una columna que nadie
    escribe nunca.

    Va acá y no en el import del server porque comprobarlo necesita una
    conexión, y un módulo que se conecta a la base para poder importarse vuelve
    imposible arrancar el proceso con la base apagada.
    """
    with conexion() as cx:
        print("extensiones")
        instaladas = {f["extname"] for f in
                      cx.execute("SELECT extname FROM pg_extension").fetchall()}
        for ext in EXTENSIONES:
            print(f"  {'ok  ' if ext in instaladas else 'FALTA'} {ext}")

        print("tablas")
        presentes = {f["tablename"] for f in cx.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()}
        for tabla in TABLAS:
            if tabla not in presentes:
                print(f"  FALTA {tabla}")
                continue
            n = cx.execute(f"SELECT count(*) AS n FROM {tabla}").fetchone()["n"]
            print(f"  ok   {tabla:<16} {n:>6} filas")

        print("contrato de items (renglon_factura contra CAMPOS_ITEM)")
        if "renglon_factura" not in presentes:
            print("  no se puede: falta la tabla")
            return
        columnas = [f["column_name"] for f in cx.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'renglon_factura' "
            "ORDER BY ordinal_position"
        ).fetchall()]

    # Se filtra por nombre y se compara el orden relativo: `renglon_factura`
    # tiene columnas propias (id, id_subida, producto_id...) intercaladas, y no
    # son asunto del contrato.
    items = [c for c in columnas if c in set(CAMPOS_ITEM)]
    if items == list(CAMPOS_ITEM):
        print(f"  ok   las {len(items)} columnas coinciden y están en orden")
    else:
        print("  NO COINCIDE — manda nucleo/esquema.py, actualizá schema.sql")
        print(f"    en la base:  {items}")
        print(f"    en el esquema: {list(CAMPOS_ITEM)}")
        sys.exit(1)


# ---------------------------------------------------------------------------

ACCIONES = {"reset": reset, "seed": seed, "check": check}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in ACCIONES:
        print(f"uso: python -m scripts.db {{{'|'.join(ACCIONES)}}}")
        return 2
    try:
        ACCIONES[argv[0]]()
    except SinBaseDeDatos as e:
        # El mensaje ya dice qué hacer (completar el .env, o levantar el
        # contenedor). Un traceback encima sólo lo taparía.
        print(f"error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
