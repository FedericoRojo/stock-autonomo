"""llm_encabezado.py — el nivel 2: los títulos de columna, resueltos por un LLM.

Se le mandan únicamente los textos de la fila de encabezados: una llamada de
~100 tokens, independiente de la cantidad de filas (factura2 con 44 items
cuesta lo mismo que factura4 con 1). Los números nunca pasan por el modelo,
que es donde un modelo chico alucina caro y sin dejar rastro.

Es el respaldo de `encabezado.py`, no su reemplazo: quien decide si vale la
pena pagarlo es `items.estandarizar`, y en los formatos que ya conocemos no
debería dispararse nunca. Vive en su propio módulo justamente para que esa
decisión sea visible y para que el resto del paso 5 se pueda probar y medir
sin API key — `vision` se importa adentro de la función, no acá arriba.
"""

from __future__ import annotations

import json
import re

from esquema import CAMPOS_ITEM
from grilla import x0
from texto import clave

__all__ = ["MODELO_TEXTO", "PROMPT_ENCABEZADO", "mapear_encabezado_llm"]

MODELO_TEXTO = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"

PROMPT_ENCABEZADO = (
    "Te paso los encabezados de columna de la tabla de items de una factura "
    "argentina, numerados de izquierda a derecha, tal como los leyó un OCR "
    "(pueden tener errores de lectura).\n"
    "Asigná a cada uno el campo canónico que le corresponde, eligiendo de "
    "esta lista: {campos}.\n"
    "Si un encabezado no corresponde a ninguno, omitilo. No inventes campos.\n"
    "Respondé SOLO con un objeto JSON {{\"<indice>\": \"<campo>\"}}, "
    "sin markdown ni explicación.\n\n"
    "Encabezados:\n{encabezados}"
)


def mapear_encabezado_llm(fila: list[dict], modelo: str = MODELO_TEXTO,
                          verbose: bool = True) -> dict[int, str]:
    """Encabezados → mapeo, pidiéndoselo a un LLM de texto."""
    from vision import get_client            # import tardío: el paso 5 solo no
                                             # necesita openai ni paddle
    orden = sorted(fila, key=x0)
    listado = "\n".join(f"{i}: {c['txt']}" for i, c in enumerate(orden))
    campos = ", ".join(CAMPOS_ITEM)

    rta = get_client().chat.completions.create(
        model=modelo,
        messages=[{"role": "user", "content": PROMPT_ENCABEZADO.format(
            campos=campos, encabezados=listado)}],
        max_tokens=256, temperature=0.0,
        extra_body={"top_k": 1, "chat_template_kwargs": {"enable_thinking": False}},
    ).choices[0].message.content

    m = re.search(r"\{.*\}", rta.replace("```json", "").replace("```", ""), re.S)
    if not m:
        if verbose:
            print(f"[encabezado-llm] no hay JSON en la respuesta: {rta[:200]}")
        return {}
    try:
        crudo = json.loads(m.group())
    except json.JSONDecodeError as e:
        if verbose:
            print(f"[encabezado-llm] JSON inválido ({e})")
        return {}

    mapa, usados = {}, set()
    for k, v in crudo.items():
        if not str(k).strip().isdigit():
            continue
        campo = clave(v)
        campo = next((c for c in CAMPOS_ITEM if clave(c) == campo), None)
        if campo and campo not in usados:
            mapa[int(k)] = campo
            usados.add(campo)
    return mapa
