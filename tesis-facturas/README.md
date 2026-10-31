# tesis-facturas

Extracción automática de la tabla de items de fotos de facturas argentinas, por
**dos caminos distintos**, para poder compararlos.

## Por qué dos pipelines

La pregunta es dónde conviene poner al modelo de lenguaje. Hay dos respuestas
razonables y opuestas, y este repo implementa las dos para medirlas contra el
mismo ground truth.

**Pipeline A — el LLM ubica, el OCR lee.**

```
imagen original
   ↓  LLM de visión   →  bounding box de la tabla de items
imagen recortada + ampliada
   ↓  PaddleOCR       →  texto + coordenadas
   ↓  agrupado por y  →  filas
   ↓  cortes de columna → items nombrados
```

El LLM hace una sola cosa: decir dónde está la tabla. Después trabaja el OCR sobre
una imagen limpia, sin logo ni recuadro de totales, y la estructura se reconstruye
con geometría. **Los números nunca pasan por el modelo**, que es donde un modelo
chico alucina caro y sin dejar rastro.

**Pipeline B — el LLM hace todo.**

```
imagen original
   ↓  una llamada a un LLM multimodal  →  JSON con items y totales
```

Un prompt, una llamada. Más simple de escribir y más difícil de auditar: si un
precio sale mal, no hay una etapa a la que culpar.

## Cómo se comparan

Los dos producen el **mismo documento canónico** —`items` y `totales`— y se miden
con las mismas funciones. Esa es la única razón por la que la comparación
significa algo:

- **Sin ground truth:** ¿cierra `cantidad × precio ≈ importe` en cada línea? ¿Cierra
  el recuadro de totales?
- **Con ground truth:** precisión campo a campo sobre los cinco campos esenciales.

Hay un detalle que hace falta para que el cruce no mienta: el flag `iva_incluido`.
Si un pipeline lee precios con IVA y el otro sin, la diferencia va a ser del 21% y
no va a ser un error de lectura. Distinguir esos dos casos es lo que permite leer
la comparación sin sacar conclusiones falsas.

## Estructura

```
api.py       cliente del LLM. Lo único que habla con la API.
nucleo/      el contrato de salida y la medición. Compartido.
ocr/         pipeline A.
llm/         pipeline B.
tests/       pruebas con filas sintéticas.
```

La regla que los mantiene separados: **`ocr/` y `llm/` no se importan entre sí**.
Los dos dependen de `nucleo/`, y `nucleo/` no depende de ninguno —ni de
`paddleocr` ni de `openai`—, así que el corpus entero se mide sin GPU y sin API
key, replayeando salidas guardadas.

Cada paquete tiene su propio `CLAUDE.md` con el detalle de sus módulos. Lo que
hace cada archivo está en su docstring.

## Correr

Los dos entornos son independientes. Instalá el del pipeline que vayas a usar:

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate

pip install -r requirements-ocr.txt              # pipeline A (trae paddle)
pip install -r requirements-llm.txt              # pipeline B (instala en segundos)

export NVIDIA_API_KEY=...                        # pipeline A. Windows: set NVIDIA_API_KEY=...
export NANO_GPT_API_KEY=...                      # pipeline B
```

```bash
python -m ocr.banco          # medir el pipeline A sobre el corpus
python -m llm.banco          # medir el pipeline B
python tests/test_estandarizar.py
```

Todo corre local. El pipeline A no necesita GPU: `paddlepaddle` es el wheel de CPU
y son segundos por factura. El pipeline B es una llamada HTTP.

Las dos etapas caras —el OCR y la llamada al LLM— guardan su salida cruda en
`data/`, así que medir el corpus cuesta cero y da siempre lo mismo. Eso importa
especialmente en el pipeline B, donde la llamada no es determinista.

Para iterar a mano hay `llm/scratch.py`: un `.py` con celdas `# %%` que VS Code
abre en el Interactive Window.
