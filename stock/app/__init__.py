"""app — el backend de stock.

Recibe las hojas de una factura, las pasa por el pipeline B de
`tesis-facturas`, propone qué producto es cada renglón y guarda lo que el
usuario confirma. Al lado, la búsqueda para lo que escribe un cliente.

    main.py        la app y los endpoints
    esquemas.py    el contrato HTTP

    base/          el entorno, la conexión a Postgres y la llamada a un LLM
    catalogo/      productos, proveedores y alias, y la búsqueda de un renglón
    facturas/      el flujo de carga: subir, leer, enriquecer, confirmar
    conversacion/  interpretar un pedido, embeddings, búsqueda híbrida, facetas

Los imports van en un solo sentido:

    base  ←  catalogo  ←  facturas      ←  main, esquemas
                       ←  conversacion

`base` no importa nada de los otros paquetes, y `facturas` y `conversacion`
no se importan entre sí. `conversacion` todavía no tiene endpoint: la usan
los scripts de medición y los tests.
"""
