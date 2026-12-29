"""La caja solo acepta evidencia del proveedor vinculada a la orden emitida."""

import unittest
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi import HTTPException

from backend import cobros, db, ordenes, pasarelas


class PasarelasTest(unittest.TestCase):
    def setUp(self):
        self.orden = uuid4().hex
        self.total = Decimal("25.20")
        self.solicitud = pasarelas.Solicitud("checkout-1", "https://pago.payclip.com/1", "45")
        self.pago = dict(
            id=91234, external_reference=self.orden, collector_id=45,
            status="approved", status_detail="accredited", live_mode=True,
            transaction_amount=25.20, currency_id="MXN", payment_type_id="bank_transfer",
        )

    def consultar(self, resultado, canal="MERCADO_PAGO", metodo="TRANSFERENCIA"):
        with patch.object(pasarelas, "_api", return_value=resultado):
            return pasarelas.consultar(canal, "clave", self.orden, metodo, self.total, self.solicitud)

    def test_mercado_pago_exige_coincidencia_completa(self):
        self.assertEqual(self.consultar({"results": [self.pago]}), ("PAGADA", "91234"))
        for campo, valor in (
            ("collector_id", 46), ("live_mode", False), ("external_reference", "otra"),
            ("currency_id", "USD"), ("transaction_amount", 25.21), ("payment_type_id", "credit_card"),
            ("status_detail", "pending_review_manual"), ("transaction_amount_refunded", 1),
        ):
            with self.subTest(campo=campo), self.assertRaises(HTTPException):
                self.consultar({"results": [{**self.pago, campo: valor}]})
        with self.assertRaises(HTTPException):
            self.consultar({"results": [self.pago, self.pago]})

    def test_tarjeta_mercado_pago(self):
        pago = dict(self.pago, payment_type_id="debit_card")
        self.assertEqual(self.consultar({"results": [pago]}, metodo="TARJETA"), ("PAGADA", "91234"))

    def test_no_se_confirman_pagos_incompletos(self):
        for estado in ("pending", "in_process", "authorized", "unknown"):
            r = self.consultar({"results": [dict(self.pago, status=estado)]})
            self.assertEqual(r, ("PENDIENTE", None))

    def test_rechazos_no_cierran_una_transferencia_en_proceso(self):
        fallidos = [dict(self.pago, status=s) for s in ("rejected", "cancelled")]
        self.assertEqual(self.consultar({"results": fallidos}), ("SIN_PAGO_ACTIVO", None))
        pagos = fallidos + [dict(self.pago, status="pending")]
        self.assertEqual(self.consultar({"results": pagos}), ("PENDIENTE", None))
        with self.assertRaises(HTTPException):
            self.consultar({"results": [self.pago], "paging": {"offset": 0, "total": 2}})
        with self.assertRaises(HTTPException):
            self.consultar({"results": [self.pago, dict(self.pago, status="charged_back")]})

    def test_clip_exige_solicitud_importe_y_recibo(self):
        pago = dict(payment_request_id="checkout-1", status="CHECKOUT_COMPLETED",
                    amount="25.20", currency="MXN", receipt_no="00124")
        self.assertEqual(self.consultar(pago, "CLIP", "TARJETA"), ("PAGADA", "00124"))
        for campo, valor in (("amount", 25), ("currency", "USD"), ("receipt_no", None),
                             ("payment_request_id", "ajena"), ("status", "UNKNOWN")):
            with self.subTest(campo=campo), self.assertRaises(HTTPException):
                self.consultar({**pago, campo: valor}, "CLIP", "TARJETA")
        for estado in ("CHECKOUT_PENDING", "CHECKOUT_EXPIRED", "CHECKOUT_CANCELLED", "CHECKOUT_CREATED"):
            self.assertIsNone(self.consultar(dict(pago, status=estado), "CLIP", "TARJETA")[1])

    def test_cuenta_sin_spei(self):
        with patch.object(pasarelas, "_api", return_value=[dict(status="active", payment_type_id="debit_card")]) as api:
            with self.assertRaises(HTTPException):
                pasarelas.crear("MERCADO_PAGO", "clave", self.orden, "TRANSFERENCIA", self.total)
            self.assertEqual(api.call_count, 1)

    def test_sin_redireccion_a_otro_dominio(self):
        with patch.object(pasarelas, "_api", return_value={
            "status": "CHECKOUT_CREATED", "payment_request_id": "id",
            "payment_request_url": "https://payclip.com.ejemplo.invalid/pago",
        }), self.assertRaises(HTTPException):
            pasarelas.crear("CLIP", "clave", self.orden, "TARJETA", self.total)

    def test_no_filtra_claves_en_la_caja(self):
        config = cobros.Configuracion(tarjeta="CLIP", tarjeta_automatica=True, clip_key="llave",
                                      clip_secret="secreto", mp_token="token")
        datos = cobros.validar(config)
        self.assertTrue({"clip_key", "clip_secret", "mp_token"}.isdisjoint(cobros.para_caja(datos)))
        with patch.object(cobros, "leer", return_value=datos), self.assertRaises(HTTPException):
            cobros.registrar(Mock(), 1, "TARJETA", datos.version, "123456")

    def test_no_filtra_secretos_si_falla_la_red(self):
        with patch.object(pasarelas, "HTTPSConnection") as conexion:
            conexion.return_value.request.side_effect = OSError("secreto")
            with self.assertRaises(HTTPException) as err:
                pasarelas._api("CLIP", "secreto", "/v2/checkout")
            self.assertNotIn("secreto", err.exception.detail)
            conexion.return_value.close.assert_called_once()

    def test_reembolsos_identifican_cada_solicitud_y_no_reintentan_el_post(self):
        operacion = uuid4()
        for canal, cabecera in (("CLIP", "Idempotency-Key"), ("MERCADO_PAGO", "X-Idempotency-Key")):
            with self.subTest(canal=canal), patch.object(pasarelas, "HTTPSConnection") as conexion:
                transporte = conexion.return_value
                transporte.getresponse.side_effect = TimeoutError("Respuesta perdida")
                with self.assertRaises(HTTPException):
                    pasarelas._api(canal, "clave", "/refunds", {"amount": 3}, operacion=operacion)
                transporte.request.assert_called_once()
                self.assertEqual(transporte.request.call_args.args[0], "POST")
                self.assertEqual(transporte.request.call_args.kwargs["headers"][cabecera], str(operacion))
                transporte.close.assert_called_once()

    def test_point_ocupada_solo_se_libera_con_rechazo_explicito(self):
        ocupado = b'{"errors":[{"code":"already_queued_order_on_terminal","details":["order_id: ORD123456","status: created"]}]}'
        for cuerpo, rechazo in (
            (ocupado, True), (ocupado.replace(b"created", b"at_terminal"), True),
            (b'{"errors":[{"code":"idempotency_conflict"}]}', False),
            (b"{}", False), (b'{"errors":null}', False), (b"no hubo respuesta", False),
            (ocupado.replace(b'}]}', b'},{"code":"otro"}]}'), False),
        ):
            with self.subTest(cuerpo=cuerpo), patch.object(pasarelas, "HTTPSConnection") as conexion:
                respuesta = conexion.return_value.getresponse.return_value
                respuesta.status = 409
                respuesta.read.return_value = cuerpo
                with self.assertRaises(HTTPException) as error:
                    pasarelas._api(pasarelas.MP, "clave", "/v1/orders", {"type":"point"}, operacion=uuid4())
                self.assertEqual(isinstance(error.exception, pasarelas.SolicitudRechazada), rechazo)
                self.assertNotIn("ORD123456", error.exception.detail)
                conexion.return_value.request.assert_called_once()
                conexion.return_value.close.assert_called_once()

    def test_sin_modalidad_se_conserva_el_modo_manual(self):
        anterior = cobros.Ajustes.model_validate_json('{"tarjeta":"TERMINAL","transferencia":true}')
        self.assertIsNone(anterior.proveedor("TARJETA"))
        self.assertIsNone(anterior.proveedor("TRANSFERENCIA"))


@unittest.skipUnless(db.DB_NAME.lower().endswith("_test"), "Requiere SQL Server de pruebas")
class OrdenesSQLTest(unittest.TestCase):
    def test_vendedor_ajeno_no_puede_consultar_orden(self):
        with db.sql_cursor() as cur:
            self.assertTrue(cur.execute("SELECT DB_NAME()").fetchval().lower().endswith("_test"))
            empleado = cur.execute("SELECT TOP 1 id_empleado FROM empleado").fetchval()
            cliente = cur.execute("SELECT TOP 1 id_cliente FROM cliente").fetchval()
            orden = uuid4().hex
            cur.execute(
                "INSERT dbo.orden_cobro(orden,empleado,cliente,metodo,proveedor,total,detalle,"
                "solicitud,comercio,enlace) VALUES (?,?,?,'TARJETA','CLIP',12,'[]',?,'','')",
                (orden, empleado, cliente, orden),
            )
            with self.assertRaises(HTTPException):
                ordenes._leer(cur, orden, dict(id_empleado=empleado + 1, rol="CAJERO"))
            self.assertEqual(ordenes._leer(cur, orden, dict(id_empleado=empleado, rol="CAJERO")).total, 12)
