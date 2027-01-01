"""Cliente JSON para los servidores HTTPS elegidos por el dueño."""

from decimal import Decimal
from http.client import HTTPSConnection, HTTPException as ErrorHTTP
import json
import re
from urllib.parse import urlsplit

from fastapi import HTTPException


def validar(url: str, token: str):
    try:
        destino = urlsplit(url)
        if (re.fullmatch(r"https://[a-zA-Z0-9.\-\[\]:]+(?:/[a-zA-Z0-9._~-]+)*/?", url)
                and destino.hostname and destino.port != 0
                and not set(destino.path.split("/")).intersection({".", ".."})
                and re.fullmatch(r"[!-~]{6,400}", token)):
            return destino
    except ValueError:
        pass
    raise HTTPException(422, "Usa una URL HTTPS sin credenciales ni parámetros y un token de 6 a 400 caracteres.")


def solicitar(cuenta, ruta, datos=None, *, clave=None, limite=2_000_000):
    destino = validar(cuenta["url"], cuenta["token"])
    cabeceras = {"Authorization": "Bearer " + cuenta["token"], "Accept": "application/json",
                 "Content-Type": "application/json"}
    if clave:
        cabeceras["Idempotency-Key"] = clave
    conexion = HTTPSConnection(destino.hostname, destino.port, timeout=20)
    try:
        conexion.request("GET" if datos is None else "POST", destino.path.rstrip("/") + ruta,
                         None if datos is None else json.dumps(datos).encode(), cabeceras)
        respuesta = conexion.getresponse()
        if respuesta.status in (200, 201):
            cuerpo = respuesta.read(limite + 1)
            if len(cuerpo) <= limite:
                return json.loads(cuerpo, parse_float=Decimal)
    except (OSError, ErrorHTTP, ValueError, RecursionError):
        pass
    finally:
        conexion.close()
    raise HTTPException(502, "El servidor no confirmó la operación. Verifica la conexión y el acceso.")
