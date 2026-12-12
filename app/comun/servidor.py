"""Arranca la app con uvicorn sin su configuración de logs.

El log de acceso de uvicorn escribe la URL completa y la IP del cliente; con
log_config=None sus mensajes pasan por nuestro formato JSON y el de acceso se apaga.
Un solo proceso: con varios, cada uno tendría sus propios contadores.
"""

import uvicorn

from observabilidad import configurar_logs

if __name__ == "__main__":
    configurar_logs()
    uvicorn.run(
        "app.main:app", host="0.0.0.0", port=8000, log_config=None, access_log=False
    )
