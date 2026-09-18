"""main.py — la app y el endpoint.

    POST /facturas          multipart/form-data
      proveedor : str       requerido
      imagenes  : file[]    1..N, EN ORDEN DE HOJA

    GET  /facturas/{id}     lo mismo que devolvió el POST, sin llamar al modelo

Una request es **una factura**, con todas sus hojas. El orden en que vienen las
imágenes es el orden de las hojas, y eso no es un detalle: la fusión toma el
recuadro de totales de la última hoja que traiga uno. Quién decide qué fotos van
juntas es el frontend; para cuando llega acá esa pregunta ya está contestada y
este módulo nunca ve un booleano de "son la misma factura".

Para probarlo a mano: `http://localhost:8000/docs` tiene el formulario de subida.
"""

from __future__ import annotations

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import catalogo
from .catalogo import ProveedorDuplicado
from .config import CORS_ORIGENES, MODELO_FACTURA, extraer_factura
from .esquemas import Proveedor, ProveedorNuevo, RespuestaFactura
from .subidas import (HojaEntrante, SubidaInvalida, guardar,
                      guardar_extraccion, leer_extraccion, leer_meta)

app = FastAPI(
    title="stock",
    description="Recibe fotos de facturas y devuelve lo que extrajo el pipeline.",
    version="0.1.0",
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


@app.get("/proveedores", response_model=list[Proveedor])
def listar_proveedores() -> list[Proveedor]:
    """Los proveedores cargados.

    Existe para que el frontend muestre una lista en vez de un campo de texto, y
    eso no es cosmético: el `id` que elijas acá es media clave de matching
    —`(proveedor_id, codigo)` es lo que reconoce un producto ya visto— así que
    "Dist. X" tipeado en lugar de "Distribuidora X" no sería un typo sino un
    proveedor nuevo, con su catálogo vacío y sin ninguno de los alias aprendidos.
    """
    return catalogo.listar()


@app.post("/proveedores", response_model=Proveedor, status_code=201)
def crear_proveedor(body: ProveedorNuevo) -> Proveedor:
    """Un proveedor nuevo. 409 si ya hay uno con el mismo nombre normalizado.

    409 y no 200 devolviendo el existente: crear algo que ya estaba y crear algo
    nuevo son dos resultados distintos y quien llama suele querer distinguirlos.
    El `detail` nombra al que ya existía, así que el frontend puede ofrecer
    usarlo sin tener que volver a pedir la lista.
    """
    try:
        return catalogo.crear(body.nombre)
    except ProveedorDuplicado as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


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
    proveedor = catalogo.por_id(proveedor_id)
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

    return RespuestaFactura(id=id_subida, proveedor=proveedor,
                            hojas=len(rutas), doc=doc, avisos=avisos)


@app.get("/facturas/{id_subida}", response_model=RespuestaFactura)
def ver_factura(id_subida: str) -> RespuestaFactura:
    """Una factura ya procesada. Dos `json.loads` y nada más.

    **No llama al modelo ni vuelve a fusionar las hojas.** La fusión corrió una
    sola vez, en el POST, y dejó el `doc` en `data/facturas/<id>.json`; acá se
    lee. Para quien consulta, una factura es un documento: que haya entrado
    como tres fotos es un detalle de cómo llegó y no sobrevive hasta acá.

    Que este camino no dependa de `llm` es el punto, más que ahorrarse el
    trabajo de fusionar. El `doc` que sirve el GET es el mismo objeto que
    devolvió el POST, no uno reconstruido por un código que podría divergir, y
    sigue siendo el mismo el día que se toque el parser. Para una factura que
    alguien ya confirmó, eso es lo correcto: sus datos no cambian solos.

    Lee dos archivos porque son dos hechos distintos y cada uno vive en un
    lugar: `meta.json` dice qué se subió —el proveedor, cuántas hojas—, y
    `facturas/<id>.json` dice qué se extrajo. Duplicar el proveedor en los dos
    sería tener dos verdades el día que se pueda editar.

    Lo que sirve es del `MODELO_FACTURA` con el que se procesó, que quedó
    anotado en el archivo. Cambiar el modelo no invalida lo ya extraído: esta
    factura se leyó con el de entonces, y eso es un dato, no una inconsistencia.

    Para el frontend: subís una factura real una vez, anotás el `id`, y
    desarrollás la pantalla de confirmación contra ella gratis y con el mismo
    dato siempre. Volver a subir la misma foto NO es gratis —otro `id`, otro
    `ruta_cache`, otra llamada paga—, así que ésta es la forma de iterar sin
    gastar cuota.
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
    proveedor = catalogo.por_id(meta["proveedor_id"])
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

    return RespuestaFactura(id=id_subida, proveedor=proveedor,
                            hojas=len(meta["hojas"]), doc=extraccion["doc"],
                            avisos=extraccion["avisos"])
