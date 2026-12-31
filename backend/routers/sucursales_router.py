"""Control centralizado de existencias por sucursal. La caja opera sobre la matriz."""

import os
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from desktop import tiendas
from scripts.crear_dueno import Cuenta

from .. import db, lotes, sql_comun
from ..auth import Administrador
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe

router = APIRouter(prefix="/api/sucursales", tags=["sucursales"])


class Sucursal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nombre: str = Field(min_length=2, max_length=80)


class Tienda(Sucursal):
    nombre: str = Field(min_length=2, max_length=70)
    titular: str = Field(min_length=1, max_length=120)
    usuario: str = Field(min_length=3, max_length=80)
    password: SecretStr = Field(exclude=True)
    confirmar: SecretStr = Field(exclude=True)


@router.get("/locales")
def directorio(request: Request, user: Administrador):
    return {"habilitado": getattr(request.app.state, "escritorio", False),
            "principal": not os.getenv("MINISUPER_SEDE"),
            "tiendas": [dict(clave=str(f[0]), nombre=f[1]) for f in db.fetchall(
                "SELECT clave,nombre FROM dbo.tienda_local ORDER BY nombre")[1]]}


@router.post("/locales")
def tienda_independiente(datos: Tienda, user: Administrador):
    from ..autorizaciones import confirmar_dueno

    if os.getenv("MINISUPER_SEDE"):
        raise HTTPException(403, "Crea tiendas independientes desde la instalación principal.")
    confirmar_dueno(user, datos.confirmar, "crear_tienda")
    cuenta = Cuenta(datos.usuario, datos.titular, datos.password.get_secret_value(), "DUENO")
    try:
        cuenta.validar(titular=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    clave = uuid4()
    with db.sql_cursor(commit=True) as cur:
        if cur.execute("SELECT 1 FROM dbo.tienda_local WITH (UPDLOCK,HOLDLOCK) WHERE nombre=?", datos.nombre).fetchval():
            raise HTTPException(409, "Ya existe una tienda con ese nombre.")
        cur.execute("INSERT dbo.tienda_local(clave,nombre) VALUES (?,?)", str(clave), datos.nombre)
        try:
            tiendas.preparar(clave, cuenta)
        except (Exception, SystemExit) as exc:
            raise HTTPException(500, "No se pudo preparar la tienda. Revisa el almacenamiento de SQL Server.") from exc
    return {"clave": str(clave)}


@router.post("/abrir")
def otra_caja(request: Request, user: Administrador, clave: UUID | None = None):
    if not getattr(request.app.state, "escritorio", False):
        raise HTTPException(409, "La apertura de cajas requiere la aplicación de escritorio.")
    if clave and not db.fetchone("SELECT 1 FROM dbo.tienda_local WHERE clave=?", (str(clave),)):
        raise HTTPException(404, "Sucursal no registrada.")
    actual = os.getenv("MINISUPER_SEDE")
    tiendas.abrir(clave or (UUID(actual) if actual else None))
    return {"ok": True}


class Traspaso(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operacion: UUID
    origen: int = Field(gt=0)
    destino: int = Field(gt=0)
    producto: int = Field(gt=0)
    lote: int | None = Field(default=None, gt=0)
    cantidad: int = Field(strict=True, gt=0, le=2147483647)
    motivo: str = Field(min_length=3, max_length=120)


@router.post("")
def crear(datos: Sucursal, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        if cur.execute("SELECT 1 FROM dbo.sucursal WITH (UPDLOCK,HOLDLOCK) WHERE nombre=?", datos.nombre).fetchval():
            raise HTTPException(409, "Ya existe una sucursal con ese nombre.")
        return {"id": cur.execute(
            "INSERT dbo.sucursal(nombre,id_empleado) OUTPUT INSERTED.id_sucursal VALUES (?,?)",
            datos.nombre, user["id_empleado"],
        ).fetchval()}


@router.get("")
def consultar(user: Administrador):
    with db.sql_cursor() as cur:
        sedes = db.registros(cur, "SELECT id_sucursal id,nombre FROM dbo.sucursal ORDER BY id_sucursal")
        existencias = db.registros(cur, """
            WITH saldos AS (
                SELECT 1 sede,p.id_producto,NULL lote,p.stock-ISNULL(SUM(l.saldo),0) cantidad
                FROM dbo.producto p LEFT JOIN dbo.lote_producto l ON l.id_producto=p.id_producto
                GROUP BY p.id_producto,p.stock
                UNION ALL SELECT 1,id_producto,id_lote,saldo FROM dbo.lote_producto
                UNION ALL SELECT id_sucursal,id_producto,NULLIF(lote,0),cantidad FROM dbo.existencia_sucursal
            )
            SELECT s.sede,s.id_producto,p.nombre producto,p.codigo_barras,p.unidad_medida,
                   s.lote,l.codigo,l.caducidad,s.cantidad
            FROM saldos s JOIN dbo.producto p ON s.id_producto=p.id_producto
            LEFT JOIN dbo.lote_producto l ON l.id_lote=s.lote
            WHERE s.cantidad>0 ORDER BY p.nombre,l.caducidad,s.sede""")
        movimientos = db.registros(cur, """
            SELECT TOP 500 t.id_traspaso folio,t.fecha,o.nombre origen,d.nombre destino,p.nombre producto,
                   l.codigo lote,t.cantidad,p.unidad_medida,t.motivo,e.nombre empleado
            FROM dbo.traspaso t JOIN dbo.sucursal o ON t.origen=o.id_sucursal
            JOIN dbo.sucursal d ON t.destino=d.id_sucursal JOIN dbo.producto p ON t.id_producto=p.id_producto
            LEFT JOIN dbo.lote_producto l ON l.id_lote=t.id_lote JOIN dbo.empleado e ON t.id_empleado=e.id_empleado
            ORDER BY t.id_traspaso DESC""")
    return json_safe(dict(sedes=sedes, existencias=existencias, movimientos=movimientos))


@router.post("/traspasos")
def transferir(datos: Traspaso, user: Administrador):
    origen, destino, producto, lote, cantidad = datos.origen, datos.destino, datos.producto, datos.lote, datos.cantidad
    empleado = user["id_empleado"]
    if origen == destino:
        raise HTTPException(422, "Selecciona dos sucursales distintas.")
    valores = (origen, destino, producto, lote, cantidad, datos.motivo, empleado)
    fecha = get_cdmx_now_naive()
    with db.sql_cursor(commit=True) as cur:
        stock = cur.execute(
            "SELECT stock FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) WHERE id_producto=? "
            "AND activo=1 AND ISNULL(eliminado,0)=0 AND id_estatus=1", producto,
        ).fetchval()
        previo = cur.execute(
            "SELECT id_traspaso,origen,destino,id_producto,id_lote,cantidad,motivo,id_empleado "
            "FROM dbo.traspaso WITH (UPDLOCK,HOLDLOCK) WHERE operacion=?", str(datos.operacion),
        ).fetchone()
        if previo:
            if tuple(previo)[1:] != valores:
                raise HTTPException(409, "El folio de operación ya corresponde a otro traspaso.")
            return {"folio": previo[0]}
        if stock is None or cur.execute(
            "SELECT COUNT(*) FROM dbo.sucursal WHERE id_sucursal IN (?,?)", origen, destino,
        ).fetchval() != 2:
            raise HTTPException(409, "Revisa el producto y las sucursales.")
        if lote:
            registro = cur.execute(
                "SELECT saldo,caducidad FROM dbo.lote_producto WHERE id_lote=? AND id_producto=?", lote, producto,
            ).fetchone()
            if not registro:
                raise HTTPException(409, "El lote no corresponde al producto.")
            if registro.caducidad < fecha.date() and destino != 1:
                raise HTTPException(409, "Solo puedes devolver un lote vencido a Matriz para registrar la merma.")
        if origen == 1:
            disponible = registro.saldo if lote else stock - cur.execute(
                sql_comun.SALDO_LOTES, producto,
            ).fetchval()
        else:
            disponible = cur.execute(
                "SELECT cantidad FROM dbo.existencia_sucursal WHERE id_sucursal=? AND id_producto=? AND lote=?",
                origen, producto, lote or 0,
            ).fetchval()
        if not disponible or cantidad > disponible:
            raise HTTPException(409, "El saldo de origen ya no alcanza para ese traspaso.")
        if origen == 1 and cantidad > lotes.disponible(cur, producto, stock):
            raise HTTPException(409, "Revisa los cobros pendientes antes de trasladar unidades reservadas.")
        if destino == 1:
            actual = stock
        else:
            actual = cur.execute(
                "SELECT ISNULL(SUM(CONVERT(BIGINT,cantidad)),0) FROM dbo.existencia_sucursal "
                "WHERE id_sucursal=? AND id_producto=?", destino, producto,
            ).fetchval()
        if actual + cantidad > 2147483647:
            raise HTTPException(422, "El saldo de destino superaría el límite de existencias.")
        folio = cur.execute(
            "INSERT dbo.traspaso(operacion,fecha,origen,destino,id_producto,id_lote,cantidad,motivo,id_empleado) "
            "OUTPUT INSERTED.id_traspaso VALUES (?,?,?,?,?,?,?,?,?)", str(datos.operacion), fecha, *valores,
        ).fetchval()
        for sede, delta in ((origen, -cantidad), (destino, cantidad)):
            if sede != 1:
                cur.execute(
                    "UPDATE dbo.existencia_sucursal SET cantidad=cantidad+? WHERE id_sucursal=? AND id_producto=? AND lote=?",
                    delta, sede, producto, lote or 0,
                )
                if not cur.rowcount:
                    cur.execute(
                        "INSERT dbo.existencia_sucursal(id_sucursal,id_producto,lote,cantidad) VALUES (?,?,?,?)",
                        sede, producto, lote or 0, delta,
                    )
                continue
            nota = f"Traspaso #{folio} · {origen} a {destino}"
            cur.execute("UPDATE dbo.producto SET stock=stock+?,actualizado_en=? WHERE id_producto=?", delta, fecha, producto)
            ajuste = cur.execute(
                sql_comun.INSERTAR_AJUSTE, fecha, producto, empleado,
                "ENTRADA" if delta>0 else "SALIDA", delta, nota, empleado,
            ).fetchval()
            if lote:
                lotes._mover(cur, lote, empleado, delta, "AJUSTE", ajuste)
            cur.execute(
                "INSERT dbo.movimiento_inventario(fecha,id_producto,tipo,cantidad,referencia_tipo,referencia_id,"
                "id_empleado,nota) VALUES (?,?,?,?,'AJUSTE',?,?,?)",
                fecha, producto, "E" if delta>0 else "S", cantidad, ajuste, empleado, nota,
            )
    return {"folio": folio}
