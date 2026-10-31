"""scratch.py — el banco de trabajo del pipeline B. Reemplaza al notebook.

Los separadores `# %%` le dicen a VS Code que esto son celdas: `Shift+Enter`
corre una y abre el Interactive Window, con las variables vivas entre celdas.
Es lo que daba el notebook, pero en un `.py`: diffea bien, no embebe outputs en
el repo y no hay que acordarse de borrarlos antes de commitear.

No tiene lógica a propósito — igual que el notebook viejo. Si algo de acá vale
la pena conservarlo, va a `extraccion.py` o a `banco.py`.

**No lo importes ni lo corras entero** (`python llm/scratch.py`): las celdas se
ejecutarían todas de corrido y, con el caché frío, eso son llamadas pagas a la
API. Es la misma propiedad que tenía el notebook, sólo que un `.py` parece más
ejecutable de lo que es. Se usa celda por celda con `Shift+Enter`.

Requisitos: `pip install -r requirements-llm.txt` y `NANO_GPT_API_KEY` en el
entorno. Se corre desde la raíz del repo.
"""

# %%
import pandas as pd

from llm import banco
from llm.pipeline import (PROMPT_FACTURA, extraer, extraer_factura,
                          imprimir_avisos, items_a_dataframe,
                          validar_aritmetica, validar_totales)

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 40)

FACTURA = banco.DIR_IMAGENES / "factura2.jpeg"

# %% el prompt que se está probando
print(PROMPT_FACTURA)

# %% una factura. Usa el caché si ya está; con el caché frío, ESTO LLAMA Y COBRA.
# `usar_cache=False` fuerza la llamada, que es lo que hay que hacer después de
# tocar el prompt.
doc, avisos = extraer(FACTURA, usar_cache=True)
imprimir_avisos(avisos)
items_a_dataframe(doc)

# %% una factura de varias hojas. El orden de la lista es el orden de las hojas:
# la última es la que manda en el recuadro de totales. Con el caché frío, ESTO
# LLAMA Y COBRA UNA VEZ POR HOJA.
doc2, avisos2 = extraer_factura(banco.hojas_de("factura2"), usar_cache=True)
imprimir_avisos(avisos2)
print(len(doc2["items"]), "items |", doc2["totales"])

# %% los totales, que se validan sin ground truth
doc["totales"]

# %% ¿cierra la aritmética de cada línea?
validar_aritmetica(doc)

# %% ¿cierra el recuadro de totales? `dif_pct` cerca de 21 = desacuerdo de IVA
validar_totales(doc)

# %% la respuesta cruda, cuando algo no parsea y hay que ver qué contestó
sobre = banco.cargar_respuesta(FACTURA.stem)
print(sobre["modelo"], sobre["fecha"], sobre.get("tokens"))
print(sobre["respuesta"][:2000])

# %% el corpus entero, contra el ground truth. Cero llamadas: corre sobre caché
banco.resumen()

# %% una sola factura, en detalle
banco.detalle("factura2")

# %% CUESTA: vuelve a llamar a la API. Correr después de tocar prompt.py
# banco.refrescar(["factura2"])

# %% los dos pipelines lado a lado — la tabla de la tesis
# from ocr import banco as banco_ocr
# print("A (ocr):"); print(banco_ocr.resumen().to_string(index=False))
# print("B (llm):"); print(banco.resumen().to_string(index=False))
