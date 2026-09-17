# ocr/ — pipeline A: visión + PaddleOCR + geometría

```
imagen original
   ↓  vision      LLM de visión → bounding box de la tabla de items
   ↓  imagen      orientación (EXIF), enderezado, recorte + zoom + borde
   ↓  paddle      PaddleOCR → texto con coordenadas
   ↓  filas       agrupado por y
   ↓  grilla + encabezado + items   → doc canónico
```

La idea de fondo: que el LLM haga **una sola cosa** —ubicar la tabla— y que el OCR
trabaje sobre una imagen limpia, sin logo ni recuadro de totales. Los números
nunca pasan por un modelo.

Un módulo por pregunta. Los dos últimos pasos son dos preguntas distintas y viven
separados a propósito: **cómo se llama** cada columna es vocabulario y no mira
coordenadas; **dónde empieza** es geometría y no sabe de facturas.

| Módulo | Qué es |
|---|---|
| `vision.py` | **Dónde está la tabla**: imagen → LLM → bbox. El prompt y su validación. |
| `imagen.py` | **Los píxeles antes del OCR**. Dueño de `recortes/`. |
| `paddle.py` | PaddleOCR y nada más. Lo único que importa `paddleocr`. |
| `filas.py` | **Qué cajas son el mismo renglón**: inclinación, paso, agrupado. Geometría pura. |
| `grilla.py` | **Dónde empieza** cada columna. Se descubre de los datos, no de los títulos. |
| `encabezado.py` | **Cómo se llama** cada columna: `ARTICULO`→`codigo`. Vocabulario, sin coordenadas. |
| `llm_encabezado.py` | El nivel 2: los títulos resueltos por un LLM cuando el vocabulario no alcanzó. ~100 tokens, sólo el encabezado. |
| `items.py` | El casamiento de grilla y vocabulario: filas → items nombrados. |
| `diagnostico.py` | Para mirar qué pasó cuando algo sale mal. No corre en el camino normal. |
| `pipeline.py` | **Fachada de corrida.** Encadena y re-exporta. Sin lógica propia. |
| `banco.py` | **Fachada de medición.** Corre el corpus replayeando OCR guardado. Por acá entra `tests/`. |

Hay dos fachadas y no una porque con el pipeline se hacen dos cosas distintas:
`pipeline.py` es por donde se lo **corre**, `banco.py` por donde se lo **mide**.

## Reglas

- **No importa nada de `llm/`.** El contrato y la medición se piden a `nucleo/`;
  el cliente de la API, a `api.py`.
- De `filas.py` en adelante nadie importa `paddleocr`: del agrupado para allá todo
  se prueba y se mide replayeando salidas guardadas. `paddle.py` importa paddle
  adentro de `get_ocr`, así que ni él lo arrastra al importarse. **No subas ese
  import al tope del archivo.**
- Si vas a cambiar un umbral o un default, el lugar es el módulo, no `pipeline.py`.

## Zonas minadas, ya medidas

Antes de tocar `unclip`, `unwarping` o el borde blanco, leé el docstring de
`get_ocr` en `paddle.py`: las tres cosas están medidas y entrelazadas, y una de
ellas (unwarping + borde) nunca se probó por separado.

`enable_mkldnn` está en `False` sin motivo documentado. Prenderlo suele dar 2-3×
en CPU Intel, pero puede mover los números, y como la salida del OCR se cachea y
se replayea, un cambio ahí corre la línea de base. **Medilo con
`comparar_variantes` antes de cambiarlo.**

El keystone de factura2 (la pendiente de los renglones varía con la altura de la
página) se acepta como zona de baja confianza: una rotación rígida no puede
arreglarlo, y ni el unwarping ni el unclip mejoraron la medición.

## Correr y medir

```bash
python -m ocr.banco             # resumen de las 5
python -m ocr.banco factura2    # detalle de una
```

Corre local, sin GPU: `paddlepaddle` es el wheel de CPU. Son segundos por factura
y la salida se cachea.
