"""llm — pipeline B: la factura leída directamente por un LLM multimodal.

    imagen original
       ↓  prompt + extraccion    una llamada: la foto entra, el JSON sale
    doc {items, totales}

Es la contracara del pipeline A: allá el LLM hace una sola cosa (ubicar la tabla)
y los números nunca pasan por el modelo; acá el modelo hace todo, números
incluidos. Cuál de los dos gana, y en qué campos, es la pregunta de la tesis.

Regla: **este paquete no importa nada de `ocr/`, y `ocr/` no importa nada de acá.**
Los dos hablan con `nucleo` (el contrato y la medición) y con `api` (el cliente),
y producen el mismo `doc`, que es lo que los hace comparables.

Lo que hay que tener presente al tocarlo: la llamada **no es determinista**. Por
eso `extraccion` guarda la respuesta cruda en `data/llm/` y todo lo demás corre
sobre ese caché. Después de cambiar `prompt.py` hay que refrescarlo, o se estará
midiendo el experimento anterior.

Dos entradas, igual que en `ocr/`:

    from llm.pipeline import extraer         # correrlo
    from llm.banco import resumen            # medirlo

Este pipeline corre local: no necesita GPU, sólo `NANO_GPT_API_KEY` (la del
modelo por defecto) y `requirements-llm.txt`.
"""
