"""filtrar.py — un pedido y los candidatos de la búsqueda → los que encajan.

    from app.conversacion.filtrar import filtrar, unir
    r = filtrar(unir(["cartulina verde", "la verde pastel"]), candidatos)
    r["encajan"]  # → [55]   (producto_id, en el orden de la búsqueda; puede ser [])

Etapa 5.2 del plan de búsqueda conversacional (B4 del doc). La búsqueda
siempre trae algo: la vectorial devuelve el producto más parecido aunque no sea
lo que se pidió, y el umbral de coseno para "no lo tenemos" no alcanzó en la
etapa 1 (AUC 0,933). En β, un LLM mira el pedido y los candidatos y dice
cuáles podrían ser lo pedido. Sólo elige entre los que trajo la búsqueda: un id
que no se le mandó se descarta, así que no puede aparecer un producto inventado.

Con lo que queda decide el código (etapa 5.4): 0 → "no lo tenemos", 1 →
responder, 2 a 4 → listar, 5 o más → preguntar.

Los candidatos son dicts con `producto_id` y `nombre` (lo que devuelve
`buscar_pedido`), y opcionalmente las columnas de `producto`; al LLM le llegan
con `entrada()` de facetas: ids 1..n, por las mismas razones.

El texto del pedido se acumula entre turnos ("cartulina verde" + "la verde
pastel"): `unir()` es la forma, y el prompt la explica.
"""

from __future__ import annotations

import json
import os

from ..base.entorno import DIR_DATOS  # noqa: I001

from api import extraer_json

from ..base.llm import pedir_json
from .facetas import entrada

__all__ = ["MODELO_FILTRAR", "SEPARADOR", "SISTEMA", "EJEMPLOS", "unir", "mensajes",
           "validar", "filtrar"]

MODELO_FILTRAR = os.environ.get("MODELO_FILTRAR", "groq:qwen/qwen3.8-27b")
DIR_CRUDO = DIR_DATOS / "filtrar" / "crudo"
SEPARADOR = " / "

SISTEMA = """Atendés el WhatsApp de un local multirubro de Argentina: \
librería, algo de electrónica y juguetería. Un cliente pidió un producto y la \
búsqueda del catálogo trajo una lista de productos. La búsqueda siempre trae \
algo, aunque el local no tenga lo que se pidió: puede haber productos que no \
tienen nada que ver.

Recibís un objeto JSON con:
- "pedido": lo que pidió el cliente, con sus palabras. Si aclaró en varios \
mensajes, vienen uno detrás del otro separados por " / ", del primero al \
último: son aclaraciones del mismo producto, y si se contradicen vale la última.
- "productos": la lista, cada uno con un "id" y su "nombre" tal como figura en \
la factura del proveedor (mayúsculas, abreviado, a veces cortado al final).

Devolvés los ids de los productos que podrían ser lo que pide el cliente.

Reglas:
- Si el pedido es genérico ("un cuaderno"), van todos los de ese tipo.
- Si el pedido dice color, marca, medida, modelo u otra característica, van \
sólo los que la cumplen y los que no dicen ese dato en el nombre (pueden \
cumplirla). Los que dicen otro valor, no.
- Si el cliente describe para qué lo quiere, van los productos que sirven para eso.
- Si ninguno es lo que pide, la lista va vacía. No elijas el más parecido.

Devolvés SOLO un objeto JSON con esta forma:
{"encajan": [int]}"""

# Productos que no están en el catálogo: enseñan la forma, no las respuestas.
_GLOBOS = [
    {"producto_id": 1, "nombre": "GLOBO PERLADO N° 12 X 50 U ROJO"},
    {"producto_id": 2, "nombre": "GLOBO PERLADO N° 9 X 50 U ROJO"},
    {"producto_id": 3, "nombre": "(4471) GLOBO METALIZADO ESTRELLA DORADO 45 CM"},
    {"producto_id": 4, "nombre": "GLOBO PERLADO Nº12 X 50 U AZU"},
    {"producto_id": 5, "nombre": "GLOBO LATEX N° 9 X 25 U"},
    {"producto_id": 6, "nombre": "SERPENTINA METALIZADA X 10"},
]
EJEMPLOS = [
    ("globos rojos", _GLOBOS, [1, 2, 5]),
    ("globos" + SEPARADOR + "los metalizados, la estrella", _GLOBOS, [3]),
    ("una piñata para un cumple", _GLOBOS, []),
]

ESQUEMA = {
    "type": "object", "required": ["encajan"],
    "properties": {"encajan": {"type": "array", "items": {"type": "integer"}}},
}


def unir(textos: list[str]) -> str:
    """Los textos de un pedido, del primero al último → el pedido acumulado."""
    return SEPARADOR.join(" ".join(t.split()) for t in textos if t and t.strip())


def _usuario(texto: str, candidatos: list[dict]) -> str:
    return json.dumps({"pedido": texto, "productos": entrada(candidatos)},
                      ensure_ascii=False)


def mensajes(texto: str, candidatos: list[dict]) -> list[dict]:
    """El sistema, cada ejemplo como un turno resuelto, y el pedido."""
    salida = [{"role": "system", "content": SISTEMA}]
    for t, prods, encajan in EJEMPLOS:
        salida += [{"role": "user", "content": _usuario(t, prods)},
                   {"role": "assistant", "content": json.dumps({"encajan": encajan})}]
    return salida + [{"role": "user", "content": _usuario(texto, candidatos)}]


def validar(crudo: str | None, ids: list[int]) -> tuple[list[int] | None, list[str]]:
    """Respuesta cruda → (producto_ids que encajan, avisos). `ids` son los
    `producto_id` en el orden en que se mandaron (el 1 del LLM es `ids[0]`).

    Salen en el orden de la búsqueda, no en el que los dijo el modelo. Un id
    fuera de 1..n, o repetido, se descarta con aviso. `None` si no hubo JSON
    usable.
    """
    doc = extraer_json(crudo or "", verbose=False)
    lista = doc.get("encajan") if isinstance(doc, dict) else None
    if not isinstance(lista, list):
        return None, ["respuesta sin JSON válido"]
    elegidos, avisos = set(), []
    for i in lista:
        if isinstance(i, bool) or not isinstance(i, int) or not 1 <= i <= len(ids):
            avisos.append(f"id fuera de la lista: {i!r}")
            continue
        if i in elegidos:
            avisos.append(f"id repetido: {i}")
            continue
        elegidos.add(i)
    return [ids[i - 1] for i in sorted(elegidos)], avisos


def filtrar(texto: str, candidatos: list[dict], modelo: str = MODELO_FILTRAR,
            completar_uso: bool = False) -> dict:
    """El pedido y sus candidatos → `{"encajan": [...] | None, "avisos",
    "latencia_s", "cache", "modelo"}`.

    `encajan` es None cuando el modelo no respondió o no devolvió JSON: quien
    llama decide qué hacer. Sin candidatos no se llama al modelo. `uso` son los
    tokens; `completar_uso`, ver `pedir_json`.
    """
    if not candidatos:
        return {"encajan": [], "avisos": [], "modelo": modelo, "uso": None,
                "latencia_s": None, "cache": False}
    ids = [c["producto_id"] for c in candidatos]
    sobre = pedir_json(mensajes(texto, candidatos), ESQUEMA, "filtrar", modelo, DIR_CRUDO,
                       firma=[SISTEMA, EJEMPLOS, texto, entrada(candidatos)],
                       max_tokens=200, timeout=120, completar_uso=completar_uso)
    encajan, avisos = validar(sobre.get("crudo"), ids)
    if sobre.get("error"):
        avisos.insert(0, sobre["error"])
    return {"encajan": encajan, "avisos": avisos, "modelo": modelo, "uso": sobre.get("uso"),
            "latencia_s": sobre.get("latencia_s"), "cache": sobre.get("cache", False)}
