"""grilla.py — DÓNDE EMPIEZA cada columna de la tabla de items.

El pipeline entrega cajas de texto con coordenadas, agrupadas en filas. Este
módulo responde una sola pregunta sobre ellas: en qué franja horizontal vive
cada columna. Es el espejo geométrico de `encabezado.py`:

    CÓMO SE LLAMA cada columna  → encabezado.py (vocabulario, sin coordenadas)
    DÓNDE EMPIEZA cada columna  → acá (geometría, sin vocabulario)

Acá no aparece ni una vez la palabra `codigo` o `descripcion`: las columnas se
descubren de los datos y salen numeradas de izquierda a derecha. Ponerles
nombre es trabajo de `items.py`, que es el único que conoce a los dos.

Las dos formas de descubrir la grilla, en orden de preferencia:

    bandas_desde_datos(filas)   la proyección de blancos — lo que de verdad se usa
    limites_columnas(encabezado)  el respaldo, cuando hay muy pocas filas

y una corrección sobre la primera, para las columnas que se tocan:

    subdividir_bandas(bandas, filas)
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "x0", "x1", "limites_columnas", "bandas_desde_datos", "subdividir_bandas",
    "bandas_tocadas", "columna_de", "columna_y_solape", "mapa_legible",
]


def x0(c: dict) -> float:
    """Dónde arranca la caja."""
    return float(c.get("x0", c["x"]))


def x1(c: dict) -> float:
    """Dónde termina la caja."""
    return float(c.get("x1", c.get("x0", c["x"])))


def limites_columnas(fila: list[dict]) -> list[tuple[float, float]]:
    """Franja horizontal de cada columna, a partir de dónde ARRANCA su encabezado.

    Primera versión de esto: el límite entre dos columnas era el punto medio
    entre el fin de un encabezado y el arranque del siguiente. Suena razonable
    y está mal, porque el encabezado es una palabra corta y el dato debajo es
    ancho: 'DESCRIPCION' ocupa 220px pero la descripción del producto ocupa
    500px, y el pedazo que sobra cae del otro lado del punto medio y aterriza
    en la columna de precio. Es justo el caso de una descripción que el OCR
    parte en dos cajas.

    Lo que sí es estable es dónde arranca cada columna: una tabla se arma de
    izquierda a derecha y ninguna columna invade el arranque de la siguiente.
    Así que la franja de la columna i va desde el arranque de su encabezado
    hasta el arranque del siguiente, y la primera y la última se extienden
    hasta el infinito para no perder nada por los costados.
    """
    orden = sorted(fila, key=x0)
    arranques = [x0(c) for c in orden]
    franjas = []
    for i, a in enumerate(arranques):
        izq = float("-inf") if i == 0 else a
        der = arranques[i + 1] if i + 1 < len(arranques) else float("inf")
        franjas.append((izq, der))
    return franjas


def bandas_desde_datos(filas: list[list[dict]], min_hueco: float = 3.0,
                       frac_umbral: float = 0.15) -> list[tuple[float, float]]:
    """Descubre las columnas mirando dónde NO hay texto en ninguna fila.

    Por qué no alcanza con los encabezados: en factura5 el título 'Descripción'
    está centrado sobre su columna y arranca 190px a la derecha de donde
    arrancan las descripciones, así que usar su posición como límite mete la
    descripción entera en la columna de código. Y en factura4 hay una columna
    de código de barras que directamente no tiene encabezado: sin descubrirla
    desde los datos, su contenido se pega a la descripción.

    El método: se proyectan todas las cajas sobre el eje x contando EN CUÁNTAS
    FILAS está ocupado cada píxel. Una columna es una franja ocupada en muchas
    filas; un separador es un hueco ocupado en casi ninguna. Contar por filas y
    no por cajas es lo que hace que una línea rara no arruine la grilla: la
    línea 'DESPACHO: S/FACT102141' de factura5 cruza el hueco entre código y
    descripción, pero lo cruza en una sola fila de cinco.

    Con una o dos filas de datos no hay estadística posible y el umbral baja a
    cero: cualquier hueco cuenta. Es lo correcto para una factura de un ítem.
    """
    cajas = [c for f in filas for c in f]
    if not cajas:
        return []

    x_ini = int(min(x0(c) for c in cajas))
    x_fin = int(max(x1(c) for c in cajas)) + 1
    ancho = x_fin - x_ini + 1
    if ancho <= 1:
        return []

    n = len(filas)
    cobertura = np.zeros(ancho, dtype=int)
    for fila in filas:
        marca = np.zeros(ancho, dtype=bool)
        for c in fila:
            marca[int(x0(c)) - x_ini: int(x1(c)) - x_ini + 1] = True
        cobertura += marca

    umbral = 0 if n <= 2 else max(1, int(frac_umbral * n))
    ocupado = cobertura > umbral

    bandas: list[list[float]] = []
    dentro = False
    for i, v in enumerate(ocupado):
        if v and not dentro:
            bandas.append([x_ini + i, x_ini + i])
            dentro = True
        elif v:
            bandas[-1][1] = x_ini + i
        else:
            dentro = False

    # huecos demasiado finos no son separadores de columna, son el espacio
    # entre dos palabras que el OCR separó en cajas distintas
    unidas: list[list[float]] = []
    for b in bandas:
        if unidas and b[0] - unidas[-1][1] < min_hueco:
            unidas[-1][1] = b[1]
        else:
            unidas.append(list(b))

    # Las bandas quedan con sus extremos reales, sin extender a ±infinito: una
    # caja que cae afuera de todas igual aterriza en la más cercana (el solape
    # negativo más chico), y así "afuera de todas" sigue siendo distinguible,
    # que es lo que permite descartar el título de una columna vacía.
    return [(a, b) for a, b in unidas]


def bandas_tocadas(caja: dict, bandas: list[tuple[float, float]],
                   min_frac: float = 0.15) -> list[int]:
    """Bandas sobre las que la caja se apoya de verdad.

    Con "solape positivo" a secas no alcanza: los títulos sobresalen unos
    píxeles sobre la columna vecina y eso basta para que parezcan abarcarla.
    'Cód. Barras Cód. Prov' de factura1 mide 305px, pisa 21 de la columna de
    código, y con el criterio laxo terminaba adueñándose de ella y dejando el
    código sin leer en las 12 filas. Se exige que el solape sea al menos una
    fracción del ancho del propio título.
    """
    a, b = x0(caja), x1(caja)
    minimo = max(1.0, min_frac * (b - a))
    return [k for k, (izq, der) in enumerate(bandas)
            if min(b, der) - max(a, izq) >= minimo]


def subdividir_bandas(bandas: list[tuple[float, float]],
                      filas: list[list[dict]], min_frac: float = 0.7,
                      max_sd: float = 0.05) -> list[tuple[float, float]]:
    """Parte una banda que en realidad son dos columnas pegadas.

    La proyección de blancos no separa dos columnas cuyas cajas se tocan. En
    factura1 pasa dos veces: la descripción arranca donde termina el código de
    proveedor —en varias filas el OCR devuelve las dos en una sola caja—, y
    'Neto Unit.' con 'Neto Total' se rozan en algunas filas. La banda sale una
    sola y adentro viven dos columnas.

    Lo que sí delata la estructura es la repetición: si casi todas las filas
    ponen exactamente k cajas dentro de la banda, y el hueco entre ellas cae
    siempre en el mismo lugar, entonces son k columnas. La exigencia de que el
    corte sea CONSISTENTE (desvío chico frente al ancho de la banda) es la que
    evita partir una descripción que el OCR corta en dos pedazos cada vez en un
    lugar distinto.

    El "casi todas" se mide contra las filas que traen evidencia (2+ cajas
    dentro de la banda), no contra todas las que caen dentro de la banda. Una
    fila donde el OCR pegó las dos columnas en una sola caja no vota en contra
    del corte: no vota nada, porque no hay corte que medir ahí. Contarla en el
    denominador castiga al corte por un error de OCR ajeno a si la columna
    existe. En factura1 esto hundía el corte proveedor/descripción por 0.4 filas
    (8 de 12) a pesar de que las 8 filas que sí podían opinar coincidían con
    2.5px de desvío contra un margen de 27.85px.
    """
    salida: list[tuple[float, float]] = []
    for izq, der in bandas:
        ancho = der - izq
        conteos, cortes = [], []
        for f in filas:
            dentro = sorted((c for c in f
                             if min(x1(c), der) - max(x0(c), izq) > 0), key=x0)
            if dentro:
                conteos.append(len(dentro))
            if len(dentro) >= 2:
                cortes.append([(x1(dentro[i]) + x0(dentro[i + 1])) / 2
                               for i in range(len(dentro) - 1)])

        if not conteos:
            salida.append((izq, der))
            continue
        k = max(set(conteos), key=conteos.count)
        utiles = [c for c in cortes if len(c) == k - 1]
        if k < 2 or len(utiles) < min_frac * len(cortes):
            salida.append((izq, der))
            continue

        arr = np.array(utiles, dtype=float)
        if (arr.std(axis=0) > max_sd * ancho).any():
            salida.append((izq, der))       # el corte no cae siempre igual
            continue

        puntos = [izq, *arr.mean(axis=0).tolist(), der]
        salida.extend((puntos[i], puntos[i + 1]) for i in range(len(puntos) - 1))
    return salida


def columna_de(caja: dict, franjas: list[tuple[float, float]]) -> int:
    """Columna con la que la caja se superpone más.

    Por superposición y no por el centro ni por el borde izquierdo: una columna
    numérica alineada a la derecha puede tener un número que arranca antes que
    su propio encabezado (el número es más largo que el título), y un texto
    largo puede terminar bien adentro de la columna siguiente. La superposición
    acierta en los dos casos; el centro y el borde fallan cada uno en uno.
    """
    return columna_y_solape(caja, franjas)[0]


def columna_y_solape(caja: dict, franjas: list[tuple[float, float]]):
    """(columna, solape). Solape negativo = la caja cae en un hueco.

    El arranque en -inf importa: con `mejor_sup = -1` la función devolvía la
    columna 0 por defecto cada vez que TODOS los solapes eran negativos, que es
    justo lo que pasa con el título de una columna vacía en todas las filas
    ('% DTO' en factura2). El título terminaba pisando la columna de código.
    """
    a, b = x0(caja), x1(caja)
    mejor, mejor_sup = 0, float("-inf")
    for k, (izq, der) in enumerate(franjas):
        sup = min(b, der) - max(a, izq)
        if sup > mejor_sup:
            mejor, mejor_sup = k, sup
    return mejor, mejor_sup


def _borde(v: float) -> str:
    return "·" if v in (float("-inf"), float("inf")) else f"{v:.0f}"


def mapa_legible(limites: list[tuple[float, float]],
                 mapa: dict[int, str]) -> dict[str, str | None]:
    """La grilla tal como quedó: una entrada por columna, con su rango.

    Con nombre de columna y no de título a propósito. Una columna puede no tener
    título (la banda [1392,1523] de factura1) y un título puede tapar dos
    columnas: en esa misma factura el encabezado sale en una sola caja,
    'Cód. Barras Cód. Prov', y abajo hay datos en una sola de las dos —la de
    Cód. Prov; la de Cód. Barras está vacía en las 12 filas—. Las dos cosas se
    ven acá y ninguna se ve en un dict indexado por título.
    """
    return {f"{k} [{_borde(izq)},{_borde(der)}]": mapa.get(k)
            for k, (izq, der) in enumerate(limites)}
