"""Pruebas de transacciones reales. El aislamiento evita guardar ventas en la tienda."""

import os
import unittest
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException, Response, UploadFile
from openpyxl import load_workbook
from pydantic import ValidationError

from backend import inventario, reportes
from backend import carritos, cobros, db, historial, ordenes, pasarelas, tickets, turnos as caja
from backend.fechas import get_cdmx_now_naive

with patch.dict(os.environ, {"JWT_SECRET": uuid4().hex}):
    from backend import autorizaciones, credenciales
    from backend.routers import turnos_router as turnos
    from backend.routers import devoluciones_router as devoluciones
    from backend.routers import abasto_router as abasto
    from backend.routers import importacion_router as carga
    from backend.routers import finanzas_router as fin
    from backend.routers import sucursales_router as sedes
    from backend.routers import catalogos_router as catalogos
    from backend.routers import cfdi_router as cfdi
    from backend.routers import config_router as configuracion
    from backend.routers import dashboard_router as panel
    from backend.routers import operaciones_router as operaciones
    from backend.routers import ventas_write_router as ventas


def xml_simulado():
    folio = uuid4()
    return f'''<c:Comprobante xmlns:c="http://www.sat.gob.mx/cfd/4" xmlns:t="http://www.sat.gob.mx/TimbreFiscalDigital"
    Version="4.0" TipoDeComprobante="I" Moneda="MXN" SubTotal="25.00" Total="25.00" Sello="simulado">
    <c:Emisor Rfc="AAA010101AAA" Nombre="Tienda de prueba"/>
    <c:Receptor Rfc="BBB020202BBB" Nombre="Cliente de prueba"/>
    <c:Conceptos><c:Concepto Cantidad="2" ClaveUnidad="H87" ValorUnitario="12.50" Importe="25.00"
        Descripcion="Prueba sin validez fiscal"/></c:Conceptos>
    <c:Complemento><t:TimbreFiscalDigital Version="1.1" UUID="{folio}" SelloCFD="simulado"
        SelloSAT="ejemplo" FechaTimbrado="2026-12-29T09:20:00"/></c:Complemento>
</c:Comprobante>'''.encode()


def xml_con_iva(iva="4.00", global_iva="4.00", base_global="25.00"):
    def traslado(base, importe):
        return (f'<c:Traslados><c:Traslado Base="{base}" Impuesto="002" TipoFactor="Tasa" '
                f'TasaOCuota="0.160000" Importe="{importe}"/></c:Traslados>')

    total = Decimal("25") + Decimal(iva)
    return xml_simulado().decode().replace(' Total="25.00"', f' Total="{total:.2f}"').replace(
        '/></c:Conceptos>', f'><c:Impuestos>{traslado("25.00", iva)}</c:Impuestos></c:Concepto></c:Conceptos>'
        f'<c:Impuestos TotalImpuestosTrasladados="{iva}">{traslado(base_global, global_iva)}</c:Impuestos>'
    ).encode()


class EntradaCajaTest(unittest.TestCase):
    def test_alta_y_catalogo_respetan_los_limites_de_producto(self):
        datos = dict(nombre="A" * 160, marca="B" * 80, codigo_barras="1" * 40,
                     precio_venta=10, stock=0)
        for modelo in (catalogos.ProductoPayload, ventas.ProductoRapidoRequest):
            modelo(**datos)
            for campo in ("nombre", "marca", "codigo_barras"):
                with self.subTest(modelo=modelo, campo=campo), self.assertRaises(ValidationError):
                    modelo(**{**datos, campo: datos[campo] + "X"})
            for stock in (True, -1, 1.5, 2147483648):
                with self.subTest(modelo=modelo, stock=stock), self.assertRaises(ValidationError):
                    modelo(**{**datos, "stock": stock})
        for campo, limite in (("ubicacion", 100), ("contenido_neto", 50)):
            with self.subTest(campo=campo), self.assertRaises(ValidationError):
                catalogos.ProductoPayload(**{campo: "X" * (limite + 1)})

    def test_identificador_invalido_no_llega_a_la_caja(self):
        for valor in (True, 0, -1, 2147483648, 10**22):
            for modelo, campos in ((ventas.DetalleVentaItem, {"precio": 5}),
                                   (ventas.DetalleCompraItem, {"costo": 3}),
                                   (carritos.Partida, {})):
                with self.subTest(modelo=modelo, valor=valor), self.assertRaises(ValidationError):
                    modelo(id_producto=valor, cantidad=1, **campos)

    def test_impuestos_conciliados_por_grupo_en_ventas_y_compras(self):
        from backend.routers import pedidos_router as pedidos

        for lector in (cfdi.leer_xml, pedidos.leer_partidas):
            self.assertEqual(lector(xml_con_iva())["total"], 29)
            for xml in (xml_con_iva("3.00", "3.00"), xml_con_iva(global_iva="3.00"),
                        xml_con_iva(base_global="24.99"), xml_con_iva().replace(b'Base="25.00"', b'', 1),
                        xml_con_iva().replace(b'TotalImpuestosTrasladados="4.00"', b'TotalImpuestosTrasladados="3.99"')):
                with self.subTest(lector=lector.__name__, xml=xml), self.assertRaises(HTTPException) as error:
                    lector(xml)
                self.assertEqual(error.exception.status_code, 422)

    def test_xml_fecha_y_base_iva_invalidas(self):
        from backend.routers import pedidos_router as pedidos

        for lector in (cfdi.leer_xml, pedidos.leer_partidas):
            for xml in (
                xml_con_iva("8.00", "8.00").replace(b'Base="25.00"', b'Base="50.00"'),
                xml_simulado().replace(b"2026-12-29", b"2026-02-30"),
                xml_simulado().replace(b"09:20:00", b"25:61:00"),
            ):
                with self.subTest(lector=lector.__name__, xml=xml):
                    with self.assertRaises(HTTPException) as error:
                        lector(xml)
                    self.assertEqual(error.exception.status_code, 422)

    def test_xml_exento_retenciones_y_unidades_de_compra(self):
        from backend.routers import pedidos_router as pedidos

        exento = xml_con_iva("0.00", "0.00").replace(
            b'TipoFactor="Tasa" TasaOCuota="0.160000" Importe="0.00"', b'TipoFactor="Exento"')
        self.assertEqual(cfdi.leer_xml(exento)["total"], 25)
        retencion = xml_simulado().replace(b' Total="25.00"', b' Total="22.50"').replace(
            b'/></c:Conceptos>', b""">
            <c:Impuestos><c:Retenciones><c:Retencion Base="25" Impuesto="001" TipoFactor="Tasa"
            TasaOCuota="0.100000" Importe="2.50"/></c:Retenciones></c:Impuestos></c:Concepto></c:Conceptos>
            <c:Impuestos TotalImpuestosRetenidos="2.50"><c:Retenciones>
            <c:Retencion Impuesto="001" Importe="2.50"/></c:Retenciones></c:Impuestos>""")
        self.assertEqual(cfdi.leer_xml(retencion)["total"], 22.50)
        with self.assertRaises(HTTPException):
            cfdi.leer_xml(retencion.replace(b'Base="25"', b'Base="15"'))
        peso = xml_simulado().replace(b'H87', b'KGM')
        p = pedidos.leer_partidas(peso)["partidas"][0]
        self.assertEqual((p["granel"], p["unidades"], p["precio"]), (True, 2000, 12.5))
        with self.assertRaises(HTTPException):
            pedidos.leer_partidas(peso.replace(b'Cantidad="2"', b'Cantidad="2.000001"'))

    def test_caja_rechaza_fracciones_de_centavo(self):
        for importe in ("1.005", "NaN", -1, True):
            with self.subTest(importe=importe), self.assertRaises(ValidationError):
                operaciones.CorteCreateRequest(total_fisico=importe)
            with self.subTest(importe=importe), self.assertRaises(ValidationError):
                ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=importe, detalle=[])

    def test_cfdi_rechaza_entradas_incompatibles(self):
        xml = xml_simulado()
        for otro in (
            b"", b"no es XML", b"<!DOCTYPE prueba>" + xml, b" " * 2_000_001,
            xml.replace(b"MXN", b"USD"), xml.replace(b'="I"', b'="E"'),
            xml.replace(b"25.00", b"NaN"), xml.replace(b"25.00", b"25.001"),
            xml.replace(b'Cantidad="2"', b'Cantidad="0"'),
            xml.replace(b'Importe="25.00"', b'Importe="24.99"'),
            xml.replace(b' Total="25.00"', b' Total="25.01"'),
            xml.replace(b"4.0", b"3.3"), xml.replace(b"UUID", b"Folio"),
            xml.replace(b"AAA010101AAA", b"XXX"), xml.replace(b'SelloCFD="simulado"', b'SelloCFD="otro"'),
            xml.replace(b"<c:Emisor ", b"<c:InformacionGlobal/><c:Emisor "),
            xml.replace(b"<c:Emisor ", b"<c:Emisor/><c:Emisor "),
        ):
            with self.subTest(muestra=otro[:30]), self.assertRaises(HTTPException) as error:
                cfdi.leer_xml(otro)
            self.assertIn(error.exception.status_code, (413, 422))

    def test_no_acepta_importes_negativos_fraccionarios_o_no_finitos(self):
        for valor in ["-0.01", "0.101", "NaN", "Infinity", True]:
            with self.subTest(valor=valor), self.assertRaises(ValidationError):
                turnos.Apertura(fondo=valor)
            with self.subTest(valor=valor), self.assertRaises(ValidationError):
                ventas.VentaCreateRequest(metodo_pago="TARJETA", efectivo_mixto=valor, detalle=[])

    def test_suspension_no_admite_datos_de_pago(self):
        with self.assertRaises(ValidationError):
            carritos.Borrador(id=uuid4(), revision=0, referencia_pago="ABC",
                              detalle=[dict(id_producto=1, cantidad=1)])


@unittest.skipUnless(db.DB_NAME.lower().endswith("_test"), "Requiere SQL Server de pruebas")
class CajaSQLTest(unittest.TestCase):
    def setUp(self):
        transaccion = db.sql_cursor()
        self.cur = cur = transaccion.__enter__()
        self.addCleanup(transaccion.__exit__, None, None, None)
        self.assertTrue(cur.execute("SELECT DB_NAME()").fetchval().lower().endswith("_test"))

        @contextmanager
        def cursor(**_):
            yield cur

        self.enterContext(patch.object(db, "sql_cursor", cursor))
        self.ref = uuid4().hex
        self.empleado = cur.execute(
            "SELECT TOP 1 id_empleado FROM dbo.empleado WHERE rol='DUENO'"
        ).fetchval()
        self.user = dict(id_empleado=self.empleado, rol="DUENO")
        self.ajeno = dict(id_empleado=self.empleado + 1, rol="CAJERO")
        categoria = cur.execute(
            "INSERT categoria(nombre) OUTPUT INSERTED.id_categoria VALUES (?)", self.ref,
        ).fetchval()
        self.producto = cur.execute(
            "INSERT producto(nombre, precio_venta, id_categoria, stock) "
            "OUTPUT INSERTED.id_producto VALUES (?, 12.50, ?, 5)", self.ref, categoria,
        ).fetchval()
        cur.execute(
            "UPDATE dbo.turno_caja SET cierre=SYSDATETIME(), esperado=0,contado=0,cerrado_por=? "
            "WHERE id_empleado=? AND cierre IS NULL", self.empleado, self.empleado,
        )
        self.turno = turnos.abrir(turnos.Apertura(fondo="100.29"), self.user)["id_turno"]
        self.detalle = [dict(id_producto=self.producto, cantidad=2, precio=12.5)]

    def stock(self):
        return self.cur.execute("SELECT stock FROM producto WHERE id_producto=?", self.producto).fetchval()

    def disponible(self):
        tabla = ventas.productos_para_carrito(self.user)
        return next(f[tabla["columns"].index("stock")] for f in tabla["rows"] if f[0] == self.producto)

    def test_catalogos_conservan_columnas_y_estados(self):
        from backend.catalogos import CATALOGOS
        from backend.roles import CAMPOS

        self.assertEqual(set(CATALOGOS), {
            "categorias", "productos", "clientes", "proveedores", "promociones", "empleados",
        })
        for entidad in CATALOGOS:
            activas = None
            for estado in ("activos", "inactivos"):
                with self.subTest(entidad=entidad, estado=estado):
                    tabla = catalogos.listar(entidad, self.user, inactivos=estado == "inactivos", completo=True)
                    columnas = tabla["columns"]
                    self.assertIn("id", columnas)
                    self.assertIn("nombre", columnas)
                    if estado == "activos":
                        activas = columnas
                    else:
                        self.assertEqual(columnas, activas)
                    if entidad == "empleados":
                        self.assertTrue(set(CAMPOS).issubset(columnas))
                    if entidad == "productos" and estado == "activos":
                        self.assertIn(self.producto, [r[columnas.index("id")] for r in tabla["rows"]])
                        self.assertIn("id_categoria", columnas)

    def test_diagnostico_y_generador_comparten_reportes_pendientes(self):
        from backend.routers import analisis_router as analisis
        from backend.routers import respaldos_router as respaldos

        self.cur.execute("UPDATE dbo.reporte_periodico SET activo=1, fin=NULL, inicio=NULL, pdf=NULL")
        pendientes = list(analisis.periodos_pendientes(self.cur))
        self.assertEqual({p[0] for p in pendientes}, {"DIARIO", "SEMANAL", "MENSUAL"})
        self.assertEqual(set(respaldos.diagnostico(self.user)["Reportes pendientes"].split(", ")),
                         {p[0] for p in pendientes})
        self.assertEqual(analisis.generar_pendientes(), [])
        self.assertFalse(list(analisis.periodos_pendientes(self.cur)))
        for frecuencia, inicio, fin in pendientes:
            fila = self.cur.execute("SELECT inicio,fin,pdf FROM dbo.reporte_periodico WHERE frecuencia=?",
                                    frecuencia).fetchone()
            self.assertEqual((fila.inicio, fila.fin), (inicio, fin))
            self.assertTrue(bytes(fila.pdf).startswith(b"%PDF-"))
        with patch.object(analisis.exportes, "_pdf_bytes") as generar:
            self.assertEqual(analisis.generar_pendientes(), [])
            generar.assert_not_called()

    def test_pedido_recepcion_parcial_y_xml_unico(self):
        from backend.routers import pedidos_router as pedidos

        proveedor = self.cur.execute(
            "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref,
        ).fetchval()
        def compra(n, **opciones):
            return ventas.crear_compra(ventas.CompraCreateRequest(
                id_proveedor=proveedor, detalle=[dict(id_producto=self.producto, cantidad=n, costo=12.50)],
                **opciones,
            ), self.user)

        pedido = compra(3, crear_pedido=uuid4())["id_pedido"]
        self.assertEqual(self.stock(), 5)
        xml = xml_simulado().replace(b'SubTotal="25.00"', b'SubTotal="26" Descuento="1"').replace(
            b'ValorUnitario="12.50" Importe="25.00"', b'ValorUnitario="13" Importe="26" Descuento="1"')
        datos = pedidos.leer_partidas(xml)
        self.assertEqual(datos["partidas"][0]["importe"], 25)
        recepcion = dict(pedido=pedido, revision=1)
        with self.assertRaisesRegex(HTTPException, "cantidades"):
            ventas.crear_compra(ventas.CompraCreateRequest(
                id_proveedor=proveedor, detalle=[dict(id_producto=self.producto, cantidad=1, costo=25)],
                factura_xml=datos["xml"],
            ), self.user)
        self.assertEqual(self.stock(), 5)
        compra(2, recepcion=recepcion, factura_xml=datos["xml"])
        self.assertEqual(self.stock(), 7)
        with self.assertRaises(HTTPException):
            compra(2, factura_xml=datos["xml"])
        with self.assertRaises(HTTPException):
            compra(1, recepcion=recepcion)
        parcial = next(f for f in pedidos.pedidos(self.user) if f["id_pedido"] == pedido)
        self.assertEqual(parcial["estado"], "PARCIAL")
        self.assertEqual(parcial["detalle"][0]["recibido"], 2)
        recepcion["revision"] = parcial["revision"]
        with self.assertRaises(HTTPException):
            compra(2, recepcion=recepcion)
        compra(1, recepcion=recepcion)
        self.assertEqual(self.stock(), 8)
        self.assertEqual(self.cur.execute("SELECT estado FROM dbo.pedido_compra WHERE id_pedido=?", pedido).fetchval(), "COMPLETO")

    def test_editar_precio_no_revierte_venta(self):
        ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)
        with self.assertRaises(HTTPException) as error:
            catalogos.editar_registro("productos", self.producto, {"precio_venta": 14, "stock": 5}, self.user)
        self.assertEqual(error.exception.status_code, 409)
        catalogos.editar_registro("productos", self.producto, {"precio_venta": 14}, self.user)
        self.assertEqual(self.stock(), 3)

    def test_factura_manual_unica_por_proveedor(self):
        for sufijo in ("A", "B"):
            proveedor = self.cur.execute(
                "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref + sufijo,
            ).fetchval()
            req = ventas.CompraCreateRequest(
                id_proveedor=proveedor, numero_factura=" QA-501 ",
                detalle=[dict(id_producto=self.producto, cantidad=1, tipo_unidad_compra="caja", piezas_por_unidad=12, costo=100)],
            )
            ventas.crear_compra(req, self.user)
            with self.assertRaises(HTTPException) as error:
                ventas.crear_compra(req, self.user)
            self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.stock(), 29)

    def _venta_granel(self, gramos):
        return ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=1500000,
            detalle=[dict(id_producto=self.producto, cantidad=gramos, precio=1)],
        ), self.user)

    def test_granel_sin_importe(self):
        self.cur.execute("UPDATE producto SET unidad_medida='granel', precio_venta=1 WHERE id_producto=?", self.producto)
        with self.assertRaises(HTTPException) as error:
            self._venta_granel(1)
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(self._venta_granel(5)["total"], 0.01)

    def test_acumulado_grande_en_reporte(self):
        self.cur.execute("UPDATE producto SET unidad_medida='granel', precio_venta=1 WHERE id_producto=?", self.producto)
        for _ in range(2):
            self.cur.execute("UPDATE producto SET stock=1500000000 WHERE id_producto=?", self.producto)
            self._venta_granel(1500000000)
        dia = get_cdmx_now_naive().date().isoformat()
        filas = reportes.fetch_sales_summary(dia, dia)["top_rows"]
        self.assertEqual(next(f[1] for f in filas if f[0] == self.ref), 3000000000)

    def test_conteo_fisico_con_stock_obsoleto(self):
        from backend.routers import operaciones_router as op

        p = next(f for f in op.productos_conteo(self.user) if f["producto"] == self.producto)
        item = op.PartidaConteo(producto=self.producto, stock=p["stock"], unidad=p["unidad"], contado=3)
        self.assertEqual(op.conciliar_conteo([item], self.user)["ajustes"], 1)
        self.assertEqual(self.stock(), 3)
        with self.assertRaises(HTTPException):
            op.conciliar_conteo([item], self.user)
        with self.assertRaises(HTTPException):
            op.conciliar_conteo([item, item], self.user)
        self.assertEqual(self.stock(), 3)

    def test_lista_de_precios_margen_e_historial(self):
        from backend.routers import precios_router as precios

        self.cur.execute("UPDATE dbo.producto SET precio_compra=8,marca=? WHERE id_producto=?", self.ref, self.producto)
        args = dict(marca=self.ref, metodo="margen", porcentaje=20)
        propuesta = precios.cambiar(precios.Cambio(**args), self.user)
        self.assertEqual(propuesta["cambios"][str(self.producto)], [12.5, 10])
        pedido = precios.Cambio(**args, confirmar=propuesta["cambios"])
        self.assertEqual(precios.cambiar(pedido, self.user)["actualizados"], 1)
        with self.assertRaises(HTTPException):
            precios.cambiar(pedido, self.user)
        fila = precios.consultar(self.user)["historial"][0]
        self.assertEqual((fila["producto"], fila["venta_actual"]), (self.ref, 10))
        self.assertTrue(fila["empleado"])
        pct = precios.Cambio(marca=self.ref, metodo="porcentaje", porcentaje=-5)
        self.assertEqual(precios.cambiar(pct, self.user)["cambios"][str(self.producto)], [10, 9.5])

    def test_asistencia_por_empleado_y_reintentos(self):
        from backend.routers import control_router as control

        self.cur.execute("DELETE dbo.asistencia WHERE id_empleado=?", self.empleado)
        entrada = control.Marca(jornada=None)
        jornada = control.marcar(entrada, self.user)["jornada"]
        with self.assertRaises(HTTPException):
            control.marcar(entrada, self.user)
        self.assertEqual(control.asistencia(self.user)["actual"]["id_asistencia"], jornada)
        self.assertFalse(any(f["id_asistencia"] == jornada for f in control.asistencia(self.ajeno)["filas"]))
        salida = control.Marca(jornada=jornada)
        with self.assertRaises(HTTPException):
            control.marcar(salida, self.ajeno)
        control.marcar(salida, self.user)
        self.assertIsNone(control.asistencia(self.user)["actual"])
        control.marcar(entrada, self.user)
        with self.assertRaises(HTTPException):
            control.marcar(salida, self.user)

    def test_cierre_ciego_arqueo_y_cambio_de_saldo(self):
        cajero = dict(self.user, rol="CAJERO")
        turnos.configurar(turnos.Politica(ciego=True), self.user)
        turnos.cerrar(self.turno, turnos.Cierre(esperado="100.29", contado=100), self.user)
        turno = turnos.abrir(turnos.Apertura(fondo=100), cajero)["id_turno"]
        turnos.configurar(turnos.Politica(ciego=False), self.user)
        fila = turnos.listar(cajero)[0]
        for clave in ("esperado", "disponible", "efectivo", "fondo"):
            self.assertNotIn(clave, fila)
        self.assertEqual(turnos.listar(self.user)[0]["esperado"], 100)
        with self.assertRaises(HTTPException):
            turnos.cerrar(turno, turnos.Cierre(esperado=100, contado=100), cajero)
        turnos.registrar(turno, turnos.Movimiento(operacion=uuid4(), tipo="ENTRADA", importe=1, motivo="Extra"), cajero)
        with self.assertRaises(HTTPException):
            turnos.cerrar(turno, turnos.Cierre(revision=fila["revision"], contado=100), cajero)
        revision = turnos.listar(cajero)[0]["revision"]
        for arqueo in ({}, {"1": 10000}, {"5000": 1}):
            with self.assertRaises(HTTPException):
                turnos.cerrar(turno, turnos.Cierre(revision=revision, contado=100, arqueo=arqueo), cajero)
        cierre = turnos.Cierre(revision=revision, contado=100, arqueo={"5000": 2})
        self.assertEqual(turnos.cerrar(turno, cierre, cajero)["diferencia"], -1)
        self.assertEqual(turnos.listar(cajero)[0]["arqueo"], cierre.arqueo)

    def test_movimientos_cierre_y_permisos(self):
        with self.assertRaises(HTTPException):
            turnos.abrir(turnos.Apertura(fondo=0), self.user)
        for tipo, importe in [("ENTRADA", "34.89"), ("GASTO", "20.22"), ("RETIRO", "10.03")]:
            mov = turnos.Movimiento(operacion=uuid4(), tipo=tipo, importe=importe, motivo="Prueba")
            turnos.registrar(self.turno, mov, self.user)
            turnos.registrar(self.turno, mov, self.user)
        self.assertEqual(len(turnos.movimientos(self.turno, self.user)), 3)
        self.assertFalse(turnos.movimientos(self.turno, self.ajeno))
        with self.assertRaises(HTTPException):
            turnos.registrar(self.turno, mov.model_copy(update=dict(operacion=uuid4(), importe=999)), self.user)
        cierre = turnos.Cierre(esperado="104.93", contado="104.03")
        with self.assertRaises(HTTPException):
            turnos.cerrar(self.turno, cierre, self.ajeno)
        with self.assertRaises(HTTPException):
            turnos.cerrar(self.turno, turnos.Cierre(esperado=0, contado=0), self.user)
        self.assertEqual(turnos.cerrar(self.turno, cierre, self.user)["diferencia"], -0.9)
        with self.assertRaises(HTTPException):
            ventas.crear_venta(ventas.VentaCreateRequest(
                metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
            ), self.user)

    def test_suspender_retomar_y_cobrar_una_sola_vez(self):
        f = carritos.Borrador(id=uuid4(), revision=0, detalle=[dict(id_producto=self.producto, cantidad=2)])
        for _ in range(2):
            self.assertEqual(carritos.guardar(f, self.empleado)["revision"], 1)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(self.disponible(), 5)
        self.assertFalse(any(str(f.id).lower() == c["id"].lower() for c in carritos.listar(self.ajeno["id_empleado"])))
        f.revision = 1
        self.assertEqual(carritos.guardar(f, self.empleado)["revision"], 2)
        datos = cobros.validar(cobros.Configuracion(tarjeta="TERMINAL", terminal="Caja"))
        req = ventas.VentaCreateRequest(
            metodo_pago="TARJETA", total_esperado=25, efectivo_mixto="10.10", efectivo_separado=True,
            pago_verificado=True, referencia_pago=self.ref, version_cobros=datos.version,
            carrito=carritos.Referencia(id=f.id, revision=1), detalle=self.detalle,
        )
        with patch.object(cobros, "leer", return_value=datos):
            with self.assertRaises(HTTPException):
                ventas.crear_venta(req, self.user)
            req.carrito.revision = 2
            v = ventas.crear_venta(req, self.user)
            with self.assertRaises(HTTPException):
                ventas.crear_venta(req, self.user)
        self.assertEqual(self.stock(), 3)
        self.assertEqual(self.pagos(v["id_venta"]), {"EFECTIVO": Decimal("10.10"), "TARJETA": Decimal("14.90")})
        dia = get_cdmx_now_naive().date().isoformat()
        caja_dia = reportes.fetch_cash_summary(dia, dia)
        self.assertEqual(dict(caja_dia["rows"]), dict(reportes.fetch_dashboard_metrics()["pay_rows"]))
        self.assertEqual(caja_dia["total"], self.resumen()["cobrado"])
        resumen = []
        ticket = tickets.build_sale_ticket_html(v["id_venta"], "Prueba", resumen=resumen)
        self.assertNotIn(self.ref.upper(), "\n".join(resumen))
        self.assertIn("Total original $25.00 MXN · Mixto", resumen)
        for texto in ("Mixto", "$10.10", "$14.90", self.ref.upper()):
            self.assertIn(texto, ticket)
        columnas, filas = historial.fetch_sales_history("2020-01-01", "2099-01-01")
        fila = next(dict(zip(columnas, f)) for f in filas if f[1] == v["id_venta"])
        self.assertEqual(fila["electronico"], Decimal("14.90"))
        cliente, dia = self.cur.execute(
            "SELECT id_cliente, CAST(fecha AS date) FROM venta WHERE id_venta=?", v["id_venta"]
        ).fetchone()
        campos, compras = historial.historial_cliente(cliente, dia, dia)
        compra = next(dict(zip(campos, r)) for r in compras if r[1] == v["id_venta"])
        self.assertEqual(compra["metodo_pago"], "EFECTIVO + TARJETA")
        self.assertNotIn(v["id_venta"], [r[1] for r in historial.historial_cliente(cliente, hasta=dia-timedelta(days=1))[1]])
        conciliacion = fin.Conciliacion(venta=v["id_venta"], deposito="14.50", comision=1, referencia=self.ref)
        with self.assertRaises(HTTPException):
            fin.conciliar(conciliacion, self.user)
        conciliacion.comision = Decimal("0.40")
        fin.conciliar(conciliacion, self.user)
        with self.assertRaises(HTTPException):
            fin.conciliar(conciliacion, self.user)

    def test_descuento_autorizado_sin_exponer_pin_y_con_bloqueo(self):
        usuario = self.cur.execute("SELECT usuario FROM empleado WHERE id_empleado=?", self.empleado).fetchval()
        self.cur.execute("DELETE FROM dbo.pin_supervision WHERE id_empleado=?", self.empleado)
        self.cur.execute(
            "INSERT dbo.pin_supervision(id_empleado,hash_pin,actualizado) VALUES (?,?,SYSDATETIME())",
            self.empleado, credenciales.hash_password("386104"),
        )
        cajero = dict(id_empleado=self.empleado, rol="CAJERO")
        req = ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=25,
            detalle=[dict(id_producto=self.producto, precio=11, cantidad=2)])
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, cajero)
        req.autorizacion = autorizaciones.Descuento(usuario=usuario, pin="386104", motivo="Cliente frecuente")
        self.assertNotIn("386104", req.model_dump_json())
        folio = ventas.crear_venta(req, cajero)["id_venta"]
        self.assertEqual(tuple(self.cur.execute(
            "SELECT catalogo,aplicado,autorizado_por FROM dbo.autorizacion_precio WHERE id_venta=?", folio,
        ).fetchone()), (Decimal("12.5"), Decimal("11"), self.empleado))
        self.cur.execute("UPDATE dbo.pin_supervision SET fallos=4 WHERE id_empleado=?", self.empleado)
        with self.assertRaises(HTTPException):
            autorizaciones.autorizar(autorizaciones.Descuento(usuario=usuario, pin="000000", motivo="Prueba"), self.empleado)
        with self.assertRaises(HTTPException) as bloqueo:
            ventas.crear_venta(req, cajero)
        self.assertEqual(bloqueo.exception.status_code, 429)
        self.assertEqual(self.stock(), 3)

    def pagos(self, folio):
        return dict(self.cur.execute(
            "SELECT metodo_pago,total FROM dbo.v_pagos_venta WHERE id_venta=?", folio,
        ).fetchall())

    def test_devoluciones_parciales_reponen_solo_productos_aptos(self):
        inicial = operaciones.resumen_corte(self.user)["breakdown"].get("EFECTIVO", 0)
        v = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=30, detalle=self.detalle,
        ), self.user)["id_venta"]
        original = devoluciones.consultar(v, self.user)
        for revision in (0, 1):
            req = devoluciones.Confirmacion(
                tipo="DEVOLUCION", revision=revision, id_turno=self.turno, motivo="Revisión",
                operacion=uuid4(), efectivo="12.50", electronico=0, confirmado=True,
                partidas=[dict(id_detalle=original["partidas"][0]["id_detalle"],
                               cantidad=1, reponer=revision == 0)],
            )
            self.assertEqual(devoluciones.cotizar(v, req, self.user)["total"], 12.5)
            devoluciones.registrar(v, req, self.user)
            esperado = inicial + (12.5 if revision == 0 else 0)
            resumen = operaciones.resumen_corte(self.user)
            self.assertAlmostEqual(resumen["breakdown"].get("EFECTIVO", 0), esperado)
            # Los reembolsos de ventas anteriores pueden dejar el neto del día en negativo.
            contado = max(0, esperado)
            corte = operaciones.crear_corte(operaciones.CorteCreateRequest(total_fisico=contado), self.user)
            self.assertAlmostEqual(corte["total_sistema"], esperado)
            self.assertAlmostEqual(corte["diferencia"], contado - esperado)
            with self.assertRaises(HTTPException):
                devoluciones.registrar(v, req, self.user)
        self.assertEqual(self.stock(), 4)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))
        self.assertEqual(devoluciones.consultar(v, self.user)["partidas"][0]["disponible"], 0)

    def test_devolucion_posterior_se_descuenta_el_dia_del_reembolso(self):
        from backend.routers import exportes_router as exportes

        hoy = get_cdmx_now_naive().date()
        dia, ayer = hoy.isoformat(), (hoy - timedelta(days=1)).isoformat()
        inicial = reportes.datos_reporte(dia, dia)
        anterior = reportes.fetch_sales_summary(ayer, ayer)
        v = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)["id_venta"]
        self.cur.execute("UPDATE dbo.venta SET fecha=? WHERE id_venta=?", ayer, v)
        partida = devoluciones.consultar(v, self.user)["partidas"][0]
        devoluciones.registrar(v, devoluciones.Confirmacion(
            tipo="DEVOLUCION", revision=0, id_turno=self.turno, motivo="Prueba de fechas",
            operacion=uuid4(), efectivo="12.50", electronico=0, confirmado=True,
            partidas=[dict(id_detalle=partida["id_detalle"], cantidad=1, reponer=True)],
        ), self.user)
        ventas_hoy = exportes._recoger_datos("ventas", dia, dia)
        neto = ventas_hoy["sales"]
        self.assertEqual(neto["bruto"], inicial["sales"]["bruto"])
        self.assertAlmostEqual(neto["devoluciones"] - inicial["sales"]["devoluciones"], 12.50)
        self.assertAlmostEqual(neto["total"] - inicial["sales"]["total"], -12.50)
        self.assertAlmostEqual(reportes.fetch_sales_summary(ayer, ayer)["total"] - anterior["total"], 25)
        self.assertAlmostEqual(reportes.fetch_cash_summary(dia, dia)["total"] - inicial["cash"]["total"], -12.50)
        self.assertEqual(reportes.fetch_dashboard_metrics()["chart_week"][-1][1], neto["total"])
        libro = load_workbook(BytesIO(exportes._workbook_bytes(
            exportes._construir_workbook("ventas", ventas_hoy, dia, dia))))
        resumen = dict(libro["Resumen"].values)
        self.assertEqual(resumen["Ventas netas"], neto["total"])
        self.assertEqual(resumen["Devoluciones y cancelaciones"], neto["devoluciones"])
        self.assertIn(v, [fila[2] for fila in libro["Devoluciones"].values])

    def _cuenta_servicios(self, canal, modo="PRODUCCION"):
        from backend.routers import servicios_router as servicios
        from cryptography.fernet import Fernet

        self.enterContext(patch.object(pasarelas, "_cifrado", return_value=Fernet(Fernet.generate_key())))
        servicios.configurar(servicios.Cuenta(canal=canal, modo=modo, usuario="demo", secreto="a"*32,
                                              prefijo="TEST", cp="01234", serie="MS"), self.user)
        return servicios

    def test_recarga_rechazada_y_catalogo_ambiguo(self):
        servicios = self._cuenta_servicios("ALISTAE")
        for url in ("http://ejemplo.test", "https://user:clave@ejemplo.test", "https://ejemplo.test/?token=abc",
                    "https://ejemplo.test:70000", "https://ejemplo.test/../aplicacion"):
            with self.assertRaises(HTTPException):
                servicios.configurar(servicios.Cuenta(canal="ALISTAE", modo="PRODUCCION", url=url,
                                                      secreto="token-prueba"), self.user)
        cuenta = servicios.Cuenta(canal="ALISTAE", modo="PRODUCCION", usuario="demo", prefijo="TEST",
                                  secreto="a"*32, celulares="TEL, MOV", comision="2.25")
        revision = servicios.configurar(cuenta, self.user)["revision"]
        datos = servicios.Servicio(operacion=uuid4(), sku="TEL", referencia="1234567890", importe=50,
                                   revision=revision, comision="2.25")
        catalogo = [dict(sku="TEL", amount=0, description="Tiempo aire")]
        with patch.object(pasarelas, "_api", return_value=catalogo*2), self.assertRaises(HTTPException):
            servicios.enviar(datos, self.user)
        def responder(proveedor, secreto, ruta, cuerpo=None):
            if ruta.endswith("getProducts"):
                return catalogo
            self.assertEqual(Decimal(cuerpo["amount"]), 50)
            return dict(code="21", id=cuerpo["id"])
        antes = self.resumen()
        with patch.object(pasarelas, "_api", side_effect=responder):
            self.assertEqual(servicios.enviar(datos, self.user)["estado"], "RECHAZADO")
        self.assertEqual(self.resumen(), antes)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))

    def test_recargas_servidor_propio_cambio_y_recuperacion(self):
        servicios = self._cuenta_servicios("ALISTAE")
        cuenta = servicios.Cuenta(canal="ALISTAE", modo="PRODUCCION", url="https://ejemplo.test/api",
                                  secreto="token-prueba", comision="3.50")
        revision = servicios.configurar(cuenta, self.user)["revision"]
        self.assertEqual(servicios.historial(self.ajeno)["url"], "")
        datos = servicios.Servicio(operacion=uuid4(), sku="TEL", importe=50, referencia="5555555555",
                                   revision=revision, comision="3.50")
        datos.revision = servicios.configurar(cuenta, self.user)["revision"]
        catalogo = [dict(sku="TEL", amount="50", description="Telefonía")]
        antes = self.resumen()
        with patch.object(servicios.servidor, "solicitar", return_value=catalogo):
            for cambio in ({"referencia": "12345"}, {"comision": 0}):
                with self.assertRaises(HTTPException):
                    servicios.enviar(datos.model_copy(update=cambio), self.user)
        with patch.object(servicios.servidor, "solicitar", side_effect=[catalogo, HTTPException(502), None]) as api:
            with self.assertRaises(HTTPException):
                servicios.enviar(datos.model_copy(update={"revision": revision}), self.user)
            self.assertEqual(servicios.enviar(datos, self.user)["estado"], "PENDIENTE")
            self.assertEqual([c.args[1] for c in api.call_args_list], ["/getProducts", "/doTransaction", "/query"])
            envio, consulta = api.call_args_list[1:]
            folio = envio.kwargs["clave"]
            self.assertEqual(consulta.args[2], {"id": folio})
            self.assertEqual(envio.args[2], dict(id=folio, sku="TEL", reference=datos.referencia, amount="50.00"))
        with self.assertRaises(HTTPException):
            servicios.configurar(cuenta, self.user)
        respuesta = dict(id=folio, product="TEL", reference=datos.referencia, amount="50", code="00",
                         auth="1234", transaction="ok")
        with patch.object(servicios.servidor, "solicitar", return_value=respuesta):
            self.assertEqual(servicios.consultar(datos.operacion, self.user)["estado"], "APROBADO")
        servicios._resolver(datos.operacion, self.user, respuesta)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("153.79"))
        despues = self.resumen()
        for campo in ("utilidad", "flujo", "comisiones_recargas"):
            self.assertAlmostEqual(despues[campo] - antes[campo], 3.50)

    def test_servicio_respuesta_perdida_y_confirmacion_unica(self):
        servicios = self._cuenta_servicios("ALISTAE")
        datos = servicios.Servicio(operacion=uuid4(), sku="PRUEBA", referencia="5555555555", importe=20)
        catalogo = [dict(sku="PRUEBA", amount="20", description="Prueba", branch="TEST")]
        with patch.object(pasarelas, "_api", side_effect=[catalogo, HTTPException(502), None]) as peticion:
            self.assertEqual(servicios.enviar(datos, self.user)["estado"], "PENDIENTE")
            self.assertEqual(peticion.call_args.args[2], "/api0001/customer/query")
            self.assertNotIn("reference", peticion.call_args.args[3])
        with self.assertRaises(HTTPException):
            caja.comprobar_pendientes(self.cur, self.empleado)
        registro = servicios.historial(self.user)["filas"][0]
        with patch.object(pasarelas, "_api", return_value=catalogo) as peticion, self.assertRaises(HTTPException):
            servicios.enviar(datos, self.user)
        self.assertEqual(peticion.call_count, 1)
        respuesta = dict(id=registro["folio"], reference=datos.referencia, product=datos.sku,
                         amount="21", code="00", auth="OK", transaction="TEST")
        with patch.object(pasarelas, "_api", return_value=respuesta):
            self.assertEqual(servicios.consultar(datos.operacion, self.user)["estado"], "PENDIENTE")
            respuesta["amount"] = "20"
            self.assertEqual(servicios.consultar(datos.operacion, self.user)["estado"], "APROBADO")
        servicios._resolver(datos.operacion, self.user, respuesta)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("120.29"))
        caja.comprobar_pendientes(self.cur, self.empleado)

    def test_timbrado_reintento_descarga_y_separacion_de_ambientes(self):
        import base64
        from backend.routers import timbrado_router as t

        venta = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)["id_venta"]
        for modo in ["PRUEBAS", "PRODUCCION"]:
            self._cuenta_servicios("FACTURAMA", modo)
            partida = t.estado(venta, self.user)["partidas"][0]
            datos = t.Factura(ambiente=modo, rfc="BBB020202BBB", nombre="Cliente de prueba", cp="01234",
                              regimen="601", uso="G03", forma="01", confirmado=True,
                              conceptos=[dict(id=partida["id"], clave="12345678", iva="16")])
            xml = xml_simulado().replace(b'Version="4.0"', (
                f'Serie="MS" Folio="{venta}" FormaPago="01" MetodoPago="PUE" Version="4.0"'
            ).encode()).replace(b'SubTotal="25.00"', b'SubTotal="21.55"').replace(
                b'ValorUnitario="12.50" Importe="25.00"',
                b'ValorUnitario="10.775862" Importe="21.551724" ClaveProdServ="12345678" ObjetoImp="02"'
            ).replace(b'/></c:Conceptos>', b'''>
                <c:Impuestos><c:Traslados><c:Traslado Base="21.551724" Impuesto="002" TipoFactor="Tasa"
                TasaOCuota="0.160000" Importe="3.448276"/></c:Traslados></c:Impuestos>
                </c:Concepto></c:Conceptos><c:Impuestos TotalImpuestosTrasladados="3.45">
                <c:Traslados><c:Traslado Base="21.55" Impuesto="002" TipoFactor="Tasa"
                TasaOCuota="0.160000" Importe="3.45"/></c:Traslados></c:Impuestos>''')
            with patch.object(pasarelas, "_api", side_effect=[HTTPException(502), {"Id": "ABC"},
                              HTTPException(502), {"Content": base64.b64encode(xml).decode()}]) as api:
                with self.assertRaises(HTTPException):
                    t.emitir(venta, modo, self.user, datos)
                with self.assertRaises(HTTPException):
                    t.emitir(venta, modo, self.user)
                t.emitir(venta, modo, self.user)
                primera, segunda, *descargas = api.call_args_list
                self.assertEqual(primera, segunda)
                self.assertEqual(primera.args[3]["Items"][0]["Total"], 25)
                for cambiado in (xml.replace(b'Cantidad="2"', b'Cantidad="1"'),
                                 xml.replace(b'0.160000', b'0.080000'),
                                 xml.replace(b'FormaPago="01"', b'FormaPago="03"')):
                    with self.assertRaises(HTTPException):
                        cfdi.validar_timbrado(cambiado, primera.args[3])
                self.assertEqual([d.args[2] for d in descargas], ["/cfdi/xml/issued/ABC"] * 2)
                with self.assertRaises(HTTPException):
                    t.emitir(venta, modo, self.user, datos)
            self.assertEqual(bool(cfdi.consultar(venta, self.user, Response())["historial"]), modo == "PRODUCCION")
            if modo == "PRUEBAS":
                self.assertEqual(t.prueba(venta, self.user).body, xml)

    def test_cfdi_por_venta_previsualizacion_archivo_y_correccion(self):
        a, b = [ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)["id_venta"] for _ in range(2)]
        xml = xml_simulado()

        def archivo(datos=xml):
            return UploadFile(filename="prueba.xml", file=BytesIO(datos))

        with self.assertRaises(HTTPException):
            cfdi.revisar(a, archivo(xml.replace(b"25.00", b"25.01")), self.user, Response())
        otra_cantidad = xml.replace(b'Cantidad="2"', b'Cantidad="1"').replace(b'ValorUnitario="12.50"', b'ValorUnitario="25"')
        with self.assertRaisesRegex(HTTPException, "cantidades"):
            cfdi.revisar(a, archivo(otra_cantidad), self.user, Response())
        vista = cfdi.revisar(a, archivo(), self.user, Response())
        for nuevo, confirmar in [(xml_simulado(), True), (xml, False)]:
            with self.assertRaises(HTTPException):
                cfdi.vincular(a, archivo(nuevo), self.user, vista["huella"], 0, confirmar)
        self.assertFalse(cfdi.consultar(a, self.user, Response())["historial"])
        cfdi.vincular(a, archivo(), self.user, vista["huella"], 0, True)
        for venta, contenido in [(a, xml_simulado()), (b, xml)]:
            with self.assertRaises(HTTPException):
                cfdi.revisar(venta, archivo(contenido), self.user, Response())
        registro = cfdi.consultar(a, self.user, Response())["historial"][0]
        self.assertEqual(registro["folio"], vista["folio"])
        with self.assertRaises(HTTPException):
            cfdi.descargar(b, registro["id"], self.user)
        cfdi.desvincular(a, registro["id"], cfdi.Retiro(motivo="Corrección"), self.user)
        self.assertEqual(cfdi.descargar(a, registro["id"], self.user).body, xml)
        with self.assertRaises(HTTPException):
            cfdi.vincular(a, archivo(), self.user, vista["huella"], 0, True)
        cfdi.vincular(b, archivo(), self.user, vista["huella"], 0, True)
        self.assertEqual(self.stock(), 1)

    def test_cancelacion_conserva_folio_y_original(self):
        v = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)["id_venta"]
        original = devoluciones.consultar(v, self.user)
        req = devoluciones.Confirmacion(
            tipo="CANCELACION", revision=0, id_turno=self.turno, motivo="Cancelación",
            operacion=uuid4(), efectivo=25, electronico=0, confirmado=True,
            partidas=[dict(id_detalle=original["partidas"][0]["id_detalle"], cantidad=1, reponer=True)],
        )
        with self.assertRaises(HTTPException):
            devoluciones.registrar(v, req, self.user)
        req.partidas[0].cantidad = 2
        devoluciones.registrar(v, req, self.user)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(devoluciones.consultar(v, self.user)["estado"], "CANCELADA")
        with self.assertRaises(HTTPException) as error:
            cfdi.revisar(v, UploadFile(file=BytesIO(xml_simulado())), self.user, Response())
        self.assertEqual(error.exception.status_code, 409)
        resumen = []
        self.assertIn("VENTA CANCELADA", tickets.build_sale_ticket_html(v, "Prueba", resumen=resumen))
        self.assertIn("Neto $0.00", resumen[-1])
        self.assertEqual(self.cur.execute(
            "SELECT SUM(total) FROM dbo.v_caja_neta WHERE id_venta=?", v,
        ).fetchval(), 0)

    def test_orden_solo_con_rechazos_se_libera_sin_vender(self):
        cliente = self.cur.execute("SELECT TOP 1 id_cliente FROM dbo.cliente").fetchval()
        self.cur.execute(
            "INSERT dbo.orden_cobro(orden,empleado,cliente,metodo,proveedor,total,detalle,solicitud,comercio,enlace) "
            "VALUES (?,?,?,'TARJETA','MERCADO_PAGO',25,'[]',?,'123','')",
            self.ref, self.empleado, cliente, self.ref,
        )
        fallido = dict(status="rejected", external_reference=self.ref)
        with patch.object(pasarelas, "acceso", return_value="simulado"), patch.object(
            pasarelas, "_api", return_value={"results": [fallido]}
        ):
            self.assertEqual(ordenes.verificar(self.ref, self.user)["estado"], "PENDIENTE")
            self.cur.execute("UPDATE orden_cobro SET creada=DATEADD(hour,-25,creada) WHERE orden=?", self.ref)
            self.assertEqual(ordenes.verificar(self.ref, self.user)["estado"], "VENCIDA")
            self.assertIsNone(ordenes.verificar(self.ref, self.user)["id_venta"])
        self.assertEqual(self.stock(), 5)
        turnos.cerrar(self.turno, turnos.Cierre(esperado="100.29", contado="100.29"), self.user)

    def configurar_point(self):
        self.terminal = "NEWLAND_N950__P" + self.ref[:12]
        ajustes = cobros.validar(cobros.Configuracion(tarjeta="POINT", tarjeta_automatica=True, terminal=self.terminal))
        self.enterContext(patch.object(cobros, "leer", return_value=ajustes))
        self.enterContext(patch.object(pasarelas, "acceso", return_value="simulado"))
        self.devuelto = 0
        self.fallo = False
        self.no_red = False
        self.procesado = False
        self.enviados = 0
        self.oid = "ORD" + self.ref[:24].upper()
        self.pid = "PAY" + self.ref[:24].upper()
        self.rid = "REF" + self.ref[:24].upper()
        self.modo = "PDV"
        self.enterContext(patch.object(pasarelas, "_api", side_effect=self.respuesta_point))
        return ventas.VentaCreateRequest(
            metodo_pago="TARJETA", intento_point=uuid4(), total_esperado=25,
            version_cobros=ajustes.version, detalle=self.detalle,
        )

    def respuesta_point(self, proveedor, acceso, ruta, datos=None, *, operacion=None):
        self.assertEqual(proveedor, pasarelas.MP)
        if ruta.startswith("/terminals/v1/list?"):
            return {"data": {"terminals": [dict(id=self.terminal, operating_mode=self.modo)]}}
        if ruta == "/v1/orders":
            self.enviados += 1
            self.orden = datos["external_reference"]
            self.assertEqual(operacion.hex, self.orden)
            self.assertEqual(datos["transactions"]["payments"], [{"amount": "25.00"}])
            self.assertEqual(datos["config"]["point"]["terminal_id"], self.terminal)
            self.assertEqual(self.cur.execute(
                "SELECT solicitud FROM dbo.orden_cobro WHERE orden=?", self.orden,
            ).fetchval(), "LOCAL-" + self.orden)
            if self.no_red:
                raise HTTPException(502, "Respuesta perdida")
        elif ruta.endswith("/refund"):
            self.assertEqual(ruta, "/v1/orders/" + self.oid + "/refund")
            self.assertEqual(datos["transactions"], [dict(id=self.pid, amount="12.50")])
            self.devuelto = 12.50
        else:
            self.assertEqual(ruta, "/v1/orders/" + self.oid)
            self.assertIsNone(datos)
        estado = "processed" if self.procesado else "created"
        pago = dict(id=self.pid, amount="25.00", status=estado, paid_amount=25 if self.procesado else 0,
                    refunded_amount=self.devuelto, status_detail="accredited", payment_method={"type":"debit_card"})
        if self.fallo:
            pago["paid_amount"] = 24
        return dict(id=self.oid, type="point", external_reference=self.orden, user_id="123", country_code="MEX",
                    processing_mode="automatic", status=estado, status_detail="partially_refunded" if self.devuelto else estado,
                    config={"point":{"terminal_id":self.terminal}}, transactions={"payments":[pago],
                    "refunds":[dict(id=self.rid, transaction_id=self.pid, amount=self.devuelto, status="processed")]
                    if self.devuelto else []})

    def test_cobro_pendiente_protege_unidades_hasta_confirmar(self):
        ventas.iniciar_cobro(self.configurar_point(), self.user)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(self.disponible(), 3)
        def vender(cantidad):
            ventas.crear_venta(ventas.VentaCreateRequest(
                metodo_pago="EFECTIVO", pago_recibido=100,
                detalle=[dict(id_producto=self.producto, cantidad=cantidad, precio=12.5)],
            ), self.user)
        with self.assertRaises(HTTPException):
            vender(4)
        sede = sedes.crear(sedes.Sucursal(nombre=self.ref), self.user)["id"]
        with self.assertRaises(HTTPException):
            sedes.transferir(sedes.Traspaso(operacion=uuid4(), origen=1, destino=sede,
                              producto=self.producto, motivo="Reposición", cantidad=4), self.user)
        with self.assertRaises(HTTPException):
            operaciones.crear_ajuste(operaciones.AjustePayload(
                id_producto=self.producto, cantidad=4, tipo="MERMA", nota="Daño"), self.user)
        for cambios in ({"unidad_medida": "granel"}, {"stock": 1}, {"activo": False}):
            with self.assertRaises(HTTPException) as error:
                catalogos.editar_registro("productos", self.producto, cambios, self.user)
            self.assertEqual(error.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            catalogos.dar_de_baja("productos", self.producto, self.user)
        vender(3)
        self.assertEqual(self.stock(), 2)
        self.assertEqual(self.disponible(), 0)
        self.procesado = True
        self.assertEqual(ordenes.verificar(self.orden, self.user)["estado"], "PAGADA")
        self.assertEqual(self.stock(), 0)

    def test_reservas_qr_lotes_y_vencimiento_sin_venta(self):
        datos = cobros.validar(cobros.Configuracion(tarjeta="CLIP", tarjeta_automatica=True))
        req = ventas.VentaCreateRequest(metodo_pago="TARJETA", total_esperado=25,
                                        version_cobros=datos.version, detalle=self.detalle)
        def caducados(cantidad):
            return abasto.asignar(abasto.Asignar(producto=self.producto, codigo="V",
                                  cantidad=cantidad, sin_asignar=5,
                                  caducidad=get_cdmx_now_naive().date()-timedelta(days=1)), self.user)
        with (
            patch.object(cobros, "leer", return_value=datos),
            patch.object(pasarelas, "acceso", return_value="simulado"),
            patch.object(pasarelas, "crear", side_effect=[
                pasarelas.Solicitud(uuid4().hex, "https://ejemplo.invalid") for _ in range(2)
            ]) as enviar,
            patch.object(pasarelas, "consultar", return_value=("VENCIDA", None)),
        ):
            a, b = [ventas.iniciar_cobro(req, self.user)["orden"] for _ in range(2)]
            with self.assertRaises(HTTPException):
                ventas.iniciar_cobro(req, self.user)
            self.assertEqual(enviar.call_count, 2)
            self.assertEqual(self.disponible(), 1)
            with self.assertRaises(HTTPException):
                caducados(2)
            lote = caducados(1)["id_lote"]
            self.assertEqual(self.disponible(), 0)
            operaciones.crear_ajuste(operaciones.AjustePayload(
                id_producto=self.producto, cantidad=1, tipo="MERMA", nota="Vencido", id_lote=lote), self.user)
            for orden, libres in [(a, 2), (a, 2), (b, 4)]:
                self.assertEqual(ordenes.verificar(orden, self.user)["estado"], "VENCIDA")
                self.assertEqual(self.disponible(), libres)
                self.assertEqual(self.stock(), 4)

    def test_revalida_al_volver_de_la_pasarela_antes_de_enviar_a_point(self):
        req = self.configurar_point()
        with patch.object(ordenes.point, "validar_terminal", side_effect=lambda *_:
                          self.cur.execute("UPDATE producto SET stock=1 WHERE id_producto=?", self.producto)):
            with self.assertRaises(HTTPException) as error:
                ventas.iniciar_cobro(req, self.user)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.enviados, 0)

    def test_point_exige_pdv_y_un_intento_unico_por_terminal(self):
        req = self.configurar_point()
        self.modo = "STANDALONE"
        with self.assertRaises(HTTPException):
            ventas.iniciar_cobro(req, self.user)
        self.assertEqual(self.enviados, 0)
        self.modo = "PDV"
        resp = ventas.iniciar_cobro(req, self.user)
        self.assertFalse(resp["qr"])
        self.assertEqual(resp["terminal_point"], self.terminal)
        self.assertEqual(ordenes.verificar(self.orden, self.user, True)["estado"], "PENDIENTE")
        with self.assertRaises(HTTPException):
            ventas.iniciar_cobro(req.model_copy(update={"intento_point": uuid4()}), self.user)
        self.procesado = True
        self.fallo = True
        with self.assertRaises(HTTPException):
            ordenes.verificar(self.orden, self.user)
        self.assertEqual(self.stock(), 5)
        self.fallo = False
        folio = ordenes.verificar(self.orden, self.user)["id_venta"]
        self.assertEqual(ordenes.verificar(self.orden, self.user)["id_venta"], folio)
        self.assertEqual(self.stock(), 3)
        with self.assertRaises(HTTPException):
            ventas.iniciar_cobro(req, self.user)
        self.assertEqual(self.enviados, 1)
        detalle = devoluciones.consultar(folio, self.user)["partidas"][0]
        reembolso = devoluciones.Reembolso(
            password="simulado", operacion=uuid4(), motivo="Devolución", revision=0,
            tipo="DEVOLUCION", confirmado=True, efectivo=0, electronico=12.50,
            partidas=[dict(id_detalle=detalle["id_detalle"], cantidad=1, reponer=True)],
        )
        with patch.object(autorizaciones, "confirmar_dueno"):
            res = devoluciones.reembolsar(folio, reembolso, self.user)
            self.assertEqual(res["total"], 12.50)
        self.assertEqual(self.stock(), 4)

    def test_point_aclaracion_sin_cargo_solo_sin_id_y_tras_espera(self):
        req = self.configurar_point()
        self.no_red = True
        ventas.iniciar_cobro(req, self.user)
        dueño = dict(self.user, usuario="Prueba")
        aclaracion = ventas.AclaracionPoint(folio="CL-999", password="simulado", sin_cargo=True)
        with patch.object(ventas, "confirmar_dueno"):
            with self.assertRaises(HTTPException):
                ventas.aclarar_point(self.orden, aclaracion, dueño)
            self.cur.execute("UPDATE dbo.orden_cobro SET creada=DATEADD(minute,-31,creada) WHERE orden=?", self.orden)
            self.assertEqual(ventas.aclarar_point(self.orden, aclaracion, dueño)["estado"], "VENCIDA")
            with self.assertRaises(HTTPException):
                ventas.aclarar_point(self.orden, aclaracion, dueño)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(self.enviados, 1)
        self.assertEqual(self.cur.execute(
            "SELECT COUNT(*) FROM dbo.auth_auditoria WHERE accion='aclaracion_point' AND detalle LIKE ?",
            "%" + self.orden + "%",
        ).fetchval(), 1)

    def test_point_rechazada_recupera_carrito_con_cambios_sin_perder_folio(self):
        borrador = carritos.Borrador(id=uuid4(), revision=0, detalle=[dict(id_producto=self.producto, cantidad=1)])
        carritos.guardar(borrador, self.empleado)
        req = self.configurar_point()
        req.carrito = carritos.Referencia(id=borrador.id, revision=1)
        with patch.object(ordenes.point, "validar_terminal"), patch.object(
            pasarelas, "_api", side_effect=pasarelas.SolicitudRechazada(409, "Terminal ocupada")
        ), self.assertRaises(pasarelas.SolicitudRechazada):
            ventas.iniciar_cobro(req, self.user)
        recuperados = [f for f in carritos.listar(self.empleado) if f["id"].lower() == str(borrador.id)]
        self.assertEqual(len(recuperados), 1)
        self.assertEqual(recuperados[0]["revision"], 2)
        self.assertEqual(recuperados[0]["detalle"], [dict(id_producto=self.producto, cantidad=2)])
        self.assertEqual(self.disponible(), 5)
        with self.assertRaises(HTTPException):
            ventas.iniciar_cobro(req, self.user)
        req.carrito.revision = 2
        req.intento_point = uuid4()
        self.procesado = True
        orden = ventas.iniciar_cobro(req, self.user)["orden"]
        self.assertEqual(ordenes.verificar(orden, self.user)["estado"], "PAGADA")
        self.assertEqual(self.stock(), 3)
        self.assertFalse(any(f["id"].lower()==str(borrador.id) for f in carritos.listar(self.empleado)))

    def test_perfil_y_bloqueo_independiente_de_sesion(self):
        from fastapi import Request
        from backend import auth, permisos
        from backend.routers import acceso_router as acceso

        empleado = self.cur.execute(
            "INSERT empleado(nombre,usuario,[password],rol,id_estatus,eliminado) "
            "OUTPUT INSERTED.id_empleado VALUES (?,?,'','CAJERO',1,0)", self.ref, self.ref,
        ).fetchval()
        perfil = acceso.guardar_perfil(acceso.Perfil(nombre=self.ref, acciones={"puede_ver_stock"}), self.user)
        asignacion = acceso.Asignacion(empleado=empleado, perfil=perfil["id_perfil"])
        acceso.asignar_perfil(asignacion, self.user)
        with self.assertRaises(HTTPException):
            acceso.asignar_perfil(asignacion.model_copy(update={"empleado": self.empleado}), self.user)
        empleado_datos = permisos.cuenta(empleado, cur=self.cur)
        self.assertTrue(empleado_datos["puede_ver_stock"])
        self.assertFalse(empleado_datos["puede_crear_ventas"])
        self.cur.execute("INSERT dbo.pin_acceso(id_empleado,hash_pin) VALUES (?,?)",
                         empleado, credenciales.hash_password("754781"))
        self.cur.execute("UPDATE empleado SET password_actualizada_en=NULL WHERE id_empleado=?", empleado)
        token = auth.create_access_token(empleado_datos)
        req = Request({"type": "http", "headers": []})
        usuario = auth.get_current_user(token, request=req)
        self.assertTrue(acceso.bloquear(req, Response(), usuario)["pin"])
        with self.assertRaises(HTTPException) as error:
            auth.get_current_user(token, request=req)
        self.assertEqual(error.exception.status_code, 423)
        bloqueado = auth.sesion_bloqueada(req, token)
        with self.assertRaises(HTTPException):
            acceso.desbloquear(acceso.Pin(pin="000000"), req, bloqueado)
        acceso.desbloquear(acceso.Pin(pin="754781"), req, bloqueado)
        self.assertEqual(auth.get_current_user(token)["id_empleado"], empleado)

    def test_apartado_protege_stock_y_no_duplica_anticipos(self):
        from backend.routers import apartados_router as a

        cliente = self.cur.execute("INSERT cliente(nombre) OUTPUT INSERTED.id_cliente VALUES (?)", self.ref).fetchval()
        datos = a.Apartar(id=uuid4(), revision=0, cliente=cliente, anticipo=5, total=25,
                          vence=get_cdmx_now_naive().date(), detalle=[dict(id_producto=self.producto, cantidad=2)])
        folio = a.apartar(datos, self.user)["folio"]
        self.assertEqual((self.stock(), self.disponible()), (5, 3))
        abono = a.Abono(folio=folio, saldo=20, importe=8, operacion=uuid4())
        a.abonar(abono, self.user)
        with self.assertRaises(HTTPException):
            a.abonar(abono, self.user)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("113.29"))
        resultado = a.abonar(a.Abono(folio=folio, saldo=12, importe=12, operacion=uuid4()), self.user)
        self.assertTrue(resultado["venta"])
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("125.29"))
        self.assertEqual((self.stock(), self.disponible()), (3, 3))
        otro = a.apartar(datos.model_copy(update={"id": uuid4()}), self.user)["folio"]
        a.cancelar_apartado(a.Accion(folio=otro, saldo=20, operacion=uuid4()), self.user)
        self.assertEqual(self.disponible(), 3)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("125.29"))

    def test_envases_retorno_parcial_sin_doble_reembolso(self):
        from backend.routers import apartados_router as a

        datos = a.Envase(operacion=uuid4(), concepto="Botella", deposito=10, cantidad=2)
        folio = a.registrar_envase(datos, self.user)["folio"]
        retorno = a.Retorno(operacion=uuid4(), folio=folio, pendientes=2, cantidad=1)
        a.retornar(retorno, self.user)
        with self.assertRaises(HTTPException):
            a.retornar(retorno, self.user)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("110.29"))
        self.assertTrue(any(e["folio"]==folio and e["pendientes"]==1 for e in a.consultar(self.user)["envases"]))

    def test_cotizacion_pdf_mayoreo_y_conversion(self):
        from backend.routers import precios_router as precios
        import asyncio

        tarifa = precios.Tarifa(producto=self.producto, paquete=2, caja=4, minimo=2, mayoreo=10)
        precios.guardar_tarifa(tarifa, self.user)
        folio = uuid4()
        datos = ventas.Cotizacion(id=folio, revision=0, total=20, detalle=[dict(id_producto=self.producto, cantidad=2)])
        ventas.cotizacion(datos, self.user)
        self.assertEqual(self.stock(), 5)
        with self.assertRaises(HTTPException):
            ventas.pdf_cotizacion(folio, self.ajeno)
        pdf = ventas.pdf_cotizacion(folio, self.user)
        async def contenido():
            return b"".join([parte async for parte in pdf.body_iterator])
        self.assertTrue(asyncio.run(contenido()).startswith(b"%PDF"))
        req = ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=20, total_esperado=20,
                                       carrito=dict(id=folio, revision=1), detalle=self.detalle, intento_caja=uuid4())
        self.assertEqual(ventas.crear_venta(req, self.user)["total"], 20)
        self.assertEqual(self.stock(), 3)

    def test_estancados_y_demanda_por_dia_de_semana(self):
        from backend.routers import precios_router
        self.cur.execute("UPDATE producto SET creado_en=DATEADD(day,-95,?),stock_minimo=0 WHERE id_producto=?",
                         get_cdmx_now_naive(), self.producto)
        def sin_ventas():
            return [f for f in precios_router.consultar(self.user)["estancados"] if f["producto"] == self.ref]
        self.assertEqual(sin_ventas()[0]["dias_sin_venta"], 95)
        ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=30, detalle=self.detalle, intento_caja=uuid4()
        ), self.user)
        self.assertFalse(sin_ventas())
        self.cur.execute("UPDATE venta SET fecha=DATEADD(day,-7,fecha) WHERE id_venta IN "
                         "(SELECT id_venta FROM detalle_venta WHERE id_producto=?)", self.producto)
        tabla = abasto.reposicion(self.user, 90)
        fila = next(f for f in tabla["rows"] if f[0] == self.ref)
        valores = dict(zip(tabla["columns"], fila))
        self.assertEqual((valores["demanda_prevista"], valores["sugerido"]), (7, 4))
        from backend.routers import pedidos_router
        proveedor = self.cur.execute("INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref).fetchval()
        pedidos_router.guardar_pedido(self.cur, uuid4(), proveedor, self.empleado,
                                       [dict(id_producto=self.producto, cantidad=3, costo=9)])
        fila = next(f for f in abasto.reposicion(self.user, 90)["rows"] if f[0] == self.ref)
        self.assertEqual(fila[-1], 1)
        self.cur.execute("UPDATE venta SET fecha=DATEADD(day,-357,fecha) WHERE id_venta IN "
                         "(SELECT id_venta FROM detalle_venta WHERE id_producto=?)", self.producto)
        self.assertFalse(any(f[0] == self.ref for f in abasto.reposicion(self.user, 90)["rows"]))
        fila = next(f for f in abasto.reposicion(self.user, 90, True)["rows"] if f[0] == self.ref)
        valores = dict(zip(tabla["columns"], fila))
        self.assertEqual((valores["temporada_anterior"], valores["demanda_prevista"], valores["sugerido"]), (2, 1, 0))

    def test_margen_con_costo_historico_y_meta(self):
        from backend.routers import analisis_router as analisis

        self.cur.execute("UPDATE producto SET costo_promedio=5 WHERE id_producto=?", self.producto)
        ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=30, detalle=self.detalle, intento_caja=uuid4()
        ), self.user)
        self.cur.execute("UPDATE producto SET costo_promedio=8 WHERE id_producto=?", self.producto)
        hoy = get_cdmx_now_naive().date()
        analisis.guardar_meta(analisis.Meta(importe=200), self.user)
        datos = analisis.analizar(hoy.isoformat(), hoy.isoformat(), self.user)
        margen = next(m for m in datos["margenes"] if m["grupo"]=="productos" and m["nombre"]==self.ref)
        self.assertEqual((margen["ventas"], margen["costo"], margen["utilidad"]), (25, 10, 15))
        self.assertEqual(datos["meta"], 200)
        self.assertTrue(datos["horas"])
        self.assertEqual(len(datos["proyeccion"]), 7)
        self.assertEqual(len(datos["proyeccion_30"]), 30)
        self.assertEqual(datos["proyeccion_30"][:7], datos["proyeccion"])
        self.assertEqual(datos["proyeccion_30"][28]["previsto"], datos["proyeccion"][0]["previsto"])
        lunes, domingo = analisis.periodo_cerrado(hoy, "SEMANAL")
        self.assertEqual((lunes.weekday(), domingo.weekday(), (domingo-lunes).days), (0, 6, 6))
        self.assertLess(domingo, hoy)
        self.assertEqual(analisis.periodo_cerrado(hoy, "MENSUAL")[1], hoy.replace(day=1)-timedelta(days=1))

    def test_efectivo_respuesta_perdida_no_duplica_venta(self):
        intento = uuid4()
        req = ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=30,
                                       detalle=self.detalle, intento_caja=intento)
        venta = ventas.crear_venta(req, self.user)
        with self.assertRaises(HTTPException) as error:
            ventas.crear_venta(req, self.user)
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.stock(), 3)
        estado = ventas.consultar_intento(intento, self.user, Response())
        self.assertEqual((estado["id_venta"], estado["total"], estado["cambio"]), (venta["id_venta"], 25, 5))
        self.assertIsNone(ventas.consultar_intento(intento, self.ajeno, Response()))

    def test_point_recupera_id_perdido_sin_volver_a_enviar(self):
        req = self.configurar_point()
        self.no_red = True
        resp = ventas.iniciar_cobro(req, self.user)
        self.assertTrue(resp["requiere_id"])
        with self.assertRaises(HTTPException):
            ordenes.verificar(self.orden, self.user)
        self.assertEqual(self.stock(), 5)
        self.procesado = True
        self.assertEqual(ordenes.verificar(self.orden, self.user, recuperar=self.oid)["estado"], "PAGADA")
        self.assertEqual(self.stock(), 3)
        self.assertEqual(self.enviados, 1)

    def test_qr_sin_respuesta_se_consulta_y_al_vencer_recupera_el_carrito(self):
        datos = cobros.validar(cobros.Configuracion(tarjeta="CLIP", tarjeta_automatica=True))
        producto = dict(id_producto=self.producto, cantidad=2)
        carrito = carritos.Borrador(id=uuid4(), revision=0, detalle=[producto])
        carritos.guardar(carrito, self.empleado)
        req = ventas.VentaCreateRequest(
            metodo_pago="TARJETA", total_esperado=25, intento_caja=uuid4(),
            version_cobros=datos.version, detalle=self.detalle,
            carrito=carritos.Referencia(id=carrito.id, revision=1),
        )
        with (
            patch.object(cobros, "leer", return_value=datos),
            patch.object(pasarelas, "acceso", return_value="simulado"),
            patch.object(pasarelas, "crear", return_value=pasarelas.Solicitud(
                self.ref, "https://ejemplo.invalid",
            )) as crear,
            patch.object(pasarelas, "consultar", return_value=("VENCIDA", None)),
        ):
            orden = ventas.iniciar_cobro(req, self.user)["orden"]
            with self.assertRaises(HTTPException):
                ventas.iniciar_cobro(req, self.user)
            with self.assertRaises(HTTPException):
                ventas.crear_venta(ventas.VentaCreateRequest(
                    metodo_pago="EFECTIVO", pago_recibido=25, intento_caja=req.intento_caja,
                    detalle=self.detalle,
                ), self.user)
            crear.assert_called_once()
            resultado = ventas.consultar_intento(req.intento_caja, self.user, Response())
            self.assertEqual((resultado["orden"], resultado["estado"]), (orden, "PENDIENTE"))
            self.assertEqual(self.disponible(), 3)
            for _ in range(2):
                self.assertEqual(ordenes.verificar(orden, self.user)["estado"], "VENCIDA")
            self.assertEqual(self.disponible(), 5)
            guardado = next(f for f in carritos.listar(self.empleado) if f["id"].lower() == str(carrito.id))
            self.assertEqual((guardado["revision"], guardado["detalle"]), (2, [producto]))
            self.assertIsNone(guardado["cliente"])

    def venta_qr(self, proveedor, efectivo=0):
        self.enterContext(patch.object(autorizaciones, "confirmar_dueno"))
        self.enterContext(patch.object(pasarelas, "acceso", return_value="simulado"))
        datos = cobros.validar(cobros.Configuracion(tarjeta=proveedor, tarjeta_automatica=True))
        venta = ventas.VentaCreateRequest(
            metodo_pago="TARJETA", total_esperado=25, efectivo_mixto=efectivo,
            efectivo_separado=bool(efectivo), version_cobros=datos.version, detalle=self.detalle,
        )
        solicitud = pasarelas.Solicitud(self.ref, "https://ejemplo.invalid", "123")
        self.pago = str(uuid4().int)[:12] if proveedor == pasarelas.MP else self.ref[:10]
        with (
            patch.object(cobros, "leer", return_value=datos),
            patch.object(pasarelas, "crear", return_value=solicitud),
            patch.object(pasarelas, "consultar", return_value=("PAGADA", self.pago)),
        ):
            self.orden = ventas.iniciar_cobro(venta, self.user)["orden"]
            v = ordenes.verificar(self.orden, self.user)["id_venta"]
        datos = devoluciones.consultar(v, self.user)
        self.assertEqual(datos["proveedor"], proveedor)
        solicitud = devoluciones.Reembolso(
            password="clave-que-no-se-guarda", operacion=uuid4(), motivo="Prueba", revision=0,
            tipo="CANCELACION", confirmado=True, efectivo=efectivo, electronico=25-efectivo,
            id_turno=self.turno if efectivo else None,
            partidas=[dict(id_detalle=datos["partidas"][0]["id_detalle"], cantidad=2, reponer=True)],
        )
        return v, solicitud

    def pago_mp(self, devuelto=0):
        return dict(id=int(self.pago), collector_id=123, external_reference=self.orden,
                    status="approved", live_mode=True, currency_id="MXN", payment_type_id="credit_card",
                    transaction_amount=25, transaction_amount_refunded=devuelto)

    def test_mercado_pago_reembolsos_parciales(self):
        venta, req = self.venta_qr(pasarelas.MP)
        req.tipo = "DEVOLUCION"
        req.partidas[0].cantidad = 1
        req.electronico = Decimal("12.50")
        for paso in (0, 1):
            req.operacion = uuid4()
            req.revision = paso
            folio = int(str(uuid4().int)[:12])
            ref = dict(id=folio, status="approved", amount=12.5, payment_id=int(self.pago))
            with patch.object(pasarelas, "_api", side_effect=[
                self.pago_mp(paso*12.5), {"id": folio}, [ref],
            ]) as api:
                resultado = devoluciones.reembolsar(venta, req, self.user)
                self.assertEqual(resultado["electronico"], 12.5)
                self.assertEqual(api.call_args_list[1].args[3], {"amount": 12.5})
                self.assertEqual(api.call_args_list[1].kwargs["operacion"], req.operacion)
                self.assertEqual(self.stock(), 4+paso)
                with self.assertRaises(HTTPException):
                    devoluciones.reembolsar(venta, req, self.user)
                self.assertEqual(api.call_count, 3)

    def test_clip_mixto_no_duplica_reembolso_tras_timeout(self):
        venta, req = self.venta_qr(pasarelas.CLIP, 5)
        original = dict(payment_request_id=self.ref, status="CHECKOUT_COMPLETED",
                        amount=20, currency="MXN", receipt_no=self.pago)
        with patch.object(pasarelas, "_api", side_effect=[original, HTTPException(502, "timeout")]) as api:
            with self.assertRaises(HTTPException):
                devoluciones.reembolsar(venta, req, self.user)
            self.assertEqual(api.call_args_list[1].args[3]["reference"], {"type":"receipt", "id":self.pago})
            self.assertNotIn("clave-que-no-se-guarda", self.cur.execute(
                "SELECT solicitud FROM dbo.reembolso_proveedor WHERE id_venta=?", venta,
            ).fetchval())
            self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))
            turno = next(t for t in turnos.listar(self.user) if t["id_turno"] == self.turno)
            self.assertEqual((turno["disponible"], turno["reservado"]), (100.29, 5))
            self.assertEqual(self.stock(), 3)
            with self.assertRaises(HTTPException):
                turnos.cerrar(self.turno, turnos.Cierre(esperado=105.29, contado=105.29), self.user)
            with self.assertRaises(HTTPException):
                devoluciones.registrar(venta, req.model_copy(update={"referencia": "OTRO"}), self.user)
            with self.assertRaises(HTTPException):
                devoluciones.reembolsar(venta, req.model_copy(update={"operacion": uuid4()}), self.user)
            self.assertEqual(api.call_count, 2)
        consulta = devoluciones.ConsultaReembolso(operacion=req.operacion, externo=str(uuid4()))
        aprobado = dict(id=consulta.externo, status="approved", amount=20, currency="MXN",
                        reference={"type":"receipt","id":self.pago}, reason="Devolucion MiniSuper "+str(req.operacion))
        with patch.object(pasarelas, "_api", return_value=aprobado) as api:
            self.assertEqual(devoluciones.verificar(venta, consulta, self.user)["total"], 25)
            api.assert_called_once_with("CLIP", "simulado", "/refunds/" + consulta.externo)
            self.assertEqual(self.stock(), 5)
            self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))
            with self.assertRaises(HTTPException):
                devoluciones.verificar(venta, consulta, self.user)

    def test_pago_diferente_no_envia_reembolso(self):
        venta, req = self.venta_qr(pasarelas.MP)
        with patch.object(pasarelas, "_api", return_value=self.pago_mp(5)) as api:
            with self.assertRaises(HTTPException):
                devoluciones.reembolsar(venta, req, self.user)
            api.assert_called_once_with(pasarelas.MP, "simulado", "/v1/payments/"+self.pago)
        self.assertNotIn("pendiente", devoluciones.consultar(venta, self.user))
        self.assertEqual(self.stock(), 3)

    def test_reembolso_pendiente_solo_concilia_importe_y_pago_correctos(self):
        venta, req = self.venta_qr(pasarelas.MP)
        folio = int(str(uuid4().int)[:12])
        ref = dict(id=folio, status="approved", amount=25, payment_id=int(self.pago))
        with patch.object(pasarelas, "_api", side_effect=[self.pago_mp(), {"id":folio}, []]) as api:
            with self.assertRaises(HTTPException):
                devoluciones.reembolsar(venta, req, self.user)
            self.assertEqual(api.call_args_list[1].args[3], {})
        self.assertEqual(devoluciones.consultar(venta, self.user)["pendiente"]["externo"], str(folio))
        consulta = devoluciones.ConsultaReembolso(operacion=req.operacion)
        for cambio in (dict(payment_id=4), dict(amount=24), dict(status="pending"), dict(id=88)):
            with patch.object(pasarelas, "_api", return_value=[{**ref, **cambio}]), self.assertRaises(HTTPException):
                devoluciones.verificar(venta, consulta, self.user)
        self.assertEqual(self.stock(), 3)
        with patch.object(pasarelas, "_api", return_value=[ref]):
            devoluciones.verificar(venta, consulta, self.user)
        self.assertEqual(self.stock(), 5)

    def test_spei_mixto_consulta_duplicada_no_repite_venta(self):
        datos = cobros.validar(cobros.Configuracion(transferencia=True, spei_automatico=True))
        req = ventas.VentaCreateRequest(
            metodo_pago="TRANSFERENCIA", total_esperado=25, efectivo_mixto="4.98",
            efectivo_separado=True, version_cobros=datos.version, detalle=self.detalle,
        )
        solicitud = pasarelas.Solicitud(self.ref, "https://ejemplo.invalid", "123")
        with (
            patch.object(cobros, "leer", return_value=datos),
            patch.object(pasarelas, "acceso", return_value="simulado"),
            patch.object(pasarelas, "crear", return_value=solicitud) as proveedor,
            patch.object(pasarelas, "consultar", side_effect=[("PENDIENTE", None), ("PAGADA", self.ref)]) as consulta,
        ):
            orden = ventas.iniciar_cobro(req, self.user)["orden"]
            with self.assertRaises(HTTPException) as error:
                cobros.guardar(cobros.Configuracion(transferencia=True, spei_automatico=True, mp_token="simulado"))
            self.assertEqual(error.exception.status_code, 409)
            self.cur.execute("UPDATE dbo.orden_cobro SET creada=DATEADD(minute,-1,creada) WHERE orden=?", orden)
            self.assertIn(orden, [f.orden for f in ordenes.por_verificar()])
            self.assertEqual(proveedor.call_args.args[-1], Decimal("20.02"))
            self.assertEqual(ordenes.verificar(orden, self.user)["estado"], "PENDIENTE")
            self.assertEqual(self.stock(), 5)
            with self.assertRaises(HTTPException):
                turnos.cerrar(self.turno, turnos.Cierre(esperado="100.29", contado="100.29"), self.user)
            folio = ordenes.verificar(orden, self.user)["id_venta"]
            self.assertEqual(folio, ordenes.verificar(orden, self.user)["id_venta"])
            self.assertEqual(consulta.call_count, 2)
            self.assertTrue(any(o["id_venta"] == folio for o in ordenes.recientes(self.user)))
            self.assertFalse(any(f.orden == orden for f in ordenes.por_verificar()))
        self.assertEqual(self.stock(), 3)
        self.assertEqual(self.pagos(folio), {"EFECTIVO": Decimal("4.98"), "TRANSFERENCIA": Decimal("20.02")})

    def test_lotes_salida_por_caducidad_y_merma(self):
        hoy = get_cdmx_now_naive().date()
        def asignar(codigo, dias, cantidad, saldo):
            return abasto.asignar(abasto.Asignar(
                producto=self.producto, codigo=codigo, caducidad=hoy+timedelta(days=dias),
                cantidad=cantidad, sin_asignar=saldo,
            ), self.user)["id_lote"]
        self.cur.execute("UPDATE producto SET precio_compra=3.15,stock_minimo=8 WHERE id_producto=?", self.producto)
        vencido = asignar("A", -1, 2, 5)
        tardio = asignar("B", 80, 2, 3)
        temprano = asignar("C", 1, 1, 1)
        ofertas = {f["id_lote"]: f.get("descuento_sugerido") for f in abasto.consultar(self.user)["lotes"]}
        self.assertEqual((ofertas[vencido], ofertas[temprano], ofertas[tardio]), (None, 30, None))
        with self.assertRaises(HTTPException):
            asignar("C", 1, 1, 1)
        req = ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=100, detalle=self.detalle)
        req.detalle[0].cantidad = 4
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, self.user)
        req.detalle[0].cantidad = 2
        ventas.crear_venta(req, self.user)
        saldos = self.cur.execute(
            "SELECT id_lote,saldo FROM dbo.lote_producto WHERE id_producto=?", self.producto,
        ).fetchall()
        self.assertEqual(dict(saldos), {vencido: 2, tardio: 1, temprano: 0})
        operaciones.crear_ajuste(operaciones.AjustePayload(
            id_producto=self.producto, cantidad=2, tipo="MERMA", nota="Caducado", id_lote=vencido,
        ), self.user)
        self.assertEqual(self.stock(), 1)
        tabla = abasto.perdidas(self.user)["tabla"]
        self.assertEqual(next(f for f in tabla["rows"] if f[1] == self.ref)[-1], 6.3)
        from backend.routers import analisis_router
        analisis = analisis_router.analizar(hoy.isoformat(), hoy.isoformat(), self.user)
        margen = next(m for m in analisis["margenes"] if m["grupo"] == "productos" and m["nombre"] == self.ref)
        self.assertEqual(margen["mermas"], 6.3)
        self.assertAlmostEqual(margen["utilidad_tras_mermas"], margen["utilidad"] - 6.3)
        filas = abasto.reposicion(self.user)["rows"]
        self.assertEqual(next(f for f in filas if f[0] == self.ref)[-1], 7)
        self.assertNotIn("total", abasto.perdidas(self.ajeno))

    def test_compras_con_lote_y_caducidad(self):
        proveedor = self.cur.execute(
            "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref,
        ).fetchval()
        item = ventas.DetalleCompraItem(
            id_producto=self.producto, cantidad=10, costo=3, lote="L1",
            caducidad=get_cdmx_now_naive().date() - timedelta(days=1),
        )
        req = ventas.CompraCreateRequest(id_proveedor=proveedor, detalle=[item])
        with self.assertRaises(HTTPException):
            ventas.crear_compra(req, self.user)
        item.caducidad += timedelta(days=10)
        ventas.crear_compra(req, self.user)
        self.assertEqual(self.stock(), 15)
        self.assertEqual(self.cur.execute(
            "SELECT saldo FROM dbo.lote_producto WHERE id_producto=?", self.producto,
        ).fetchval(), 10)

    def resumen(self):
        hoy = get_cdmx_now_naive().date()
        return fin.consultar(self.user, hoy, hoy)["resumen"]

    def test_traspaso_por_lote_conserva_total_en_tres_sucursales(self):
        antes = panel.avisos_dueno()
        a,b = [sedes.crear(sedes.Sucursal(nombre=self.ref+n), self.user)["id"] for n in ("A","B")]
        lote = abasto.asignar(abasto.Asignar(
            producto=self.producto, codigo=self.ref, cantidad=4, sin_asignar=5,
            caducidad=get_cdmx_now_naive().date()+timedelta(days=3),
        ), self.user)["id_lote"]
        def mover(origen, destino, cantidad, lote=lote):
            t = sedes.Traspaso(operacion=uuid4(), origen=origen, destino=destino, producto=self.producto,
                               motivo="Reposición", lote=lote, cantidad=cantidad)
            self.assertEqual(sedes.transferir(t, self.user), sedes.transferir(t, self.user))
            filas = sedes.consultar(self.user)["existencias"]
            self.assertEqual(sum(f["cantidad"] for f in filas if f["id_producto"]==self.producto), 5)
        with self.assertRaises(HTTPException):
            mover(1,a,2,None)
        mover(1,a,4)
        avisos = panel.avisos_dueno()
        self.assertEqual(avisos["sucursales"], antes["sucursales"] + 1)
        self.assertEqual(avisos["proximos"], antes["proximos"])
        self.assertEqual(self.stock(), 1)
        mover(a,b,2)
        with self.assertRaises(HTTPException):
            mover(a,1,3)
        self.cur.execute("UPDATE dbo.lote_producto SET caducidad=? WHERE id_lote=?",
                         get_cdmx_now_naive().date() - timedelta(days=1), lote)
        with self.assertRaises(HTTPException):
            mover(b,a,1)
        mover(b,1,2)
        mover(a,1,2)
        self.assertEqual(panel.avisos_dueno()["vencidos"], antes["vencidos"] + 1)
        mover(1,a,1,None)
        self.assertEqual(self.stock(), 4)
        self.assertEqual(self.cur.execute("SELECT saldo FROM lote_producto WHERE id_lote=?", lote).fetchval(),4)

    def test_diagnostico_comprueba_metodos_sin_crear_orden(self):
        datos = cobros.Ajustes(tarjeta="MERCADO_PAGO", tarjeta_automatica=True,
                              transferencia=True, spei_automatico=True)
        medios = [dict(status="active", payment_type_id="credit_card")]
        with patch.object(cobros, "leer", return_value=datos), patch.object(
            pasarelas, "acceso", return_value=self.ref
        ), patch.object(pasarelas, "_api", return_value=medios) as servicio:
            with self.assertRaises(HTTPException):
                configuracion.comprobar_cobros("CLIP", self.user)
            servicio.assert_not_called()
            with self.assertRaises(HTTPException):
                configuracion.comprobar_cobros("MERCADO_PAGO", self.user)
            medios.append(dict(status="active", payment_type_id="bank_transfer"))
            mensaje = configuracion.comprobar_cobros("MERCADO_PAGO", self.user)["mensaje"]
            self.assertIn("transferencia", mensaje)
            self.assertNotIn(self.ref, mensaje)
            self.assertEqual(servicio.call_count, 2)
            for llamada in servicio.call_args_list:
                self.assertEqual(llamada.args, ("MERCADO_PAGO", self.ref, "/v1/payment_methods"))

    def test_granel_menor_a_un_peso_y_limites_de_precio(self):
        self.cur.execute("UPDATE producto SET unidad_medida='granel',precio_venta=0.80,stock=2000 "
                         "WHERE id_producto=?", self.producto)
        cajero = {**self.user, "rol": "CAJERO"}
        venta = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=1, total_esperado="0.80",
            detalle=[dict(id_producto=self.producto, cantidad=1000, precio=0.80)],
        ), cajero)
        self.assertEqual((venta["total"], venta["cambio"]), (0.80, 0.20))
        with self.assertRaises(HTTPException) as error:
            ventas.crear_venta(ventas.VentaCreateRequest(
                metodo_pago="EFECTIVO", pago_recibido=1,
                detalle=[dict(id_producto=self.producto, cantidad=1, precio=10**9)],
            ), self.user)
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(self.stock(), 1000)

    def test_unidad_del_historial_no_cambia_al_editar_catalogo(self):
        catalogos.editar_registro("productos", self.producto, {"unidad_medida": "granel"}, self.user)
        catalogos.editar_registro("productos", self.producto, {"unidad_medida": "pieza"}, self.user)
        venta = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)
        with self.assertRaises(HTTPException) as error:
            catalogos.editar_registro("productos", self.producto, {"unidad_medida": "granel"}, self.user)
        self.assertEqual(error.exception.status_code, 409)
        cols, filas = historial.fetch_sale_detail(venta["id_venta"])
        detalle = dict(zip(cols, filas[0]))
        self.assertEqual((detalle["unidad_medida"], detalle["cantidad"], detalle["precio"]), ("pieza", 2, 12.5))

    def test_costo_por_caja_se_conserva_al_vender_todas_las_piezas(self):
        proveedor = self.cur.execute(
            "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref,
        ).fetchval()
        self.cur.execute("UPDATE producto SET stock=0 WHERE id_producto=?", self.producto)
        for piezas, costo in ((3, "10"), (6, "20"), (12, "100"), (24, "199.99"), (100, "1.39"), (1000, "199.99")):
            with self.subTest(piezas=piezas):
                antes = self.resumen()
                compra = ventas.crear_compra(ventas.CompraCreateRequest(
                    id_proveedor=proveedor, detalle=[dict(id_producto=self.producto, cantidad=1,
                    tipo_unidad_compra="caja", piezas_por_unidad=piezas, costo=costo)],
                ), self.user)
                self.assertEqual(self.stock(), piezas)
                self.assertEqual(compra["total"], float(costo))
                for n in (1, piezas-1):
                    ventas.crear_venta(ventas.VentaCreateRequest(
                        metodo_pago="EFECTIVO", pago_recibido=n*12.50,
                        detalle=[dict(id_producto=self.producto, cantidad=n, precio=12.50)],
                    ), self.user)
                self.assertEqual(self.stock(), 0)
                self.assertAlmostEqual(self.resumen()["costo"] - antes["costo"], float(costo))

    def test_margenes_por_grupo_concilian_con_finanzas_y_reporte(self):
        from backend.routers import analisis_router

        dia = get_cdmx_now_naive().date().isoformat()
        antes = self.resumen()
        detalle = []
        for i in range(10):
            producto = self.cur.execute(
                "INSERT producto(nombre,precio_venta,precio_compra,unidad_medida,id_categoria,stock) "
                "OUTPUT INSERTED.id_producto SELECT ?,15,5,'granel',id_categoria,2000 "
                "FROM producto WHERE id_producto=?", self.ref + str(i), self.producto,
            ).fetchval()
            detalle.append(dict(id_producto=producto, cantidad=1501, precio=15))
        ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=230, detalle=detalle,
        ), self.user)
        resumen = self.resumen()
        self.assertAlmostEqual(resumen["costo"] - antes["costo"], 75.05)
        utilidad = reportes.fetch_sales_summary(dia, dia)["utilidad"]
        margenes = analisis_router.analizar(dia, dia, self.user)["margenes"]
        for grupo in ("productos", "categorias", "proveedores"):
            filas = [f for f in margenes if f["grupo"] == grupo]
            for campo, esperado in (("costo", resumen["costo"]), ("ventas", resumen["ventas"]),
                                    ("utilidad", utilidad)):
                self.assertAlmostEqual(sum(f[campo] for f in filas), esperado, (grupo, campo))

    def test_conciliacion_granel_panel_reporte_utilidad_excel_y_ticket(self):
        from backend.routers import exportes_router as exportes, reportes_router, analisis_router
        from backend.routers import timbrado_router as timbrado

        hoy = get_cdmx_now_naive().date()
        dia = hoy.isoformat()
        self.cur.execute(
            "UPDATE producto SET unidad_medida='granel',stock=2000,stock_minimo=600,"
            "precio_venta=15,precio_compra=5 WHERE id_producto=?", self.producto,
        )
        inicial = reportes.datos_reporte(dia, dia)
        venta = ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=30,
            detalle=[dict(id_producto=self.producto, cantidad=1501, precio=15)],
        ), self.user)
        self.assertEqual((venta["total"], venta["cambio"], self.stock()), (22.52, 7.48, 499))
        folio = venta["id_venta"]
        html = tickets.build_sale_ticket_html(folio, "Caja")
        qr = ventas.ticket_qr(folio, dict(self.user, nombre="Caja"))
        self.assertEqual(qr["total"], 1)
        self.assertTrue(qr["qr"].startswith("data:image/svg+xml;base64,"))
        self.assertIn("1.501 kg", html)
        self.assertIn("$22.52", html)
        linea = timbrado._partidas(self.cur, folio)[0]
        item = timbrado._concepto(linea, timbrado.Concepto(id=linea.id_detalle, clave="12345678", iva="16"))
        self.assertEqual((item["Quantity"], item["UnitCode"], item["Total"]), (1.501, "KGM", 22.52))
        self.assertAlmostEqual(item["Subtotal"] + item["Taxes"][0]["Total"], 22.52)
        vista = reportes_router.comparativo(self.user, dia, dia)
        tablero = reportes.fetch_dashboard_metrics()
        finanzas = self.resumen()
        self.assertAlmostEqual(vista["ventas"]["total"] - inicial["sales"]["total"], 22.52)
        self.assertAlmostEqual(vista["corte_actual"]["total"] - inicial["cash"]["total"], 22.52)
        self.assertEqual(tablero["total_hoy"], tablero["chart_week"][-1][1])
        self.assertEqual(tablero["total_hoy"], finanzas["ventas"])
        self.assertEqual(tablero["ticket_promedio"], vista["ventas"]["ticket_promedio"])
        self.assertEqual(finanzas["cobrado"], vista["corte_actual"]["total"])
        self.assertAlmostEqual(vista["utilidad"], finanzas["ventas"] - finanzas["costo"])
        analisis = analisis_router.analizar(dia, dia, self.user)
        producto = next(p for p in analisis["margenes"] if p["grupo"] == "productos" and p["nombre"] == self.ref)
        self.assertEqual((producto["ventas"], producto["costo"], producto["utilidad"]), (22.52, 7.51, 15.01))
        self.assertEqual(len(inventario.productos(self.ref, "LOW")[1]), 1)
        self.assertEqual(len(vista["inventario"]["low_rows"]), tablero["stock_bajo"] + tablero["agotados"])
        datos = exportes._recoger_datos("reporte", dia, dia)
        libro = load_workbook(BytesIO(exportes._workbook_bytes(exportes._construir_workbook("reporte", datos, dia, dia))))
        self.assertEqual(dict(list(libro["Comparativo"].values)[1:]), {
            "Ventas netas": finanzas["ventas"], "Compras": vista["compras"]["total"], "Utilidad bruta": vista["utilidad"],
        })
        self.assertEqual(len(libro["Resumen"]._charts), 1)
        self.assertTrue(exportes._pdf_bytes("reporte", datos, dia, dia).startswith(b"%PDF"))

        # Aísla la venta del ranking diario cuando ya hay diez productos con mayor importe.
        fecha = self.cur.execute("SELECT DATEADD(day, 1, MAX(fecha)) FROM dbo.venta").fetchval()
        self.cur.execute("UPDATE dbo.venta SET fecha=? WHERE id_venta=?", fecha, folio)
        dia = fecha.date().isoformat()
        datos = exportes._recoger_datos("ventas", dia, dia)
        libro = exportes._construir_workbook("ventas", datos, dia, dia)
        self.assertIn((self.ref, 1.501, 22.52, "kg"), list(libro["Top ventas"].values))

    def test_inventario_compartido_respeta_filtros_y_stock_oculto(self):
        cols, filas = inventario.productos(self.ref, "LOW")
        self.assertEqual([r[cols.index("id_producto")] for r in filas], [self.producto])
        self.assertFalse(inventario.productos(self.ref, "OUT")[1])
        self.assertFalse(inventario.productos(self.ref, inactivos=True)[1])
        self.assertNotIn("stock", inventario.consulta_productos(self.ref, ver_stock=False)[0])
        self.assertIn("stock", inventario.consulta_productos(self.ref)[0])
        self.assertEqual(inventario.movimientos()[0], inventario.MOVIMIENTOS_COLS)
        base = reportes.metricas_stock()
        self.cur.execute("UPDATE producto SET stock=0 WHERE id_producto=?", self.producto)
        self.assertEqual(len(inventario.productos(self.ref, "OUT")[1]), 1)
        cambios = reportes.metricas_stock()
        self.assertEqual(cambios["stock_bajo"], base["stock_bajo"] - 1)
        self.assertEqual(cambios["agotados"], base["agotados"] + 1)
        panel_dueno = reportes.fetch_dashboard_metrics()
        self.assertEqual(cambios, {k: panel_dueno[k] for k in cambios})

    def test_catalogos_conservan_clave_al_desactivar_y_reactivar(self):
        from backend.catalogos import CATALOGOS

        def aparece(inactivos=False):
            tabla = catalogos.listar("productos", self.user, inactivos=inactivos, completo=True)
            indice = tabla["columns"].index("id")
            return any(fila[indice] == self.producto for fila in tabla["rows"])

        self.assertTrue(aparece())
        self.cur.execute("UPDATE producto SET eliminado=1, id_estatus=2 WHERE id_producto=?", self.producto)
        self.assertTrue(aparece(inactivos=True))
        self.assertFalse(aparece())
        self.cur.execute(CATALOGOS["productos"]["reactivar"], self.producto)
        self.assertTrue(aparece())
        self.assertFalse(aparece(inactivos=True))

    def test_catalogo_paginado_incluye_productos_posteriores_al_millar(self):
        from backend.routers import catalogos_router

        self.cur.execute("""
            WITH numeros AS (
                SELECT TOP 1001 ROW_NUMBER() OVER (ORDER BY object_id) AS n
                FROM sys.all_objects
            )
            INSERT producto(nombre, precio_venta, id_categoria, stock)
            SELECT CONCAT(?, n), 12.50, p.id_categoria, 5
            FROM numeros CROSS JOIN producto p WHERE p.id_producto=?;
        """, self.ref, self.producto)
        ultimo = self.cur.execute(
            "SELECT MAX(id_producto) FROM producto WHERE nombre LIKE ?", self.ref + "%"
        ).fetchval()
        self.assertIsNotNone(ultimo)
        tabla = catalogos_router.listar("productos", self.user, completo=True)
        indice = tabla["columns"].index("id")
        self.assertIn(ultimo, {fila[indice] for fila in tabla["rows"]})
        limitada = catalogos_router.listar("productos", self.user)
        self.assertEqual(limitada["total"], 1000)
        self.assertNotIn(ultimo, {fila[indice] for fila in limitada["rows"]})

    def test_promociones_eligen_el_mayor_descuento_y_redondean_centavos(self):
        hoy = get_cdmx_now_naive().date()
        for tipo, valor in (("FIJO", 1), ("PORCENTAJE", 5)):
            promo = self.cur.execute(
                "INSERT promocion(nombre,tipo,valor,fecha_inicio,fecha_fin,activa) "
                "OUTPUT INSERTED.id_promocion VALUES (?,?,?,?,?,1)",
                self.ref + tipo, tipo, valor, hoy, hoy,
            ).fetchval()
            self.cur.execute(
                "INSERT promocion_detalle(id_promocion,id_producto,cantidad_min) VALUES (?,?,1)",
                promo, self.producto,
            )
        for cantidad, tipo, importe in [(1, "FIJO", "1.00"), (3, "PORCENTAJE", "1.88")]:
            promo = ventas._mejor_promocion(self.cur, self.producto, cantidad, Decimal("12.50"), "pieza")
            self.assertEqual(promo["tipo"], tipo)
            self.assertEqual(promo["descuento_aplicado"], Decimal(importe))

    def test_sincronizar_sucursales_sin_duplicar_inventario(self):
        import json
        from tempfile import TemporaryDirectory
        from cryptography.fernet import Fernet
        from backend import red
        from scripts import servidor_sucursales as central

        origen = self.stock()
        claves = {"Matriz": uuid4().hex, "Norte": uuid4().hex}
        with TemporaryDirectory() as carpeta, patch.dict(os.environ, {
            "MINISUPER_SUCURSALES": json.dumps(claves), "MINISUPER_ARCHIVO_RED": carpeta + "/red.db",
        }), patch.object(pasarelas, "_cifrado", return_value=Fernet(Fernet.generate_key())):
            def peticion(cuenta, ruta, datos, **kwargs):
                self.assertEqual(ruta, "/sincronizar")
                self.assertNotIn("empleado", datos)
                credencial = central.HTTPAuthorizationCredentials(scheme="Bearer", credentials=cuenta["token"])
                return central.sincronizar(red.Resumen(**datos), central.identificar(credencial)).model_dump(mode="json")

            segunda = red.resumen()
            segunda.productos[0].cantidad = 500
            central.sincronizar(segunda, "Norte")
            cuenta = red.Conexion(url="https://ejemplo.test", token=claves["Matriz"])
            with patch.object(red.servidor, "solicitar", side_effect=peticion):
                self.assertEqual(red.conectar(cuenta, self.user)["local"], "Matriz")
                red.actualizar(self.user)
            with patch.object(red.servidor, "solicitar", side_effect=HTTPException(502)), self.assertRaises(HTTPException):
                red.actualizar(self.user)
            sedes = red.estado(self.user)["red"].sedes
            self.assertEqual([(s.sede, s.productos[0].cantidad) for s in sedes], [("Norte", 500)])
            self.assertEqual(self.stock(), origen)
            red.desconectar(self.user)
            self.assertFalse(red.sincronizar())

    def test_asistente_consultas_locales(self):
        for pregunta, ruta in [("¿Cuánto gané ayer?", "/finanzas"), ("¿Qué comprar?", "/abasto"),
                               ("¿Qué vence?", "/abasto"), ("Productos más vendidos del mes", "/reportes"),
                               ("Pronóstico de 30 días", "/reportes"), ("Desconocido", "/control")]:
            respuesta = panel.consultar(panel.Consulta(pregunta=pregunta), self.user)
            self.assertEqual(respuesta["ruta"], ruta)
            if "30" in pregunta:
                self.assertEqual(respuesta["filas"][0]["días"], 30)

    def test_favoritos_por_cajero(self):
        self.assertEqual(ventas.marcar_favorito(self.producto, True, self.user), [self.producto])
        self.assertEqual(ventas.favoritos(self.user), [self.producto])
        self.assertEqual(ventas.favoritos(self.ajeno), [])
        self.assertEqual(ventas.marcar_favorito(self.producto, False, self.user), [])

    def test_precio_paquete_con_horario_nocturno(self):
        ahora = get_cdmx_now_naive()
        datos = dict(nombre=self.ref, tipo="PAQUETE", valor=20, hora_inicio="21:00", hora_fin="02:00",
                     activa=True, id_producto=self.producto, cantidad_min=2, fecha_inicio=ahora.date(),
                     fecha_fin=ahora.date())
        with self.assertRaises(HTTPException):
            catalogos.crear_registro("promociones", {**datos, "cantidad_min": 1}, self.user)
        catalogos.crear_registro("promociones", datos, self.user)
        for hora in (1, 2, 3, 20, 21, 23):
            with patch.object(ventas.fechas, "get_cdmx_now_naive", return_value=ahora.replace(hour=hora, minute=0)):
                promo = ventas._mejor_promocion(self.cur, self.producto, 5, Decimal("12.50"), "pieza")
                if hora in (3, 20):
                    self.assertIsNone(promo)
                else:
                    self.assertEqual(promo["descuento_aplicado"], 10)

    def test_promociones_por_grupo_completo_hora_local_y_sin_granel(self):
        hoy = get_cdmx_now_naive().date()
        promo = self.cur.execute(
            "INSERT dbo.promocion(nombre,tipo,valor,fecha_inicio,fecha_fin,activa) "
            "OUTPUT INSERTED.id_promocion VALUES (?,'3X2',1,?,?,1)", self.ref, hoy, hoy,
        ).fetchval()
        self.cur.execute("INSERT dbo.promocion_detalle(id_promocion,id_producto,cantidad_min) VALUES (?,?,1)",
                         promo, self.producto)
        def descuento(n, unidad="pieza"):
            return ventas._mejor_promocion(self.cur, self.producto, n, Decimal("12.5"), unidad)
        self.assertIsNone(descuento(2))
        self.assertIsNone(descuento(1000, "granel"))
        self.assertEqual(descuento(7)["descuento_aplicado"], 25)
        self.cur.execute("UPDATE promocion SET tipo='2X1' WHERE id_promocion=?", promo)
        self.assertEqual(descuento(5)["descuento_aplicado"], Decimal("25.00"))
        with patch.object(ventas.fechas, "get_cdmx_now_naive", return_value=get_cdmx_now_naive()+timedelta(days=1)):
            self.assertIsNone(descuento(5))
        req = ventas.VentaCreateRequest(metodo_pago="EFECTIVO", pago_recibido=25, total_esperado=12.5,
                                        detalle=self.detalle)
        self.assertEqual(ventas.crear_venta(req, self.user)["cambio"], 12.5)
        self.assertEqual(self.stock(), 3)

    def test_canje_y_reverso_de_puntos_por_devolucion_parcial(self):
        cliente = self.cur.execute("INSERT cliente(nombre) OUTPUT INSERTED.id_cliente VALUES (?)", self.ref).fetchval()
        fin.monedero(fin.Monedero(cliente=cliente, anterior=0, porcentaje=10), self.user)
        def saldo():
            return ventas.monedero(cliente, self.user)["saldo"]
        req = ventas.VentaCreateRequest(id_cliente=cliente, metodo_pago="EFECTIVO", pago_recibido=25,
                                        total_esperado=25, detalle=self.detalle)
        ventas.crear_venta(req, self.user)
        self.assertEqual(saldo(), 250)
        req.puntos = 251
        req.total_esperado = Decimal("22.49")
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, self.user)
        self.assertEqual(self.stock(), 3)
        req.puntos = 125
        req.total_esperado = Decimal("23.75")
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, self.ajeno)
        v = ventas.crear_venta(req, self.user)["id_venta"]
        self.assertEqual(saldo(), 362)
        self.assertIn("Puntos canjeados", tickets.build_sale_ticket_html(v, "Cajero"))
        p = devoluciones.consultar(v, self.user)["partidas"][0]
        for rev, importe, esperado in [(0, "11.88", 305), (1, "11.87", 250)]:
            datos = devoluciones.Confirmacion(
                tipo="DEVOLUCION", revision=rev, id_turno=self.turno, motivo="Revisión",
                operacion=uuid4(), efectivo=importe, electronico=0, confirmado=True,
                partidas=[dict(id_detalle=p["id_detalle"], cantidad=1, reponer=True)],
            )
            devoluciones.registrar(v, datos, self.user)
            self.assertEqual(saldo(), esperado)

    def test_credito_no_entra_en_caja_abono_y_cancelacion(self):
        cliente = self.cur.execute("INSERT cliente(nombre) OUTPUT INSERTED.id_cliente VALUES (?)", self.ref).fetchval()
        self.cur.execute("UPDATE producto SET precio_compra=3.50 WHERE id_producto=?", self.producto)
        antes = self.resumen()
        req = ventas.VentaCreateRequest(metodo_pago="CREDITO", total_esperado=25, id_cliente=cliente, detalle=self.detalle)
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, self.user)
        fin.autorizar(fin.Linea(cliente=cliente, limite=30, anterior=0), self.user)
        venta = ventas.crear_venta(req, self.user)
        v = venta["id_venta"]
        self.assertEqual(venta["pago_recibido"], 0)
        with self.assertRaises(HTTPException):
            ventas.crear_venta(req, self.user)
        self.assertEqual(self.stock(), 3)
        self.cur.execute("UPDATE producto SET precio_compra=20 WHERE id_producto=?", self.producto)
        despues = self.resumen()
        self.assertAlmostEqual(despues["utilidad"]-antes["utilidad"], 18)
        self.assertEqual(despues["flujo"], antes["flujo"])
        dia = get_cdmx_now_naive().date().isoformat()
        datos = reportes.datos_reporte(dia, dia)
        self.assertAlmostEqual(datos["sales"]["total"] - antes["ventas"], 25)
        self.assertEqual(datos["cash"]["total"], antes["cobrado"])
        abono = fin.Movimiento(operacion=uuid4(), tipo="ABONO", documento=v, importe=15, turno=self.turno, concepto="Anticipo")
        for _ in range(2):
            fin.registrar(abono, self.user)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("115.29"))
        self.assertIn("Saldo actual", tickets.build_sale_ticket_html(v, "QA"))
        self.assertAlmostEqual(self.resumen()["flujo"]-antes["flujo"], 15)
        with self.assertRaises(HTTPException):
            fin.registrar(abono.model_copy(update=dict(operacion=uuid4())), self.user)
        p = devoluciones.consultar(v, self.user)["partidas"][0]
        cancelar = devoluciones.Confirmacion(
            tipo="CANCELACION", revision=0, id_turno=self.turno, motivo="Corrección",
            operacion=uuid4(), efectivo=15, credito=10, electronico=0, confirmado=True,
            partidas=[dict(id_detalle=p["id_detalle"], cantidad=2, reponer=True)],
        )
        devoluciones.registrar(v, cancelar, self.user)
        self.assertEqual(self.stock(), 5)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))
        self.assertEqual(self.cur.execute("SELECT saldo FROM dbo.v_saldo_cliente WHERE id_venta=?", v).fetchval(), 0)
        for campo in ("flujo", "utilidad", "ventas"):
            self.assertEqual(self.resumen()[campo], antes[campo])

    def test_proveedor_a_credito_gasto_y_flujo(self):
        antes = self.resumen()
        proveedor = self.cur.execute("INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref).fetchval()
        req = ventas.CompraCreateRequest(id_proveedor=proveedor, a_credito=True,
            detalle=[dict(id_producto=self.producto, cantidad=3, costo=5)])
        compra = ventas.crear_compra(req, self.user)["id_compra"]
        self.assertEqual(self.resumen()["flujo"], antes["flujo"])
        pago = fin.Movimiento(tipo="PROVEEDOR", importe=10, concepto="Factura", referencia=self.ref,
                              operacion=uuid4(), documento=compra)
        fin.registrar(pago, self.user)
        self.assertEqual(self.cur.execute("SELECT saldo FROM dbo.v_saldo_proveedor WHERE id_compra=?", compra).fetchval(), 5)
        with self.assertRaises(HTTPException):
            fin.registrar(pago.model_copy(update=dict(operacion=uuid4(), importe=1)), self.user)
        gasto = fin.Movimiento(tipo="GASTO", importe="5.09", turno=self.turno, operacion=uuid4(), concepto="Renta")
        fin.registrar(gasto, self.user)
        despues = self.resumen()
        self.assertAlmostEqual(antes["flujo"]-despues["flujo"], 15.09)
        self.assertAlmostEqual(antes["utilidad"]-despues["utilidad"], 5.09)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("95.20"))
        hoy = get_cdmx_now_naive().date()
        libro = load_workbook(BytesIO(fin.descargar(self.user, hoy, hoy).body))
        self.assertEqual(libro["Resultados"]["B13"].value, despues["flujo"])
        self.assertEqual(len(libro.sheetnames), 6)

    def test_compra_de_cajas_suma_piezas_y_prorratea_costo(self):
        proveedor = self.cur.execute(
            "INSERT proveedor(nombre) OUTPUT INSERTED.id_proveedor VALUES (?)", self.ref,
        ).fetchval()
        item = ventas.DetalleCompraItem(
            id_producto=self.producto, cantidad=3, costo=100, tipo_unidad_compra="caja",
            piezas_por_unidad=12, lote="C1", caducidad=get_cdmx_now_naive().date() + timedelta(days=15),
        )
        req = ventas.CompraCreateRequest(id_proveedor=proveedor, detalle=[item])
        compra = ventas.crear_compra(req, self.user)
        self.assertEqual(compra["total"], 300)
        self.assertEqual(self.stock(), 41)
        self.assertEqual(self.cur.execute(
            "SELECT saldo FROM dbo.lote_producto WHERE id_producto=?", self.producto,
        ).fetchval(), 36)
        self.assertEqual(tuple(self.cur.execute(
            "SELECT cantidad,costo,tipo_unidad_compra FROM detalle_compra WHERE id_compra=?", compra["id_compra"],
        ).fetchone()), (36, Decimal("8.333333"), "caja x12"))
        self.cur.execute("UPDATE producto SET unidad_medida='granel' WHERE id_producto=?", self.producto)
        with self.assertRaises(HTTPException):
            ventas.crear_compra(req, self.user)
        self.assertEqual(self.stock(), 41)

    def test_excel_precios_conserva_stock_y_rechaza_vista_obsoleta(self):
        libro = load_workbook(BytesIO(carga.plantilla(self.user).body))
        hoja = libro["Productos"]
        codigo = "000" + self.ref[:9]
        for j, valor in enumerate([codigo, self.ref, self.ref, "pieza", 3, 5.99, 9, 2], 1):
            hoja.cell(2, j).value = valor

        def revisar():
            archivo = BytesIO()
            libro.save(archivo)
            archivo.seek(0)
            return carga.Importacion(filas=carga.previsualizar(UploadFile(archivo), self.user))

        with self.assertRaises(HTTPException) as error:
            revisar()
        self.assertEqual(error.exception.status_code, 409)
        hoja["B2"] = self.ref + " otro"
        self.assertEqual(carga.importar(revisar(), self.user)["altas"], 1)
        hoja["G2"] = hoja["H2"] = 0
        hoja["F2"] = 7.25
        vista = revisar()
        self.assertEqual(carga.importar(vista, self.user)["actualizados"], 1)
        with self.assertRaises(HTTPException) as conflicto:
            carga.importar(vista, self.user)
        self.assertEqual(conflicto.exception.status_code, 409)
        self.assertEqual(tuple(self.cur.execute(
            "SELECT stock,stock_minimo,precio_venta FROM producto WHERE codigo_barras=?", codigo,
        ).fetchone()), (9, 2, Decimal("7.25")))
        etiquetas = carga.Etiquetas(productos=[vista.filas[0].id], copias=15)
        self.assertTrue(carga.etiquetas(etiquetas, self.user).body.startswith(b"%PDF"))
        etiquetas.formato = "grande"
        self.assertTrue(carga.etiquetas(etiquetas, self.user).body.startswith(b"%PDF"))
        hoja["F2"] = "=2+3"
        with self.assertRaises(HTTPException):
            revisar()
