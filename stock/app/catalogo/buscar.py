"""buscar.py — de un texto a los productos que pueden ser, en orden.

La cascada
----------
    1. alias exacto   (proveedor_id, codigo) está en `alias` → un candidato, fin.
    2. candidatos     lo que entra por CUALQUIERA de dos puertas de texto:
                      trigramas sobre `nombre_norm` (similitud >= UMBRAL_TRGM)
                      o full-text en español. Es recall: el correcto y los
                      parecidos entran todos.
    3. puntaje        combinación lineal de las señales, con pesos fijos. Los
                      números entran acá, no en el paso 2.
    4. top-k          con las señales de cada candidato, no sólo el orden.

El paso 1 es el que aprende: cada confirmación escribe un alias y la próxima
vez ese renglón no llega al texto. El resto sólo corre la primera vez que un
proveedor factura un artículo, y lo lee un humano que elige de una lista: no
tiene que acertar, tiene que tener al correcto entre los k.

Las dos puertas del paso 2 se unen, nunca se intersecan: un nombre con un
typo que rompe el full-text entra por trigramas, y uno con las palabras en
otro orden o en plural entra por full-text aunque sus trigramas no lleguen.

Los números NO son puerta, a propósito. Hasta el 2026-09-23 lo eran
(`numeros && consulta`), y sobre los positivos sintéticos nunca fueron los
que dejaron entrar al producto correcto: siempre había entrado también por
texto. Lo que sí hacían era llenar el top-k con productos que sólo
compartían un número común (`1 MM`, `X 5`, `160`) — en la factura real
medida, la mitad de los renglones mostraba alguno. Compartir un número no
dice qué producto es; que los números difieran entre dos textos parecidos
sí dice cuál de los dos no es. Por eso sólo puntúan entre candidatos que el
texto ya propuso.

Las señales
-----------
    trgm         `similarity()` de pg_trgm entre `nombre_norm` y la consulta
                 normalizada. En [0, 1].
    fts          `ts_rank()` del full-text español, dividido por el máximo
                 entre los candidatos de ESTA consulta, así queda en [0, 1].
                 Es relativa: ordena dentro de una búsqueda, no compara entre
                 búsquedas. Un umbral absoluto sobre ella no tendría sentido.
                 Lo que está por debajo de PISO_FTS cuenta como 0 antes de
                 normalizar (ver la constante).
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

from ..base.db import transaccion
from .normalizar import normalizar, numeros

__all__ = ["PESOS", "PISO_FTS", "UMBRAL_TRGM", "buscar", "combinar",
           "filas_crudas", "jaccard"]

PESOS = {"trgm": 1.0, "fts": 0.5, "jaccard_num": 0.5}

# La similitud mínima para entrar por la puerta de trigramas. El default de
# pg_trgm es 0.3; con 0.4, sobre los positivos sintéticos se pierde 1 caso
# de 866 del top-5 y los negativos (el producto no está en el catálogo)
# pasan de 1.7 a 1.3 candidatos mostrados en promedio.
UMBRAL_TRGM = 0.4

# Con dos o más términos, `ts_rank` puntúa pares de términos encontrados; si
# el producto tiene uno solo o ninguno, no hay pares y Postgres devuelve un
# piso fijo de 1e-20 en vez de 0. Sin este corte, cuando TODOS los candidatos
# quedan en el piso, dividir por el máximo da 1e-20 / 1e-20 = 1.0 y el log
# registra fts=1.0 para una señal que no aportó nada. Un par real, aun con
# los dos términos en las puntas de un nombre de 47 caracteres, vale más de
# 0.01, así que 1e-10 queda lejos de los dos lados.
PISO_FTS = 1e-10

# `%` compara contra `pg_trgm.similarity_threshold`, que es una variable de
# sesión y no un argumento: se fija con `set_config(..., true)`, local a la
# transacción, justo antes de la consulta. Escribirlo como
# `similarity(...) >= x` daría lo mismo pero sin usar el índice GIN.
_UMBRAL = "SELECT set_config('pg_trgm.similarity_threshold', %s, true)"

# Las dos puertas en un solo WHERE con OR: Postgres las resuelve con un
# BitmapOr sobre los dos índices GIN. Las columnas `via_*` dicen por cuál
# entró cada fila, para el log y para la ablación. `%%` es el `%` de pg_trgm
# escapado: psycopg lo exige cuando la consulta lleva parámetros.
_CANDIDATOS = """
    SELECT p.id AS producto_id, p.nombre, p.numeros,
           similarity(p.nombre_norm, %(norm)s)                  AS trgm,
           ts_rank(p.fts, plainto_tsquery('spanish', %(norm)s)) AS fts,
           p.nombre_norm %% %(norm)s                            AS via_trgm,
           p.fts @@ plainto_tsquery('spanish', %(norm)s)        AS via_fts
      FROM producto p
     WHERE p.nombre_norm %% %(norm)s
        OR p.fts @@ plainto_tsquery('spanish', %(norm)s)
"""

_POR_ALIAS = """
    SELECT p.id AS producto_id, p.nombre, a.factor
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
    opcionalmente, `via_trgm`/`via_fts`. Devuelve dicts con la forma
    que guarda `busqueda.candidatos`: `{producto_id, nombre, trgm, fts,
    jaccard_num, score, rank, via}`, con floats y no Decimals para que vayan a
    jsonb sin conversión.

    Desempate por `producto_id` para que el orden sea reproducible: dos
    corridas del banco con la misma base tienen que dar la misma lista.
    """
    fts = [float(f["fts"]) if float(f["fts"]) >= PISO_FTS else 0.0
           for f in filas]
    max_fts = max(fts, default=0.0)
    candidatos = []
    for f, fts_f in zip(filas, fts):
        senales = {
            "trgm": round(float(f["trgm"]), 4),
            "fts": round(fts_f / max_fts, 4) if max_fts else 0.0,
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
            "via": [k for k in ("trgm", "fts") if f.get(f"via_{k}")],
        })
    candidatos.sort(key=lambda c: (-c["score"], c["producto_id"]))
    for i, c in enumerate(candidatos, 1):
        c["rank"] = i
    return candidatos


def buscar(consulta: str, proveedor_id: int | None = None,
           codigo: str | None = None, k: int = 5,
           pesos: dict[str, float] = PESOS,
           umbral_trgm: float = UMBRAL_TRGM, cx=None) -> dict:
    """La cascada entera. Devuelve
    `{"via_alias": bool, "factor": int | None, "candidatos": [...]}`.

    Con `proveedor_id` y `codigo` intenta primero el alias exacto; si está,
    ése es el único candidato y el texto no se mira. Si no está —o no vinieron—
    se buscan candidatos por texto y se puntúan con texto y números.

    `factor` es el del alias (`alias.factor`), y `None` cuando no resolvió por
    alias: sin alias no hay un factor aprendido, y proponer uno es cosa de la
    pantalla. Va afuera de `candidatos` a propósito: la lista es lo que se
    guarda en `busqueda`, y el factor no es una señal del ranking.

    Puede devolver menos de `k`, o ninguno: si el texto no propone nada, no
    se rellena.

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
            return {"via_alias": True, "factor": fila["factor"], "candidatos": [{
                "producto_id": fila["producto_id"], "nombre": fila["nombre"],
                "trgm": None, "fts": None, "jaccard_num": None, "score": None,
                "via": ["alias"], "rank": 1,
            }]}

    norm, nums = normalizar(consulta), numeros(consulta)
    if not norm:
        return {"via_alias": False, "factor": None, "candidatos": []}

    filas = filas_crudas(norm, umbral_trgm, cx)
    return {"via_alias": False, "factor": None,
            "candidatos": combinar(filas, nums, pesos)[:k]}


def filas_crudas(norm: str, umbral_trgm: float = UMBRAL_TRGM,
                 cx=None) -> list[dict]:
    """El paso 2 solo: las filas de SQL con sus señales crudas, sin puntuar.

    `norm` ya tiene que venir de `normalizar()`. Existe aparte de `buscar()`
    para `scripts/evaluar.py`, que trae las filas una vez y prueba sobre ellas
    varias variantes de pesos y umbral en Python.
    """
    with transaccion(cx) as cx_:
        cx_.execute(_UMBRAL, (str(umbral_trgm),))
        return cx_.execute(_CANDIDATOS, {"norm": norm}).fetchall()
