"""app — el backend de stock.

Recibe las hojas de una factura, las pasa por el pipeline B de
`tesis-facturas` y devuelve el documento extraído. Los proveedores viven en
Postgres; el catálogo de productos y la confirmación son lo que sigue.

    entorno.py     el .env, las rutas y DATABASE_URL. No importa nada
    config.py      el puente al pipeline: el único que importa `llm`
    db.py          la conexión a Postgres
    catalogo.py    las entidades durables: proveedores y productos
    normalizar.py  cómo se deja un texto para compararlo: nombre_norm y numeros
    buscar.py      de un texto a los productos que pueden ser, en orden
    confirmar.py   el camino de escritura: renglón + alias + stock + log, todo o nada
    subidas.py     los bytes que llegan → archivos en disco con nombre único
    esquemas.py    el contrato HTTP
    main.py        la app y los endpoints
    enriquecer.py  tipo, marca, color y unidad por renglón (Gemini). Aparte:
                   nada de lo de arriba lo importa
"""
