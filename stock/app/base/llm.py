"""llm.py — una llamada a un LLM de NVIDIA que devuelve JSON, con caché y reintentos.

    from app.base.llm import pedir_json
    sobre = pedir_json(mensajes, esquema, "pedidos", modelo, DIR_CRUDO, firma)
    sobre["crudo"]   # el texto que devolvió el modelo, o None si falló

Es lo que `app/facturas/enriquecer.py` hace adentro de `pedir_lote`, sacado para los que
vinieron después (`scripts/alias.py`, `app/conversacion/interpretar.py`). `enriquecer` no lo
usa a propósito: su clave de caché es la que midió `scripts/atributos.py`, y
moverla invalidaría esas respuestas.

La respuesta CRUDA queda en `dir_crudo`, con la `firma` en la clave: quien llama
pone en la firma todo lo que cambia la respuesta (prompt, ejemplos, entrada), y
un prompt nuevo nunca reusa una respuesta vieja. Reintenta 429, 5xx y timeouts
con espera creciente; un 4xx es un pedido mal armado y no se reintenta.

Acá vive también lo que comparten todos los que llaman a un LLM: el modelo por
defecto (`MODELO_ENRIQUECER`, que `interpretar` y `facetas` toman como default
propio), lo propio de cada modelo (`EXTRA`) y qué cuenta como respuesta vacía
(`nulo`). Vivían en `enriquecer.py`, que fue el primero en llamar al modelo, y
eso hacía que este módulo —y la búsqueda conversacional— dependieran de él.

**Groq** (06/10/2026). Un modelo con el prefijo `groq:` (`groq:qwen/qwen3.8-27b`)
va a Groq Cloud en vez de NVIDIA, con `GROQ_API_KEY`: Qwen contesta
`interpretar` en ~0,4 s contra 16,7 s de Gemma. Dos diferencias:
  - En modo estricto Groq exige `additionalProperties: false` en cada objeto
    del esquema; `estricto()` se lo agrega, sin tocar el esquema de quien llama.
  - Plan gratuito: 1000 llamadas por día y 8000 tokens por minuto, y el cupo de
    tokens descuenta el `max_tokens` pedido, no lo usado. Un 429 trae
    `retry-after`, y se espera eso (hasta `ESPERA_MAX` s) en vez de la espera
    fija. Medido el 06/10/2026 contra los encabezados `x-ratelimit-*`.
El prefijo queda en la clave del caché: una respuesta de Groq nunca se confunde
con una de NVIDIA del mismo modelo.

**Herramientas** (etapa 4, α). `pedir_herramientas` es la misma llamada, con
la misma caché y los mismos reintentos, pero con `tools` en vez de un esquema
de respuesta: devuelve el mensaje del modelo (texto y llamadas a herramientas)
y los tokens usados. Quien llama arma la vuelta de las herramientas.

**`tool_use_failed`** (etapa 7.2, α2). Con `tool_choice="required"`, si el
modelo escribe texto en vez de llamar a una herramienta, Groq contesta un 400
con `code: "tool_use_failed"` y lo que intentó escribir en `failed_generation`.
Es una falla del modelo, no del proveedor: no se reintenta (con temperatura 0
saldría igual), el sobre trae `falla_modelo` y `texto_fallido`, y se guarda en
el caché como cualquier respuesta, para que una corrida repetida dé lo mismo.
La forma es la documentada por Groq: la prueba previa (7.1) no la pudo provocar.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

from .entorno import DIR_DATOS  # noqa: F401,I001  (el .env antes que `api`)

from api import get_client

__all__ = ["MODELO_ENRIQUECER", "EXTRA", "NULOS", "nulo", "pedir_json", "pedir_herramientas",
           "PREFIJO_GROQ", "proveedor", "estricto"]

# El modelo por defecto. La variable conserva el nombre con el que nació
# (`enriquecer.py` fue el primero en usarla) para no romper ningún `.env`.
MODELO_ENRIQUECER = os.environ.get("MODELO_ENRIQUECER", "google/gemma-4-31b-it")

# Lo propio de cada modelo. Nemotron razona en texto plano ANTES del JSON: sin
# apagarlo gastó los 1024 tokens pensando y no llegó a contestar. GLM razona
# aparte (`reasoning_content`) pero contra el mismo `max_tokens`: con el
# razonamiento prendido cortó los lotes vacíos o a la mitad, y un renglón
# suelto tardó 55 s contra 8 s apagado.
_SIN_RAZONAR = {"chat_template_kwargs": {"enable_thinking": False}}
EXTRA = {"nvidia/nemotron-3.5-lightning-30b-a3b": _SIN_RAZONAR,
         "z-ai/glm-5.3-flash": _SIN_RAZONAR,
         # Qwen 3.8 razona por defecto; `none` lo apaga y contesta directo.
         "groq:qwen/qwen3.8-27b": {"reasoning_effort": "none"}}

PREFIJO_GROQ = "groq:"
URL_GROQ = "https://api.groq.com/openai/v1"
ESPERA_MAX = 120   # segundos: un retry-after más largo es el límite diario, no el del minuto

# Lo que un modelo devuelve cuando quiere decir "no hay".
NULOS = {"", "null", "none", "n/a", "na", "ninguno", "ninguna", "sin marca", "-"}


def nulo(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NULOS)


def _ruta(dir_crudo: Path, firma: list, modelo: str) -> Path:
    # `[modelo, *firma]` y no `[modelo, firma]`: es la clave que usaba
    # `scripts/alias.py` antes de mudarse acá, y así sus respuestas siguen valiendo.
    h = hashlib.sha1(json.dumps([modelo, *firma], ensure_ascii=False)
                     .encode("utf-8")).hexdigest()[:16]
    return dir_crudo / f"{h}_{modelo.replace('/', '_').replace(':', '_')}.json"


def _guardar(ruta: Path, sobre: dict) -> dict:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(sobre, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**sobre, "cache": False}


def proveedor(modelo: str) -> tuple[str, str]:
    """`groq:qwen/x` → `("groq", "qwen/x")`; cualquier otro → `("nvidia", modelo)`."""
    if modelo.startswith(PREFIJO_GROQ):
        return "groq", modelo[len(PREFIJO_GROQ):]
    return "nvidia", modelo


def estricto(esquema):
    """Una copia del esquema con `additionalProperties: false` en cada objeto."""
    if isinstance(esquema, dict):
        salida = {k: estricto(v) for k, v in esquema.items()}
        if salida.get("type") == "object":
            salida.setdefault("additionalProperties", False)
        return salida
    if isinstance(esquema, list):
        return [estricto(v) for v in esquema]
    return esquema


def _cliente(nombre: str):
    if nombre == "groq":
        from openai import OpenAI
        clave = os.environ.get("GROQ_API_KEY")
        if not clave:
            raise RuntimeError("falta GROQ_API_KEY en stock/.env para usar un modelo groq:")
        return OpenAI(api_key=clave, base_url=URL_GROQ)
    return get_client()


def _espera(e, intento: int) -> float | None:
    """Cuánto esperar antes de reintentar, o None si no hay que reintentar:
    un 4xx que no es 429 es un pedido mal armado y saldría igual."""
    codigo = getattr(e, "status_code", None)
    if codigo is not None and codigo < 500 and codigo != 429:
        return None
    if codigo == 429:
        respuesta = getattr(e, "response", None)
        pedido = respuesta.headers.get("retry-after") if respuesta is not None else None
        try:
            return min(float(pedido) + 1, ESPERA_MAX)
        except (TypeError, ValueError):
            pass
    return 5 * intento ** 2


def _uso(r) -> dict:
    u = r.usage
    return {"entrada": getattr(u, "prompt_tokens", None),
            "salida": getattr(u, "completion_tokens", None)}


def _llamar_json(mensajes, esquema, nombre, modelo, max_tokens, reintentos,
                 timeout) -> tuple[dict | None, str | None]:
    """La llamada con reintentos → (sobre sin `cache`, None) o (None, error)."""
    import openai

    proveedor_, modelo_api = proveedor(modelo)
    cliente = _cliente(proveedor_).with_options(timeout=timeout, max_retries=0)
    if proveedor_ == "groq":
        esquema = estricto(esquema)
    error, espera = None, 0
    for intento in range(1, reintentos + 2):
        time.sleep(espera)   # la que pidió la falla anterior; tras la última no se espera
        t0 = time.time()
        try:
            r = cliente.chat.completions.create(
                model=modelo_api, messages=mensajes, temperature=0, max_tokens=max_tokens,
                response_format={"type": "json_schema", "json_schema": {
                    "name": nombre, "schema": esquema, "strict": True}},
                extra_body=EXTRA.get(modelo))
        except (openai.APIStatusError, openai.APIConnectionError) as e:
            codigo = getattr(e, "status_code", None)
            error = f"{codigo} {str(e)[:200]}"
            espera = _espera(e, intento)
            if espera is None:
                break
            continue
        return {"modelo": modelo, "intentos": intento,
                "latencia_s": round(time.time() - t0, 2),
                "crudo": r.choices[0].message.content, "uso": _uso(r),
                "fecha": datetime.now().astimezone().isoformat(timespec="seconds")}, None
    return None, error


def _falta_uso(guardado: dict) -> bool:
    """Una respuesta guardada antes del 06/10/2026: tiene `crudo` pero no `uso`."""
    return not guardado.get("uso") and guardado.get("crudo") is not None


def _completar_uso(ruta: Path, guardado: dict, llamar) -> None:
    """Repite la llamada SÓLO para medir tokens; `crudo` sigue siendo el guardado."""
    otra, _ = llamar()
    if otra:
        guardado["uso"] = otra["uso"]
        guardado["uso_completado"] = otra["fecha"]
        _guardar(ruta, guardado)


def pedir_json(mensajes: list[dict], esquema: dict, nombre: str, modelo: str,
               dir_crudo: Path, firma: list, max_tokens: int = 1024,
               reintentos: int = 3, timeout: float = 300,
               completar_uso: bool = False) -> dict:
    """Una llamada → el sobre `{crudo, uso, latencia_s, intentos, cache, ...}`.

    `crudo` es None si no hubo respuesta; `error` dice por qué. `uso` son los
    tokens (`{entrada, salida}`); las respuestas guardadas antes del
    06/10/2026 no lo tienen.

    `completar_uso` (etapa 5.4, para medir los tokens de β): si la respuesta
    está en el caché sin `uso`, se repite la llamada SÓLO para medirlos. La
    respuesta sigue siendo la guardada —el resultado no cambia—, se le agrega
    el `uso` y la próxima vez ya no se repite.
    """
    def llamar():
        return _llamar_json(mensajes, esquema, nombre, modelo, max_tokens,
                            reintentos, timeout)

    ruta = _ruta(dir_crudo, firma, modelo)
    if ruta.exists():
        guardado = json.loads(ruta.read_text(encoding="utf-8"))
        if completar_uso and _falta_uso(guardado):
            _completar_uso(ruta, guardado, llamar)
        return {**guardado, "cache": True}

    sobre, error = llamar()
    if sobre is None:
        return {"modelo": modelo, "crudo": None, "error": error, "cache": False}
    return _guardar(ruta, sobre)


def _tool_use_failed(e) -> dict | None:
    """El cuerpo del 400 `tool_use_failed`, o None si el error es otro. El SDK
    deja en `body` lo de adentro de `{"error": ...}`; se aceptan las dos formas."""
    cuerpo = getattr(e, "body", None)
    if isinstance(cuerpo, dict) and isinstance(cuerpo.get("error"), dict):
        cuerpo = cuerpo["error"]
    if (getattr(e, "status_code", None) == 400 and isinstance(cuerpo, dict)
            and cuerpo.get("code") == "tool_use_failed"):
        return cuerpo
    return None


def pedir_herramientas(mensajes: list[dict], herramientas: list[dict], tool_choice,
                       modelo: str, dir_crudo: Path, firma: list, max_tokens: int = 300,
                       reintentos: int = 3, timeout: float = 120) -> dict:
    """Una llamada con herramientas → el sobre
    `{mensaje: {content, tool_calls: [{id, nombre, argumentos}]}, uso: {entrada,
    salida}, latencia_s, intentos, cache}`.

    `argumentos` es el JSON tal como lo escribió el modelo, sin validar.
    `mensaje` es None si no hubo respuesta; `error` dice por qué. Si fue un
    `tool_use_failed`, el sobre trae además `falla_modelo` y `texto_fallido` y
    queda en el caché. Las herramientas van como vienen: tienen que traer ya
    el esquema estricto.
    """
    import openai

    ruta = _ruta(dir_crudo, firma, modelo)
    if ruta.exists():
        return {**json.loads(ruta.read_text(encoding="utf-8")), "cache": True}

    nombre, modelo_api = proveedor(modelo)
    cliente = _cliente(nombre).with_options(timeout=timeout, max_retries=0)
    error, espera = None, 0
    for intento in range(1, reintentos + 2):
        time.sleep(espera)   # la que pidió la falla anterior; tras la última no se espera
        t0 = time.time()
        try:
            r = cliente.chat.completions.create(
                model=modelo_api, messages=mensajes, tools=herramientas,
                tool_choice=tool_choice, temperature=0, max_tokens=max_tokens,
                extra_body=EXTRA.get(modelo))
        except (openai.APIStatusError, openai.APIConnectionError) as e:
            codigo = getattr(e, "status_code", None)
            fallida = _tool_use_failed(e)
            if fallida is not None:
                return _guardar(ruta, {
                    "modelo": modelo, "intentos": intento,
                    "latencia_s": round(time.time() - t0, 2), "mensaje": None,
                    "falla_modelo": "tool_use_failed",
                    "texto_fallido": fallida.get("failed_generation"),
                    "error": "400 tool_use_failed", "uso": None,
                    "fecha": datetime.now().astimezone().isoformat(timespec="seconds")})
            error = f"{codigo} {str(e)[:200]}"
            espera = _espera(e, intento)
            if espera is None:
                break
            continue
        m = r.choices[0].message
        return _guardar(ruta, {
            "modelo": modelo, "intentos": intento,
            "latencia_s": round(time.time() - t0, 2),
            "mensaje": {"content": m.content,
                        "tool_calls": [{"id": c.id, "nombre": c.function.name,
                                        "argumentos": c.function.arguments}
                                       for c in m.tool_calls or []]},
            "uso": _uso(r),
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds")})
    return {"modelo": modelo, "mensaje": None, "error": error, "cache": False}
