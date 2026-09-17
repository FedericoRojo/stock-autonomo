"""items.py — filas del pipeline → items canónicos. El paso 5, armado.

El pipeline entrega columnas por posición, sin nombre, y cada formato usa
nombres distintos para lo mismo: código es ARTICULO en factura2, Codigo en
factura1 y Código (tercera columna) en factura5.

Son dos preguntas distintas, y cada una se resuelve en su propio módulo:

    CÓMO SE LLAMA cada columna  → encabezado.py (vocabulario, sin coordenadas)
    DÓNDE EMPIEZA cada columna  → grilla.py     (geometría, sin vocabulario)

Este módulo es el único que conoce a los dos, y su trabajo es exactamente ese
casamiento: la grilla se descubre de los datos, el encabezado sólo la nombra, y
cada caja cae en la celda que le toca.

Dos niveles:

    desde_filas(filas)    nivel 1 — la tabla de alias de `encabezado.py`
    estandarizar(filas)   nivel 1, y si no alcanzó, el LLM de `llm_encabezado.py`
"""

from __future__ import annotations

from nucleo.esquema import (CAMPOS_ESENCIALES, CAMPOS_ITEM, ITEM_NUMERICOS,
                            documento_vacio)
from nucleo.valores import a_numero, a_numero_suelto, a_texto

from .encabezado import (TIER_EXACTO, elegir_encabezado, partir_titulo,
                         puntaje_columna)
from .grilla import (bandas_desde_datos, bandas_tocadas, columna_de,
                     columna_y_solape, limites_columnas, mapa_legible,
                     subdividir_bandas, x0)
from .llm_encabezado import mapear_encabezado_llm

__all__ = ["desde_filas", "estandarizar"]

# Campos donde una celda tiene que traer un solo valor. Si trae dos, no es que
# el OCR partió el texto: es que dos items quedaron pegados en la misma fila.
_CAMPOS_ATOMICOS = ("codigo", "cantidad", "precio_unitario", "importe")


def _fila_a_item(fila: list[dict], franjas: list[tuple[float, float]],
                 mapa: dict[int, str]) -> tuple[dict, list[str]]:
    celdas: dict[int, list[dict]] = {}
    for caja in fila:
        celdas.setdefault(columna_de(caja, franjas), []).append(caja)

    it = {c: None for c in CAMPOS_ITEM}
    conflictos = []
    for k, cajas in celdas.items():
        campo = mapa.get(k)
        if campo not in CAMPOS_ITEM:
            continue                       # columna sin nombre, o `iva`
        cajas = sorted(cajas, key=x0)
        # Varias cajas en la misma celda: en la descripción es el OCR que partió
        # el texto y se unen. En una columna atómica es el síntoma de dos filas
        # fusionadas, y conviene que grite en vez de elegir una y seguir.
        if len(cajas) > 1 and campo in _CAMPOS_ATOMICOS:
            conflictos.append(f"{campo}: {[c['txt'] for c in cajas]}")
        texto = " ".join(c["txt"] for c in cajas)
        it[campo] = a_numero_suelto(texto) if campo in ITEM_NUMERICOS else a_texto(texto)
    return it, conflictos


def _es_item(it: dict) -> bool:
    """Una línea es un item si tiene código, o cantidad e importe juntos."""
    if it["codigo"]:
        return True
    return it["cantidad"] is not None and it["importe"] is not None


def _nombrar_bandas(encabezado: list[dict], bandas: list[tuple[float, float]],
                    avisos: dict) -> dict[int, str]:
    """Pone nombre canónico a cada columna descubierta en los datos.

    Un título puede apoyarse sobre varias bandas (el OCR pegó dos o tres
    títulos en una caja): ahí se lo desarma y cada pedazo va a su banda, de
    izquierda a derecha. Un título que no se apoya sobre ninguna banda es el de
    una columna vacía en todas las filas y se descarta, en vez de empujarlo a
    la columna de al lado.
    """
    candidatos: list[tuple[float, int, int, str]] = []
    for i, celda in enumerate(encabezado):
        tocadas = bandas_tocadas(celda, bandas)
        if len(tocadas) > 1:
            partes = partir_titulo(celda["txt"])
            if len(partes) > 1:
                # Se proponen todas las partes para todas las bandas que toca,
                # con preferencia por el orden pero sin imponerlo: el título
                # suele sobresalir un poco sobre la columna vecina, así que la
                # cantidad de partes y la de bandas no siempre coincide, y una
                # asignación posicional rígida se corre entera.
                escala = ((len(partes) - 1) / (len(tocadas) - 1)
                          if len(tocadas) > 1 else 0)
                for ib, b in enumerate(tocadas):
                    for ip, campo in enumerate(partes):
                        castigo = 0.1 * abs(ip - ib * escala)
                        candidatos.append((TIER_EXACTO - castigo, i, b, campo))
                avisos.setdefault("titulos_partidos", []).append(
                    {"texto": celda["txt"], "en": partes})
                continue
        b, solape = columna_y_solape(celda, bandas)
        if solape <= 0:
            avisos["titulos_sin_datos"].append(celda["txt"])
            continue
        for campo, p in puntaje_columna(celda["txt"]).items():
            candidatos.append((p, i, b, campo))

    # Primero los matches más fuertes; a igual fuerza gana el título de más a
    # la izquierda. En factura1 conviven 'P. Unit.' (precio de lista) y
    # 'Neto Unit' (después de la bonificación), los dos empatan en puntaje, y
    # el ground truth guarda el de lista: el de la izquierda.
    candidatos.sort(key=lambda t: (-t[0], t[1]))
    mapa: dict[int, str] = {}
    usados: set[str] = set()
    ganadores: set[int] = set()
    for _, i, b, campo in candidatos:
        if b in mapa or campo in usados:
            continue
        mapa[b], _ = campo, usados.add(campo)
        ganadores.add(i)

    # Un título que compitió y perdió todas sus bandas no deja rastro en `mapa`,
    # y es el aviso que más importa: el dato se lee igual, pegado a la columna
    # vecina, y el síntoma —descripciones con el código adelante— aparece recién
    # al comparar contra el ground truth. Es lo que pasaba en factura1 con
    # 'Cód. Barras Cód. Prov' antes de que `subdividir_bandas` partiera la banda
    # [348,909]; hoy la parte y el título sí gana columna, con 4 de 12 filas
    # donde el OCR igual pegó las dos cajas en una sola. Distinto de
    # `titulos_sin_datos`, que son los que ni siquiera llegaron a competir.
    perdedores = set(range(len(encabezado))) - ganadores
    avisos["titulos_sin_columna"] = [
        encabezado[i]["txt"] for i in sorted(perdedores)
        if encabezado[i]["txt"] not in avisos["titulos_sin_datos"]]
    return mapa


def desde_filas(filas: list[list[dict]], modo: str = "x",
                mapa_forzado: dict[int, str] | None = None
                ) -> tuple[dict, dict]:
    """Filas del pipeline → documento canónico (sólo la sección `items`).

    `modo`:
      "x"           asigna cada caja a la columna por su posición horizontal.
                    Aguanta columnas vacías (en factura2 `descuento` e `iva`
                    están vacías en las 44 filas).
      "posicional"  la caja k-ésima es la columna k-ésima. Es la línea de base
                    barata; se rompe con la primera celda vacía. Está para
                    medir cuánto peor es, no para usarla.

    Devuelve (doc, avisos). El doc trae sólo items: el recorte que produce el
    pipeline contiene la tabla, no la cabecera de la factura.

    Sobre los dos mapas que salen en los avisos: `mapa_alias` es lo que el
    vocabulario dedujo mirando sólo los títulos, y `mapa` es la grilla que de
    verdad se usó para repartir las cajas. Casi nunca son iguales, y la que
    importa es la segunda.
    """
    doc = documento_vacio()
    avisos = {"encabezado": None, "mapa": {}, "mapa_alias": {},
              "sin_nombre": [], "descartadas": [], "conflictos": [],
              "titulos_sin_datos": [], "titulos_partidos": [],
              "titulos_sin_columna": [], "columnas_sin_titulo": [],
              "modo": modo, "origen_mapa": "alias"}

    idx, mapa, punt = elegir_encabezado(filas)
    if mapa_forzado is not None:
        idx = idx if idx is not None else 0
        mapa, avisos["origen_mapa"] = dict(mapa_forzado), "forzado"
    if idx is None:
        avisos["error"] = "no encontré la fila de encabezados"
        return doc, avisos

    encabezado = sorted(filas[idx], key=x0)
    avisos["encabezado"] = [c["txt"] for c in encabezado]
    avisos["mapa_alias"] = {encabezado[i]["txt"]: campo
                            for i, campo in mapa.items() if i < len(encabezado)}
    avisos["sin_nombre"] = [c["txt"] for i, c in enumerate(encabezado)
                            if i not in mapa]

    filas_datos = filas[idx + 1:]

    # La grilla sale de los datos; el encabezado sólo la nombra. Si no se puede
    # descubrir (pocas filas, todo pegado), se cae al reparto por encabezado.
    limites = subdividir_bandas(bandas_desde_datos(filas_datos), filas_datos)
    if len(limites) >= 2 and modo != "posicional":
        avisos["origen_grilla"] = f"datos ({len(limites)} columnas)"
        mapa = _nombrar_bandas(encabezado, limites, avisos)
        avisos["columnas_sin_titulo"] = sorted(
            set(range(len(limites))) - set(mapa))
    else:
        limites = limites_columnas(encabezado)
        avisos["origen_grilla"] = "encabezado"

    # Después de nombrar las bandas y no antes: `_nombrar_bandas` reemplaza el
    # mapa del vocabulario por completo, y `esenciales` es el número con el que
    # `estandarizar` decide si le pide ayuda al LLM. Medirlo sobre el mapa que
    # ya se descartó es decidir sobre algo que no se usó.
    avisos["mapa"] = mapa_legible(limites, mapa)
    avisos["esenciales"] = sorted(set(mapa.values()) & set(CAMPOS_ESENCIALES))

    for fila in filas_datos:
        if modo == "posicional":
            orden = sorted(fila, key=x0)
            it = {c: None for c in CAMPOS_ITEM}
            for k, caja in enumerate(orden):
                campo = mapa.get(k)
                if campo in CAMPOS_ITEM:
                    it[campo] = (a_numero(caja["txt"]) if campo in ITEM_NUMERICOS
                                 else a_texto(caja["txt"]))
        else:
            it, conflictos = _fila_a_item(fila, limites, mapa)
            if conflictos:
                avisos["conflictos"].append(
                    {"fila": len(doc["items"]), "detalle": conflictos})

        if _es_item(it):
            doc["items"].append(it)
        else:
            # No se descarta en silencio: la línea 'DESPACHO: S/FACT 102141'
            # de factura5 no es un item, y tampoco lo son las de totales.
            avisos["descartadas"].append(" | ".join(c["txt"] for c in fila))
    return doc, avisos


def estandarizar(filas: list[list[dict]], usar_llm: bool = True,
                 minimo_esenciales: int = 3, verbose: bool = True):
    """Nivel 1 con respaldo en el nivel 2.

    El LLM entra sólo si la tabla de alias no encontró encabezado o dejó menos
    de `minimo_esenciales` de los cinco campos que importan. En los formatos
    que ya conocemos no debería dispararse nunca; está para el formato nuevo.
    """
    doc, avisos = desde_filas(filas)
    if not usar_llm:
        return doc, avisos

    esenciales = len(avisos.get("esenciales", []))
    if avisos.get("error") is None and esenciales >= minimo_esenciales:
        return doc, avisos

    idx, _, _ = elegir_encabezado(filas, minimo=1)
    if idx is None:
        idx = 0
    if verbose:
        print(f"[estandarizar] alias mapeó {esenciales} esenciales; pido al LLM")
    mapa = mapear_encabezado_llm(filas[idx], verbose=verbose)
    if not mapa:
        return doc, avisos

    doc2, avisos2 = desde_filas(filas, mapa_forzado=mapa)
    avisos2["origen_mapa"] = "llm"
    return doc2, avisos2
