"""esquemas.py — el contrato HTTP. Sólo la forma de la respuesta."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

__all__ = ["RespuestaFactura"]


class RespuestaFactura(BaseModel):
    """Lo que devuelve `POST /facturas`.

    `doc` va como dict y no tipado campo por campo a propósito: el contrato
    canónico ya está escrito en `nucleo/esquema.py` del otro repo, y es lo que
    hace comparables a los dos pipelines. Copiarlo acá sería el segundo lugar
    donde habría que arreglar un cambio de contrato, y el día que los dos se
    desincronicen este archivo estaría mintiendo sobre lo que el pipeline manda.
    """

    id: str = Field(description="El handle de esta subida. Nombra las fotos "
                                "guardadas y su caché, y es con lo que el "
                                "frontend va a volver a pedir esta factura.")
    proveedor: str = Field(description="Tal como llegó. Todavía no entra al "
                                       "`doc` ni al prompt: se guarda al lado "
                                       "de las fotos y se devuelve.")
    hojas: int = Field(description="Cuántas imágenes se procesaron. Una llamada "
                                   "al modelo por hoja.")
    doc: dict[str, Any] = Field(description="El documento canónico: `items` y "
                                            "`totales`.")
    avisos: list[str] = Field(description="Lo que el pipeline tiene para decir "
                                          "sobre esta lectura. NO son errores: "
                                          "una factura leída a medias devuelve "
                                          "200 con el `doc` parcial y el aviso "
                                          "que explica qué le falta.")
