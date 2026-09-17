# nucleo/ — el contrato y la medición

Lo que hace que los dos pipelines sean **comparables**. Si tocás algo acá, lo
estás tocando para los dos a la vez.

| Módulo | Qué es |
|---|---|
| `esquema.py` | El formato canónico: `items` (el producto) y `totales` (el verificador). Sólo el molde, sin lógica. |
| `valores.py` | Un valor crudo → uno comparable. El `5.829,97` que llega al revés se arregla acá. |
| `texto.py` | Primitivas de comparación de strings. No sabe de nada. |
| `ground_truth.py` | Los `.json` cargados a mano → el esquema canónico, por tabla de alias explícita. No sabe que existen pipelines. |
| `evaluacion.py` | Cuán bien salió: aritmética y cierre de totales (sin ground truth), y comparación campo a campo (con él). |
| `fusion.py` | Varias hojas de la misma factura → un `doc`. Items concatenados; el recuadro de totales, el de la última hoja que traiga uno. |

Dirección de las dependencias, sin ciclos:

```
texto → valores → esquema → ground_truth / evaluacion / fusion
```

## Las dos cosas que no se rompen

**No importa `paddleocr`, ni `openai`, ni `ocr/`, ni `llm/`.** Por eso el corpus
entero se mide sin GPU y sin API key, replayeando cachés. El cliente de la API
vive en `api.py`, en la raíz, para no meterlo acá.

**Un cambio de esquema es un cambio de contrato.** Si agregás un campo a
`CAMPOS_ITEM`, lo tenés que agregar también en `llm/prompt.py`, que es la
traducción literal del esquema al formato que se le pide al modelo. Y el ground
truth tiene que poder llenarlo, o vas a estar midiendo un campo que nadie completa
—que es exactamente por lo que las cabeceras (emisor, cliente, CAE) salieron del
esquema: inflaban el informe con filas que nunca se iban a llenar.

## `iva_incluido`

No es un campo más: es el que evita el falso positivo al cruzar los dos pipelines.
Si uno lee precios con IVA y el otro sin, la diferencia va a ser del 21% y **no**
va a ser un error de lectura. `validar_totales` devuelve `dif_pct` justamente para
distinguir "leyó mal un número" de "los dos miran distinto lado del IVA".

Es también el único campo que `fusion.py` no trata como parte del recuadro: no es
un número del pie sino una propiedad del comprobante, y la hoja que mejor puede
contestarlo (la que tiene los precios unitarios) suele ser justo la que pierde la
fusión de totales.

## Al medir

Ojo con qué corrida se mide. `data/ocr/` (adentro del repo) es la corrida vieja,
de antes del enderezado: lee mejor a nivel carácter pero no es lo que produce el
pipeline de hoy. La que corresponde es la de `DIR_OCR`, que por default apunta
afuera del repo. Está explicado en el docstring de `ocr/banco.py`.
