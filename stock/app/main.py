"""main.py — la app y los endpoints.

    GET  /proveedores                  la lista para elegir
    POST /proveedores                  uno nuevo; 409 si ya existe

    POST /facturas                     multipart/form-data
      proveedor_id : int               requerido
      imagenes     : file[]            1..N, EN ORDEN DE HOJA
    GET  /facturas/{id}                lo mismo que devolvió el POST, sin llamar
                                       al modelo; `estado` dice si ya se confirmó
    GET  /facturas/{id}/candidatos     un top-k de productos por renglón
    POST /facturas/{id}/confirmar      el usuario decidió cada renglón; se escribe
                                       todo o nada. 409 si ya estaba confirmada

    GET  /productos?q=                 búsqueda manual, para cuando ningún
                                       candidato sirve

    POST /chat/mensaje                 un mensaje del cliente → la respuesta de β
                                       (o de α2, con SISTEMA_CHAT=alfa2 en el .env);
                                       409 si hay otro en curso
    POST /chat/reset                   la próxima conversación empieza de cero

Una request a `POST /facturas` es **una factura**, con todas sus hojas. El
orden en que vienen las imágenes es el orden de las hojas, y eso no es un
detalle: la fusión toma el recuadro de totales de la última hoja que traiga
uno. Quién decide qué fotos van juntas es el frontend; para cuando llega acá
esa pregunta ya está contestada y este módulo nunca ve un booleano de "son la
misma factura".

El flujo completo, desde el frontend: subir (POST /facturas) → pedir
candidatos (GET .../candidatos) → mostrar la tabla con un top-k por fila y un
cuadro de búsqueda manual (GET /productos) → confirmar (POST .../confirmar).
Después de eso, la misma factura resuelta por alias la próxima vez.

Los atributos (tipo, marca, color, contenido) viajan por el mismo camino: el
POST los propone por renglón con `enriquecer_factura`, los candidatos los
traen —la propuesta del renglón y los que ya tiene cada producto—, y
confirmar los escribe en el producto sólo si es nuevo. No tocan el ranking.

El factor también: los candidatos traen el del alias (`factor`) y el que
sugiere el contenido (`factor_sugerido`), y confirmar recibe el que eligió el
usuario, suma `cantidad × factor` al stock y lo deja en el alias.

Para probarlo a mano: `http://localhost:8000/docs` tiene el formulario de subida.
"""

from __future__ import annotations

import logging

from fastapi import (BackgroundTasks, FastAPI, File, Form, HTTPException, Query,
                     UploadFile)
from fastapi.middleware.cors import CORSMiddleware

from .base.entorno import CORS_ORIGENES
from .catalogo import catalogo
from .catalogo.buscar import buscar
from .catalogo.catalogo import ProveedorDuplicado
from .conversacion.chat import Chat, ContratoRoto, Ocupado, sistema_del_chat
from .conversacion.embeddings import completar_catalogo
from .esquemas import (Candidato, CandidatosFactura, CandidatosRenglon,
                       ConfirmacionFactura, MensajeCliente, Proveedor, ProveedorNuevo,
                       RespuestaChat, RespuestaFactura, ResumenConfirmacion)
from .facturas.config import MODELO_FACTURA, extraer_factura
from .facturas.confirmar import (ConfirmacionInvalida, YaConfirmada, confirmar,
                                 esta_confirmada)
from .facturas.enriquecer import (a_atributos, avisos_atributos, enriquecer_factura,
                                  leer_enriquecido, sugerir_factor)
from .facturas.subidas import (HojaEntrante, SubidaInvalida, guardar,
                               guardar_extraccion, leer_extraccion, leer_meta)

log = logging.getLogger("stock")

app = FastAPI(
    title="stock",
    description="Recibe fotos de facturas, propone a qué productos corresponde "
                "cada renglón, y carga el stock cuando el usuario confirma.",
    version="0.2.0",
)

# El browser bloquea la request antes de que salga si el frontend vive en otro
# puerto, y el error que muestra no dice "CORS" de forma evidente. Sin orígenes
# configurados no se monta nada, que es lo que corresponde si algún día este
# mismo FastAPI sirve el frontend.
if CORS_ORIGENES:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGENES,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# ---------------------------------------------------------------------------
# proveedores
# ---------------------------------------------------------------------------

@app.get("/proveedores", response_model=list[Proveedor])
def listar_proveedores() -> list[Proveedor]:
    """Los proveedores cargados.

    Existe para que el frontend muestre una lista en vez de un campo de texto, y
    eso no es cosmético: el `id` que elijas acá es media clave de matching
    —`(proveedor_id, codigo)` es lo que reconoce un producto ya visto— así que
    "Dist. X" tipeado en lugar de "Distribuidora X" no sería un typo sino un
    proveedor nuevo, con su catálogo vacío y sin ninguno de los alias aprendidos.
    """
    return catalogo.listProveedor()


@app.post("/proveedores", response_model=Proveedor, status_code=201)
def crear_proveedor(body: ProveedorNuevo) -> Proveedor:
    """Un proveedor nuevo. 409 si ya hay uno con el mismo nombre normalizado.

    409 y no 200 devolviendo el existente: crear algo que ya estaba y crear algo
    nuevo son dos resultados distintos y quien llama suele querer distinguirlos.
    El `detail` nombra al que ya existía, así que el frontend puede ofrecer
    usarlo sin tener que volver a pedir la lista.
    """
    try:
        return catalogo.newProveedor(body.nombre)
    except ProveedorDuplicado as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ---------------------------------------------------------------------------
# facturas
# ---------------------------------------------------------------------------

@app.post("/facturas", response_model=RespuestaFactura)
def subir_factura(
    proveedor_id: int = Form(..., description="El id de `GET /proveedores`."),
    imagenes: list[UploadFile] = File(..., description="Las hojas, en orden."),
) -> RespuestaFactura:
    """Las hojas de una factura → el documento que extrajo el modelo.

    Es `def` y no `async def` a propósito. `extraer_factura` bloquea: es una
    llamada HTTP sincrónica al modelo por cada hoja, de decenas de segundos.
    Declarado así, FastAPI lo corre en su threadpool; con `async def` el mismo
    código congelaría el event loop y el server atendería una factura por vez.
    """
    # Antes de escribir nada: un id que no existe es un 400, y conviene darlo
    # ahora y no después de haber guardado las fotos de una factura que no se va
    # a poder atribuir a nadie.
    proveedor = catalogo.proveedorByID(proveedor_id)
    if proveedor is None:
        raise HTTPException(
            status_code=400,
            detail=f"no hay ningún proveedor con id {proveedor_id}. "
                   f"Pedí la lista en GET /proveedores.")

    try:
        id_subida, rutas = guardar(
            proveedor_id,
            [HojaEntrante(img.filename or "sin-nombre", img.content_type,
                          img.file.read())
             for img in imagenes],
        )
    except SubidaInvalida as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        doc, avisos = extraer_factura(rutas)
    except RuntimeError as e:
        # La que lanza `api._api_key` cuando no hay credencial. Es una falla de
        # configuración de este server, no algo que el cliente pueda arreglar.
        raise HTTPException(status_code=500, detail=str(e)) from e
    except Exception as e:
        # Que la API del modelo se caiga, corte o rechace la imagen tampoco es
        # culpa de quien subió la foto. Las imágenes ya quedaron guardadas bajo
        # `id_subida`, así que el intento no se perdió.
        raise HTTPException(
            status_code=502,
            detail=f"falló la llamada al modelo ({type(e).__name__}): {e}",
        ) from e

    # La fusión de las hojas corre acá y no vuelve a correr nunca para esta
    # factura: `GET /facturas/{id}` lee este archivo.
    guardar_extraccion(id_subida, doc, avisos, MODELO_FACTURA)

    # Los atributos propuestos por renglón, a `data/enriquecido/<id>.json`.
    # Una falla acá NO es una falla del POST: la extracción ya se pagó y está
    # guardada, y los atributos se pueden completar a mano al confirmar. Lo
    # que el usuario ve es el aviso, que sale del archivo (o de su ausencia).
    if doc["items"]:
        try:
            enriquecer_factura(id_subida)
        except Exception:
            log.exception("falló el enriquecimiento de %s", id_subida)

    return RespuestaFactura(id=id_subida, proveedor=proveedor,
                            hojas=len(rutas), doc=doc,
                            avisos=avisos + avisos_atributos(id_subida))


def _factura(id_subida: str) -> tuple[dict, dict, dict]:
    """`(meta, extraccion, proveedor)` de una factura procesada, o la HTTPException.

    Lo comparten los tres endpoints que arrancan de una factura que ya existe.
    Lee dos archivos porque son dos hechos distintos y cada uno vive en un
    lugar: `meta.json` dice qué se subió —el proveedor, cuántas hojas—, y
    `facturas/<id>.json` dice qué se extrajo. Duplicar el proveedor en los dos
    sería tener dos verdades el día que se pueda editar.
    """
    meta = leer_meta(id_subida)
    if meta is None:
        raise HTTPException(status_code=404,
                            detail=f"no hay ninguna subida con id '{id_subida}'")

    extraccion = leer_extraccion(id_subida)
    if extraccion is None:
        # La subida existe pero no tiene resultado: el POST se cortó entre
        # guardar las fotos y terminar de procesarlas. Las imágenes están, así
        # que el intento es recuperable; hoy, volviéndolas a subir.
        raise HTTPException(
            status_code=404,
            detail=(f"la subida '{id_subida}' existe pero no se procesó: no "
                    f"hay extracción guardada para ese id"))

    # El `meta.json` guarda el id, no el nombre, así que el nombre se resuelve
    # acá: renombrar un proveedor se ve en las facturas viejas en vez de dejarlas
    # mostrando el nombre que tenía el día que las subiste.
    proveedor = catalogo.proveedorByID(meta["proveedor_id"])
    if proveedor is None:
        # No es un 404 de esta factura: la factura está. Es que el proveedor al
        # que apuntaba ya no existe, o sea un `reset` de la base con subidas
        # viejas todavía en `data/`. 409 porque lo que hay es una inconsistencia
        # entre el disco y la base, no un recurso ausente.
        raise HTTPException(
            status_code=409,
            detail=(f"la subida '{id_subida}' apunta al proveedor "
                    f"{meta['proveedor_id']}, que no existe en la base. "
                    f"¿Corriste `scripts.db reset` con subidas viejas en data/?"))

    return meta, extraccion, proveedor


@app.get("/facturas/{id_subida}", response_model=RespuestaFactura)
def ver_factura(id_subida: str) -> RespuestaFactura:
    """Una factura ya procesada. Dos `json.loads` y una consulta de estado.

    **No llama al modelo ni vuelve a fusionar las hojas.** La fusión corrió una
    sola vez, en el POST, y dejó el `doc` en `data/facturas/<id>.json`; acá se
    lee. Para quien consulta, una factura es un documento: que haya entrado
    como tres fotos es un detalle de cómo llegó y no sobrevive hasta acá.

    Que este camino no dependa de `llm` es el punto, más que ahorrarse el
    trabajo de fusionar. El `doc` que sirve el GET es el mismo objeto que
    devolvió el POST, no uno reconstruido por un código que podría divergir, y
    sigue siendo el mismo el día que se toque el parser. Para una factura que
    alguien ya confirmó, eso es lo correcto: sus datos no cambian solos.

    Lo que sirve es del `MODELO_FACTURA` con el que se procesó, que quedó
    anotado en el archivo. Cambiar el modelo no invalida lo ya extraído: esta
    factura se leyó con el de entonces, y eso es un dato, no una inconsistencia.

    Para el frontend: subís una factura real una vez, anotás el `id`, y
    desarrollás la pantalla de confirmación contra ella gratis y con el mismo
    dato siempre. Volver a subir la misma foto NO es gratis —otro `id`, otro
    `ruta_cache`, otra llamada paga—, así que ésta es la forma de iterar sin
    gastar cuota.
    """
    meta, extraccion, proveedor = _factura(id_subida)
    return RespuestaFactura(
        id=id_subida,
        estado="confirmada" if esta_confirmada(id_subida) else "listo",
        proveedor=proveedor, hojas=len(meta["hojas"]),
        doc=extraccion["doc"],
        avisos=extraccion["avisos"] + avisos_atributos(id_subida))


def _propuestas(id_subida: str, n: int) -> list[dict | None]:
    """Los atributos que propuso el LLM, uno por fila del `doc` (o `None`)."""
    enriquecido = leer_enriquecido(id_subida)
    por_fila = {r["fila"]: a_atributos(r)
                for r in (enriquecido or {}).get("renglones", [])}
    return [por_fila.get(fila) for fila in range(n)]


def _con_atributos(candidatos: list[dict]) -> list[Candidato]:
    """Los candidatos de `buscar()` con los atributos de cada producto."""
    attrs = catalogo.atributos_de([c["producto_id"] for c in candidatos])
    return [Candidato(**c, atributos=attrs.get(c["producto_id"]))
            for c in candidatos]


@app.get("/facturas/{id_subida}/candidatos", response_model=CandidatosFactura)
def candidatos_factura(
    id_subida: str,
    k: int = Query(5, ge=1, le=20, description="Cuántos candidatos por renglón."),
) -> CandidatosFactura:
    """Para cada renglón, los productos que pueden ser, en orden.

    Es `buscar()` una vez por fila, con el proveedor de la factura y el código
    que leyó el modelo: si ese código ya tiene alias, el renglón viene
    resuelto (`via_alias`) y el único candidato es la respuesta.

    Esto NO escribe nada, ni siquiera el log. El log lo escribe `confirmar`,
    corriendo la misma búsqueda de nuevo en el momento de confirmar. Así el
    frontend puede pedir esto tantas veces como quiera —recargar, volver
    mañana— sin dejar rastro, y lo que se mide es lo que el sistema propone,
    no cuántas veces alguien miró la pantalla.
    """
    meta, extraccion, proveedor = _factura(id_subida)
    items = extraccion["doc"]["items"]
    propuestas = _propuestas(id_subida, len(items))
    renglones = []
    for fila, item in enumerate(items):
        r = buscar(item.get("descripcion") or "", proveedor["id"],
                   item.get("codigo"), k=k)
        renglones.append(CandidatosRenglon(
            fila=fila, descripcion=item.get("descripcion"),
            codigo=item.get("codigo"), via_alias=r["via_alias"],
            atributos=propuestas[fila],
            factor=r["factor"], factor_sugerido=sugerir_factor(propuestas[fila]),
            candidatos=_con_atributos(r["candidatos"])))
    return CandidatosFactura(id=id_subida, proveedor=proveedor,
                             renglones=renglones)


@app.post("/facturas/{id_subida}/confirmar", response_model=ResumenConfirmacion)
def confirmar_factura(id_subida: str, body: ConfirmacionFactura,
                      tareas: BackgroundTasks) -> ResumenConfirmacion:
    """El usuario decidió cada renglón. Se escribe todo, o nada.

    Un renglón puede ir a un producto del catálogo, a uno nuevo, o descartarse.
    Todas las filas del `doc` tienen que venir decididas, o es 400: una factura
    confirmada a medias no es un estado que exista. 409 si ya estaba
    confirmada, porque confirmar dos veces cargaría el stock dos veces.

    El `item` de cada renglón es lo que el usuario confirmó y puede diferir de
    lo que devolvió el GET: la pantalla existe para corregir. Lo que se guarda
    es lo confirmado; lo leído queda en `data/facturas/<id>.json` como
    procedencia.

    Si la factura creó productos, sus embeddings se calculan después de
    responder: sin ellos, la búsqueda del chat por embeddings no los ve.
    """
    meta, extraccion, proveedor = _factura(id_subida)
    try:
        items = extraccion["doc"]["items"]
        resumen = confirmar(
            id_subida, proveedor["id"], items,
            [r.model_dump() for r in body.renglones],
            propuestos=_propuestas(id_subida, len(items)))
    except YaConfirmada as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ConfirmacionInvalida as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        # `crear_producto` con un nombre sin letras ni dígitos.
        raise HTTPException(status_code=400, detail=str(e)) from e
    if resumen["nuevos"]:
        tareas.add_task(_embeber_nuevos, id_subida)
    return ResumenConfirmacion(**resumen)


def _embeber_nuevos(id_subida: str) -> None:
    # Una falla acá NO es una falla de la confirmación: el stock ya se cargó.
    # Los productos quedan sin embedding y `scripts.embeddings` los completa.
    try:
        completar_catalogo()
    except Exception:
        log.exception("fallaron los embeddings de los productos de %s", id_subida)


# ---------------------------------------------------------------------------
# productos
# ---------------------------------------------------------------------------

@app.get("/productos", response_model=list[Candidato])
def buscar_productos(
    q: str = Query(..., min_length=1, description="Texto libre."),
    k: int = Query(10, ge=1, le=50),
) -> list[Candidato]:
    """Búsqueda manual en el catálogo. Sin proveedor, así que sin alias.

    Es la misma `buscar()` de los candidatos, para el cuadro de texto de la
    pantalla de confirmación: cuando ningún candidato del renglón sirve, el
    usuario busca a mano y elige, o crea uno nuevo. No se loguea: no es una
    propuesta del sistema para un renglón, es alguien buscando.
    """
    return _con_atributos(buscar(q, k=k)["candidatos"])


# ---------------------------------------------------------------------------
# chat (etapa 6 de la búsqueda conversacional)
# ---------------------------------------------------------------------------

# Un solo chat para todo el server (decidido el 07/10/2026): el sistema de la
# conversación en curso vive acá, entre un request y el siguiente. Si el server
# se reinicia —también por `--reload`— la conversación se pierde, y el mensaje
# siguiente empieza otra. Contesta β, o α2 con `SISTEMA_CHAT=alfa2` en el .env
# (14/10/2026). Ver `app/conversacion/chat.py`.
_fabrica, _nombre = sistema_del_chat()
chat = Chat(sistema_=_fabrica, nombre_sistema=_nombre)


@app.post("/chat/mensaje", response_model=RespuestaChat)
def chat_mensaje(body: MensajeCliente) -> RespuestaChat:
    """Un mensaje del cliente → la respuesta de β, anotada en el registro.

    `def` y no `async def`, como `subir_factura`: β bloquea esperando al LLM, y
    así FastAPI la corre en su threadpool sin trabar el resto del server.

    409 si llega con otro mensaje en curso: la conversación es lineal y la app
    no manda el siguiente hasta tener la respuesta. 502 si β rompe el contrato:
    el turno queda anotado con sus errores y el chat sigue.
    """
    try:
        return RespuestaChat(**chat.mensaje(body.texto))
    except Ocupado as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ContratoRoto as e:
        raise HTTPException(status_code=502,
                            detail=f"β devolvió una respuesta inválida: {e}") from e


@app.post("/chat/reset", status_code=204)
def chat_reset() -> None:
    """Cierra la conversación en el registro (no borra nada) y la próxima
    empieza de cero. 409 si hay un mensaje en curso."""
    try:
        chat.reset()
    except Ocupado as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
