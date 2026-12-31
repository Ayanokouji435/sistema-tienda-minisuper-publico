"""Bloqueo independiente por sesión y perfiles de permisos gestionados por el dueño."""

import json

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .. import credenciales, db, permisos
from ..auth import Administrador, JWT_EXPIRE_MINUTES, SesionBloqueada, UsuarioActual
from ..autorizaciones import confirmar_cuenta, preparar_pin
from .auth_router import logout

router = APIRouter(prefix="/api/acceso", tags=["acceso"])


class Datos(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pin(Datos):
    pin: SecretStr = Field(max_length=10, exclude=True)


class Configurar(Pin):
    password: SecretStr = Field(max_length=128, exclude=True)
    quitar: bool = False


@router.post("/pin")
def configurar_acceso(datos: Configurar, user: UsuarioActual):
    confirmar_cuenta(user, datos.password, "pin_personal")
    valor = preparar_pin(datos.pin.get_secret_value(), datos.quitar)
    empleado = user["id_empleado"]
    with db.sql_cursor(commit=True) as cur:
        cur.execute("DELETE FROM dbo.pin_acceso WITH (HOLDLOCK) WHERE id_empleado=?", empleado)
        if valor:
            cur.execute("INSERT dbo.pin_acceso(id_empleado,hash_pin) VALUES (?,?)", empleado, valor)
    return {"activo": bool(valor)}


@router.post("/bloquear")
def bloquear(request: Request, response: Response, user: UsuarioActual):
    empleado = user["id_empleado"]
    with db.sql_cursor(commit=True) as cur:
        cur.execute("DELETE dbo.sesion_bloqueada WHERE caduca<SYSUTCDATETIME()")
        cur.execute(
            "IF NOT EXISTS (SELECT 1 FROM dbo.sesion_bloqueada WITH (UPDLOCK,HOLDLOCK) WHERE huella=?) "
            "INSERT dbo.sesion_bloqueada(huella,id_empleado,caduca) VALUES (?,?,DATEADD(minute,?,SYSUTCDATETIME()))",
            request.state.huella, request.state.huella, empleado, JWT_EXPIRE_MINUTES + 1,
        )
        activo = cur.execute("SELECT 1 FROM dbo.pin_acceso WHERE id_empleado=?", empleado).fetchval()
    if not activo:
        logout(request, response)
    return {"pin": bool(activo)}


@router.post("/desbloquear")
def desbloquear(datos: Pin, request: Request, user: SesionBloqueada):
    clave = request.state.huella
    with db.sql_cursor(commit=True) as cur:
        fila = cur.execute(
            "SELECT b.fallos,p.hash_pin FROM dbo.sesion_bloqueada b WITH (UPDLOCK,HOLDLOCK) "
            "JOIN dbo.pin_acceso p ON p.id_empleado=b.id_empleado WHERE b.huella=? AND b.id_empleado=?",
            clave, user["id_empleado"],
        ).fetchone()
        if not fila or fila.fallos >= 5:
            raise HTTPException(429, "Inicia sesión con tu contraseña.")
        correcto = credenciales.verify_password(datos.pin.get_secret_value(), fila.hash_pin)
        if correcto:
            cur.execute("DELETE dbo.sesion_bloqueada WHERE huella=?", clave)
        else:
            cur.execute("UPDATE dbo.sesion_bloqueada SET fallos=fallos+1 WHERE huella=?", clave)
    if not correcto:
        raise HTTPException(403, "PIN incorrecto. Tras cinco intentos se requiere la contraseña.")
    return user


class Perfil(Datos):
    nombre: str = Field(min_length=1, max_length=60)
    acciones: set[str]
    id_perfil: int | None = Field(default=None, gt=0, le=2147483647)


class Asignacion(Datos):
    empleado: int = Field(gt=0, le=2147483647)
    perfil: int = Field(gt=0, le=2147483647)


@router.get("/perfiles")
def consultar_perfiles(user: Administrador):
    with db.sql_cursor() as cur:
        perfiles = db.registros(cur, "SELECT id_perfil,nombre,permisos FROM dbo.perfil_acceso ORDER BY nombre")
        for fila in perfiles:
            fila["acciones"] = json.loads(fila.pop("permisos"))
        empleados = db.registros(cur, """
            SELECT e.id_empleado,e.nombre,e.usuario,e.rol,p.id_perfil FROM dbo.empleado e
            LEFT JOIN dbo.perfil_empleado p ON p.id_empleado=e.id_empleado
            WHERE e.id_estatus=1 AND ISNULL(e.eliminado,0)=0 AND e.rol<>'DUENO' ORDER BY e.nombre
        """)
    return dict(perfiles=perfiles, empleados=empleados, campos=permisos.CAMPOS)


def _aplicar(cur, perfil, acciones, empleado=None):
    columnas = ",".join(f"{campo}=?" for campo in permisos.CAMPOS)
    cur.execute(
        f"UPDATE e SET {columnas},password_actualizada_en=SYSUTCDATETIME(),actualizado_en=SYSDATETIME() "
        "FROM dbo.empleado e JOIN dbo.perfil_empleado p ON p.id_empleado=e.id_empleado "
        "WHERE p.id_perfil=? AND e.rol<>'DUENO' AND (?=0 OR e.id_empleado=?)",
        *(int(campo in acciones) for campo in permisos.CAMPOS), perfil, empleado or 0, empleado or 0,
    )


@router.post("/perfiles")
def guardar_perfil(datos: Perfil, user: Administrador):
    nombre = datos.nombre.strip()
    if not nombre or nombre.upper() in ("DUENO", "DUEÑO") or datos.acciones - set(permisos.CAMPOS):
        raise HTTPException(422, "Revisa el nombre y los permisos seleccionados.")
    with db.sql_cursor(commit=True) as cur:
        perfil = datos.id_perfil
        if cur.execute("SELECT id_perfil FROM dbo.perfil_acceso WITH (UPDLOCK,HOLDLOCK) WHERE nombre=? "
                       "AND id_perfil<>?", nombre, perfil or 0).fetchval():
            raise HTTPException(409, "Ya existe un perfil con este nombre.")
        valores = json.dumps(sorted(datos.acciones))
        if perfil:
            cur.execute("UPDATE dbo.perfil_acceso SET nombre=?,permisos=? WHERE id_perfil=?", nombre, valores, perfil)
            if cur.rowcount != 1:
                raise HTTPException(404, "Perfil no encontrado.")
            _aplicar(cur, perfil, datos.acciones)
        else:
            perfil = cur.execute("INSERT dbo.perfil_acceso(nombre,permisos) OUTPUT inserted.id_perfil VALUES (?,?)",
                                 nombre, valores).fetchval()
    return {"id_perfil": perfil}


@router.post("/asignar")
def asignar_perfil(datos: Asignacion, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        valores = cur.execute("SELECT permisos FROM dbo.perfil_acceso WITH (UPDLOCK,HOLDLOCK) WHERE id_perfil=?",
                              datos.perfil).fetchval()
        cuenta = permisos.cuenta(datos.empleado, cur=cur)
        if not valores or not cuenta or not permisos.puede_administrar(user, cuenta):
            raise HTTPException(409, "Elige un empleado activo y un perfil válido.")
        cur.execute("DELETE dbo.perfil_empleado WHERE id_empleado=?", datos.empleado)
        cur.execute("INSERT dbo.perfil_empleado(id_empleado,id_perfil) VALUES (?,?)", datos.empleado, datos.perfil)
        _aplicar(cur, datos.perfil, json.loads(valores), datos.empleado)
    return {"ok": True}
