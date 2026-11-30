"""base — lo que sirve a todos. No importa nada de los otros paquetes.

    entorno.py     el .env, las rutas y DATABASE_URL. No importa nada
    db.py          la conexión a Postgres
    llm.py         una llamada a un LLM de NVIDIA que devuelve JSON, y lo que
                   comparten todos los que llaman a un modelo
"""
