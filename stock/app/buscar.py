"""buscar.py — de un texto a los productos que pueden ser, en orden.

La cascada
----------
    1. alias exacto   (proveedor_id, codigo) está en `alias` → un candidato, fin.
    2. candidatos     lo que entra por CUALQUIERA de tres puertas: trigramas
                      sobre `nombre_norm`, full-text en español, o compartir
                      algún número. Es recall: el correcto y los parecidos
                      entran todos.
    3. puntaje        combinación lineal de las señales, con pesos fijos.
    4. top-k          con las señales de cada candidato, no sólo el orden.

El paso 1 es el que aprende: cada confirmación escribe un alias y la próxima
vez ese renglón no llega al texto. El resto sólo corre la primera vez que un
proveedor factura un artículo, y lo lee un humano que elige de una lista: no
tiene que acertar, tiene que tener al correcto entre los k.

Las tres puertas del paso 2 se unen, nunca se intersecan. Un nombre sin
números, o que perdió el último por el truncado, entra por las otras dos; un
nombre con un typo que rompe el full-text entra por trigramas. Que a un
candidato le falte una señal nunca lo excluye, sólo no lo empuja.

Las señales
-----------
    trgm         `similarity()` de pg_trgm entre `nombre_norm` y la consulta
                 normalizada. En [0, 1].
    fts          `ts_rank()` del full-text español, dividido por el máximo
                 entre los candidatos de ESTA consulta, así queda en [0, 1].
                 Es relativa: ordena dentro de una búsqueda, no compara entre
                 búsquedas. Un umbral absoluto sobre ella no tendría sentido.
    jaccard_num  Jaccard de multiconjuntos entre los números de los dos lados.
                 `None` —y peso cero— cuando alguno de los dos no tiene
                 números: se abstiene, no castiga.

No hay señal por "código parecido" aunque el plan la nombraba: en el corpus
los códigos son enteros opacos por proveedor y parecido no significa nada
todavía. Cuando aparezca un caso real, es una entrada más en `PESOS`.

El puntaje se calcula en Python y no en SQL a propósito. La tabla de ablación
de la tesis es poner un peso en cero y volver a correr, y `combinar()` se
testea sin base. SQL hace lo que sólo SQL hace rápido —los índices— y devuelve
las señales crudas.

Los pesos son los del baseline, puestos a mano mirando la suite de positivos
sintéticos (`tests/test_buscar.py`). Cuando `alias` acumule pares confirmados,
se estiman (Fellegi-Sunter / regresión) en vez de fijarse.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from .db import transaccion
from .normalizar import normalizar, numeros

__all__ = ["PESOS", "buscar", "combinar", "jaccard"]

PESOS = {"trgm": 1.0, "fts": 0.5, "jaccard_num": 0.5}

# Las tres puertas en un solo WHERE con OR: Postgres las resuelve con un
# BitmapOr sobre los tres índices GIN. Las columnas `via_*` dicen por cuál
# entró cada fila, para el log y para la ablación. `%%` es el `%` de pg_trgm
# escapado: psycopg lo exige cuando la consulta lleva parámetros.
_CANDIDATOS = """
    SELECT p.id AS producto_id, p.nombre, p.numeros,
           similarity(p.nombre_norm, %(norm)s)                  AS trgm,
           ts_rank(p.fts, plainto_tsquery('spanish', %(norm)s)) AS fts,
           p.nombre_norm %% %(norm)s                            AS via_trgm,
           p.fts @@ plainto_tsquery('spanish', %(norm)s)        AS via_fts,
           p.numeros && %(nums)s::numeric[]                     AS via_num
      FROM producto p
     WHERE p.nombre_norm %% %(norm)s
        OR p.fts @@ plainto_tsquery('spanish', %(norm)s)
        OR p.numeros && %(nums)s::numeric[]
"""

_POR_ALIAS = """
    SELECT p.id AS producto_id, p.nombre
      FROM alias a JOIN producto p ON p.id = a.producto_id
     WHERE a.proveedor_id = %s AND a.codigo = %s
"""


def jaccard(a: list[Decimal], b: list[Decimal]) -> float | None:
    """Jaccard de multiconjuntos: `[10, 10]` y `[10]` no son lo mismo.

    `None` si alguno está vacío. No es 0: "no se puede opinar" y "son
    distintos" tienen que llegar distintos a `combinar()`, que al primero le
    da peso cero y al segundo lo hunde.
    """
    if not a or not b:
        return None
    ca, cb = Counter(a), Counter(b)
    return sum((ca & cb).values()) / sum((ca | cb).values())


def combinar(filas: list[dict], nums_consulta: list[Decimal],
             pesos: dict[str, float] = PESOS) -> list[dict]:
    """De las filas crudas de SQL a candidatos puntuados, ordenados y con rank.

    Cada fila trae `producto_id`, `nombre`, `numeros`, `trgm`, `fts` y,
    opcionalmente, `via_trgm`/`via_fts`/`via_num`. Devuelve dicts con la forma
    que guarda `busqueda.candidatos`: `{producto_id, nombre, trgm, fts,
    jaccard_num, score, rank, via}`, con floats y no Decimals para que vayan a
    jsonb sin conversión.

    Desempate por `producto_id` para que el orden sea reproducible: dos
    corridas del banco con la misma base tienen que dar la misma lista.
    """
    max_fts = max((float(f["fts"]) for f in filas), default=0.0)
    candidatos = []
    for f in filas:
        senales = {
            "trgm": round(float(f["trgm"]), 4),
            "fts": round(float(f["fts"]) / max_fts, 4) if max_fts else 0.0,
            "jaccard_num": jaccard(nums_consulta, f["numeros"]),
        }
        if senales["jaccard_num"] is not None:
            senales["jaccard_num"] = round(senales["jaccard_num"], 4)
        score = sum(pesos[k] * v for k, v in senales.items() if v is not None)
        candidatos.append({
            "producto_id": f["producto_id"],
            "nombre": f["nombre"],
            **senales,
            "score": round(score, 4),
            "via": [k for k in ("trgm", "fts", "num") if f.get(f"via_{k}")],
        })
    candidatos.sort(key=lambda c: (-c["score"], c["producto_id"]))
    for i, c in enumerate(candidatos, 1):
        c["rank"] = i
    return candidatos


def buscar(consulta: str, proveedor_id: int | None = None,
           codigo: str | None = None, k: int = 5,
           pesos: dict[str, float] = PESOS, cx=None) -> dict:
    """La cascada entera. Devuelve `{"via_alias": bool, "candidatos": [...]}`.

    Con `proveedor_id` y `codigo` intenta primero el alias exacto; si está,
    ése es el único candidato y el texto no se mira. Si no está —o no vinieron—
    se buscan candidatos por texto y números y se puntúan.

    Los candidatos vienen con sus señales y no sólo en orden: es lo que la
    tabla `busqueda` guarda para poder medir después qué señal disparó cada
    match. Quien llama —`confirmar()`, el banco— es quien escribe ese log.

    `cx`: la conexión de quien llama (ver `db.transaccion`). Importa más acá
    que en las otras: adentro de `confirmar()`, el renglón 2 tiene que ver el
    producto que el renglón 1 acaba de crear sin commitear, y eso sólo pasa
    desde la misma conexión.
    """
    if proveedor_id is not None and codigo:
        with transaccion(cx) as cx_:
            fila = cx_.execute(_POR_ALIAS, (proveedor_id, codigo)).fetchone()
        if fila is not None:
            return {"via_alias": True, "candidatos": [{
                "producto_id": fila["producto_id"], "nombre": fila["nombre"],
                "trgm": None, "fts": None, "jaccard_num": None, "score": None,
                "via": ["alias"], "rank": 1,
            }]}

    norm, nums = normalizar(consulta), numeros(consulta)
    if not norm:
        return {"via_alias": False, "candidatos": []}

    with transaccion(cx) as cx_:
        filas = cx_.execute(_CANDIDATOS, {"norm": norm, "nums": nums}).fetchall()
    return {"via_alias": False, "candidatos": combinar(filas, nums, pesos)[:k]}
