"""Regresiones de caja sin cuentas bancarias ni procesadores externos."""

import os
import unittest
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException

from backend import cobros, operaciones

with patch.dict(os.environ, {"JWT_SECRET": uuid4().hex}):
    from backend.routers import ventas_write_router as ventas


class CobrosTest(unittest.TestCase):
    def test_clabe_con_cero_inicial_y_digito_verificador(self):
        config = cobros.Configuracion(
            transferencia=True, banco="Prueba", titular="Ejemplo", clabe="002 180 03224094670 0"
        )
        self.assertEqual(cobros.validar(config).clabe, "002180032240946700")
        for numero in ("002180032240946701", "123", "0" * 18):
            config.clabe = numero
            with self.subTest(numero=numero), self.assertRaises(HTTPException):
                cobros.validar(config)
        config.transferencia = False
        datos = cobros.validar(config)
        self.assertFalse(datos.clabe or datos.banco or datos.titular)

    def test_enlaces_por_proveedor_y_qr_local(self):
        for canal, enlace in (("CLIP", "https://clip.mx/tienda"),
                              ("MERCADO_PAGO", "https://mpago.la/ejemplo")):
            datos = cobros.validar(cobros.Configuracion(tarjeta=canal, enlace=enlace))
            self.assertTrue(cobros.para_caja(datos)["qr"].startswith("data:image/svg+xml;base64,"))
        for enlace in ("http://clip.mx/tienda", "https://clip.mx.ejemplo.com/tienda",
                       "https://clip.mx@ejemplo.com/tienda", "https://mpago.la/ejemplo"):
            with self.subTest(enlace=enlace), self.assertRaises(HTTPException):
                cobros.validar(cobros.Configuracion(tarjeta="CLIP", enlace=enlace))

    def test_terminal_requiere_nombre_y_omite_enlaces_anteriores(self):
        with self.assertRaises(HTTPException):
            cobros.validar(cobros.Configuracion(tarjeta="TERMINAL"))
        datos = cobros.validar(cobros.Configuracion(
            tarjeta="TERMINAL", terminal="Caja", enlace="https://clip.mx/tienda"
        ))
        self.assertEqual(datos.enlace, "")
        self.assertNotIn("qr", cobros.para_caja(datos))

    def test_metodo_invalido_o_sin_confirmacion_no_inicia_venta(self):
        for metodo in ("OTRO", "TARJETA", "TRANSFERENCIA"):
            req = ventas.VentaCreateRequest(
                metodo_pago=metodo, detalle=[dict(id_producto=1, cantidad=1, precio=20)]
            )
            with self.subTest(metodo=metodo), patch.object(ventas.db, "sql_cursor") as sql:
                with self.assertRaises(HTTPException):
                    ventas.crear_venta(req, {})
                sql.assert_not_called()

    def test_precio_cambia_antes_de_confirmar(self):
        req = ventas.VentaCreateRequest(
            metodo_pago="TARJETA", referencia_pago="ABC", total_esperado=4.51,
            pago_verificado=True, detalle=[dict(id_producto=1, cantidad=301, precio=15)]
        )
        with (
            patch.object(ventas.db, "sql_cursor") as sql,
            patch.object(ventas.turnos, "turno_venta", return_value=None),
            patch.object(ventas, "_producto_para_operacion", return_value=(Decimal(15), "granel", 500)),
            patch.object(ventas, "estado_granel", return_value={}),
            patch.object(ventas, "_mejor_promocion", return_value=None),
            patch.object(operaciones, "guardar_venta") as guardar,
            self.assertRaises(HTTPException) as error,
        ):
            sql.return_value.__enter__.return_value.execute.return_value.fetchval.return_value = 0
            ventas.crear_venta(req, {"id_empleado": 1})
        self.assertEqual(error.exception.status_code, 409)
        guardar.assert_not_called()
        self.assertEqual(operaciones.total_linea(301, "granel", Decimal(15)), Decimal("4.52"))

    def test_no_registra_cobros_inactivos_obsoletos_ni_duplicados(self):
        datos = cobros.validar(cobros.Configuracion(tarjeta="TERMINAL", terminal="Mostrador"))
        with patch.object(cobros, "leer", return_value=datos):
            for metodo, version, folio in (
                ("TRANSFERENCIA", datos.version, "AB123"),
                ("TARJETA", "anterior", "AB123"),
                ("TARJETA", datos.version, "1234567890123456"),
                ("TARJETA", datos.version, "AB123"),
            ):
                cur = Mock()
                cur.fetchone.return_value = (1,)
                with self.subTest(metodo=metodo, folio=folio), self.assertRaises(HTTPException):
                    cobros.registrar(cur, 10, metodo, version, folio)
                for llamada in cur.execute.call_args_list:
                    self.assertNotIn("INSERT", llamada.args[0])

    def test_referencia_no_pierde_ceros(self):
        datos = cobros.validar(cobros.Configuracion(tarjeta="TERMINAL", terminal="Caja"))
        cur = Mock()
        cur.fetchone.return_value = None
        with patch.object(cobros, "leer", return_value=datos):
            cobros.registrar(cur, 8, "TARJETA", datos.version, " 001Abc ")
        self.assertEqual(cur.execute.call_args.args[1][:3], (8, "TERMINAL", "001ABC"))
