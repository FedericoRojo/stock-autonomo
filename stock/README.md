# stock

El backend. Recibe las fotos de una factura y devuelve lo que extrajo de ellas el
pipeline B de `../tesis-facturas`.

Ya hay base de datos, con el esquema del catálogo creado. Lo que todavía no está
es el camino de escritura: `producto`, `alias` y `renglon_factura` existen y están
vacías, y se llenan cuando exista la confirmación del usuario. Ver
[El esquema](#el-esquema).

## Los endpoints

```
GET  /proveedores       los proveedores cargados
POST /proveedores       {"nombre": "..."}  -> 201, o 409 si ya existe

POST /facturas          multipart/form-data
  proveedor_id : int    requerido, de GET /proveedores
  imagenes     : file[] 1..N, EN ORDEN DE HOJA

GET  /facturas/{id}     la misma respuesta, sin llamar al modelo
```

```json
{
  "id": "20260917-094742-850594",
  "estado": "listo",
  "proveedor": { "id": 1, "nombre": "uju", "clave": "uju" },
  "hojas": 2,
  "doc": { "items": [...], "totales": {...} },
  "avisos": ["hoja 2: el modelo no devolvió ningún item"]
}
```

### Por qué `proveedor` dejó de ser un string

Porque es **media clave de matching**. Cuando el usuario confirme una factura se
va a escribir `(proveedor_id, codigo) → producto_id`, y esa fila es lo que hace
que la segunda vez que ese proveedor facture el mismo artículo se lo reconozca sin
mirar la descripción — o sea, sin depender de que el modelo la haya leído igual.

Con un `str` de formulario, "uju", "UJU" y "Uju " son tres proveedores. El alias
guardado bajo uno no se encuentra bajo los otros y el sistema vuelve a preguntar
por un producto que ya conocía. **No hay error visible: simplemente no aprende.**

La defensa es la columna `clave`, que guarda el nombre normalizado con `clave()`
de `nucleo/texto.py` (minúsculas, sin acentos ni separadores) y tiene un `UNIQUE`.
Por eso `POST /proveedores {"nombre": "UJU"}` da 409 contra el `uju` sembrado.

Lo que la normalización **no** ataja es "Dist. X" contra "Distribuidora X": son
claves distintas y para la base son dos proveedores. Eso lo ataja `GET
/proveedores` — que el frontend muestre una lista en vez de un campo de texto. La
normalización cubre el error de tipeo; la lista, el de criterio.

Una request es **una factura**, con todas sus hojas. El orden de `imagenes` es el
orden de las hojas y decide cuál recuadro de totales gana en la fusión. Qué fotos
van juntas lo resuelve el frontend: acá esa pregunta ya llega contestada.

**`estado` vale siempre `"listo"`, y está a propósito.** Siendo el endpoint
sincrónico, construir una respuesta ya significa que salió bien: un fallo es un
4xx/5xx con `{"detail": ...}`. El campo está porque los valores que faltan son
los que todavía no existen —`en_proceso → listo → confirmada`— y el primero en
llegar va a ser `confirmada`, con la base de datos. Declararlo ahora cuesta un
campo constante; no declararlo cuesta un frontend escrito asumiendo que toda
factura que llega es una factura lista. El detalle está en `esquemas.py`.

**`avisos` no es una lista de errores.** Una factura que el modelo leyó a medias
devuelve 200 con el `doc` parcial y el aviso que explica qué le falta. Es la misma
política que `llm.extraccion.a_documento`, y la razón es que ese es el caso
frecuente: si devolviera 500 perderías la lectura parcial, que casi siempre sirve.

| Código | Cuándo |
|---|---|
| 400 | lo que mandó el cliente no sirve: `proveedor_id` que no existe, archivo vacío, no es imagen, pesa de más |
| 409 | `POST /proveedores` con un nombre cuya `clave` ya está |
| 422 | falta un campo entero del formulario (lo tira FastAPI) |
| 500 | no hay `NVIDIA_API_KEY`: es configuración de este server |
| 502 | la llamada al modelo falló. Las fotos ya quedaron guardadas: el intento no se perdió |

El `proveedor_id` se valida **antes** de escribir nada. Un id inexistente no deja
fotos huérfanas en `data/subidas/` de una factura que después no se va a poder
atribuir a nadie.

### `GET /facturas/{id}`

Devuelve el mismo `RespuestaFactura` que el POST, leyendo dos archivos. **No
llama al modelo ni vuelve a fusionar las hojas**: la fusión corre una sola vez
en la vida de una factura, en el POST, y deja el `doc` en
`data/facturas/<id>.json`.

Que el camino de lectura no dependa de `llm` es el punto, más que ahorrarse el
trabajo de fusionar. El `doc` que sirve el GET es el mismo objeto que devolvió
el POST, no uno reconstruido por un código que podría divergir, y sigue siendo
el mismo el día que se toque el parser. Para una factura que alguien ya
confirmó, eso es lo correcto: sus datos no cambian solos.

Para qué sirve: iterar la pantalla de confirmación son decenas de recargas, y
volver a subir la misma foto no las regala —cada subida genera un `id` nuevo, o
sea otro `ruta_cache` y otra llamada paga. Subís una factura real una vez,
anotás el `id`, y desarrollás el frontend contra ella gratis y siempre con el
mismo dato. De paso es lo que hace que la confirmación sobreviva a un F5.

Da 404 si no hay ninguna subida con ese `id`, y también si la subida existe pero
no llegó a procesarse —el POST se cortó entre guardar las fotos y terminar la
extracción.

Da **409** en un caso distinto: la subida está y se procesó, pero su
`proveedor_id` ya no existe en la base. Eso es un `scripts.db reset` con subidas
viejas todavía en `data/`, o sea una inconsistencia entre el disco y la base, no
un recurso ausente. El `meta.json` guarda el **id** y no el nombre a propósito:
así renombrar un proveedor se ve en las facturas viejas, en vez de dejarlas
mostrando el nombre que tenía el día que las subiste.

El `id` que llega por la URL se valida contra el formato de `nuevo_id` antes de
tocar el disco: sin eso, un `id` con `../` adentro leería archivos de afuera de
`data/`.

## Correr

```bash
python -m venv .venv
.venv\Scripts\activate                    # Linux/Mac: . .venv/bin/activate
pip install -r requirements.txt
pip install -e ../tesis-facturas[llm]     # el pipeline, editable

cp .env.example .env                      # y completalo

docker compose up -d                      # la base
python -m scripts.db reset                # esquema + seed
python -m pytest                          # los tests; no necesitan la base

uvicorn app.main:app --reload
```

El editable install es un puntero a `../tesis-facturas`, no una copia: lo que
edites en el pipeline se ve acá en el acto. **El repo del pipeline tiene que estar
en esta misma máquina**, porque `extraer_factura` corre dentro de este proceso.

La `NVIDIA_API_KEY` puede ir en el `.env` de acá o en el de `tesis-facturas`. Si
está en los dos, gana el de acá.

### La base

```bash
python -m scripts.db reset    # borra todo, recrea desde db/schema.sql, siembra
python -m scripts.db seed     # sólo el seed, idempotente
python -m scripts.db check    # extensiones, tablas, conteos, contrato de items
python -m scripts.catalogo    # el catálogo de prueba: los 68 productos del ground truth
python -m scripts.buscar "adhesivo vinilico x250 grs"   # la búsqueda a mano, con señales
```

`scripts.catalogo` va **aparte de `reset`** a propósito. `reset` deja el estado
del que arranca cada medición, y para el banco que mide la curva de aprendizaje
ese estado es catálogo vacío: la gracia es verlo llenarse con las
confirmaciones. El catálogo sembrado es la otra punta —ya lleno, sin pagar una
llamada al modelo ni pasar por la pantalla— para desarrollar y medir la búsqueda
desde el primer día. Exige el catálogo vacío y te manda a `reset` si no.

**El contenedor escucha en 5442, no en 5432.** Los puertos de siempre suelen estar
tomados por Postgres instalados como servicio, y Windows deja que el contenedor
bindee encima sin error: la conexión termina en el Postgres equivocado y lo que
ves es `la autentificación falló para el usuario «stock»` — que parece una
contraseña mal puesta y es un puerto compartido. Si lo cambiás, cambialo en
`docker-compose.yml` y en el `.env`.

**No hay migraciones, y es una decisión.** Durante la tesis el esquema va a cambiar
seguido y no hay datos que preservar, así que `reset` es total: `DROP SCHEMA public
CASCADE` y de nuevo desde `db/schema.sql`. Lo que sobrevive es el seed, que está
versionado en `db/`. Cuando exista un catálogo etiquetado a mano, ese etiquetado se
vuelve otro archivo de seed y no filas sueltas en una base.

Lo que compra ese "total": la medición de la resolución de renglones es
**secuencial** —confirmar escribe aliases, así que la quinta factura se resuelve
mejor que la primera— y eso sólo es reproducible si el punto de partida es siempre
el mismo.

Los nombres de los proveedores viven en `db/proveedores.json` y la `clave` la
calcula `clave()` de `nucleo/texto.py` al sembrar, en vez de venir escrita en un
`.sql`. Si viniera escrita habría dos definiciones de la misma cosa, y el día que
`clave()` cambie las sembradas quedarían viejas: `POST /proveedores` con un nombre
ya sembrado insertaría un duplicado en vez de dar 409.

## Qué queda en disco

```
data/subidas/<id>_hoja1.jpeg    las fotos como llegaron
data/subidas/<id>_meta.json     el proveedor_id, los nombres originales, la fecha
data/llm/<id>_hoja1_<modelo>.json   la respuesta cruda del modelo, por hoja
data/facturas/<id>.json         el `doc` fusionado: lo que sirve el GET
```

Los tres directorios son tres cosas distintas: `subidas/` es lo que mandó el
cliente, `llm/` lo que contestó el modelo, y `facturas/` el resultado del
pipeline. El `doc` va aparte de `llm/` a propósito — `extraccion.py` guarda el
texto crudo y **no** el parseado, porque el parseo es lo que se itera y guardar
su salida congelaría el bug en vez del dato. Eso sigue valiendo para `llm/`:
`facturas/` no reemplaza nada, agrega. Es otro artefacto con otro ciclo de
vida, el que la app le mostró al usuario, y ése sí tiene que quedar fijo.

El `id` va **en el nombre del archivo, no en una carpeta**, y no es cosmético:
`llm.extraccion.ruta_cache` indexa el caché por `ruta.stem`. Con las hojas en
`subidas/<id>/hoja1.jpg`, dos subidas distintas darían el mismo `stem` y la
segunda leería la factura de la primera.

"Traeme de nuevo la factura `<id>`" es entonces leer un archivo, y la base de
datos recién hace falta cuando confirmás los datos, no para mostrarlos.

Los sobres de `llm/` quedan igual, y eso es lo que hace recuperable el
`facturas/<id>.json`: rehacerlo es fusionar los sobres de nuevo, sin pagar una
llamada. Sirve si algún día cambia el **parseo**. Si lo que cambia es el
**prompt**, no alcanza: el sobre guardado corresponde al prompt viejo y hay que
volver a llamar.

Lo que el caché **no** hace: si subís dos veces la misma foto, son dos `id`
distintos y dos llamadas pagas. Por eso existe `GET /facturas/{id}`: para volver a
mirar una factura no hace falta volver a subirla. Deduplicar por hash del
contenido es un cambio de una línea el día que moleste.

## Bordes conocidos

- **Tarda.** Una hoja son ~75s, dos hojas ~5min, porque las llamadas son
  secuenciales. La request se queda esperando: no hay jobs en background. Cuando
  haya frontend esto se convierte en `202` + polling, y el `id` de la respuesta ya
  es el handle que hace falta para eso.
- **HEIC.** Un iPhone puede mandar `image/heic`. Se acepta y se guarda, pero el
  modelo probablemente no lo lea y vas a ver el aviso de "no traía JSON
  parseable". Convertir del lado del frontend, o acá, cuando aparezca el caso.
- **`proveedor` no entra al `doc`.** Vive en el `meta.json` (como id) y en su
  tabla. Fuera del `doc` a propósito: el contrato canónico es lo que hace
  comparables a los dos pipelines, y agregarle un campo obligaría a `ocr/` a
  producirlo.
- **El catálogo está vacío y nada lo escribe.** `producto`, `alias` y
  `renglon_factura` existen con sus índices, pero el camino de escritura es la
  confirmación del usuario, que todavía no está.
- **Importar `app/db.py` arrastra el pipeline.** `db.py` toma `DATABASE_URL` de
  `config.py`, y `config.py` termina importando `llm`. Consecuencia:
  `python -m scripts.db` crea de paso `data/subidas/` y `data/facturas/`, vuelca
  `tesis-facturas/.env` en el entorno y exige el editable install. No rompe nada
  hoy; se separa cuando el banco de resolución tenga que correr sin credencial.

## El esquema

```
proveedor         quién emitió la factura. `clave` UNIQUE = nombre normalizado.
producto          el catálogo: lo que el cliente busca y lo que tiene stock.
alias             (proveedor_id, codigo) -> producto_id. La PK ES el lookup.
renglon_factura   el hecho histórico: una fila por línea confirmada.
busqueda          el log de qué ofreció la búsqueda y qué eligió el usuario.
                  La materia prima de la curva de aprendizaje. Definida ya;
                  la escribe `confirmar()`, que todavía no existe.
```

La decisión de fondo es separar **renglón** de **producto**. Los renglones son
hechos inmutables ("el 17/9 el proveedor 3 me facturó esto a este precio"); el
producto es una entidad durable con stock. Sin esa separación el stock no
funciona: `ADHESIVO VINILICO STA X 250 GRS.` y `ADHESIVO VINILICO STA X250 GRS`
son dos renglones y un solo producto.

`renglon_factura` duplica los campos que ya están en `data/facturas/<id>.json`, y
no son dos verdades: el JSON es lo que **el modelo leyó**, la fila es lo que **el
usuario confirmó**, y pueden diferir porque la pantalla existe para corregir. El
JSON es la procedencia, la fila es el dato consultable. `scripts.db check`
verifica que esas columnas espejen `CAMPOS_ITEM` de `nucleo/esquema.py`, al estilo
del `_verificar()` de `esquemas.py`.

Los índices están puestos para lo que viene: `gin_trgm_ops` sobre `nombre_norm`
tolera los typos de lectura (`ADRESIVO`) y los espacios que el modelo mueve
(`X250` vs `X 250`); el GIN sobre `numeros` es la otra señal. `numeros` guarda
todos los números del nombre sin interpretar qué son —`{250}`, `{15, 22, 200}`,
`{}`— y es lo que separa dos productos casi idénticos como texto:
`adhesivo vinilico sta 250 grs` y `... 500 grs` dan **0.765 de similitud** y
`{250}` contra `{500}` los distingue sin saber que `grs` es una unidad. Suma y
nunca resta: entra al puntaje y como una puerta más de candidatos, no como
filtro, porque un tercio de los nombres del ground truth están truncados y un
filtro estricto excluiría a un nombre de su propio match.

## Estructura

```
app/config.py      el .env, las rutas, y el puente al pipeline.
                   EL ÚNICO que importa `llm`, y el import va al final del
                   archivo a propósito: `llm/extraccion.py` lee DIR_CACHE_LLM en
                   el cuerpo del módulo, así que la variable tiene que estar
                   puesta antes.
app/db.py          la conexión a Postgres, y nada más. No sabe de FastAPI.
app/catalogo.py    las entidades durables. Hoy, proveedores. Funciones planas:
                   el banco que va a medir la resolución las importa directo,
                   sin levantar un server.
app/normalizar.py  cómo se deja un texto para compararlo: `normalizar()` llena
                   `nombre_norm`, `numeros()` llena `numeros`. Sin diccionario
                   del rubro ni regex por formato, a propósito: la consulta
                   pasa por las mismas dos funciones que lo guardado.
app/buscar.py      la cascada: alias exacto → candidatos por trigramas, full-text
                   y números (unión, nunca intersección) → puntaje con pesos
                   fijos en Python → top-k con las señales de cada uno. El
                   puntaje va en Python para que la ablación sea poner un peso
                   en cero.
scripts/catalogo.py  siembra los 68 productos del ground truth. Aparte de reset.
scripts/buscar.py  probar la búsqueda a mano y ver las señales.
app/subidas.py     bytes → archivos con nombre único. No sabe de FastAPI.
app/esquemas.py    el contrato HTTP.
app/main.py        la app y los endpoints.
db/schema.sql      el esquema. La fuente de verdad, se lee de corrido.
db/proveedores.json  el seed.
scripts/db.py      reset / seed / check.
tests/             pytest. `test_normalizar` corre sin base y pregunta "¿estos
                   dos productos quedan separados?", no "¿captura este
                   formato?". `test_buscar` va contra el catálogo sembrado (se
                   saltea si no está) y es la suite de positivos sintéticos:
                   cada producto dañado como lo daña la realidad tiene que
                   encontrarse a sí mismo. `-s` muestra recall@5 y recall@1
                   por tipo de daño.
```

El endpoint es `def`, no `async def`: `extraer_factura` bloquea durante minutos y
así FastAPI lo corre en su threadpool. Con `async def` el server atendería una
factura por vez.
