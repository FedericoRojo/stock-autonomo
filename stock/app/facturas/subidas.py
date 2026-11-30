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
    data/facturas/20260917-143022-a3f1c9.json

El `id` lleva la fecha adelante para que el directorio se ordene solo, y es el
handle con el que el frontend va a volver a buscar esta factura cuando exista el
paso de confirmación.
"""

from __future__ import annotations

import io
import json
import mimetypes
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Sequence

from ..base.entorno import DIR_FACTURAS, DIR_SUBIDAS, TOPE_BYTES

__all__ = ["HojaEntrante", "SubidaInvalida", "guardar", "guardar_extraccion",
           "leer_extraccion", "leer_meta", "nuevo_id"]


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


# La forma exacta de lo que devuelve `nuevo_id`, y vive pegado a él a propósito:
# el día que cambie el formato, las dos cosas que tienen que cambiar juntas
# están a tres líneas de distancia.
_FORMATO_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")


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


# Hasta este peso la hoja se guarda tal cual llegó. Las fotos de galería que se
# probaron pesaban menos de 1 MB; la foto de cámara en resolución completa
# (3000×4000, 5 MB) hizo que el proveedor del modelo contestara 413: la imagen
# viaja en base64 dentro del JSON, un tercio más pesada.
PESO_SIN_ACHICAR = 2 * 1024 * 1024
LADO_MAYOR = 2560


def _achicar_si_pesa(contenido: bytes, extension: str) -> tuple[bytes, str]:
    """Una hoja demasiado pesada → JPEG con el lado mayor en `LADO_MAYOR` px.

    Es un arreglo para que la foto de cámara pase el límite del proveedor, no
    una decisión medida: lo que está por debajo de `PESO_SIN_ACHICAR` no se
    toca, así que las subidas que ya funcionaban le llegan al modelo igual que
    antes.

    `exif_transpose` aplica la rotación que el teléfono anota en el EXIF: al
    reescribir el JPEG ese dato se pierde, y la hoja quedaría acostada. La
    extensión vuelve como `.jpg` porque es lo que se escribe, y de ella sale el
    mime del `data:` URL (ver `_extension`).
    """
    if len(contenido) <= PESO_SIN_ACHICAR:
        return contenido, extension

    from PIL import Image, ImageOps

    imagen = ImageOps.exif_transpose(Image.open(io.BytesIO(contenido)))
    imagen.thumbnail((LADO_MAYOR, LADO_MAYOR))
    salida = io.BytesIO()
    imagen.convert("RGB").save(salida, format="JPEG", quality=85)
    return salida.getvalue(), ".jpg"


def guardar(proveedor_id: int, hojas: Sequence[HojaEntrante]) -> tuple[str, list[Path]]:
    """Valida y escribe las hojas en orden. Devuelve `(id, rutas)`.

    El orden de `hojas` es el orden de las hojas de la factura y se preserva en
    el nombre (`_hoja1`, `_hoja2`): es lo que después decide, en la fusión, cuál
    recuadro de totales manda.

    Recibe un `proveedor_id` y no el nombre. Que el proveedor exista es asunto
    de quien llama —`main.py` lo resuelve contra `catalogo` y contesta 400 si no
    está—, porque este módulo no habla con la base: sabe de bytes y de rutas, y
    consultar una tabla para validar un argumento lo ataría a la db para siempre.
    """
    if not hojas:
        raise SubidaInvalida("no llegó ninguna imagen")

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
    # El directorio lo crea quien escribe, no quien importa: así `entorno.py`
    # se puede importar sin tocar el disco, y `scripts.db` deja de crear
    # `data/subidas/` de paso.
    DIR_SUBIDAS.mkdir(parents=True, exist_ok=True)
    rutas, detalle = [], []
    for n, hoja in enumerate(hojas, start=1):
        contenido, extension = _achicar_si_pesa(hoja.contenido, _extension(hoja))
        ruta = DIR_SUBIDAS / f"{id_subida}_hoja{n}{extension}"
        ruta.write_bytes(contenido)
        rutas.append(ruta)
        detalle.append({"archivo": ruta.name, "original": hoja.nombre,
                        "tipo": hoja.tipo, "bytes": len(hoja.contenido)})

    # El proveedor sigue sin entrar al `doc` —el contrato canónico es lo que hace
    # comparables a los dos pipelines— así que vive acá, al lado de las fotos.
    # Se guarda el ID y NO el nombre: el nombre es editable y si quedara copiado
    # acá, renombrar un proveedor dejaría las subidas viejas mostrando el nombre
    # anterior. El id no cambia nunca, y el nombre se resuelve al leer.
    meta = {"id": id_subida, "proveedor_id": proveedor_id,
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
            "hojas": detalle}
    (DIR_SUBIDAS / f"{id_subida}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    return id_subida, rutas


def leer_meta(id_subida: str) -> dict | None:
    """El `meta.json` de una subida, o `None` si no hay ninguna con ese `id`.

    Es la contraparte de lo que escribe `guardar`, y vive acá por eso: este
    módulo es el que decidió el layout en disco, así que es el que sabe
    reconstruirlo. Devuelve el dict crudo —`id`, `proveedor`, `fecha`, `hojas`—
    y no un modelo: el contrato HTTP se arma en `esquemas.py`.

    El orden de `hojas` es el orden en que se guardaron, que es el orden de las
    hojas de la factura. No es un detalle de prolijidad: quien levante los
    sobres a partir de esta lista tiene que preservarlo, porque de eso depende
    cuál recuadro de totales gana en la fusión.

    **Valida el formato del `id` antes de tocar el disco**, y eso no es
    cosmético: el `id` llega de la URL y se usa para construir una ruta. Sin el
    chequeo, un `GET /facturas/..%2F..%2F..%2Falgo` haría que el server leyera
    un archivo de afuera de `data/`. No hace falta una excepción aparte para
    ese caso: un `id` que `nuevo_id` no pudo haber generado no nombra ninguna
    subida, así que `None` —"no existe"— es también la respuesta honesta.
    """
    if not _FORMATO_ID.match(id_subida):
        return None
    ruta = DIR_SUBIDAS / f"{id_subida}_meta.json"
    if not ruta.exists():
        return None
    return json.loads(ruta.read_text(encoding="utf-8"))


def guardar_extraccion(id_subida: str, doc: dict, avisos: list[str],
                       modelo: str) -> Path:
    """El resultado del pipeline para una factura → `data/facturas/<id>.json`.

    Se escribe UNA vez, cuando el POST termina de procesar, y a partir de ahí
    leer la factura es leer este archivo. La fusión de las hojas corre una sola
    vez en la vida de una factura.

    Guarda el `doc` ya fusionado, no un sobre por hoja: para quien consulta,
    una factura es un documento y no N respuestas del modelo. Que la factura
    estuviera repartida en varias fotos es un detalle de cómo entró, y muere
    acá.

    `modelo` y `fecha` van adentro por la misma razón por la que el sobre los
    lleva: sin eso, un `data/facturas/` de hace dos semanas es un documento que
    no dice con qué se extrajo, y deja de servir para comparar.

    Esto NO reemplaza a `data/llm/`. Los sobres crudos se siguen guardando, que
    es lo que permite rehacer este archivo sin pagar una llamada si algún día
    cambia el parseo.
    """
    DIR_FACTURAS.mkdir(parents=True, exist_ok=True)
    destino = DIR_FACTURAS / f"{id_subida}.json"
    destino.write_text(
        json.dumps({"id": id_subida, "modelo": modelo,
                    "fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "avisos": avisos, "doc": doc},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    return destino


def leer_extraccion(id_subida: str) -> dict | None:
    """Lo que guardó `guardar_extraccion`, o `None` si esa factura no se procesó.

    Un `json.loads` y nada más: no importa `llm` ni vuelve a fusionar nada. Que
    este camino no dependa del pipeline es el punto de guardar el `doc`.

    Valida el `id` por lo mismo que `leer_meta`: llega de la URL y arma una
    ruta.
    """
    if not _FORMATO_ID.match(id_subida):
        return None
    ruta = DIR_FACTURAS / f"{id_subida}.json"
    if not ruta.exists():
        return None
    return json.loads(ruta.read_text(encoding="utf-8"))
