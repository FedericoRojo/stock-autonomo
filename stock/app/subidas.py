"""subidas.py — los bytes que llegan por HTTP → archivos en disco con nombre único.

No sabe nada de FastAPI: recibe tuplas y devuelve rutas. Es a propósito, porque
es la parte que sobrevive intacta si algún día el framework cambia.

El nombre único va **en el archivo, no en la carpeta**, y ése es el detalle que
importa. `llm.extraccion.ruta_cache` indexa el caché por `ruta.stem`:

    DIR_CACHE / f"{ruta.stem}_{modelo}.json"

Con las hojas guardadas en `subidas/<id>/hoja1.jpg`, dos subidas distintas dan el
mismo `stem` —`hoja1`— y la segunda leería del caché de la primera: devolverías
la factura de otro. Por eso el layout es plano y el `id` está en cada archivo:

    data/subidas/20260917-143022-a3f1c9_hoja1.jpg
    data/subidas/20260917-143022-a3f1c9_hoja2.jpg
    data/subidas/20260917-143022-a3f1c9_meta.json
    data/llm/20260917-143022-a3f1c9_hoja1_moonshotai-kimi-k3.json

El `id` lleva la fecha adelante para que el directorio se ordene solo, y es el
handle con el que el frontend va a volver a buscar esta factura cuando exista el
paso de confirmación.
"""

from __future__ import annotations

import json
import mimetypes
import uuid
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Sequence

from .config import DIR_SUBIDAS, TOPE_BYTES

__all__ = ["HojaEntrante", "SubidaInvalida", "guardar", "nuevo_id"]


class HojaEntrante(NamedTuple):
    """Una hoja tal como llegó: el nombre que traía, lo que dice ser, y los bytes."""
    nombre: str
    tipo: str | None
    contenido: bytes


class SubidaInvalida(Exception):
    """Lo que mandó el cliente no sirve. `main` la traduce a un 400."""


def nuevo_id() -> str:
    """`20260917-143022-a3f1c9`: ordenable por fecha y único por el sufijo."""
    return f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


def _extension(hoja: HojaEntrante) -> str:
    """La extensión con la que guardar, mirando primero el nombre original.

    No es cosmético: `api.data_url` deduce el mime con `mimetypes.guess_type`
    sobre la ruta del archivo, así que la extensión es lo que termina viajando en
    el `data:` URL hacia el modelo. Un archivo sin extensión sale como
    `image/jpeg` por el default de `data_url`, que para un PNG es mentira.
    """
    sufijo = Path(hoja.nombre).suffix.lower()
    if sufijo:
        return sufijo
    return mimetypes.guess_extension(hoja.tipo or "") or ".jpg"


def guardar(proveedor: str, hojas: Sequence[HojaEntrante]) -> tuple[str, list[Path]]:
    """Valida y escribe las hojas en orden. Devuelve `(id, rutas)`.

    El orden de `hojas` es el orden de las hojas de la factura y se preserva en
    el nombre (`_hoja1`, `_hoja2`): es lo que después decide, en la fusión, cuál
    recuadro de totales manda.
    """
    if not hojas:
        raise SubidaInvalida("no llegó ninguna imagen")
    if not proveedor.strip():
        raise SubidaInvalida("falta el proveedor")

    for hoja in hojas:
        if not hoja.contenido:
            raise SubidaInvalida(f"'{hoja.nombre}' llegó vacía")
        if len(hoja.contenido) > TOPE_BYTES:
            raise SubidaInvalida(
                f"'{hoja.nombre}' pesa {len(hoja.contenido) / 1e6:.1f} MB y el "
                f"tope es {TOPE_BYTES / 1e6:.0f} MB")
        if not (hoja.tipo or "").startswith("image/"):
            raise SubidaInvalida(
                f"'{hoja.nombre}' dice ser '{hoja.tipo or 'nada'}' y se esperaba "
                f"una imagen")

    id_subida = nuevo_id()
    rutas, detalle = [], []
    for n, hoja in enumerate(hojas, start=1):
        ruta = DIR_SUBIDAS / f"{id_subida}_hoja{n}{_extension(hoja)}"
        ruta.write_bytes(hoja.contenido)
        rutas.append(ruta)
        detalle.append({"archivo": ruta.name, "original": hoja.nombre,
                        "tipo": hoja.tipo, "bytes": len(hoja.contenido)})

    # El proveedor todavía no entra a ningún lado —no es parte del `doc`— así que
    # por ahora vive acá, al lado de las fotos. Cuando exista la db, éste es el
    # archivo que dice de quién era la factura `20260917-143022-a3f1c9`.
    meta = {"id": id_subida, "proveedor": proveedor,
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
            "hojas": detalle}
    (DIR_SUBIDAS / f"{id_subida}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return id_subida, rutas
