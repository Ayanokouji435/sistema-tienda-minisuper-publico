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
    Version="4.0" TipoDeComprobante="I" Moneda="MXN" Total="25.00" Sello="simulado">
    <c:Emisor Rfc="AAA010101AAA" Nombre="Tienda de prueba"/>
    <c:Receptor Rfc="BBB020202BBB" Nombre="Cliente de prueba"/>
    <c:Conceptos><c:Concepto Descripcion="Prueba sin validez fiscal"/></c:Conceptos>
    <c:Complemento><t:TimbreFiscalDigital Version="1.1" UUID="{folio}" SelloCFD="simulado"
        SelloSAT="ejemplo" FechaTimbrado="2026-12-29T09:20:00"/></c:Complemento>
</c:Comprobante>'''.encode()


class EntradaCajaTest(unittest.TestCase):
    def test_cfdi_rechaza_entradas_incompatibles(self):
        xml = xml_simulado()
        for otro in (
            b"", b"no es XML", b"<!DOCTYPE prueba>" + xml, b" " * 2_000_001,
            xml.replace(b"MXN", b"USD"), xml.replace(b'="I"', b'="E"'),
            xml.replace(b"25.00", b"NaN"), xml.replace(b"25.00", b"25.001"),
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
            with self.assertRaises(HTTPException):
                devoluciones.registrar(v, req, self.user)
        self.assertEqual(self.stock(), 4)
        self.assertEqual(caja.saldo(self.cur, self.turno), Decimal("100.29"))
        self.assertEqual(devoluciones.consultar(v, self.user)["partidas"][0]["disponible"], 0)

    def test_cfdi_por_venta_previsualizacion_archivo_y_correccion(self):
        a, b = [ventas.crear_venta(ventas.VentaCreateRequest(
            metodo_pago="EFECTIVO", pago_recibido=25, detalle=self.detalle,
        ), self.user)["id_venta"] for _ in range(2)]
        xml = xml_simulado()

        def archivo(datos=xml):
            return UploadFile(filename="prueba.xml", file=BytesIO(datos))

        with self.assertRaises(HTTPException):
            cfdi.revisar(a, archivo(xml.replace(b"25.00", b"25.01")), self.user, Response())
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
        from backend.catalogos import CATALOGOS, CATALOGOS_QT
        from backend.utils import sql_listado

        for catalogo, clave in ((CATALOGOS, "id"), (CATALOGOS_QT, "id_producto")):
            consultas = catalogo["productos"]

            def aparece(estado):
                self.cur.execute(sql_listado(consultas[estado], completo=catalogo is CATALOGOS))
                return self.producto in [getattr(fila, clave) for fila in self.cur.fetchall()]

            self.assertTrue(aparece("activos"))
            self.cur.execute("UPDATE producto SET eliminado=1, id_estatus=2 WHERE id_producto=?", self.producto)
            self.assertTrue(aparece("inactivos"))
            self.assertFalse(aparece("activos"))
            self.cur.execute(consultas["reactivar"], self.producto)
            self.assertTrue(aparece("activos"))

    def test_catalogo_paginado_incluye_productos_posteriores_al_millar(self):
        from backend.catalogos import CATALOGOS_QT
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
        self.cur.execute(CATALOGOS_QT["productos"]["activos"])
        self.assertIn(ultimo, {fila.id_producto for fila in self.cur.fetchall()})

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
        hoja["F2"] = "=2+3"
        with self.assertRaises(HTTPException):
            revisar()
