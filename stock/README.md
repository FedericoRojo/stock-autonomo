# stock

El backend. Hoy hace una sola cosa: recibe las fotos de una factura y devuelve lo
que extrajo de ellas el pipeline B de `../tesis-facturas`.

No hay base de datos todavía. Confirmar los datos, cargarlos y después buscarlos
son los pasos siguientes.

## El endpoint

```
POST /facturas          multipart/form-data
  proveedor : str       requerido
  imagenes  : file[]    1..N, EN ORDEN DE HOJA
```

```json
{
  "id": "20260917-094742-850594",
  "proveedor": "Distribuidora X",
  "hojas": 2,
  "doc": { "items": [...], "totales": {...} },
  "avisos": ["hoja 2: el modelo no devolvió ningún item"]
}
```

Una request es **una factura**, con todas sus hojas. El orden de `imagenes` es el
orden de las hojas y decide cuál recuadro de totales gana en la fusión. Qué fotos
van juntas lo resuelve el frontend: acá esa pregunta ya llega contestada.

**`avisos` no es una lista de errores.** Una factura que el modelo leyó a medias
devuelve 200 con el `doc` parcial y el aviso que explica qué le falta. Es la misma
política que `llm.extraccion.a_documento`, y la razón es que ese es el caso
frecuente: si devolviera 500 perderías la lectura parcial, que casi siempre sirve.

| Código | Cuándo |
|---|---|
| 400 | lo que mandó el cliente no sirve: sin proveedor, archivo vacío, no es imagen, pesa de más |
| 422 | falta un campo entero del formulario (lo tira FastAPI) |
| 500 | no hay `NVIDIA_API_KEY`: es configuración de este server |
| 502 | la llamada al modelo falló. Las fotos ya quedaron guardadas: el intento no se perdió |

`http://localhost:8000/docs` tiene el formulario para subir una foto a mano.

## Correr

```bash
python -m venv .venv
.venv\Scripts\activate                    # Linux/Mac: . .venv/bin/activate
pip install -r requirements.txt
pip install -e ../tesis-facturas[llm]     # el pipeline, editable

cp .env.example .env                      # y completalo

uvicorn app.main:app --reload
```

El editable install es un puntero a `../tesis-facturas`, no una copia: lo que
edites en el pipeline se ve acá en el acto. **El repo del pipeline tiene que estar
en esta misma máquina**, porque `extraer_factura` corre dentro de este proceso.

La `NVIDIA_API_KEY` puede ir en el `.env` de acá o en el de `tesis-facturas`. Si
está en los dos, gana el de acá.

## Qué queda en disco

```
data/subidas/<id>_hoja1.jpeg    las fotos como llegaron
data/subidas/<id>_meta.json     el proveedor, los nombres originales, la fecha
data/llm/<id>_hoja1_<modelo>.json   la respuesta cruda del modelo
```

El `id` va **en el nombre del archivo, no en una carpeta**, y no es cosmético:
`llm.extraccion.ruta_cache` indexa el caché por `ruta.stem`. Con las hojas en
`subidas/<id>/hoja1.jpg`, dos subidas distintas darían el mismo `stem` y la
segunda leería la factura de la primera.

Eso deja el caché del pipeline indexado por subida, y de ahí sale algo que el
paso siguiente va a agradecer: **volver a armar el `doc` de una factura ya subida
no cuesta ninguna llamada.** `a_documento` sobre el sobre guardado es una función
pura, así que "traeme de nuevo la factura `<id>`" es leer un archivo. La base de
datos recién hace falta cuando confirmás los datos, no para mostrarlos.

Lo que el caché **no** hace: si subís dos veces la misma foto, son dos `id`
distintos y dos llamadas pagas. Deduplicar por hash del contenido es un cambio de
una línea el día que moleste.

## Bordes conocidos

- **Tarda.** Una hoja son ~75s, dos hojas ~5min, porque las llamadas son
  secuenciales. La request se queda esperando: no hay jobs en background. Cuando
  haya frontend esto se convierte en `202` + polling, y el `id` de la respuesta ya
  es el handle que hace falta para eso.
- **HEIC.** Un iPhone puede mandar `image/heic`. Se acepta y se guarda, pero el
  modelo probablemente no lo lea y vas a ver el aviso de "no traía JSON
  parseable". Convertir del lado del frontend, o acá, cuando aparezca el caso.
- **`proveedor` no se usa todavía.** Se guarda en el `meta.json` y se devuelve,
  nada más. No entra al `doc`: el contrato canónico es lo que hace comparables a
  los dos pipelines, y agregarle un campo obligaría a `ocr/` a producirlo.

## Estructura

```
app/config.py      el .env, las rutas, y el puente al pipeline.
                   EL ÚNICO que importa `llm`, y el import va al final del
                   archivo a propósito: `llm/extraccion.py` lee DIR_CACHE_LLM en
                   el cuerpo del módulo, así que la variable tiene que estar
                   puesta antes.
app/subidas.py     bytes → archivos con nombre único. No sabe de FastAPI.
app/esquemas.py    el contrato HTTP.
app/main.py        la app y el endpoint.
```

El endpoint es `def`, no `async def`: `extraer_factura` bloquea durante minutos y
así FastAPI lo corre en su threadpool. Con `async def` el server atendería una
factura por vez.
