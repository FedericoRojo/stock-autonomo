# tesis-facturas

Dos pipelines que extraen la tabla de items de fotos de facturas argentinas, para
compararlos entre sí. Todo corre **local**: no se usa Colab ni notebooks.

```
api.py       cliente del LLM (NVIDIA, NanoGPT, DeepSeek). Lo único que sabe hablar con la API.
nucleo/      el contrato de salida y la medición. Compartido por los dos.
ocr/         pipeline A — visión + PaddleOCR + geometría.
llm/         pipeline B — una llamada a un LLM multimodal.
tests/       pruebas del paso 5 con filas sintéticas.
data/        cachés (ignorados por git): data/ocr/ y data/llm/.
```

## Las dos reglas

1. **`ocr/` y `llm/` no se importan entre sí, nunca.** Los dos dependen de
   `nucleo/` y de `api.py`. Si algo tiene que ser compartido, va a `nucleo/`
   (si es contrato o medición) o a `api.py` (si es plomería de la API).
2. **`nucleo/` no importa `paddleocr`, ni `openai`, ni ningún pipeline.** Es lo
   que permite medir el corpus entero sin GPU y sin API key. No lo rompas: es la
   razón por la que `api.py` vive en la raíz y no adentro de `nucleo/`.

Los dos pipelines producen el **mismo** `doc {items, totales}` y se miden con las
mismas funciones de `nucleo/evaluacion.py`. Ahí está todo el valor: si cada uno
tuviera su esquema o su evaluación, compararlos no querría decir nada.

## Dónde seguir leyendo

No leas los tres. Abrí el del pipeline que estés tocando:

| Si trabajás en | Leé |
|---|---|
| el contrato, el ground truth o la evaluación | `nucleo/CLAUDE.md` |
| el pipeline OCR | `ocr/CLAUDE.md` |
| el pipeline LLM | `llm/CLAUDE.md` |

El detalle de cada módulo está en su docstring, no en los `.md`. Un hecho, un
solo lugar: si el `.md` y el docstring dicen lo mismo, sobra uno de los dos.

## Entornos

Son dos y no comparten nada. Instalá el del pipeline que vayas a correr:

```bash
pip install -r requirements-ocr.txt    # A: trae paddle, pesa
pip install -r requirements-llm.txt    # B: openai y poco más, instala en segundos
export NVIDIA_API_KEY=...              # A. Windows: set NVIDIA_API_KEY=...
export NANO_GPT_API_KEY=...            # B (el default, Kimi K3.1 Pro)
```

La key y el modelo también salen de un `.env` en la raíz: `cp .env.example .env`
y completalo. Lo lee `api.cargar_env()` al importar `api`, y no pisa lo que ya
esté en el entorno, así que una variable exportada a mano le gana al archivo.

Con `requirements.txt` solo (sin pipelines) ya corren `tests/` y la medición
sobre caché.

## Flujo

Se edita y se corre en la misma máquina. Sin `git pull`, sin recargar módulos,
sin borrar outputs.

```bash
python -m ocr.banco          # medir el pipeline A
python -m llm.banco          # medir el pipeline B
python tests/test_estandarizar.py
```

Para iterar a mano hay `llm/scratch.py`: un `.py` con celdas `# %%` que VS Code
abre en el Interactive Window. Es el reemplazo del notebook — mismas celdas, sin
outputs embebidos en el repo.

## Antes de dar por buena una reestructuración

Los números no pueden cambiar. `python -m ocr.banco` y `tests/` tienen que dar
exactamente lo mismo que antes del cambio.
