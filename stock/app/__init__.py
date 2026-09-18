"""app — el backend de stock.

Recibe las hojas de una factura, las pasa por el pipeline B de
`tesis-facturas` y devuelve el documento extraído. Los proveedores viven en
Postgres; el catálogo de productos y la confirmación son lo que sigue.

    config.py      el .env, las rutas, y el puente al pipeline
    db.py          la conexión a Postgres
    catalogo.py    las entidades durables: proveedores y productos
    normalizar.py  cómo se deja un texto para compararlo: nombre_norm y numeros
    buscar.py      de un texto a los productos que pueden ser, en orden
    subidas.py     los bytes que llegan → archivos en disco con nombre único
    esquemas.py    el contrato HTTP
    main.py        la app y los endpoints
"""
