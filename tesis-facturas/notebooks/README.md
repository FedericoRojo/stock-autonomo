# notebooks/ — archivo

`factura_a_tabla.ipynb` es el notebook de la etapa Colab. **Ya no se usa y no
funciona**: sus imports apuntan a la estructura plana de antes de los paquetes.

Queda como registro de cómo se trabajó durante esa etapa, que puede servir para
la tesis.

Por qué salió: Colab estaba ahí por la GPU, pero `requirements.txt` siempre
instaló `paddlepaddle` —el wheel de **CPU**—, así que PaddleOCR nunca la usó. Sin
esa razón, el notebook sólo aportaba costos: la celda que recargaba módulos en
orden de dependencia, el ciclo `commit → push → git pull` para ver un cambio de
una línea, y el ritual de borrar los outputs antes de commitear para que el `.json`
no pesara 20×.

El reemplazo es `llm/scratch.py`: celdas `# %%` en un `.py`, que VS Code abre en
el Interactive Window. Mismas celdas, mismas variables vivas, y diffea bien.
