"""Crédito comercial, gastos y conciliación manual de ingresos del negocio."""

from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from openpyxl import Workbook
from pydantic import BaseModel, ConfigDict, Field

from .. import db, excel, turnos, sql_comun
from ..auth import Administrador
from ..branding import leer_marca
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe
from .filtros import validar_limites

router = APIRouter(prefix="/api/finanzas", tags=["finanzas"])
Dinero = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Folio = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{2,63}$")]


class Datos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Linea(Datos):
    cliente: int = Field(gt=0)
    limite: Dinero
    anterior: Dinero


class Monedero(Datos):
    cliente: int = Field(gt=0)
    porcentaje: Decimal = Field(ge=0, le=100, decimal_places=2)
    anterior: Decimal = Field(ge=0, le=100, decimal_places=2)


class Movimiento(Datos):
    operacion: UUID
    tipo: Literal["ABONO", "PROVEEDOR", "GASTO"]
    documento: int | None = Field(default=None, gt=0)
    importe: Dinero = Field(gt=0)
    concepto: str = Field(min_length=3, max_length=120)
    turno: int | None = Field(default=None, gt=0)
    referencia: Folio | None = None


class Conciliacion(Datos):
    venta: int = Field(gt=0)
    deposito: Dinero = Field(gt=0)
    comision: Dinero
    referencia: Folio


def _guardar_condicion(datos: Linea | Monedero, user: dict, valor: Decimal):
    # Tabla y columna determinadas por los modelos internos de las dos rutas.
    if isinstance(datos, Linea):
        tabla, campo = "linea_credito", "limite"
        invalido = "Selecciona un cliente activo con nombre propio."
        conflicto = "El límite cambió. Actualiza los datos antes de continuar."
        consultar = "SELECT limite FROM dbo.linea_credito WHERE id_cliente=?"
    else:
        tabla, campo = "monedero", "porcentaje"
        invalido = "Selecciona un cliente registrado."
        conflicto = "El porcentaje cambió. Consulta el monedero actualizado."
        consultar = sql_comun.PORCENTAJE_MONEDERO

    with db.sql_cursor(commit=True) as cur:
        if not cur.execute(sql_comun.VALIDAR_CLIENTE, datos.cliente).fetchval():
            raise HTTPException(422, invalido)
        previo = cur.execute(consultar, datos.cliente).fetchval()
        if (previo or 0) != datos.anterior:
            raise HTTPException(409, conflicto)
        if previo is None:
            sql = f"INSERT dbo.{tabla}({campo},actualizado,id_empleado,id_cliente) VALUES (?,?,?,?)"
        else:
            sql = f"UPDATE dbo.{tabla} SET {campo}=?,actualizado=?,id_empleado=? WHERE id_cliente=?"
        cur.execute(sql, (valor, get_cdmx_now_naive(), user["id_empleado"], datos.cliente))
    return {"ok": True}


@router.post("/limite")
def autorizar(datos: Linea, user: Administrador):
    return _guardar_condicion(datos, user, datos.limite)


@router.post("/monedero")
def monedero(datos: Monedero, user: Administrador):
    return _guardar_condicion(datos, user, datos.porcentaje)


@router.post("/movimientos")
def registrar(datos: Movimiento, user: Administrador):
    if bool(datos.turno) == bool(datos.referencia):
        raise HTTPException(422, "Indica un turno para efectivo o una referencia bancaria.")
    if bool(datos.documento) != (datos.tipo != "GASTO"):
        raise HTTPException(422, "Revisa la venta o la compra a la que se aplica el pago.")
    venta = datos.documento if datos.tipo == "ABONO" else None
    compra = datos.documento if datos.tipo == "PROVEEDOR" else None
    operacion = str(datos.operacion)
    referencia = datos.referencia.upper() if datos.referencia else None
    empleado = user["id_empleado"]
    valores = (datos.tipo, datos.importe, venta, compra, datos.turno, datos.concepto, referencia, empleado)
    with db.sql_cursor(commit=True) as cur:
        if datos.turno:
            turnos.bloquear_abierto(cur, datos.turno, user, permitir_dueno=True)
        previo = cur.execute(
            "SELECT tipo,importe,id_venta,id_compra,id_turno,concepto,referencia,id_empleado "
            "FROM dbo.mov_financiero WITH (UPDLOCK,HOLDLOCK) WHERE operacion=?", operacion,
        ).fetchone()
        if previo:
            if tuple(previo) != valores:
                raise HTTPException(409, "Esta operación ya se registró con otros datos.")
            return {"ok": True}
        if referencia and cur.execute(
            "SELECT 1 FROM dbo.mov_financiero WITH (UPDLOCK,HOLDLOCK) WHERE referencia=?", referencia,
        ).fetchval():
            raise HTTPException(409, "La referencia bancaria ya está registrada.")
        if venta or compra:
            tabla, clave, vista = ("venta", "id_venta", "v_saldo_cliente") if venta else (
                "compra", "id_compra", "v_saldo_proveedor",
            )
            cur.execute(f"SELECT 1 FROM dbo.{tabla} WITH (UPDLOCK,HOLDLOCK) WHERE {clave}=?", datos.documento).fetchone()
            saldo = cur.execute(f"SELECT saldo FROM dbo.{vista} WHERE {clave}=?", datos.documento).fetchval()
            if not saldo or datos.importe > saldo:
                raise HTTPException(409, "El pago supera el saldo pendiente. Actualiza las cuentas.")
        fecha = get_cdmx_now_naive()
        if datos.turno:
            tipo = {"ABONO": "ENTRADA", "PROVEEDOR": "RETIRO", "GASTO": "GASTO"}[datos.tipo]
            if tipo != "ENTRADA" and datos.importe > turnos.saldo(cur, datos.turno):
                raise HTTPException(409, "El turno no tiene efectivo suficiente.")
            motivo = f"{datos.tipo} #{datos.documento} · {datos.concepto}" if datos.documento else datos.concepto
            cur.execute(
                sql_comun.INSERTAR_MOVIMIENTO_CAJA, datos.turno, fecha, empleado, tipo, datos.importe, motivo, operacion,
            )
        cur.execute(
            "INSERT dbo.mov_financiero(operacion,fecha,tipo,importe,id_venta,id_compra,id_turno,concepto,"
            "referencia,id_empleado) VALUES (?,?,?,?,?,?,?,?,?,?)", operacion, fecha, *valores,
        )
    return {"ok": True}


@router.post("/conciliar")
def conciliar(datos: Conciliacion, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        importe = cur.execute(
            "SELECT v.total-v.efectivo_mixto FROM dbo.venta v WITH (UPDLOCK,HOLDLOCK) "
            "JOIN dbo.cobro_electronico c ON v.id_venta=c.id_venta "
            "WHERE v.id_venta=? AND NOT EXISTS (SELECT 1 FROM dbo.conciliacion WHERE id_venta=v.id_venta)",
            datos.venta,
        ).fetchval()
        if importe is None:
            raise HTTPException(409, "El cobro ya se concilió o no existe.")
        if importe != datos.comision + datos.deposito:
            raise HTTPException(422, "El depósito y la comisión deben sumar el importe electrónico original.")
        cur.execute(
            "INSERT dbo.conciliacion(id_venta,fecha,id_empleado,referencia,deposito,comision) VALUES (?,?,?,?,?,?)",
            datos.venta, get_cdmx_now_naive(), user["id_empleado"], datos.referencia.upper(), datos.deposito, datos.comision,
        )
    return {"ok": True}


@router.get("")
def consultar(user: Administrador, desde: date, hasta: date):
    validar_limites(desde, hasta)
    if (hasta - desde).days > 365:
        raise HTTPException(422, "Selecciona un período de hasta 366 días.")
    fechas = (desde, hasta + timedelta(days=1))
    with db.sql_cursor() as cur:
        clientes = db.registros(cur, """
            SELECT c.id_cliente id,c.nombre,ISNULL(l.limite,0) limite,ISNULL(s.saldo,0) saldo,
                   ISNULL(m.porcentaje,0) porcentaje,ISNULL(m.saldo,0) puntos
            FROM dbo.cliente c LEFT JOIN dbo.linea_credito l ON c.id_cliente=l.id_cliente
            LEFT JOIN dbo.v_monedero m ON c.id_cliente=m.id_cliente
            OUTER APPLY (SELECT SUM(saldo) saldo FROM dbo.v_saldo_cliente WHERE id_cliente=c.id_cliente) s
            WHERE c.id_estatus=1 AND ISNULL(c.eliminado,0)=0 AND c.nombre NOT IN ('Público general','Publico general')
            ORDER BY c.nombre,c.id_cliente""")
        puntos = db.registros(cur, """
            SELECT m.fecha,c.nombre,m.id_venta,m.id_devolucion,m.ganados,m.usados,m.porcentaje
            FROM dbo.puntos m JOIN dbo.cliente c ON m.id_cliente=c.id_cliente
            WHERE m.fecha>=? AND m.fecha<? ORDER BY m.id_movimiento DESC""", *fechas)
        cuentas = db.registros(cur, """
            SELECT 'ABONO' tipo,v.id_venta documento,c.nombre,v.fecha,v.total,v.saldo
            FROM dbo.v_saldo_cliente v JOIN dbo.cliente c ON c.id_cliente=v.id_cliente WHERE v.saldo>0
            UNION ALL
            SELECT 'PROVEEDOR',v.id_compra,p.nombre,v.fecha,v.total,v.saldo
            FROM dbo.v_saldo_proveedor v JOIN dbo.proveedor p ON p.id_proveedor=v.id_proveedor WHERE v.saldo>0
            ORDER BY fecha,documento""")
        cobros = db.registros(cur, """
            SELECT v.id_venta venta,v.fecha,c.canal,c.referencia folio,v.total-v.efectivo_mixto importe,
                   b.referencia,b.deposito,b.comision,b.fecha conciliado
            FROM dbo.cobro_electronico c JOIN dbo.venta v ON v.id_venta=c.id_venta
            LEFT JOIN dbo.conciliacion b ON v.id_venta=b.id_venta
            WHERE (v.fecha>=? AND v.fecha<?) OR (b.fecha>=? AND b.fecha<?)
            ORDER BY v.fecha DESC,v.id_venta DESC""", *fechas, *fechas)
        movimientos = db.registros(cur, """
            SELECT m.fecha,m.tipo,m.importe,COALESCE(m.id_venta,m.id_compra) documento,m.concepto,
                   m.id_turno turno,m.referencia,e.nombre empleado
            FROM dbo.mov_financiero m JOIN dbo.empleado e ON m.id_empleado=e.id_empleado
            WHERE m.fecha>=? AND m.fecha<?
            UNION ALL
            SELECT m.fecha,m.tipo,m.importe,NULL,m.motivo,m.id_turno,NULL,e.nombre
            FROM dbo.movimiento_caja m JOIN dbo.empleado e ON m.id_empleado=e.id_empleado
            WHERE m.fecha>=? AND m.fecha<? AND m.tipo='GASTO'
              AND NOT EXISTS (SELECT 1 FROM dbo.mov_financiero f WHERE f.operacion=m.operacion)
            ORDER BY fecha DESC""", *fechas, *fechas)
        resumen = db.registros(cur, """
            DECLARE @inicio DATE=?, @fin DATE=?;
            SELECT
              (SELECT ISNULL(SUM(total),0) FROM dbo.v_ventas_netas WHERE fecha>=@inicio AND fecha<@fin) ventas,
              costos.costo, costos.estimadas,
              (SELECT ISNULL(SUM(s.comision),0) FROM dbo.servicio_caja s
               JOIN dbo.movimiento_caja m ON m.operacion=s.operacion
               WHERE s.estado='APROBADO' AND m.fecha>=@inicio AND m.fecha<@fin) comisiones_recargas,
              (SELECT ISNULL(SUM(costo_perdida),0) FROM dbo.inventario_ajuste WHERE fecha>=@inicio AND fecha<@fin) mermas,
              (SELECT ISNULL(SUM(comision),0) FROM dbo.conciliacion WHERE fecha>=@inicio AND fecha<@fin) comisiones,
              (SELECT ISNULL(SUM(total),0) FROM dbo.v_caja_neta WHERE fecha>=@inicio AND fecha<@fin) cobrado,
              (SELECT ISNULL(SUM(c.total),0) FROM dbo.compra c JOIN dbo.condicion_compra k ON c.id_compra=k.id_compra
               WHERE k.a_credito=0 AND c.fecha>=@inicio AND c.fecha<@fin) compras_contado,
              (SELECT COUNT(*) FROM dbo.compra c WHERE c.fecha>=@inicio AND c.fecha<@fin
               AND NOT EXISTS(SELECT 1 FROM dbo.condicion_compra k WHERE k.id_compra=c.id_compra)) compras_sin_datos
            FROM (SELECT ISNULL(SUM(costo),0) costo,ISNULL(SUM(estimadas),0) estimadas
                  FROM dbo.costos_periodo(@inicio,@fin)) costos
            """, *fechas)[0]
    for tipo, campo in (("GASTO", "gastos"), ("ABONO", "abonos"), ("PROVEEDOR", "pagos_proveedor")):
        resumen[campo] = sum(m["importe"] for m in movimientos if m["tipo"] == tipo)
    r = resumen
    r["utilidad"] = r["ventas"] - r["costo"] - r["gastos"] - r["mermas"] - r["comisiones"] + r["comisiones_recargas"]
    r["flujo"] = r["cobrado"] + r["abonos"] - r["compras_contado"] - r["pagos_proveedor"] - r["gastos"] - r["comisiones"] + r["comisiones_recargas"]
    return json_safe(dict(clientes=clientes, cuentas=cuentas, cobros=cobros, movimientos=movimientos, puntos=puntos, resumen=r))


@router.get("/excel")
def descargar(user: Administrador, desde: date, hasta: date):
    datos = consultar(user, desde, hasta)
    marca = leer_marca().titulo
    periodo = f"{desde:%d/%m/%Y} a {hasta:%d/%m/%Y}"
    libro = Workbook()
    libro.properties.creator = marca
    ws = libro.active
    ws.title = "Resultados"
    excel.preparar_hoja(ws, marca, periodo)
    r = datos["resumen"]
    filas = [
        ("Ventas netas", r["ventas"]), ("Costo de ventas", -r["costo"]), ("Mermas", -r["mermas"]),
        ("Gastos", -r["gastos"]), ("Comisiones", -r["comisiones"]),
        ("Utilidad estimada antes de impuestos", r["utilidad"]),
        ("Ventas cobradas netas", r["cobrado"]), ("Abonos recibidos", r["abonos"]),
        ("Compras al contado", -r["compras_contado"]), ("Pagos a proveedores", -r["pagos_proveedor"]),
        ("Gastos y comisiones", -r["gastos"] - r["comisiones"]), ("Flujo operativo", r["flujo"]),
    ]
    excel.escribir_detalle(ws, 0, ["concepto", "importe"], filas, False)
    ws.column_dimensions["A"].width = 48
    ws["A14"] = "Comisiones de recargas incluidas en utilidad y flujo"
    ws["B14"] = r["comisiones_recargas"]
    ws["A15"] = periodo
    ws["A16"] = "Partidas con costo estimado o sin costo"
    ws["B16"] = r["estimadas"]
    ws["A17"] = "Compras excluidas por falta de datos de pago"
    ws["B17"] = r["compras_sin_datos"]
    for i, (clave, titulo) in enumerate([
        ("movimientos", "Movimientos"), ("cobros", "Conciliación"),
        ("cuentas", "Saldos actuales"), ("clientes", "Límites vigentes"),
        ("puntos", "Monedero"),
    ], 1):
        hoja = libro.create_sheet(titulo)
        excel.preparar_hoja(hoja, marca, periodo if clave not in ("cuentas", "clientes") else "Al momento de exportar")
        registros = datos[clave]
        campos = list(registros[0]) if registros else []
        excel.escribir_detalle(hoja, i, campos, [list(fila.values()) for fila in registros], False)
    salida = BytesIO()
    libro.save(salida)
    return Response(salida.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Cache-Control": "no-store"})
