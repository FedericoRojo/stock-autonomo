# stock-autonomo

Un sistema de stock para un comercio chico, donde la mercadería se carga
**sacándole una foto a la factura del proveedor** y se consulta **por chat, con
el lenguaje de un cliente**.

Trabajo final de la Licenciatura en Ciencias de la Computación.

> **Demo:**

https://github.com/user-attachments/assets/cb02bb8a-e612-4fdf-8cdd-f60c5c0e5f39



## Qué hace

**Carga de facturas.** Desde el celular se le saca una foto a la factura. Un
modelo de lenguaje multimodal lee la tabla de items, y para cada renglón el
sistema propone a qué producto del catálogo corresponde. La persona confirma o
corrige, y se actualiza el stock. Los renglones cuyo par (proveedor, código) ya
se confirmó antes se resuelven solos, así que la segunda factura del mismo
proveedor da menos trabajo que la primera.

**Chat de búsqueda.** Un cliente escribe como escribiría por WhatsApp
("¿tenés cinta de 20 mm? y una cartulina"). El sistema separa los pedidos, busca
cada uno en el catálogo y contesta: si lo hay, si no lo hay, o una pregunta
cuando hay varios productos posibles ("¿qué color de cartulina buscás?"). Nunca
ofrece un producto que no salió de una búsqueda ni una disponibilidad que no
salió del stock.

## Cómo está armado

```
stockReactNative/   la app (Expo): la pantalla de carga y el chat
       │  HTTP
       ▼
stock/              el backend (FastAPI + PostgreSQL): catálogo, búsqueda,
       │            confirmación de facturas y el chat
       │  import
       ▼
tesis-facturas/     la extracción: foto de factura → items y totales
```

| Carpeta | Qué es | Detalle |
|---|---|---|
| [`tesis-facturas/`](tesis-facturas/) | Dos pipelines de extracción de facturas y la medición que los compara | [README](tesis-facturas/README.md) |
| [`stock/`](stock/) | La API, el esquema, la búsqueda y los dos sistemas de chat | [README](stock/README.md) |
| [`stockReactNative/`](stockReactNative/) | La app del celular | [README](stockReactNative/README.md) |

## Decisiones de diseño

**OCR propio contra un modelo de lenguaje.** Se construyeron dos pipelines para
leer la factura y se midieron con el mismo contrato de salida y las mismas
funciones:

- **A:** PaddleOCR corriendo local, y la tabla reconstruida con geometría (un
  modelo sólo ubica dónde está). La idea era depender lo menos posible de un
  tercero. La desventaja: no generaliza bien, y cada formato nuevo de factura
  pide más código.
- **B:** un LLM multimodal lee la factura entera y devuelve JSON. Depende de un
  proveedor que corra el modelo, pero un formato nuevo no agrega complejidad.

Los resultados fueron parecidos (ver abajo), y quedó **B** por eso último.

**Un catálogo que aprende de la carga, con una persona en el medio.** El
objetivo es ahorrarle tiempo a quien carga sin meter errores en el stock. Lo
que se resuelve solo es lo seguro: el par (proveedor, código) ya confirmado.
Para el resto se buscan candidatos y la persona elige. Esa búsqueda combina
**full-text y trigramas**, porque al cargar se comparan nombres "técnicos" con
nombres "técnicos": la descripción del proveedor contra cómo está cargado el
producto. Al confirmar, un LLM le propone atributos al producto (tipo, marca,
color, contenido), que después usa el chat.

**Otra búsqueda para el lenguaje de un cliente.** Un cliente no nombra los
productos como figuran en la base. Por eso el chat suma pasos: un LLM separa
los pedidos del mensaje, otro genera alias para cada producto (los nombres con
que la gente se refiere a él), y los **embeddings** capturan el significado de
la consulta. La búsqueda léxica y la semántica se combinan con **RRF**
(Reciprocal Rank Fusion).

**Dos sistemas de chat, para medir cuánto control conviene tener:**

- **β (plantilla):** el código decide qué hacer con cada pedido (preguntar,
  listar, responder o decir que no hay), y el LLM sólo interpreta el lenguaje.
  Por construcción no puede inventar un producto, pero sólo cubre los casos
  pensados de antemano.
- **α2 (agente libre):** un agente con herramientas (`buscar`, `contestar`)
  que decide todo. Es más versátil.

Se compararon y quedó **β**: es menos versátil, pero da más control sobre lo
que el sistema le dice al cliente.

## Resultados

**Extracción de facturas:** aciertos por campo sobre los 68 renglones del
corpus, contra un ground truth hecho a mano.

| Campo | A (OCR y código) | B (modelo) |
|---|---|---|
| Código | 68 de 68 | 68 de 68 |
| Descripción | 45 de 68 | **51 de 68** |
| Cantidad | 64 de 68 | **68 de 68** |
| Precio unitario | 67 de 68 | 67 de 68 |
| Importe | 43 de 68 | **51 de 68** |

**Chat:** pedidos resueltos en las conversaciones de prueba, escritas con guion
para que la medición sea reproducible.

| Sistema | Pedidos resueltos | Productos inventados |
|---|---|---|
| α2 (agente libre) | 18 de 18 | 0 |
| β (plantilla) | 16 de 18 | 0 |

α2 resolvió más, pero antes de llegar al producto correcto llegó a confirmarle
al cliente productos equivocados. β no lo hizo nunca, y además gastó menos.

## Tecnologías

- **Backend:** Python 3.12, FastAPI, PostgreSQL 16 con `pg_trgm`, full-text y
  `pgvector`, en Docker.
- **App:** React Native con Expo y TypeScript.
- **Extracción:** PaddleOCR (pipeline A); Kimi K3.1 Pro por NanoGPT (pipeline B).
- **Modelos en el backend:** Qwen 3.8 27B por Groq (chat), Gemma 4 31B por
  NVIDIA (atributos), `nemotron-3-embed-1b` por NVIDIA (embeddings).
- **Tests:** pytest, unos 450 tests en `stock/`.

## Cómo correrlo

Hace falta Python 3.12, Docker, Node y tres claves de API: **NanoGPT** (lectura
de facturas), **NVIDIA** (atributos y embeddings) y **Groq** (chat).

Que sean tres proveedores no es una necesidad del diseño. Las pruebas se
hicieron con los planes gratuitos, y cada parte fue a parar al proveedor que la
permitía gratis. Cada modelo se elige con una variable de entorno (`MODELO_FACTURA`,
`MODELO_BETA`, `MODELO_ENRIQUECER`…), así que en principio alcanzaría con un solo
proveedor, aunque esa combinación no se probó.

```bash
# el backend
cd stock
python -m venv .venv
.venv\Scripts\activate                    # Linux/Mac: . .venv/bin/activate
pip install -r requirements.txt
pip install -e ../tesis-facturas[llm]     # el pipeline de extracción
cp .env.example .env                      # y completar las claves
docker compose up -d                      # la base, en el puerto 5442
python -m scripts.db reset                # esquema + proveedores
uvicorn app.main:app --reload --host 0.0.0.0

# la app, en otra terminal
cd stockReactNative
npm install
npx expo start                            # y abrirla con Expo Go
```

El detalle de cada parte (variables de entorno, scripts de medición, el
esquema) está en el README de cada carpeta.

## Estado y limitaciones

- **Proyecto cerrado.** El código quedó como se entregó la tesis. Lo que falla
  se documenta, no se corrige.
- **Las facturas reales no están en el repo.** Las del corpus tienen datos de
  proveedores, así que el catálogo arranca vacío y se llena cargando facturas.
- **La carga es lenta.** Una hoja tarda alrededor de 75 segundos y la request
  espera: no hay procesamiento en segundo plano.
- **Tests:** en `stock/` falla uno desde antes del cierre
  (`test_espera_usa_retry_after_con_tope`, un problema del doble de prueba, no
  del código). En `tesis-facturas/`, `test_estandarizar` necesita además
  `pillow` y `numpy`.

## Licencia

[MIT](LICENSE).
