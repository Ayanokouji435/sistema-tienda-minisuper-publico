"""Servidor independiente de una sola cadena. Sin credenciales ni acceso a SQL Server."""
from contextlib import closing
import hmac
import json
import os
import sqlite3

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.intercambio import Red, Resumen

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def cuentas():
    configuradas = json.loads(os.environ["MINISUPER_SUCURSALES"])
    if (not isinstance(configuradas, dict) or not 1 <= len(configuradas) <= 50
            or any(not nombre.strip() or len(nombre) > 80 or not isinstance(token, str)
                   or not token.isascii() or not 32 <= len(token) <= 400 for nombre, token in configuradas.items())
            or len(set(configuradas.values())) != len(configuradas)):
        raise HTTPException(503, "Revisa las cuentas de la red.")
    return configuradas


def identificar(acceso: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    for nombre, token in cuentas().items():
        if hmac.compare_digest(token.encode(), acceso.credentials.encode()):
            return nombre
    raise HTTPException(403, "Cuenta desconocida.")


@app.post("/sincronizar", response_model=Red)
def sincronizar(datos: Resumen, sede: str = Depends(identificar)):
    activas = cuentas()
    with closing(sqlite3.connect(os.environ["MINISUPER_ARCHIVO_RED"], timeout=10)) as cn, cn:
        cn.execute("CREATE TABLE IF NOT EXISTS sedes (nombre TEXT PRIMARY KEY, contenido TEXT NOT NULL)")
        cn.execute("INSERT INTO sedes VALUES (?,?) ON CONFLICT(nombre) DO UPDATE SET contenido=excluded.contenido",
                   (sede, datos.model_dump_json()))
        otras = [dict(sede=nombre, **json.loads(valor)) for nombre, valor in
                 cn.execute("SELECT nombre,contenido FROM sedes WHERE nombre<>? ORDER BY nombre", (sede,))
                 if nombre in activas]
        return Red(local=sede, sedes=otras)
