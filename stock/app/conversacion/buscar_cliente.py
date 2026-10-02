"""buscar_cliente.py — un pedido de cliente → los productos que pueden ser.

    from app.conversacion.buscar_cliente import buscar_pedido
    buscar_pedido({"texto": "algo para alumbrar"}, k=20)

Etapa 1.4 del plan de búsqueda conversacional. Es la búsqueda para lo que
escribe un cliente, al lado de `buscar()` —que es para lo que imprime una
factura— y sin tocarla: la carga de facturas y sus mediciones no cambian.

Dos listas y una fusión
-----------------------
    léxica     `filas_crudas()` + `combinar()` de `app/catalogo/buscar.py` sobre el
               texto normalizado: trigramas y full-text, que ahora también ve
               los alias de `texto_busqueda` ("plasticola").
    vectorial  coseno entre el embedding de la consulta (`query`) y el de cada
               producto (`passage`), sólo contra productos embebidos con el
               MISMO modelo (`embedding_modelo`).
    fusión     Reciprocal Rank Fusion: score = Σ 1 / (K_RRF + rank) sobre las
               listas en las que aparece. Trabaja con puestos y no con
               puntajes, así que no hace falta llevar el score léxico y el
               coseno a una misma escala. K_RRF = 60 es el valor del paper
               original y el default habitual.

`modo` elige una sola lista o la fusión: es lo que mide la ablación de
`scripts/consultas.py`.

La vectorial SIEMPRE devuelve algo: el producto más parecido existe aunque no
sea lo que se pidió. Por eso cada candidato lleva su `cos`: decidir "no lo
tenemos" con un umbral es trabajo de etapas posteriores, y esta trae el dato.
"""

from __future__ import annotations

from ..base.db import transaccion
from ..catalogo.buscar import combinar, filas_crudas
from ..catalogo.normalizar import normalizar, numeros
from .embeddings import MODELO_EMBEDDINGS, embeber, literal

__all__ = ["K_RRF", "N_VECTORIAL", "MODOS", "fusionar", "buscar_pedido"]

K_RRF = 60
N_VECTORIAL = 50
MODOS = ("lexica", "vectorial", "hibrido")

_VECTORIAL = """
    SELECT id AS producto_id, nombre,
           1 - (embedding <=> %(q)s::vector) AS cos
      FROM producto
     WHERE embedding_modelo = %(modelo)s
     ORDER BY embedding <=> %(q)s::vector, id
     LIMIT %(n)s
"""


def fusionar(lexica: list[dict], vectorial: list[dict], k_rrf: int = K_RRF) -> list[dict]:
    """Las dos listas ya ordenadas → una, por RRF, con `rank` desde 1.

    Cada candidato lleva `rank_lex` y `rank_vec` (None si no vino por esa
    lista), `cos` y `score`. Desempate por `producto_id`, como en `combinar()`,
    para que dos corridas den el mismo orden.
    """
    por_id: dict[int, dict] = {}
    for fuente, lista in (("lex", lexica), ("vec", vectorial)):
        for i, c in enumerate(lista, 1):
            d = por_id.setdefault(c["producto_id"], {
                "producto_id": c["producto_id"], "nombre": c["nombre"],
                "rank_lex": None, "rank_vec": None, "cos": None, "score": 0.0})
            d[f"rank_{fuente}"] = i
            d["score"] += 1 / (k_rrf + i)
            if fuente == "vec":
                d["cos"] = round(float(c["cos"]), 4)
    salida = sorted(por_id.values(), key=lambda d: (-d["score"], d["producto_id"]))
    for i, d in enumerate(salida, 1):
        d["score"] = round(d["score"], 6)
        d["via"] = [f for f in ("lex", "vec") if d[f"rank_{f}"] is not None]
        d["rank"] = i
    return salida


def buscar_pedido(pedido: dict, k: int = 20, modo: str = "hibrido",
                  modelo: str = MODELO_EMBEDDINGS, cx=None) -> list[dict]:
    """Un pedido (`{"texto": ...}`, lo que devuelve `interpretar`) → top-k.

    Puede devolver menos de `k`, o ninguno en `lexica` si el texto no propone
    nada.
    """
    if modo not in MODOS:
        raise ValueError(f"modo tiene que ser uno de {MODOS}, no {modo!r}")
    texto = pedido["texto"]
    lexica, vectorial = [], []
    with transaccion(cx) as cx_:
        if modo in ("lexica", "hibrido") and normalizar(texto):
            lexica = combinar(filas_crudas(normalizar(texto), cx=cx_), numeros(texto))
        if modo in ("vectorial", "hibrido"):
            q = literal(embeber([texto], tipo="query", modelo=modelo)[0])
            vectorial = cx_.execute(_VECTORIAL, {"q": q, "modelo": modelo,
                                                  "n": N_VECTORIAL}).fetchall()
    return fusionar(lexica, vectorial)[:k]
