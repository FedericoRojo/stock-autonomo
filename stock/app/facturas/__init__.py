"""facturas — el flujo de carga de una factura.

    subidas.py     los bytes que llegan → archivos en disco con nombre único
    config.py      el puente al pipeline: el único que importa `llm`
    enriquecer.py  tipo, marca, color y contenido por renglón (NVIDIA)
    confirmar.py   el camino de escritura: renglón + alias + stock + log, todo o nada
"""
