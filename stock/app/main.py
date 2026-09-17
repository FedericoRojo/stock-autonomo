"""main.py — la app y el endpoint.

    POST /facturas          multipart/form-data
      proveedor : str       requerido
      imagenes  : file[]    1..N, EN ORDEN DE HOJA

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

from .config import CORS_ORIGENES, extraer_factura
from .esquemas import RespuestaFactura
from .subidas import HojaEntrante, SubidaInvalida, guardar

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


@app.post("/facturas", response_model=RespuestaFactura)
def subir_factura(
    proveedor: str = Form(..., description="Quién emitió la factura."),
    imagenes: list[UploadFile] = File(..., description="Las hojas, en orden."),
) -> RespuestaFactura:
    """Las hojas de una factura → el documento que extrajo el modelo.

    Es `def` y no `async def` a propósito. `extraer_factura` bloquea: es una
    llamada HTTP sincrónica al modelo por cada hoja, de decenas de segundos.
    Declarado así, FastAPI lo corre en su threadpool; con `async def` el mismo
    código congelaría el event loop y el server atendería una factura por vez.
    """
    try:
        id_subida, rutas = guardar(
            proveedor,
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

    return RespuestaFactura(id=id_subida, proveedor=proveedor,
                            hojas=len(rutas), doc=doc, avisos=avisos)
