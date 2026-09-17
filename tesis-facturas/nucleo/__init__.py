"""nucleo — el contrato de salida y el aparato de medición. Lo comparten los dos pipelines.

Acá vive lo que hace que `ocr/` y `llm/` sean **comparables**: el formato canónico
del documento (`esquema`), cómo se lee un valor crudo (`valores`, `texto`), el
ground truth cargado a mano (`ground_truth`) y cómo se mide el resultado
(`evaluacion`). Si cada pipeline tuviera su propio esquema y su propia evaluación,
comparar uno con otro no querría decir nada.

Regla del paquete: **`nucleo` no importa a ningún pipeline, ni `paddleocr`, ni
`openai`.** Eso es lo que permite correr las pruebas y medir el corpus entero sin
GPU y sin API key, replayeando salidas guardadas. El cliente de la API vive en
`api.py`, en la raíz, justamente para no romper esta propiedad.

Las dependencias adentro del paquete van en una sola dirección y no hay ciclos:

    texto → valores → esquema → ground_truth / evaluacion

Se importan los módulos por su nombre, no desde acá:

    from nucleo.esquema import CAMPOS_ITEM, documento_vacio
    from nucleo.evaluacion import comparar_items
"""
