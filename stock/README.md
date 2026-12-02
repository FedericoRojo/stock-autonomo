# stock

El backend. Recibe las fotos de una factura y devuelve lo que extrajo de ellas el
pipeline B de `../tesis-facturas`.

El circuito está cerrado: subir → proponer a qué producto corresponde cada
renglón → confirmar → escribir. La confirmación llena `renglon_factura`,
`producto`, `alias` y el log `busqueda` en una sola transacción, y es lo que
hace que la próxima factura del mismo proveedor se resuelva sola. Ver
[El esquema](#el-esquema).


## Los endpoints

```
GET  /proveedores       los proveedores cargados
POST /proveedores       {"nombre": "..."}  -> 201, o 409 si ya existe

POST /facturas          multipart/form-data
  proveedor_id : int    requerido, de GET /proveedores
  imagenes     : file[] 1..N, EN ORDEN DE HOJA

GET  /facturas/{id}     la misma respuesta, sin llamar al modelo;
                        `estado` dice si ya se confirmó

GET  /facturas/{id}/candidatos?k=5   un top-k de productos por renglón
POST /facturas/{id}/confirmar        cada renglón decidido; todo o nada
GET  /productos?q=cinta%2020%20mm    búsqueda manual en el catálogo

POST /chat/mensaje      {"texto": "..."} -> la respuesta del chat: β, o α2
                        con SISTEMA_CHAT=alfa2 en el .env
POST /chat/reset        cierra la conversación; la próxima empieza de cero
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

**`estado` es `"listo"` o `"confirmada"`.** El POST siempre devuelve `listo`:
siendo sincrónico, construir una respuesta ya significa que salió bien, y un
fallo es un 4xx/5xx con `{"detail": ...}`. `confirmada` lo devuelve el GET, y
no sale del flujo de control sino de un dato: ¿hay filas en `renglon_factura`
para este `id`? Es lo que impide cargar dos veces la misma factura. Queda
`en_proceso` sin usar, para el día que el procesamiento se vaya a background.

**`avisos` no es una lista de errores.** Una factura que el modelo leyó a medias
devuelve 200 con el `doc` parcial y el aviso que explica qué le falta. Es la misma
política que `llm.extraccion.a_documento`, y la razón es que ese es el caso
frecuente: si devolviera 500 perderías la lectura parcial, que casi siempre sirve.

| Código | Cuándo |
|---|---|
| 400 | lo que mandó el cliente no sirve: `proveedor_id` que no existe, archivo vacío, no es imagen, pesa de más |
| 409 | `POST /proveedores` con un nombre cuya `clave` ya está; `POST /facturas/{id}/confirmar` de una factura ya confirmada |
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

### Candidatos, confirmación y búsqueda manual

El flujo de la pantalla es: subir → pedir candidatos → mostrar la tabla con un
top-k por fila y un cuadro de búsqueda → confirmar.

**`GET /facturas/{id}/candidatos`** corre `buscar()` una vez por renglón, con
el proveedor de la factura y el código que leyó el modelo. Si ese código ya
tiene alias, el renglón viene resuelto (`via_alias: true`) y el único candidato
es la respuesta. Cada candidato trae sus señales (`trgm`, `fts`, `jaccard_num`,
`score`, `via`) y no sólo el orden. **No escribe nada**, ni el log: se puede
recargar mil veces.

Cada renglón trae además dos factores, que no son lo mismo:

- `factor`: el del alias, cuando vino resuelto por él. Es el aprendido, y el
  que se usa si el usuario no lo toca. `null` sin alias.
- `factor_sugerido`: lo que sugiere el contenido que propuso el LLM, sólo si
  cuenta cosas (`u`, `hojas`) y es un entero mayor a 1: `FOLIO X 100 UND` → 100.
  Se ofrece, no se aplica — `CUADERNO X 48 HJS` también sugiere 48, y un
  cuaderno se vende entero.

**`POST /facturas/{id}/confirmar`** recibe todas las filas del `doc`, cada una
con exactamente una decisión —`producto_id`, `nuevo: {nombre}` o
`descartar: true`— y el `item` tal como el usuario lo confirmó, que puede
diferir de lo leído porque la pantalla existe para corregir. Se escribe **todo
o nada** en una transacción: el renglón como hecho histórico, el producto
nuevo si lo hay, `stock += cantidad × factor`, el alias
`(proveedor, codigo) → producto × factor` y el log de búsqueda. Faltan filas →
400. Ya estaba confirmada → 409.

`factor` es opcional (1) y entero ≥ 1: cuántas unidades de stock trae una
unidad facturada. `item.cantidad` se guarda como vino impresa, así sigue
cerrando contra `importe`. El factor multiplica sólo lo que entra: el stock que
ya estaba no se recalcula nunca, aunque el factor del alias cambie. Dos filas
del mismo código con factores distintos → 400.

```json
{ "renglones": [
    { "fila": 0, "item": { "codigo": "1335487", "descripcion": "...", "cantidad": 2 },
      "producto_id": 34, "factor": 100 },
    { "fila": 1, "item": { ... }, "nuevo": { "nombre": "LINTERNA TACTICA C/ZOOM P90" } },
    { "fila": 2, "item": { "descripcion": "FLETE", "cantidad": 1 }, "descartar": true }
] }
```

**El log `busqueda` se escribe al confirmar, no al pedir candidatos**, y
corriendo `buscar()` de nuevo, en orden, sobre la misma transacción. Eso hace
dos cosas. Primero, el log es una función pura de (estado de la base, factura,
orden): reproducible, que es lo que el banco necesita, y sin ids de búsqueda
viajando al frontend. Segundo, captura algo que "loguear lo que se vio" no
puede: el renglón 2 ve el producto que el renglón 1 acaba de crear. Cuando
`CINTA ... LISO B` se confirma como nuevo, el log dice que el sistema hubiera
puesto `LISO O` primero y que la respuesta correcta era "nuevo" — un falso
positivo en el top-1, que es dato para la curva de aprendizaje.

Si el paso por alias propuso un producto y el usuario eligió otro, el alias se
**reasigna**: quien confirma mirando la pantalla tiene la última palabra.

**`GET /productos?q=`** es la misma `buscar()` sin proveedor, para el cuadro de
texto: cuando ningún candidato del renglón sirve, el usuario busca a mano y
elige, o escribe uno nuevo. No se loguea: no es una propuesta del sistema.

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
edites en el pipeline se ve acá en el acto. El pipeline es la carpeta de al lado
en este mismo repo, y `extraer_factura` corre dentro de este proceso.

Las claves son tres: `NANO_GPT_API_KEY` (la lectura de la factura),
`NVIDIA_API_KEY` (atributos y embeddings) y `GROQ_API_KEY` (el chat). Las tres
pueden ir en el `.env` de acá. Las dos primeras también pueden ir en el de
`tesis-facturas`; si están en los dos, gana el de acá.

### La base

```bash
python -m scripts.db reset    # borra todo, recrea desde db/schema.sql, siembra
python -m scripts.db seed     # sólo el seed, idempotente
python -m scripts.db check    # extensiones, tablas, conteos, contrato de items
python -m scripts.catalogo    # el catálogo de prueba: los 68 productos del ground truth
python -m scripts.buscar "adhesivo vinilico x250 grs"   # la búsqueda a mano, con señales
python -m scripts.banco       # la curva de aprendizaje: reset + el corpus dos veces
```

`scripts.banco` **deja la base como terminó** (tres confirmaciones por
factura). Para volver al catálogo de prueba: `reset` + `catalogo`.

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
data/enriquecido/<id>.json      los atributos propuestos por renglón (ver Atributos)
data/enriquecido/crudo/         la respuesta cruda de cada lote del enriquecimiento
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

## Atributos (el enriquecimiento)

`app/facturas/enriquecer.py` saca **tipo, marca, color y contenido** de cada renglón,
con Gemma 4 31B (`google/gemma-4-31b-it`) por la API de NVIDIA, con la misma
`NVIDIA_API_KEY` que el pipeline. En el flujo:

1. **`POST /facturas`** lo corre al final, después de guardar el `doc`, y deja
   `data/enriquecido/<id>.json`: una propuesta por renglón. Suma ~30–80 s por
   factura. **Si falla, la factura vuelve igual** (200) con el aviso "No
   logramos generar los atributos…"; el aviso sale del archivo (o de que no
   esté), así que `GET /facturas/{id}` lo repite después de un F5.
2. **`GET .../candidatos`** trae la propuesta de cada renglón (`atributos`) y
   los atributos que ya tiene cada candidato. Sigue sin llamar a ningún modelo.
3. **`POST .../confirmar`**: un producto **nuevo** se crea con los atributos
   que dejó el usuario, partiendo de la propuesta (`atributos_origen =
   'confirmacion'`). Elegir un producto **existente no le toca los atributos**:
   se queda con los suyos, y la pantalla avisa si el renglón dice otra marca,
   color o contenido. Lo propuesto queda en `renglon_factura.atributos_propuestos`,
   para medir cuánto se corrigió.

**No cambian el ranking**: `buscar()` no los mira. Entrar a `PESOS` como señal
es otro paso, con su fila en la tabla de ablación.

Afuera se llama `contenido` y no `unidad`, porque `unidad` ya es la unidad de
venta del renglón. Adentro de `enriquecer.py` sigue diciendo `unidad`, como el
prompt medido: renombrarlo cambiaría la clave del caché.

Los 68 productos de `scripts.catalogo` se siembran con los atributos de
`imagenes/atributos_catalogo.json`, anotados a mano con las mismas reglas del
prompt y revisados (`atributos_origen = 'seed'`). El seed no llama al modelo.

Para regenerar el archivo de una factura (o de todas, desde el caché):

```bash
python -m scripts.enriquecer <id>              # → data/enriquecido/<id>.json
python -m scripts.enriquecer --todas --lote 5
python -m scripts.enriquecer <id> --modelo nvidia/nemotron-3.5-lightning-30b-a3b
                                               # → data/enriquecido/<id>__<modelo>.json
```

Los renglones van en lotes, cada uno con un `id`. Lo que vuelve desalineado
o falta se pide de a uno, y los repetidos dentro de una factura se piden una
sola vez. La medición —aciertos contra `scripts/atributos_verdad.json` por
tamaño de lote— es `python -m scripts.atributos --modo modulo --lote 1
--lote 5 --lote 10`.

## Bordes conocidos

- **Tarda.** Una hoja son ~75s, dos hojas ~5min, porque las llamadas son
  secuenciales, más ~30–80 s de atributos. La request se queda esperando: no
  hay jobs en background, y la app espera la respuesta. Pasarlo a `202` +
  polling queda como mejora, y el `id` de la respuesta ya es el handle que
  hace falta para eso.
- **HEIC.** Un iPhone puede mandar `image/heic`. Se acepta y se guarda, pero el
  modelo probablemente no lo lea y vas a ver el aviso de "no traía JSON
  parseable". Convertir del lado del frontend, o acá, cuando aparezca el caso.
- **`proveedor` no entra al `doc`.** Vive en el `meta.json` (como id) y en su
  tabla. Fuera del `doc` a propósito: el contrato canónico es lo que hace
  comparables a los dos pipelines, y agregarle un campo obligaría a `ocr/` a
  producirlo.
- **La app no borra nada, y así queda.** No hay endpoint que deshaga una
  confirmación ni que borre una factura procesada: confirmada es 409 para
  siempre. Lo que existe es borrar TODO, con `python -m scripts.db reset`, que
  es la herramienta para empezar de cero entre mediciones. Deshacer una sola
  factura sería otra cosa —revertir el stock, restaurar el alias que
  `reasignar()` pisó, decidir si el log de `busqueda` se va o se queda— y no
  hace falta mientras el reset esté a mano. Los archivos de `data/` sobreviven
  al reset, así que después la misma factura se vuelve a confirmar sin pagar
  otra llamada al modelo.
- **Importar `app/base/db.py` arrastra el pipeline.** `db.py` toma `DATABASE_URL` de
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
                  La materia prima de la curva de aprendizaje. La escribe
                  `confirmar()`, y la lee `scripts.banco`.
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
(`X250` vs `X 250`), y el GIN sobre `fts` resuelve el full-text. `numeros` guarda
todos los números del nombre sin interpretar qué son —`{250}`, `{15, 22, 200}`,
`{}`— y es lo que separa dos productos casi idénticos como texto:
`adhesivo vinilico sta 250 grs` y `... 500 grs` dan **0.765 de similitud** y
`{250}` contra `{500}` los distingue sin saber que `grs` es una unidad. Sólo
entra al puntaje, entre los candidatos que ya propuso el texto. No es filtro,
porque un tercio de los nombres del ground truth están truncados y un filtro
estricto excluiría a un nombre de su propio match. Tampoco es puerta de
candidatos: compartir un número común (`1 MM`, `X 5`) traía productos sin
relación a llenar el top-k.

## Estructura

```
app/
  main.py          la app y los endpoints. `uvicorn app.main:app`.
  esquemas.py      el contrato HTTP.

  base/            lo que sirve a todos; no importa nada de los otros paquetes.
    entorno.py     el .env, las rutas y DATABASE_URL. No importa nada del
                   proyecto ni crea directorios: la base, los scripts y el
                   banco lo usan sin cargar el pipeline.
    db.py          la conexión a Postgres, y nada más. No sabe de FastAPI.
    llm.py         una llamada a un LLM de NVIDIA que devuelve JSON, con caché
                   y reintentos (`pedir_json`), y lo que comparten todos los
                   que llaman a un modelo: MODELO_ENRIQUECER, EXTRA, `nulo`.

  catalogo/        productos, proveedores y alias, y cómo se busca en ellos.
    catalogo.py    las entidades durables. Funciones planas: el banco que
                   mide la resolución las importa directo, sin levantar un
                   server.
    normalizar.py  cómo se deja un texto para compararlo: `normalizar()` llena
                   `nombre_norm`, `numeros()` llena `numeros`. Sin diccionario
                   del rubro ni regex por formato, a propósito: la consulta
                   pasa por las mismas dos funciones que lo guardado.
    buscar.py      la cascada: alias exacto → candidatos por trigramas (>= 0.4)
                   o full-text (unión, nunca intersección) → puntaje con pesos
                   fijos en Python, números incluidos → top-k con las señales
                   de cada uno, que puede ser menos de k. El puntaje va en
                   Python para que la ablación sea poner un peso en cero.

  facturas/        el flujo de carga: subir, leer, enriquecer, confirmar.
    subidas.py     bytes → archivos con nombre único. No sabe de FastAPI.
    config.py      el puente al pipeline. EL ÚNICO que importa `llm` (el de
                   tesis-facturas), y el import va al final del archivo a
                   propósito: `llm/extraccion.py` lee DIR_CACHE_LLM en el
                   cuerpo del módulo, así que la variable tiene que estar
                   puesta antes. Sólo `main.py` lo importa.
    enriquecer.py  tipo/marca/color/contenido por renglón, en lotes, con NVIDIA.
                   Lo llama el POST; el SDK se carga adentro de la llamada.
    confirmar.py   el camino de escritura: renglón + producto nuevo + stock +
                   alias + log, todo o nada en una transacción. Corre
                   `buscar()` de nuevo por renglón, en orden, para que el log
                   sea reproducible. Lo llama el endpoint y el banco.

  conversacion/    la búsqueda para lo que escribe un cliente. La usan el chat
                   (`/chat/mensaje`), los scripts de medición y los tests.
    interpretar.py un mensaje → la lista de pedidos, sin el relleno (LLM).
    filtrar.py     un pedido y los candidatos de la búsqueda → los que encajan
                   (LLM).
    embeddings.py  texto → vector con el modelo de embeddings de NVIDIA, con
                   caché en data/embeddings/. Completa `producto.embedding`
                   para el script y para confirmar (en segundo plano).
    buscar_cliente.py  un pedido → candidatos: la búsqueda léxica de
                   `catalogo/buscar.py` y la vectorial, fusionadas con RRF.
    facetas.py     los candidatos de una consulta → en qué difieren.
    beta.py        β: un pipeline con estado por pedido, donde el código decide
                   qué hacer y el LLM sólo interpreta. Es el que usa el chat.
    alfa.py        α: un agente LLM con herramientas que decide todo. La línea
                   de base.
    alfa2.py       α2: el mismo agente libre, con el arnés de un agente real
                   (historial completo, herramienta obligatoria).
    chat.py        el chat del celular: una conversación a la vez, con β o α2.
    simulacion.py  hacer conversar un guion de cliente con un sistema.
    registro.py    escribir y leer una conversación, turno por turno, en la
                   base: lo que después se mide.

  Los imports van en un solo sentido: base ← catalogo ← facturas y
  conversacion ← main/esquemas. facturas y conversacion no se importan entre sí.

scripts/catalogo.py  siembra los 68 productos del ground truth. Aparte de reset.
scripts/buscar.py  probar la búsqueda a mano y ver las señales.
scripts/evaluar.py comparar variantes de pesos y umbral sobre el catálogo
                   actual: positivos sintéticos (separando los ambiguos),
                   negativos (qué ve un producto nuevo) y facturas reales.
                   Sólo lectura, a diferencia de `scripts.banco`, que resetea.
scripts/banco.py   la curva de aprendizaje: el corpus dos veces (nuevo →
                   recompra con código → recompra sin código y dañada), medida
                   desde la tabla `busqueda`.
scripts/perturbaciones.py  cómo se daña una descripción. Las mismas para los
                   tests y para el banco.
scripts/enriquecer.py  corre el enriquecimiento sobre facturas procesadas.
scripts/atributos.py   lo mide contra atributos_verdad.json, por lote y modelo.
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
