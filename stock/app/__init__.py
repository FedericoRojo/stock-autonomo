"""app — el backend de stock.

Hoy tiene un solo endpoint: `POST /facturas` recibe las hojas de una factura y
devuelve el documento que extrajo el pipeline B de `tesis-facturas`, más sus
avisos. No hay base de datos todavía: la confirmación de los datos y la carga de
productos son el paso siguiente.

    config.py     el .env, las rutas, y el puente al pipeline
    subidas.py    los bytes que llegan → archivos en disco con nombre único
    esquemas.py   el contrato HTTP
    main.py       la app y el endpoint
"""
