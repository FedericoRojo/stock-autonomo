"""normalizar.py — las dos funciones por las que pasa todo lo que entra al catálogo.

`producto.nombre_norm` y `producto.numeros` se calculan con lo de acá, y la
consulta de `buscar()` pasa por las mismas dos funciones antes de comparar. Esa
es la regla del módulo: **una sola función para los dos lados**. Si algo de
esto cambia, se hace `reset` y se vuelve a sembrar; no conviven filas
normalizadas de dos maneras distintas.

Lo que NO hay acá, a propósito
------------------------------
Ni diccionario de abreviaturas del rubro (`T.D.`, `HJS`, `RT`) ni extracción
de la presentación a `(valor, unidad)`. Las dos cosas estuvieron en el plan y
se descartaron (2026-09-18) por la misma razón: no generalizan. Cada formato
nuevo —`X 9`, `(22 HJS)`, `15X22X200`, `350gr`— exigía una regla nueva, y una
regla que half-matchea un formato desconocido extrae el número equivocado, que
es peor que no extraer nada. Medido sobre el ground truth, la regla ingenua
"número + palabra siguiente = unidad" daba `unidad='liso'` y `unidad='largos'`.

Lo que sí hay son dos funciones sin ningún conocimiento de papelería:

- `normalizar` deja el texto listo para comparar por trigramas y full-text.
- `numeros` saca todos los números del texto sin interpretar qué son. Es la
  señal que separa `X 250 GRS.` de `X 500 GRS.` y `EDDING 360` de `EDDING 160`
  —los pares que los trigramas confunden— y lo hace igual para una medida, un
  conteo o un número de modelo, justamente porque no intenta distinguirlos.

Las equivalencias de abreviaturas (`HJS` ↔ `HOJAS`) van a salir, cuando haya
pares confirmados, de alinear descripciones que el usuario dijo que son el
mismo producto. No se escriben a mano.

Va en `stock/` y no en `nucleo/` porque no es contrato ni medición de los dos
pipelines: es cómo el catálogo compara nombres.
"""

from __future__ import annotations

import re
from decimal import Decimal

from nucleo.texto import sin_acentos

__all__ = ["normalizar", "numeros"]


def normalizar(texto) -> str:
    """Minúsculas, sin acentos, todo lo que no es letra ni dígito → un espacio.

        'ADHESIVO VINILICO STA X 250 GRS.'               → 'adhesivo vinilico sta x 250 grs'
        'CUADERNO EPICA Nº 3 FORRADO T.D. AZUL X 100 HJS' → 'cuaderno epica n 3 forrado t d azul x 100 hjs'
        'ROLLER BORRABLE FABER-CASTELL MAGIC'            → 'roller borrable faber castell magic'

    Es `clave()` de `nucleo/texto.py` conservando los espacios. `clave` sirve
    para comparar por igualdad; acá se compara por parecido, y para los
    trigramas y el full-text los límites de palabra son información.

    La puntuación se vuelve espacio y no se borra: `T.D.` → `t d`, no `td`,
    para que `T D` del mismo proveedor normalice igual. El costo es que `X250`
    no se separa en `x 250` — y no hace falta: `numeros()` lo encuentra igual,
    y los trigramas de `x250 grs` y `x 250 grs` comparten casi todo.

    Idempotente: normalizar(normalizar(s)) == normalizar(s).
    """
    return re.sub(r"[^a-z0-9]+", " ", sin_acentos(str(texto)).lower()).strip()


# Un entero, o un decimal con coma o con punto. Ver la nota sobre el punto de
# miles en `numeros`.
_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


def numeros(texto) -> list[Decimal]:
    """Todos los números del texto crudo, como multiconjunto ordenado.

        'ADHESIVO VINILICO STA X 250 GRS.'      → [250]
        'ALB. NEW 15X22X200 LISO'               → [15, 22, 200]
        'ETIQUETA ... IBICO 12 X 21,4 MM 6/8'   → [6, 8, 12, 21.4]
        'VOLEY RUGOSA PELOTA 350gr 247-25-2'    → [2, 25, 247, 350]
        'SQUISHY TOMATE LOCO RATON'             → []

    Sobre el texto **crudo**, no sobre `normalizar()`: `normalizar` convierte la
    coma de `21,4` en espacio y partiría el número en dos. Las dos funciones son
    independientes y reciben el mismo string original.

    Coma y punto entre dígitos se toman los dos como separador decimal. Es la
    convención del corpus (`21,4 MM`, `6,5 CM`) y ningún renglón trae punto de
    miles; si aparece un `1.000` se va a leer como 1, que es un error visible en
    un test y no una regla silenciosa más.

    `Decimal` y no `float` porque la columna es `numeric` y psycopg la lee y
    escribe como `Decimal`: lo que se guarda y lo que se compara son el mismo
    tipo, sin sorpresas del estilo `250.0 != Decimal('250')`.

    Multiconjunto: `10 X 10` da `[10, 10]`. Ordenado, para que dos listas con
    los mismos números sean iguales sin importar en qué orden venían.

    No decide qué es cada número. En `BRILLANTINA X 9 E/BL C.PEN 514023` el
    `514023` es un código y el `9` un conteo, y entran los dos. Un código es
    estable por producto, así que ayuda a reconocerlo; y la alternativa
    —clasificar— es exactamente la regla por formato que este módulo no tiene.
    """
    return sorted(Decimal(m.group().replace(",", "."))
                  for m in _NUMERO.finditer(str(texto)))
