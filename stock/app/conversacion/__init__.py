"""conversacion — la búsqueda para lo que escribe un cliente.

Todavía sin endpoint: la usan `scripts/consultas.py`, `scripts/facetas.py`,
`scripts/embeddings.py` y los tests.

    interpretar.py     un mensaje → la lista de productos que pide
    embeddings.py      texto → vector, con caché
    buscar_cliente.py  un pedido → candidatos: léxica + vectorial, fusionadas
    facetas.py         los candidatos de una consulta → en qué difieren
"""
