# llm/ — pipeline B: la factura leída directamente por un LLM

```
imagen original
   ↓  prompt + extraccion    una llamada POR HOJA: la foto entra, el JSON sale
   ↓  nucleo/fusion          las hojas de una factura → un solo documento
doc {items, totales}
```

La contracara del pipeline A: allá el LLM ubica la tabla y nada más, y los números
nunca pasan por el modelo; acá el modelo hace todo, números incluidos. Cuál gana,
y en qué campos, es la pregunta de la tesis.

| Módulo | Qué es |
|---|---|
| `prompt.py` | Qué se le pide y con qué forma contesta. Los modelos pydantic son la traducción literal de `nucleo/esquema.py`, salvo `hoja`/`de_hojas`. **Es lo que se itera.** |
| `extraccion.py` | La llamada, el caché de la respuesta cruda, y crudo → `doc`. Lo único que habla con la API. |
| `pipeline.py` | **Fachada de corrida**, y el único tramo de orquestación: varias hojas → varios sobres → un `doc`. |
| `banco.py` | **Fachada de medición**, espejo de `ocr/banco.py`. |
| `scratch.py` | Banco de trabajo con celdas `# %%`. Sin lógica: si algo vale la pena, se muda a un módulo. |

## Lo que hay que tener presente

**La llamada no es determinista.** Es la diferencia de fondo con el pipeline A,
donde el OCR daba siempre lo mismo para una imagen dada. Por eso `extraccion.py`
guarda la **respuesta cruda** en `data/llm/` y todo lo demás corre sobre ese caché:
sin eso, dos corridas del mismo código pueden dar distinto y no se puede saber si
un cambio mejoró algo o si el modelo tuvo un buen día.

**Después de tocar `prompt.py`, refrescá el caché.** El sobre viejo corresponde al
prompt viejo; medirlo sería medir el experimento anterior.

```bash
python -m llm.banco --refrescar     # esto CUESTA: llama a la API
python -m llm.banco                 # esto es gratis: corre sobre el caché
```

**Se guarda el crudo, no el `doc` parseado.** El parseo es justamente lo que se
está iterando: guardar su salida congelaría el bug en vez del dato.

**El caché no está en git** (`data/*` está en `.gitignore`), y `pedir_factura`
pisa el sobre existente sin preguntar. O sea que `--refrescar` **destruye sin
vuelta atrás** las respuestas del prompt anterior, que costaron plata. Antes de
refrescar, si el experimento viejo importa: `cp -r data/llm data/llm.bak-<fecha>`.

## Facturas de varias hojas

Una factura extensa se fotografía en dos hojas. **El caché sigue siendo por
imagen —una llamada por hoja— pero la unidad de medición es el comprobante**: se
fusionan los `doc` de las hojas con `nucleo/fusion.py` y recién ahí se compara
contra el ground truth, que sigue siendo uno solo por factura.

No se mandan las dos imágenes en una sola llamada. La razón más visible es el
presupuesto de salida: la hoja 1 de `factura2` **sola** gasta ~3650 tokens contra
un `max_tokens=4096`. Esta factura entraría raspando en una sola llamada (la hoja
2 no tiene items y suma ~150), pero cualquier factura con items en las dos hojas
se pasa, y pasarse no es perder media factura: es JSON inválido, `extraer_json`
devuelve `None` y se pierde entera.

Las razones que no dependen del tamaño, y que son las que de verdad deciden:

- **El caché sigue por imagen.** Rehacer una hoja cuesta una llamada, no dos.
- **No depende de que el modelo acepte varias imágenes por mensaje**, cosa que
  varios VLM chicos no hacen.
- **`ocr/` puede reusar la fusión tal cual.** "Mandar dos imágenes juntas" no es
  algo que el pipeline A pueda hacer, así que esa vía lo dejaría afuera.

Lo que esta decisión no resuelve: una fila **partida por el corte de página**. Una
sola llamada con las dos fotos podría coserla; la fusión a nivel `doc`, no. El
corpus no tiene ese caso.

Qué fotos van juntas lo dice `hojas.json` en `DIR_IMAGENES` (`RUTA_HOJAS`), una
tabla explícita; lo que no figura ahí es una factura de una hoja. **El pipeline
nunca recibe un booleano de "son la misma factura"**: recibe la lista ya
agrupada. El booleano es del frontend, y lo que el frontend va a producir es ese
archivo.

Dos cosas que el prompt tuvo que aprender, las dos por `factura2`:

- **`TRANSPORTE` no es un total.** El recuadro de su hoja 1 está vacío salvo por
  `TRANSPORTE: 391868.27` —el arrastre— y el modelo lo devolvía como `total`.
  Fusionar con "el primer valor no nulo gana" daba 391.868,27 en vez de
  474.160,61, y la verificación *pasaba igual*, porque la suma de los items da
  391.888,96 y cerraba contra el número equivocado. Por eso la fusión toma el
  recuadro de la **última** hoja que traiga uno, y avisa cuál descartó.
- **Una hoja puede no tener items.** La hoja 2 de `factura2` tiene la tabla
  vacía y sólo el pie. Sin decírselo, el modelo rellena.

`FacturaLLM` tiene además `hoja` y `de_hojas`, del `Hoja: N de M` impreso. Son la
**única excepción** a que ese modelo sea la traducción literal de
`nucleo/esquema.py`: no entran al `doc` —meterlos en el contrato obligaría a
`ocr/` a producirlos— y sólo alimentan los avisos de "falta una hoja" o "vienen
desordenadas".

## El reparto de la validación

Pydantic valida la **forma** (qué campos hay, si `items` es una lista).
`nucleo/valores.a_numero` valida el **valor**. Por eso los campos numéricos de
`prompt.py` aceptan `str` además de `float`: el prompt pide número JSON, pero el
modelo devuelve `"1.250,50"` cada tantas llamadas, y con `float | None` pydantic
rechaza el documento **entero** por un separador. Ya pasó. No vuelvas a poner
`float` ahí.

## Reglas

- **No importa nada de `ocr/`.** Contrato y medición vienen de `nucleo/`, el
  cliente de `api.py`.
- Lo que mide este pipeline sale tal cual de `nucleo/evaluacion.py`, sin una línea
  de adaptación. Si alguna vez hace falta adaptar, los dos números dejaron de ser
  comparables y el problema es ése, no el adaptador.
- Mismo ground truth que el pipeline A (`DIR_GT`). Medir contra otro haría
  incomparables los resultados.

## Correr

```bash
pip install -r requirements-llm.txt   # sin paddle: instala en segundos
export NANO_GPT_API_KEY=...           # el default: Kimi K3.1 Pro por NanoGPT
python -m llm.banco
```

Para iterar a mano, abrí `scratch.py` en VS Code y corré las celdas con
`Shift+Enter`.
