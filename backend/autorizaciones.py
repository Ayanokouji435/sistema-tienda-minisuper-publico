"""Autorización puntual de descuentos. Nunca se guarda el PIN en órdenes ni bitácoras."""

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import credenciales, db, seguridad
from .auth import Administrador
from .fechas import get_cdmx_now_naive
from .utils import json_safe

router = APIRouter(prefix="/api/autorizaciones", tags=["autorizaciones"])


class Descuento(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    usuario: str = Field(min_length=1, max_length=100)
    pin: SecretStr = Field(exclude=True)
    motivo: str = Field(min_length=3, max_length=160)


class Configurar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    empleado: int = Field(gt=0)
    password: SecretStr = Field(exclude=True)
    pin: SecretStr | None = Field(default=None, exclude=True)
    quitar: bool = Field(default=False, strict=True)


@router.get("")
def consultar(user: Administrador):
    columnas, filas = db.fetchall(
        "SELECT TOP 200 v.fecha,v.id_venta,f.nombre producto,a.catalogo,a.aplicado,"
        "c.nombre cajero,s.nombre autoriza,a.motivo FROM dbo.autorizacion_precio a "
        "JOIN dbo.venta v ON a.id_venta=v.id_venta JOIN dbo.empleado c ON v.id_empleado=c.id_empleado "
        "JOIN dbo.empleado s ON a.autorizado_por=s.id_empleado JOIN dbo.producto f ON f.id_producto=a.id_producto "
        "ORDER BY v.fecha DESC,v.id_venta DESC,a.id_producto"
    )
    _, empleados = db.fetchall(
        "SELECT e.id_empleado,e.usuario,e.nombre,p.actualizado FROM dbo.empleado e "
        "LEFT JOIN dbo.pin_supervision p ON p.id_empleado=e.id_empleado WHERE e.rol IN ('SUPERVISOR','DUENO') "
        "AND e.id_estatus=1 AND ISNULL(e.eliminado,0)=0 ORDER BY e.nombre,e.id_empleado"
    )
    return json_safe(dict(historial=db.filas_como_dict(columnas, filas),
                          empleados=[dict(id=i, usuario=u, nombre=n, actualizado=a) for i,u,n,a in empleados]))


def confirmar_dueno(user, password: SecretStr, accion: str):
    confirmar_cuenta(user, password, accion, dueno=True)


def confirmar_cuenta(user, password: SecretStr, accion: str, *, dueno=False):
    usuario = user["usuario"]
    clave = (usuario, "local", accion)
    if seguridad.bloqueo_restante(*clave):
        raise HTTPException(429, "Espera antes de volver a confirmar la contraseña.")
    acceso = credenciales.validar_login_bd(usuario, password.get_secret_value())
    if not acceso or acceso["id_empleado"] != user["id_empleado"] or (dueno and acceso["rol"] != "DUENO"):
        seguridad.registrar_fallo(*clave)
        seguridad.auditar(usuario, accion, False, "local", "Contraseña incorrecta")
        raise HTTPException(403, "Verifica la contraseña del dueño." if dueno else "Verifica tu contraseña.")
    seguridad.limpiar_fallos(*clave)


def preparar_pin(pin: str, quitar: bool):
    if quitar and pin:
        raise HTTPException(422, "Para desactivar el PIN deja el campo vacío.")
    if not quitar and (not re.fullmatch(r"[0-9]{6,10}", pin) or len(set(pin)) == 1):
        raise HTTPException(422, "Elige un PIN de 6 a 10 dígitos que no sean todos iguales.")
    return None if quitar else credenciales.hash_password(pin)


@router.post("/pin")
def configurar(datos: Configurar, user: Administrador):
    usuario = user["usuario"]
    confirmar_dueno(user, datos.password, "gestion_pin")
    pin = datos.pin.get_secret_value() if datos.pin else ""
    valor = preparar_pin(pin, datos.quitar)
    with db.sql_cursor(commit=True) as cur:
        if not cur.execute(
            "SELECT 1 FROM dbo.empleado WITH (UPDLOCK,HOLDLOCK) WHERE id_empleado=? "
            "AND rol IN ('DUENO','SUPERVISOR') AND id_estatus=1 AND ISNULL(eliminado,0)=0", datos.empleado,
        ).fetchval():
            raise HTTPException(409, "Elige un dueño o supervisor activo.")
        cur.execute("DELETE FROM dbo.pin_supervision WHERE id_empleado=?", datos.empleado)
        if valor:
            cur.execute("INSERT dbo.pin_supervision(id_empleado,hash_pin,actualizado) VALUES (?,?,?)",
                        datos.empleado, valor, get_cdmx_now_naive())
    accion = "Desactivado" if datos.quitar else "Configurado"
    seguridad.auditar(usuario, "gestion_pin", True, "local", f"{accion} para empleado #{datos.empleado}")
    return {"ok": True}


def autorizar(datos: Descuento, cajero: int):
    # Transacción independiente para conservar los fallos aun si se revierte la venta.
    with db.sql_cursor(commit=True) as cur:
        fila = cur.execute(
            "SELECT e.id_empleado,p.hash_pin,CASE WHEN p.bloqueo>SYSUTCDATETIME() THEN 1 ELSE 0 END bloqueado "
            "FROM dbo.empleado e JOIN dbo.pin_supervision p WITH (UPDLOCK,HOLDLOCK) ON p.id_empleado=e.id_empleado "
            "WHERE e.usuario=? AND e.id_estatus=1 AND ISNULL(e.eliminado,0)=0 AND e.rol IN ('SUPERVISOR','DUENO')",
            datos.usuario,
        ).fetchone()
        if fila and fila.bloqueado:
            raise HTTPException(429, "Autorizaciones bloqueadas temporalmente. Espera 15 minutos.")
        pin = datos.pin.get_secret_value()
        valido = bool(fila and re.fullmatch(r"[0-9]{6,10}", pin) and credenciales.verify_password(pin, fila.hash_pin))
        if valido:
            cur.execute("UPDATE dbo.pin_supervision SET fallos=0,bloqueo=NULL WHERE id_empleado=?", fila.id_empleado)
        elif fila:
            cur.execute(
                "UPDATE dbo.pin_supervision SET fallos=(fallos+1)%5,"
                "bloqueo=CASE WHEN fallos>=4 THEN DATEADD(minute,15,SYSUTCDATETIME()) END WHERE id_empleado=?",
                fila.id_empleado,
            )
    if not valido:
        seguridad.auditar(datos.usuario, "pin_descuento", False, "local", f"Solicitud de cajero #{cajero}")
        raise HTTPException(403, "El usuario o PIN de autorización no es válido.")
    return fila.id_empleado
