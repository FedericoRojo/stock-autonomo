-- schema.sql — la fuente de verdad del esquema. Se lee de corrido.
--
-- Lo aplica `python -m scripts.db reset`, que antes borra el schema entero. No
-- hay migraciones a propósito: durante la tesis el esquema cambia seguido y no
-- hay datos que preservar. Lo que sobrevive a un reset es el seed
-- (`proveedores.json`, vía `scripts/db.py`), versionado acá al lado. El
-- catálogo de prueba se siembra aparte, con `scripts/catalogo.py`.
--
-- La decisión que ordena todo el archivo es separar dos cosas que hoy viven
-- juntas en `data/facturas/<id>.json`:
--
--   renglon_factura   hecho histórico, inmutable. "El 17/9 el proveedor 3 me
--                     facturó esto a este precio."
--   producto          entidad durable, editable, con stock. Es lo que el
--                     cliente busca y lo que acumula cantidad.
--
-- Sin esa separación el stock no funciona: `ADHESIVO VINILICO STA X 250 GRS.` y
-- `ADHESIVO VINILICO STA X250 GRS` son dos renglones y un solo producto, y si
-- cada factura insertara filas nuevas la cantidad nunca se acumularía.
--
-- La tabla que une las dos es `alias`, y es el mecanismo de aprendizaje de todo
-- el sistema. Ver su comentario más abajo.


CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- `unaccent` NO se instala, y es una decisión, no un olvido. La normalización
-- corre en Python (`nucleo/texto.py`) y lo que se guarda ya viene normalizado,
-- así que una sola función decide qué significa "el mismo texto" y la usan las
-- dos puntas: el alta del producto y la búsqueda. Si además existiera un
-- `unaccent` del lado de SQL habría dos definiciones y el día que difieran el
-- matching se vuelve impredecible.
--
-- De regalo evita un problema conocido: `unaccent` no es IMMUTABLE, así que no
-- se puede usar en una columna generada ni en un índice sin envolverla en una
-- función propia marcada a mano.


-- ---------------------------------------------------------------------------
-- proveedor
-- ---------------------------------------------------------------------------
-- Es media clave de matching, y por eso deja de ser el texto libre que hoy
-- recibe `POST /facturas`. Con un `str` del formulario, "uju", "UJU" y "Uju "
-- serían tres proveedores y el paso de matching por código fallaría sin error
-- visible: simplemente no encontraría el alias y preguntaría de nuevo.

CREATE TABLE proveedor (
  id     integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nombre text NOT NULL,                    -- como se muestra, tal cual se cargó
  clave  text NOT NULL UNIQUE,             -- nucleo.texto.clave(nombre)
  creado timestamptz NOT NULL DEFAULT now()
);

-- `clave` la calcula `clave()` de `nucleo/texto.py`, que ya existía y hace
-- exactamente esto: minúsculas, sin acentos, sin separadores. El UNIQUE sobre
-- ella es lo que ataja el duplicado por mayúsculas o puntuación.
--
-- Lo que NO ataja es "Dist. X" contra "Distribuidora X": son claves distintas y
-- para la base son dos proveedores. Eso lo resuelve que el usuario elija de una
-- lista en vez de tipear, que es el motivo de `GET /proveedores`.


-- ---------------------------------------------------------------------------
-- producto
-- ---------------------------------------------------------------------------
-- El catálogo. Lo que el cliente busca y lo que tiene stock.

CREATE TABLE producto (
  id                  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  nombre              text NOT NULL,       -- canónico, editable por el usuario
  nombre_norm         text NOT NULL,       -- normalizar(nombre): lo que se compara
  ean                 text UNIQUE,         -- EAN/UPC. Raro en el corpus, pero es
                                           -- identidad global cuando está.

  -- Todos los números del nombre, sin interpretar qué son (`numeros()` de
  -- `app/normalizar.py`). Es la señal que separa lo que los trigramas
  -- confunden: `X 250 GRS` y `X 500 GRS` tienen similitud altísima y son cosas
  -- distintas, y `{250}` contra `{500}` lo dice sin saber que GRS es una
  -- unidad. Vale igual para un conteo (`X 6 COLORES`) o un número de modelo
  -- (`EDDING 360`), justamente porque no distingue.
  --
  -- En `buscar()` sólo entra al score (Jaccard, que se abstiene si algún lado
  -- está vacío), entre candidatos que el texto ya propuso. No es filtro: 22 de
  -- los 68 nombres del ground truth están truncados a 47 caracteres y 19 cortan
  -- a mitad de token, y un filtro estricto excluiría a un nombre de su propio
  -- match por haber perdido el último número. Tampoco es puerta de candidatos:
  -- compartir un número común (`1 MM`, `X 5`) traía productos sin relación.
  --
  -- Reemplazó a `presentacion_valor/unidad`, que se sacaron porque extraerla
  -- exigía una regex por formato. La presentación volvió como `contenido_*`
  -- (abajo), pero de otra fuente: el LLM de `app/enriquecer.py` y la
  -- confirmación de un humano, no una regex.
  numeros             numeric[] NOT NULL DEFAULT '{}',

  -- Atributos. Los propone `app/enriquecer.py` (Gemma) por renglón al subir la
  -- factura, y se escriben acá cuando el usuario confirma un producto NUEVO,
  -- tal como los dejó en la pantalla. Elegir un producto existente no los
  -- toca: el producto se queda con los que ya tenía. Nullable a propósito:
  -- el enriquecimiento puede fallar, y un producto es buscable sin ellos.
  --
  -- Hoy NO entran a `buscar()`: el ranking es el mismo con o sin atributos.
  tipo                text,                -- "cinta de regalo": qué es, sin marca ni medidas
  marca               text,
  color               text,
  -- El contenido por envase: 50 m, 250 g, 100 hojas, 12 u. NO se llama
  -- `unidad` porque esa ya es la unidad de venta del renglón (`CAMPOS_ITEM`).
  -- La lista de unidades válidas es `UNIDADES_VALIDAS` de `app/enriquecer.py`,
  -- y la valida `esquemas.Contenido`, no un CHECK: una sola definición.
  contenido_valor     numeric,
  contenido_unidad    text,
  -- Quién los escribió: 'confirmacion' (un humano en la pantalla), 'seed'
  -- (`imagenes/atributos_catalogo.json`, revisado a mano), o NULL si no hay.
  atributos_origen    text,

  categoria           text,                -- de taxonomía CERRADA, no inventada
  alias_texto         text[] NOT NULL DEFAULT '{}',  -- "birome", "plasticola"
  texto_busqueda      text,                -- nombre + marca + alias, concatenado

  -- En unidades de venta. Cada renglón confirmado suma `cantidad × factor`
  -- (ver `alias.factor`); lo que ya estaba no se recalcula nunca.
  stock               numeric NOT NULL DEFAULT 0,
  creado              timestamptz NOT NULL DEFAULT now(),
  actualizado         timestamptz NOT NULL DEFAULT now(),

  -- Full-text en español. La forma de DOS argumentos es obligatoria: con la de
  -- uno, `to_tsvector(text)` depende de `default_text_search_config` y es
  -- apenas STABLE, así que Postgres rechaza la columna generada. Con la config
  -- explícita es IMMUTABLE y se puede almacenar e indexar.
  --
  -- Cae a `nombre_norm` mientras `texto_busqueda` sea NULL, que es el estado de
  -- todo producto recién creado: la búsqueda funciona desde el minuto cero y
  -- mejora sola cuando el enriquecimiento llena la otra columna.
  fts tsvector GENERATED ALWAYS AS
      (to_tsvector('spanish', coalesce(texto_busqueda, nombre_norm))) STORED,

  -- El embedding del producto (etapa 1 de la búsqueda conversacional): lo que
  -- encuentra "algo para alumbrar" → linterna sin compartir palabras. Lo
  -- escribe `completar_catalogo()` de `app/conversacion/embeddings.py`, sobre
  -- nombre + tipo + marca + alias: el endpoint de confirmar después de crear
  -- productos, y `scripts/embeddings.py` para el seed o si eso falló.
  --
  -- `vector` SIN dimensión a propósito: la dimensión es del modelo, y fijarla
  -- ataría el esquema a uno. `embedding_modelo` dice cuál lo calculó, porque
  -- comparar un vector de consulta contra uno de producto de OTRO modelo da
  -- un número sin sentido y ningún error: la búsqueda filtra por esta columna.
  -- Sin índice: con 2.000 productos o menos, recorrerlos todos alcanza.
  embedding           vector,
  embedding_modelo    text,

  CHECK ((contenido_valor IS NULL) = (contenido_unidad IS NULL))
);

-- Trigramas: tolera los typos de lectura (`ADRESIVO` por `ADHESIVO`) y los
-- espacios que el modelo pone o saca (`X250` vs `X 250`). El operador `%` usa
-- este índice, que es lo que permite no escanear el catálogo entero por
-- renglón.
CREATE INDEX producto_norm_trgm ON producto USING gin (nombre_norm gin_trgm_ops);
CREATE INDEX producto_busq_trgm ON producto USING gin (texto_busqueda gin_trgm_ops);

CREATE INDEX producto_fts       ON producto USING gin (fts);
CREATE INDEX producto_categoria ON producto (categoria);

-- `numeros` no lleva índice: `buscar()` ya no busca por él, sólo lo lee de
-- las filas que trajo el texto.

-- `embedding` no lleva índice (ver su comentario, arriba).


-- ---------------------------------------------------------------------------
-- alias
-- ---------------------------------------------------------------------------
-- La tabla más importante del esquema, aunque sea la más chica.
--
-- Se escribe cuando el usuario confirma un renglón, y es lo que hace que el
-- sistema se vuelva determinista con el uso: la SEGUNDA vez que un proveedor
-- factura el mismo artículo, el match sale de acá, exacto, y el matching por
-- texto no llega a correr. Eso vuelve al sistema inmune a que el modelo haya
-- leído la descripción distinto esta vez — porque no mira la descripción.
--
-- Corolario que baja mucho la vara del matching por texto: sólo corre la
-- primera vez que un proveedor factura un artículo. No es un clasificador que
-- tenga que acertar, es una lista de sugerencias para alguien que ya está
-- mirando la pantalla.

CREATE TABLE alias (
  proveedor_id integer NOT NULL REFERENCES proveedor(id) ON DELETE CASCADE,
  codigo       text    NOT NULL,
  producto_id  integer NOT NULL REFERENCES producto(id) ON DELETE CASCADE,

  -- De qué campo del renglón salió: 'codigo' o 'codigo_proveedor'. NO es parte
  -- de la clave y no se usa para buscar. Existe para poder medir cuál de los
  -- dos está cargando realmente los matches, que es un dato que hoy no tenemos.
  campo        text    NOT NULL,
  origen       text    NOT NULL,   -- 'confirmacion' | 'seed'

  -- Cuántas unidades de stock trae UNA unidad facturada con este código:
  -- `FOLIO LUMA A4 X 100 UND` × 3, si el local vende el folio suelto, entran
  -- 300. Vive acá y no en `producto` porque depende de cómo factura cada
  -- proveedor: el mismo folio puede venir de a 100 de uno y suelto de otro.
  --
  -- No es `producto.contenido_*`, aunque a veces coincida. El contenido
  -- describe el envase (`CUADERNO X 48 HJS` son 48 hojas) y no entra en
  -- ninguna cuenta; el factor es una decisión del local sobre cómo vende, y
  -- el texto no la trae. Por eso lo confirma un humano y se aprende como el
  -- alias: la primera vez a mano, las siguientes ya viene.
  --
  -- Entero: una unidad facturada no se vende en fracciones.
  factor       integer NOT NULL DEFAULT 1 CHECK (factor >= 1),
  creado       timestamptz NOT NULL DEFAULT now(),

  -- La PK ES el índice del lookup. No hace falta ninguno más.
  PRIMARY KEY (proveedor_id, codigo)
);

-- Un mismo producto puede tener dos filas del mismo proveedor —una por
-- `codigo`, otra por `codigo_proveedor`— y está bien: son strings distintos y
-- las dos apuntan al mismo `producto_id`. Cuando son el MISMO string (las 12
-- filas de uju en el ground truth) entra una sola, con `campo='codigo'`.
CREATE INDEX alias_producto ON alias (producto_id);


-- ---------------------------------------------------------------------------
-- renglon_factura
-- ---------------------------------------------------------------------------
-- El hecho histórico. Una fila por línea de una factura confirmada.
--
-- Duplica los campos que ya están en `data/facturas/<id>.json`, y eso no es
-- tener dos verdades: no son el mismo hecho. El JSON es lo que el MODELO LEYÓ;
-- esta fila es lo que el USUARIO CONFIRMÓ, y pueden diferir justamente porque
-- la pantalla existe para corregir. El JSON es la procedencia, la fila es el
-- dato consultable.

CREATE TABLE renglon_factura (
  id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_subida    text    NOT NULL,   -- el handle de data/facturas/<id>.json
  proveedor_id integer NOT NULL REFERENCES proveedor(id),
  fila         integer NOT NULL,   -- índice dentro de doc.items

  -- Estas nueve espejan CAMPOS_ITEM de `nucleo/esquema.py`, en ese orden.
  -- `scripts/db.py check` las compara contra la lista de allá y falla si se
  -- desincronizan: un campo nuevo en el esquema canónico tiene que romper
  -- fuerte, no aparecer como una columna que nadie escribe nunca.
  codigo           text,
  descripcion      text,
  cantidad         numeric,
  unidad           text,
  precio_unitario  numeric,
  descuento_pct    numeric,
  importe          numeric,
  codigo_barras    text,
  codigo_proveedor text,

  -- A qué producto resolvió. NULL mientras no esté confirmado.
  producto_id  integer REFERENCES producto(id),
  confirmado   timestamptz,

  -- El factor con el que ESTE renglón entró al stock: sumó
  -- `cantidad × factor`. Se copia y no se lee del alias porque el alias puede
  -- cambiar después (el proveedor cambió el envase), y eso no reescribe lo que
  -- ya entró. `cantidad` queda como estaba impresa, así sigue cerrando contra
  -- `importe`. 1 en los descartados: no sumaron nada.
  factor       integer NOT NULL DEFAULT 1 CHECK (factor >= 1),

  -- Lo que el LLM propuso como atributos para ESTA fila
  -- ({tipo, marca, color, contenido}), NULL si no hubo propuesta. Mismo
  -- principio que `busqueda`: contra los atributos que quedaron en `producto`,
  -- es lo propuesto contra lo confirmado, y mide al enriquecimiento en uso real.
  atributos_propuestos jsonb,

  -- Una factura no puede tener dos veces la misma fila. Es lo que hace que
  -- reenviar una confirmación sea idempotente en vez de duplicar el stock.
  UNIQUE (id_subida, fila)
);

CREATE INDEX renglon_producto  ON renglon_factura (producto_id);
CREATE INDEX renglon_proveedor ON renglon_factura (proveedor_id);
CREATE INDEX renglon_subida    ON renglon_factura (id_subida);


-- ---------------------------------------------------------------------------
-- busqueda
-- ---------------------------------------------------------------------------
-- El log de lo que `buscar()` ofreció y lo que el usuario eligió. Es la
-- materia prima de la curva de aprendizaje: recall@k y "% resuelto por alias"
-- contra el número de confirmaciones acumuladas. Sin esto no hay forma de
-- mostrar que el sistema mejora con el uso, que es el resultado principal.
--
-- Se define ahora y la escribe `confirmar()` más adelante. Existe desde ya
-- para que `buscar()` devuelva desde el primer día lo que esta tabla necesita
-- —las señales crudas de cada candidato, no sólo el orden— y no haya que
-- rediseñarla cuando aparezca quien la escriba.

CREATE TABLE busqueda (
  id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

  -- De qué renglón de qué factura salió esta búsqueda. NULL cuando la hizo
  -- alguien desde el cuadro de búsqueda manual, sin factura. Es lo que permite
  -- agrupar el log por factura y ponerlo en orden para la curva.
  id_subida    text,
  fila         integer,

  consulta     text    NOT NULL,             -- lo que entró, crudo: lo LEÍDO, no lo corregido
  proveedor_id integer REFERENCES proveedor(id),
  codigo       text,
  via_alias    boolean NOT NULL,             -- resuelta por alias exacto, sin llegar al texto

  -- Los candidatos ofrecidos, con sus señales:
  --   [{producto_id, trgm, fts, jaccard_num, score, rank}, ...]
  -- jsonb y no una tabla hija porque se escribe una vez, se lee entero, y la
  -- lista de señales va a cambiar con la tabla de ablación. Cuando haga falta
  -- consultarlas por columna, se normaliza.
  candidatos   jsonb   NOT NULL,

  elegido      integer REFERENCES producto(id),   -- NULL hasta que el usuario confirme
  rank_elegido integer,                      -- posición del elegido entre los ofrecidos; NULL si no estaba
  creado       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX busqueda_proveedor ON busqueda (proveedor_id);
CREATE INDEX busqueda_subida    ON busqueda (id_subida, fila);


-- >>> etapa 3: registro de conversaciones
-- ---------------------------------------------------------------------------
-- conversacion / turno
-- ---------------------------------------------------------------------------
-- El registro de las conversaciones de un cliente con el sistema, turno por
-- turno. Es el análogo de `busqueda` para el lado del cliente: de acá salen
-- todas las métricas de la evaluación (acierto, turnos, preguntas inútiles,
-- "no lo tenemos", "agotado", llamadas al LLM), y más adelante la confirmación
-- a demanda (lo que el cliente eligió de una lista se vuelve alias).
--
-- Lo escribe `app/conversacion/registro.py`: el simulador de la etapa 3 y,
-- más adelante, el chat. Entra a una base con datos sin reset con
-- `python -m scripts.preparar_etapa3`, que lee este bloque entre las marcas
-- `>>>` y `<<<` y lo aplica con IF NOT EXISTS: una sola definición.

CREATE TABLE conversacion (
  id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  corrida    text,                 -- la etiqueta de una tanda ("piso-1"); NULL en un chat real
  sistema    text NOT NULL,        -- quién atendió: 'piso', 'alfa', 'beta'
  caso       text,                 -- id de `casos_simulador.json`; NULL en un chat real
  origen     text NOT NULL CHECK (origen IN ('simulador', 'chat')),
  -- Lo que el cliente simulado quería: [{producto_id, agotado, descripcion}].
  -- NULL en un chat real, donde nadie lo sabe.
  objetivos  jsonb,
  creada     timestamptz NOT NULL DEFAULT now(),
  cerrada    timestamptz
);

CREATE INDEX conversacion_corrida ON conversacion (corrida);

CREATE TABLE turno (
  id               integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  conversacion_id  integer NOT NULL REFERENCES conversacion(id) ON DELETE CASCADE,
  n                integer NOT NULL,                -- 1, 2, 3…: el orden en la charla
  rol              text NOT NULL CHECK (rol IN ('cliente', 'sistema')),
  texto            text NOT NULL,

  -- El detalle, en jsonb por la misma razón que `busqueda.candidatos`: se
  -- escribe una vez y se lee entero, y su forma va a cambiar con α y β.
  --   sistema: por pedido, {pedido, texto, slots, candidatos: [{producto_id,
  --            score}], accion, producto_id, opciones, disponible, stock,
  --            elegido, de_lista}
  --   cliente simulado: por objetivo, 'acepta' | 'rechaza' | 'sigue', y si
  --            terminó la conversación
  detalle          jsonb,
  llamadas_llm     integer NOT NULL DEFAULT 0,
  latencia_s       numeric,
  creado           timestamptz NOT NULL DEFAULT now(),

  UNIQUE (conversacion_id, n)
);
-- <<< etapa 3
