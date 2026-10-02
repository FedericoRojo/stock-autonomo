"""llm.py — una llamada a un LLM de NVIDIA que devuelve JSON, con caché y reintentos.

    from app.llm import pedir_json
    sobre = pedir_json(mensajes, esquema, "pedidos", modelo, DIR_CRUDO, firma)
    sobre["crudo"]   # el texto que devolvió el modelo, o None si falló

Es lo que `app/enriquecer.py` hace adentro de `pedir_lote`, sacado para los que
vinieron después (`scripts/alias.py`, `app/interpretar.py`). `enriquecer` no lo
usa a propósito: su clave de caché es la que midió `scripts/atributos.py`, y
moverla invalidaría esas respuestas.

La respuesta CRUDA queda en `dir_crudo`, con la `firma` en la clave: quien llama
pone en la firma todo lo que cambia la respuesta (prompt, ejemplos, entrada), y
un prompt nuevo nunca reusa una respuesta vieja. Reintenta 429, 5xx y timeouts
con espera creciente; un 4xx es un pedido mal armado y no se reintenta.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from .entorno import DIR_DATOS  # noqa: F401,I001  (el .env antes que `api`)

from api import get_client

from .enriquecer import EXTRA

__all__ = ["pedir_json"]


def _ruta(dir_crudo: Path, firma: list, modelo: str) -> Path:
    # `[modelo, *firma]` y no `[modelo, firma]`: es la clave que usaba
    # `scripts/alias.py` antes de mudarse acá, y así sus respuestas siguen valiendo.
    h = hashlib.sha1(json.dumps([modelo, *firma], ensure_ascii=False)
                     .encode("utf-8")).hexdigest()[:16]
    return dir_crudo / f"{h}_{modelo.replace('/', '_')}.json"


def pedir_json(mensajes: list[dict], esquema: dict, nombre: str, modelo: str,
               dir_crudo: Path, firma: list, max_tokens: int = 1024,
               reintentos: int = 3, timeout: float = 300) -> dict:
    """Una llamada → el sobre `{crudo, latencia_s, intentos, cache, ...}`.

    `crudo` es None si no hubo respuesta; `error` dice por qué.
    """
    import openai

    ruta = _ruta(dir_crudo, firma, modelo)
    if ruta.exists():
        return {**json.loads(ruta.read_text(encoding="utf-8")), "cache": True}

    cliente = get_client().with_options(timeout=timeout, max_retries=0)
    error = None
    for intento in range(1, reintentos + 2):
        t0 = time.time()
        try:
            r = cliente.chat.completions.create(
                model=modelo, messages=mensajes, temperature=0, max_tokens=max_tokens,
                response_format={"type": "json_schema", "json_schema": {
                    "name": nombre, "schema": esquema, "strict": True}},
                extra_body=EXTRA.get(modelo))
        except (openai.APIStatusError, openai.APIConnectionError) as e:
            codigo = getattr(e, "status_code", None)
            error = f"{codigo} {str(e)[:200]}"
            if codigo is None or codigo == 429 or codigo >= 500:
                time.sleep(5 * intento ** 2)
                continue
            break
        sobre = {"modelo": modelo, "intentos": intento,
                 "latencia_s": round(time.time() - t0, 2),
                 "crudo": r.choices[0].message.content,
                 "fecha": datetime.now().astimezone().isoformat(timespec="seconds")}
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(sobre, ensure_ascii=False, indent=1), encoding="utf-8")
        return {**sobre, "cache": False}
    return {"modelo": modelo, "crudo": None, "error": error, "cache": False}
