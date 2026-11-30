"""facetas.py — los candidatos de una consulta → en qué difieren.

    from app.conversacion.facetas import facetas, de_columnas, separacion
    r = facetas(productos)            # productos: filas de `producto` (ver abajo)
    r["facetas"]  # → [{"nombre": "figura", "valores": {99: "margarita", 103: None, ...}}, ...]

Etapa 2 del plan de búsqueda conversacional, reformulada el 02/10/2026. En vez
de una taxonomía cerrada con atributos por categoría —que alguien tendría que
definir y confirmar producto por producto—, las dimensiones en que difieren los
candidatos (facetas) se calculan en el momento, mirando sólo esos candidatos.
Nada se guarda en la base: los moldes de un proveedor se separan por figura y
medida aunque nadie haya definido nunca "figura".

Tres piezas:
    facetas       una llamada al LLM por conjunto de candidatos: las facetas y
                  el valor de cada candidato (None si el nombre no lo dice).
    de_columnas   la línea de base sin LLM: las mismas facetas armadas sólo con
                  las columnas `tipo / marca / color / contenido`. Es lo que la
                  base ya permitía, y contra eso se compara.
    separacion    cuántos candidatos quedan, en promedio, si se pregunta por
                  una faceta. Mide; la política de cuándo preguntar es de la
                  etapa 5.

Un candidato sin valor (None) NO se descarta con ninguna respuesta: nada
automático filtra, porque un dato faltante no puede esconder el producto.

Los productos son dicts con `producto_id` y `nombre`, y opcionalmente `tipo`,
`marca`, `color`, `contenido_valor`, `contenido_unidad` (las columnas de
`producto`). Al LLM los ids le llegan como 1..n, no como `producto_id`: son
más cortos, no dependen de la base y la clave del caché no cambia si se
restaura con otros ids.
"""

from __future__ import annotations

import json
import os
from itertools import combinations

from ..base.entorno import DIR_DATOS  # noqa: I001

from api import extraer_json

from ..base.llm import MODELO_ENRIQUECER, nulo, pedir_json

__all__ = ["MODELO_FACETAS", "MAX_FACETAS", "COLUMNAS", "SISTEMA", "EJEMPLO",
           "entrada", "validar", "facetas", "de_columnas", "separacion",
           "sin_separar", "contenido_texto"]

MODELO_FACETAS = os.environ.get("MODELO_FACETAS", MODELO_ENRIQUECER)
DIR_CRUDO = DIR_DATOS / "facetas" / "crudo"
MAX_FACETAS = 4
COLUMNAS = ("tipo", "marca", "color", "contenido")

SISTEMA = """Atendés el WhatsApp de un local multirubro de Argentina. Un \
cliente pidió algo y la búsqueda trajo varios productos que pueden ser. Antes \
de preguntarle cuál quiere, necesitás saber en qué se diferencian.

Recibís una lista JSON de productos, cada uno con un "id" y su "nombre" tal \
como figura en la factura del proveedor (mayúsculas, abreviado, a veces \
cortado al final). Algunos traen además "tipo", "marca", "color" o \
"contenido": son datos ya cargados, pueden faltar o estar escritos distinto \
entre productos.

Devolvés las FACETAS: las características en las que difieren los productos y \
que un cliente podría contestar en una pregunta ("¿de qué color?", "¿de qué \
marca?", "¿qué tipo de globo?"). Por cada faceta, el valor de CADA producto de \
la lista.

Reglas:
- nombre de la faceta: corto, en minúsculas ("color", "marca", "tipo de globo").
- valor: corto, en minúsculas, como lo diría un cliente. Completá palabras \
cortadas ("AZU" → "azul").
- Si dos productos tienen el mismo valor escrito de formas distintas, usá una \
sola forma para los dos.
- null si el nombre no dice ese dato. No inventes.
- Nunca uses códigos de artículo, números de catálogo, códigos entre \
paréntesis ni el proveedor: el cliente no los conoce.
- Sólo facetas con al menos dos valores distintos. Como mucho 4, de la que \
más separa a la que menos.

Devolvés SOLO un objeto JSON con esta forma:
{"facetas": [{"nombre": str, "valores": [{"id": int, "valor": str|null}]}]}"""

# Productos que no están en el catálogo: enseñan la forma, no las respuestas.
EJEMPLO = (
    [{"id": 1, "nombre": "GLOBO PERLADO N° 12 X 50 U ROJO"},
     {"id": 2, "nombre": "GLOBO PERLADO N° 9 X 50 U ROJO", "color": "rojo"},
     {"id": 3, "nombre": "(4471) GLOBO METALIZADO ESTRELLA DORADO 45 CM"},
     {"id": 4, "nombre": "GLOBO PERLADO Nº12 X 50 U AZU"}],
    {"facetas": [
        {"nombre": "tipo de globo", "valores": [
            {"id": 1, "valor": "perlado"}, {"id": 2, "valor": "perlado"},
            {"id": 3, "valor": "metalizado"}, {"id": 4, "valor": "perlado"}]},
        {"nombre": "tamaño", "valores": [
            {"id": 1, "valor": "nº 12"}, {"id": 2, "valor": "nº 9"},
            {"id": 3, "valor": "45 cm"}, {"id": 4, "valor": "nº 12"}]},
        {"nombre": "color", "valores": [
            {"id": 1, "valor": "rojo"}, {"id": 2, "valor": "rojo"},
            {"id": 3, "valor": "dorado"}, {"id": 4, "valor": "azul"}]},
    ]},
)

ESQUEMA = {
    "type": "object", "required": ["facetas"],
    "properties": {"facetas": {"type": "array", "maxItems": MAX_FACETAS, "items": {
        "type": "object", "required": ["nombre", "valores"],
        "properties": {
            "nombre": {"type": "string"},
            "valores": {"type": "array", "items": {
                "type": "object", "required": ["id", "valor"],
                "properties": {"id": {"type": "integer"},
                               "valor": {"type": ["string", "null"]}},
            }},
        },
    }}},
}


# --------------------------------------------------------------------------
# Puras: sin red, sin base
# --------------------------------------------------------------------------

def contenido_texto(p: dict) -> str | None:
    """`{contenido_valor: 200, contenido_unidad: "ml"}` → `"200 ml"`."""
    v, u = p.get("contenido_valor"), p.get("contenido_unidad")
    if v is None or not u:
        return None
    return f"{float(v):g} {u}"


def _valor(v) -> str | None:
    if not isinstance(v, str) or nulo(v):
        return None
    return " ".join(v.split()).lower()


def entrada(productos: list[dict]) -> list[dict]:
    """Lo que ve el LLM: id 1..n, nombre, y las columnas que estén cargadas."""
    salida = []
    for i, p in enumerate(productos, 1):
        d = {"id": i, "nombre": p["nombre"]}
        for c in ("tipo", "marca", "color"):
            if p.get(c):
                d[c] = p[c]
        if contenido_texto(p):
            d["contenido"] = contenido_texto(p)
        salida.append(d)
    return salida


def _mensajes(productos: list[dict]) -> list[dict]:
    ej_in, ej_out = EJEMPLO
    return [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": json.dumps(ej_in, ensure_ascii=False)},
        {"role": "assistant", "content": json.dumps(ej_out, ensure_ascii=False)},
        {"role": "user", "content": json.dumps(entrada(productos), ensure_ascii=False)},
    ]


def _utiles(lista: list[dict], avisos: list[str]) -> list[dict]:
    """Saca las facetas repetidas y las que no separan (menos de 2 valores)."""
    salida, vistos = [], set()
    for f in lista:
        if f["nombre"] in vistos:
            avisos.append(f"faceta repetida descartada: {f['nombre']!r}")
            continue
        distintos = {v for v in f["valores"].values() if v is not None}
        if len(distintos) < 2:
            avisos.append(f"faceta de un solo valor descartada: {f['nombre']!r}")
            continue
        vistos.add(f["nombre"])
        salida.append(f)
    return salida[:MAX_FACETAS]


def validar(crudo: str | None, ids: list[int]) -> tuple[list[dict] | None, list[str]]:
    """Respuesta cruda → (facetas, avisos). `ids` son los `producto_id`, en el
    orden en que se mandaron (el id 1 del LLM es `ids[0]`).

    Cada faceta sale con un valor para TODOS los ids: el que el LLM no nombró
    queda None. Un id que no se mandó, o repetido, se ignora con aviso.
    `None` si no hubo JSON usable.
    """
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("facetas") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return None, ["respuesta sin JSON válido"]
    facs, avisos = [], []
    for f in lista:
        if not isinstance(f, dict) or not _valor(f.get("nombre")):
            continue
        nombre = _valor(f["nombre"])
        valores = dict.fromkeys(ids)
        vistos = set()
        for v in f.get("valores") or []:
            i = v.get("id") if isinstance(v, dict) else None
            if not isinstance(i, int) or not 1 <= i <= len(ids):
                avisos.append(f"{nombre}: id fuera de la lista: {i!r}")
                continue
            if i in vistos:
                avisos.append(f"{nombre}: id repetido: {i}")
                continue
            vistos.add(i)
            valores[ids[i - 1]] = _valor(v.get("valor"))
        facs.append({"nombre": nombre, "valores": valores})
    return _utiles(facs, avisos), avisos


def de_columnas(productos: list[dict]) -> list[dict]:
    """La línea de base: una faceta por columna de `producto`, sin LLM."""
    facs = []
    for c in COLUMNAS:
        valores = {p["producto_id"]: (contenido_texto(p) if c == "contenido"
                                      else _valor(p.get(c)))
                   for p in productos}
        facs.append({"nombre": c, "valores": valores})
    return _utiles(facs, [])


def separacion(valores: dict) -> float:
    """Candidatos que quedan, en promedio, después de preguntar por esta faceta.

    Supone que cualquiera de los candidatos es igual de probable. Si el
    buscado tiene valor v, el cliente contesta v y quedan los que tienen v más
    los que no tienen valor (nada se descarta por un dato faltante). Si el
    buscado no tiene valor, la respuesta no ayuda y quedan todos.

        todos distintos, sin None → 1     todos iguales → n
    """
    n = len(valores)
    if not n:
        return 0.0
    vals = list(valores.values())
    sin = vals.count(None)
    cuenta: dict[str, int] = {}
    for v in vals:
        if v is not None:
            cuenta[v] = cuenta.get(v, 0) + 1
    return (sum(k * (k + sin) for k in cuenta.values()) + sin * n) / n


def sin_separar(facs: list[dict], ids: list[int]) -> list[tuple[int, int]]:
    """Los pares de ids que ninguna faceta separa.

    Dos productos quedan separados si en alguna faceta los dos tienen valor y
    es distinto. Un None contra un valor NO separa: preguntando por esa
    faceta, el del None sigue en carrera con cualquier respuesta.
    """
    def separa(f, a, b):
        va, vb = f["valores"].get(a), f["valores"].get(b)
        return va is not None and vb is not None and va != vb
    return [(a, b) for a, b in combinations(ids, 2)
            if not any(separa(f, a, b) for f in facs)]


# --------------------------------------------------------------------------
# La llamada
# --------------------------------------------------------------------------

def facetas(productos: list[dict], modelo: str = MODELO_FACETAS,
            completar_uso: bool = False) -> dict:
    """Los candidatos → `{"facetas": [...] | None, "avisos", "latencia_s", "cache", "modelo"}`.

    `facetas` es None cuando el modelo no respondió o no devolvió JSON. `uso`
    son los tokens; `completar_uso`, ver `pedir_json`.
    """
    ids = [p["producto_id"] for p in productos]
    sobre = pedir_json(_mensajes(productos), ESQUEMA, "facetas", modelo, DIR_CRUDO,
                       firma=[SISTEMA, EJEMPLO, entrada(productos)],
                       max_tokens=2000, timeout=180, completar_uso=completar_uso)
    facs, avisos = validar(sobre.get("crudo"), ids)
    if sobre.get("error"):
        avisos.insert(0, sobre["error"])
    return {"facetas": facs, "avisos": avisos, "modelo": modelo, "uso": sobre.get("uso"),
            "latencia_s": sobre.get("latencia_s"), "cache": sobre.get("cache", False)}
