"""esquemas.py — el contrato HTTP. Sólo la forma de la respuesta.

`doc` va tipado campo por campo, y eso es un cambio respecto de la primera
versión, que lo declaraba `dict[str, Any]` para no tener dos lugares donde
arreglar un cambio de contrato. El miedo era el correcto; la conclusión, no.
Lo que hay que evitar es **copiar** el contrato canónico, no tiparlo: acá los
nombres se importan de `nucleo/esquema.py` y se verifican contra los modelos al
final del archivo, así que la fuente de verdad sigue siendo una sola y el día
que se desincronicen el server no arranca en vez de servir una forma vieja en
silencio.

Tiparlo es seguro porque la forma de `doc` NO depende de lo que conteste el
modelo. `llm.extraccion.a_documento` arranca de `documento_vacio()` y llena
iterando `CAMPOS_ITEM` y `ESQUEMA["totales"]` con `getattr(..., None)`: si la
respuesta no parsea, si la foto sale en blanco, si el modelo devuelve cualquier
cosa, el `doc` tiene exactamente las mismas claves igual. Es una garantía del
código, no del prompt.

Y se puede tipar sin romper la comparación entre pipelines porque esa
comparación no pasa por acá: `nucleo/esquema.py` es canónico para que `ocr/` y
`llm/` sean medibles uno contra otro, pero esta API sirve un solo pipeline
—`config.py` importa `llm.pipeline` y nada más—, así que el contrato HTTP no
tiene por qué quedarse neutral entre los dos.

Importar `nucleo.esquema` acá arriba es seguro, a diferencia de `llm`: no lee el
entorno al importarse, así que no tiene el problema de orden que obliga a
`config.py` a dejar su import para el final.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from nucleo.esquema import CAMPOS_ITEM, ESQUEMA

from .facturas.enriquecer import UNIDADES_VALIDAS

__all__ = ["ItemFactura", "TotalesFactura", "DocumentoFactura",
           "RespuestaFactura", "Proveedor", "ProveedorNuevo",
           "Contenido", "Atributos",
           "Candidato", "CandidatosRenglon", "CandidatosFactura",
           "ProductoNuevo", "RenglonConfirmado", "ConfirmacionFactura",
           "ResumenConfirmacion", "MensajeCliente", "RespuestaChat"]


class ProveedorNuevo(BaseModel):
    """El body de `POST /proveedores`. Sólo el nombre."""

    nombre: str = Field(min_length=1, max_length=120,
                        description="Como lo vas a ver en la lista. La forma "
                                    "normalizada con la que se detectan los "
                                    "duplicados la calcula el server.")


class Proveedor(BaseModel):
    """Un proveedor del catálogo.

    `clave` se publica aunque el frontend no la necesite para mostrar nada: es
    lo que explica un 409 al crear. Sin ella, "ya existe un proveedor con esa
    clave" obliga a adivinar por qué "UJU" chocó contra "uju".
    """

    id: int
    nombre: str
    clave: str = Field(description="El nombre normalizado: minúsculas, sin "
                                   "acentos ni separadores. Es lo que decide "
                                   "si dos nombres son el mismo proveedor.")


class ItemFactura(BaseModel):
    """Una línea de la tabla de productos. Espeja `CAMPOS_ITEM`.

    Todo opcional: una factura real puede no traer código de barras ni
    bonificación, y `None` es la respuesta correcta para un campo que no figura.
    Quien consuma esto tiene que estar preparado para que cualquiera falte.

    Los numéricos son `float | None` y no `float | str | None` como en
    `llm/prompt.py`. Allá la laxitud es a propósito —el modelo devuelve
    `"1.250,50"` cada tantas llamadas y con `float` estricto pydantic tiraría la
    factura entera por un separador—, pero para cuando el `doc` llega hasta acá
    ya pasó por `nucleo.valores.a_numero`, que es quien sabe cuál de los dos
    separadores es el decimal. Publicar el tipo laxo sería mandarle ese problema
    al frontend después de haberlo resuelto.
    """

    codigo: str | None = Field(
        None, description="Código de artículo tal como figura en la fila.")
    descripcion: str | None = Field(
        None, description="Descripción del producto, sin el código.")
    cantidad: float | None = None
    unidad: str | None = Field(None, description="UN, KG, LT, etc. si figura.")
    precio_unitario: float | None = None
    descuento_pct: float | None = Field(
        None, description="Porcentaje de bonificación de la línea, si figura.")
    importe: float | None = Field(
        None, description="Total de la línea. Se transcribe como está impreso: "
                          "si no da `cantidad x precio_unitario`, esa "
                          "inconsistencia es información y no se corrige.")
    codigo_barras: str | None = Field(
        None, description="EAN o UPC. No es el código de artículo ni el del "
                          "proveedor.")
    codigo_proveedor: str | None = Field(
        None, description="Código del artículo en el sistema del proveedor; "
                          "puede coincidir con `codigo`.")


class TotalesFactura(BaseModel):
    """El recuadro de totales. Espeja `ESQUEMA["totales"]`.

    No es un producto sino un verificador: sirve para contestar
    `total == (neto - descuento) + iva + percepciones` sin comparar contra nada.
    """

    neto: float | None = Field(
        None, description="Base gravada: la suma de los items YA descontado el "
                          "descuento global, no la suma bruta.")
    descuento: float | None = None
    iva: float | None = None
    percepciones: float | None = None
    total: float | None = None
    iva_incluido: bool | None = Field(
        None, description="`true` si los precios unitarios de los items ya "
                          "incluyen el IVA (factura B o C), `false` si no (A). "
                          "En `null` cuando el modelo no lo pudo determinar, y "
                          "entonces hay un aviso que lo dice.")


class DocumentoFactura(BaseModel):
    """El documento canónico: lo que el pipeline leyó de la factura.

    Las dos claves están siempre, incluso cuando no se pudo leer nada: `items`
    vacío y `totales` todo en `None` es un documento válido, y lo que explica
    por qué está vacío son los `avisos` de la respuesta, no este objeto.
    """

    items: list[ItemFactura] = Field(default_factory=list)
    totales: TotalesFactura = Field(default_factory=TotalesFactura)


class RespuestaFactura(BaseModel):
    """Lo que devuelve `POST /facturas`.

    `estado` tiene hoy un solo valor posible, y eso no es un descuido. El
    endpoint es sincrónico: o `extraer_factura` vuelve con un documento, o
    lanza y FastAPI devuelve un 4xx/5xx cuyo body es `{"detail": ...}` y ni
    siquiera pasa por este modelo. **Llegar a construir un `RespuestaFactura`
    ya significa que salió bien**, así que no hay nada que este campo pueda
    valer además de `"listo"`.

    Está igual porque los valores que faltan son los que todavía no existen,
    no los que este endpoint no puede producir:

        en_proceso → listo → confirmada

    `confirmada` llega con la base de datos, y es el que importa: es lo que
    evita cargar dos veces la misma factura. Ahí el estado deja de decidirse
    por flujo de control y pasa a ser un dato —¿hay fila para este `id`?—, que
    es la razón por la que ese `id` tiene que ser la clave. `en_proceso` llega
    sólo si el procesamiento se va a background.

    El precio de declararlo ahora es un campo constante en el JSON; el de no
    declararlo es que el frontend, escrito contra una respuesta sin estado,
    asuma en cada pantalla que una factura que llegó es una factura lista.

    Un `Literal` y no un `str`: fija el conjunto cerrado, y el día que entre un
    valor nuevo el type checker marca los `if` que quedaron sin cubrir.

    Lo que `estado` NO dice es si la lectura sirve. Una factura que el modelo
    no pudo leer es un 200, con `estado="listo"`, `doc.items` vacío y el aviso
    que lo explica: eso se pregunta mirando el `doc`, no el estado.
    """

    id: str = Field(description="El handle de esta subida. Nombra las fotos "
                                "guardadas y su caché, y es con lo que el "
                                "frontend va a volver a pedir esta factura.")
    estado: Literal["listo", "confirmada"] = Field(
        "listo",
        description="En qué punto del ciclo de vida está esta factura. "
                    "`confirmada` es un dato, no flujo de control: hay filas "
                    "en `renglon_factura` para este id. Una factura confirmada "
                    "no se confirma dos veces (409).")
    proveedor: Proveedor = Field(
        description="Quién emitió la factura. Es un objeto y no el string que "
                    "era antes porque su `id` es media clave de matching: "
                    "`(proveedor_id, codigo)` es lo que reconoce un producto ya "
                    "visto. Sigue sin entrar al `doc` ni al prompt — el "
                    "contrato canónico es lo que hace comparables a los dos "
                    "pipelines, y agregarle un campo obligaría a `ocr/` a "
                    "producirlo.")
    hojas: int = Field(description="Cuántas imágenes se procesaron. Una llamada "
                                   "al modelo por hoja.")
    doc: DocumentoFactura = Field(description="El documento canónico: `items` y "
                                              "`totales`.")
    avisos: list[str] = Field(description="Lo que el pipeline tiene para decir "
                                          "sobre esta lectura. NO son errores: "
                                          "una factura leída a medias devuelve "
                                          "200 con el `doc` parcial y el aviso "
                                          "que explica qué le falta.")


class Contenido(BaseModel):
    """Cuánto trae el envase: 50 m, 250 g, 100 hojas, 12 u. No es un tamaño."""

    valor: float = Field(gt=0)
    unidad: Literal[tuple(UNIDADES_VALIDAS)] = Field(  # type: ignore[valid-type]
        description="Una de `UNIDADES_VALIDAS` de `app/facturas/enriquecer.py`: la "
                    "misma lista que se le da al modelo.")


class Atributos(BaseModel):
    """Qué es un producto, más allá de su nombre.

    Viaja en dos sentidos que no hay que confundir: en `CandidatosRenglon` es
    lo que el LLM PROPUSO para el renglón; en `Candidato` es lo que el producto
    YA TIENE. Todo puede faltar.
    """

    tipo: str | None = Field(None, max_length=120,
                             description="Qué es, sin marca ni medidas: "
                                         "\"cinta de regalo\".")
    marca: str | None = Field(None, max_length=120)
    color: str | None = Field(None, max_length=60)
    contenido: Contenido | None = None


class Candidato(BaseModel):
    """Un producto que la búsqueda propuso, con las señales que lo pusieron ahí.

    Las señales se publican y no sólo el orden, y no es para debug: es lo que
    la tabla `busqueda` guarda para medir después qué señal disparó cada
    match. `None` en una señal es "no se pudo opinar" (sin números de un lado,
    o resuelto por alias sin mirar el texto), que no es lo mismo que 0.

    `atributos` son los del producto y no los usa el ranking: los agrega el
    endpoint después de `buscar()`, para que la pantalla muestre con qué se
    queda el renglón si elegís este.
    """

    producto_id: int
    nombre: str
    atributos: Atributos | None = None
    trgm: float | None = Field(None, description="Similitud de trigramas, [0, 1].")
    fts: float | None = Field(None, description="Full-text, relativo al mejor "
                                                "candidato de ESTA búsqueda.")
    jaccard_num: float | None = Field(None, description="Jaccard entre los "
                                                        "números de los dos lados.")
    score: float | None = None
    rank: int
    via: list[str] = Field(description="Por qué puertas entró: alias, trgm, "
                                       "fts.")


class CandidatosRenglon(BaseModel):
    fila: int
    descripcion: str | None
    codigo: str | None
    via_alias: bool = Field(description="Resuelto por `(proveedor, codigo)` "
                                        "exacto: el único candidato es la "
                                        "respuesta, el texto no se miró.")
    atributos: Atributos | None = Field(
        None, description="Lo que el LLM propuso para este renglón. `null` si "
                          "no hubo propuesta (el enriquecimiento falló).")
    factor: int | None = Field(
        None, description="El factor aprendido: el del alias, cuando el "
                          "renglón vino resuelto por él. Es el que se usa si "
                          "el usuario no lo cambia. `null` sin alias.")
    factor_sugerido: int | None = Field(
        None, description="Lo que sugiere el contenido propuesto (`X 100 UND` "
                          "→ 100), para ofrecerlo sin aplicarlo: el mismo "
                          "`X 48 HJS` puede ser un cuaderno que se vende "
                          "entero. `null` si el contenido no cuenta cosas. Se "
                          "calcula con o sin alias; la pantalla decide si "
                          "mostrarlo.")
    candidatos: list[Candidato]


class CandidatosFactura(BaseModel):
    """Lo que devuelve `GET /facturas/{id}/candidatos`: un top-k por renglón."""

    id: str
    proveedor: Proveedor
    renglones: list[CandidatosRenglon]


class ProductoNuevo(BaseModel):
    """Lo que el usuario escribe cuando ningún candidato sirve."""

    nombre: str = Field(min_length=1, max_length=200,
                        description="El nombre canónico. La forma normalizada "
                                    "y los números los calcula el server.")
    atributos: Atributos | None = Field(
        None, description="Como los dejó el usuario, partiendo de la propuesta "
                          "del LLM. Opcional: el banco crea productos sin ellos.")


class RenglonConfirmado(BaseModel):
    """Una fila de la factura, decidida. Exactamente una de las tres acciones.

    `item` es lo que el usuario CONFIRMÓ, que puede diferir de lo que el modelo
    leyó: la pantalla existe para corregir. Es lo que se guarda en
    `renglon_factura`, y de ahí sale el `codigo` del alias.
    """

    fila: int = Field(ge=0, description="Índice en `doc.items` del GET.")
    item: ItemFactura
    # `strict`: sin él pydantic aceptaría `true` como 1 y `100.0` como 100.
    # Un factor que no es un entero es un error del cliente, no algo que
    # redondear.
    factor: int = Field(
        1, ge=1, strict=True,
        description="Cuántas unidades de stock trae una unidad facturada: "
                    "entra `cantidad × factor`, y `item.cantidad` se guarda "
                    "como vino impresa. Queda en el alias para la próxima "
                    "factura. Se ignora si la fila se descarta.")
    producto_id: int | None = Field(None, description="Un producto del catálogo.")
    nuevo: ProductoNuevo | None = Field(None, description="O uno nuevo.")
    descartar: bool = Field(False, description="O ninguno: la fila existió en "
                                               "la factura (un flete) pero no "
                                               "es mercadería. No suma stock.")


class ConfirmacionFactura(BaseModel):
    """El body de `POST /facturas/{id}/confirmar`. Todas las filas, o 400."""

    renglones: list[RenglonConfirmado]


class ResumenConfirmacion(BaseModel):
    id: str
    estado: Literal["confirmada"] = "confirmada"
    renglones: int
    nuevos: int = Field(description="Productos creados, no renglones marcados "
                                    "como nuevos: dos filas del mismo código "
                                    "confirmadas como nuevo son UN producto.")
    descartados: int
    via_alias: int = Field(description="Cuántos renglones resolvió el alias "
                                       "exacto, sin llegar al texto.")
    en_top_k: int = Field(description="Cuántos eligieron algo que estaba entre "
                                      "los candidatos propuestos.")


# ---------------------------------------------------------------------------
# chat (etapa 6.2 de la búsqueda conversacional)
# ---------------------------------------------------------------------------

class MensajeCliente(BaseModel):
    """El body de `POST /chat/mensaje`. Sin espacios a los costados; vacío, 422."""

    texto: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                            max_length=1000)]


class RespuestaChat(BaseModel):
    texto: str = Field(description="Lo que contesta β, por plantilla.")
    termina: bool = Field(description="β no tiene pedidos abiertos. No cierra el "
                                      "chat: si el cliente sigue, abre pedidos nuevos.")
    latencia_s: float = Field(description="Lo que tardó β de punta a punta: LLM, "
                                          "embeddings y búsqueda.")
    llamadas_llm: int
    conversacion_id: int = Field(description="Para buscarla en el registro "
                                             "(`simular.py --ver --origen chat`).")


def _verificar(modelo: type[BaseModel], canonico: list[str], que: str) -> None:
    """Los campos del modelo contra los de `nucleo/esquema.py`, o no arranca.

    Es lo que permite tipar el `doc` sin duplicar el contrato: los nombres de
    allá son los que mandan, y esto sólo comprueba que acá estén los mismos y en
    el mismo orden. Un campo agregado en el otro repo rompe el import del server
    —fuerte y en el arranque— en vez de aparecer como un campo que la API nunca
    devuelve y que nadie mira.

    Un `if` y no un `assert`: `python -O` borra los asserts, y una verificación
    de contrato que desaparece según cómo arrancaste el proceso no verifica nada.
    """
    campos = list(modelo.model_fields)
    if campos != canonico:
        raise RuntimeError(
            f"`{que}` de esquemas.py no coincide con nucleo/esquema.py.\n"
            f"  acá:  {campos}\n"
            f"  allá: {canonico}\n"
            f"Mandan los de nucleo/esquema.py: actualizá este archivo."
        )


_verificar(ItemFactura, CAMPOS_ITEM, "items")
_verificar(TotalesFactura, ESQUEMA["totales"], "totales")
