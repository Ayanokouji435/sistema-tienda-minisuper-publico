"""Una copia local de la última sincronización. Las cajas mantienen su inventario independiente."""
import json
from threading import Lock

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, SecretStr, ValidationError

from . import db, pasarelas, servidor
from .auth import Administrador
from .fechas import get_cdmx_now_naive
from .intercambio import Red, Resumen

router = APIRouter(prefix="/api/sucursales/red", tags=["sucursales"])
_bloqueo = Lock()
_canal = "SUCURSALES"


class Conexion(BaseModel):
    url: str = Field(max_length=300)
    token: SecretStr


def resumen():
    ahora = get_cdmx_now_naive()
    with db.sql_cursor() as cur:
        ventas = cur.execute("SELECT ISNULL(SUM(total),0) FROM dbo.v_ventas_netas "
                             "WHERE fecha>=? AND fecha<?", ahora.date(), ahora).fetchval()
        productos = db.registros(cur, """
            SELECT nombre producto,codigo_barras codigo,unidad_medida unidad,stock cantidad
            FROM dbo.producto WHERE activo=1 AND eliminado=0 AND id_estatus=1 ORDER BY nombre,id_producto
        """)
    return Resumen(generado=ahora, dia=ahora.date(), ventas=ventas, productos=productos)


def intercambiar(cuenta):
    try:
        datos = resumen().model_dump(mode="json")
        recibido = servidor.solicitar(cuenta, "/sincronizar", datos, limite=32_000_000)
        return Red.model_validate(recibido)
    except ValidationError:
        raise HTTPException(502, "No se pudo validar el inventario de la red.") from None


def guardar(cur, red):
    cur.execute("DELETE dbo.red_sucursales")
    cur.execute("INSERT dbo.red_sucursales(actualizado,datos) VALUES (?,?)",
                get_cdmx_now_naive(), red.model_dump_json())


@router.get("")
def estado(user: Administrador):
    with db.sql_cursor() as cur:
        fila = cur.execute("SELECT actualizado,datos FROM dbo.red_sucursales").fetchone()
        if not fila:
            return {"activo": False}
        return {"activo": True, "actualizado": fila.actualizado, "red": Red.model_validate_json(fila.datos)}


@router.put("")
def conectar(datos: Conexion, user: Administrador):
    token = datos.token.get_secret_value()
    servidor.validar(datos.url, token)
    if len(token) < 32:
        raise HTTPException(422, "El token de la sucursal requiere al menos 32 caracteres.")
    cuenta = dict(url=datos.url, token=token)
    with _bloqueo:
        red = intercambiar(cuenta)
        with db.sql_cursor(commit=True) as cur:
            pasarelas.guardar_secreto(cur, _canal, json.dumps(cuenta))
            guardar(cur, red)
    return {"local": red.local}


@router.delete("")
def desconectar(user: Administrador):
    with _bloqueo, db.sql_cursor(commit=True) as cur:
        cur.execute("DELETE dbo.app_config WHERE clave=?", "cobros.acceso." + _canal)
        cur.execute("DELETE dbo.red_sucursales")
    return {"activo": False}


def sincronizar():
    with _bloqueo:
        with db.sql_cursor() as cur:
            if not cur.execute("SELECT 1 FROM dbo.red_sucursales").fetchval():
                return False
            cuenta = json.loads(pasarelas.acceso(cur, _canal))
        red = intercambiar(cuenta)
        with db.sql_cursor(commit=True) as cur:
            guardar(cur, red)
        return True


@router.post("")
def actualizar(user: Administrador):
    if not sincronizar():
        raise HTTPException(409, "Conecta la sucursal antes de sincronizar.")
    return {"activo": True}
