"""ocr — pipeline A: la factura leída con visión + PaddleOCR + geometría.

    imagen original
       ↓  vision      LLM de visión → bounding box de la tabla de items
       ↓  imagen      orientación, enderezado, recorte + zoom
       ↓  paddle      PaddleOCR → texto con coordenadas
       ↓  filas       agrupado por y
       ↓  grilla + encabezado + items   → documento canónico
    doc {items, totales}

La idea es que el LLM haga sólo una cosa —ubicar la tabla— y que el OCR trabaje
sobre una imagen limpia. Los números nunca pasan por un modelo.

Regla: **este paquete no importa nada de `llm/`, y `llm/` no importa nada de acá.**
Los dos hablan con `nucleo` (el contrato y la medición) y con `api` (el cliente), y
producen el mismo `doc`, que es lo que los hace comparables.

Dos entradas, una por cada cosa que se hace con el pipeline:

    from ocr.pipeline import procesar        # correrlo
    from ocr.banco import resumen            # medirlo

Este `__init__` está vacío a propósito: importar `ocr.paddle` no tiene que
arrastrar `ocr.pipeline`, para que el paso 5 se siga midiendo sin paddle instalado.
"""
