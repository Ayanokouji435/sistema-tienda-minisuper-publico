"""Regresiones del asistente de instalación y de las exportaciones de la tienda."""

import io
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook
from PIL import Image

from backend import branding
from backend.routers import exportes_router as exportes
from desktop import asistente


class InstalacionTest(unittest.TestCase):
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        entorno = patch.dict(
            os.environ,
            DB_NAME="instalacion_test",
            TIENDA_BRANDING_FILE=os.path.join(carpeta.name, "identidad.json"),
        )
        entorno.start()
        self.addCleanup(entorno.stop)
        self.datos = {
            "tienda": "  Mercado   local  ",
            "subtitulo": "Centro",
            "nombre": "Responsable",
            "usuario": "titular",
            "password": "Clave123456",
            "confirmacion": "Clave123456",
        }

    def test_formulario_invalido_no_crea_cuenta(self):
        with patch.object(asistente.crear_dueno, "registrar_dueno") as registrar:
            for campo, valor in (("tienda", "   "), ("subtitulo", "A" * 71), ("confirmacion", "")):
                with self.subTest(campo=campo), self.assertRaises(ValueError):
                    asistente.guardar_tienda({**self.datos, campo: valor}, {})
            registrar.assert_not_called()

    def test_dueno_existente_conserva_identidad(self):
        anterior = branding.actualizar_marca(nombre="Existente")
        with (
            patch.object(asistente.crear_dueno, "registrar_dueno", side_effect=SystemExit),
            self.assertRaises(SystemExit),
        ):
            asistente.guardar_tienda(self.datos, {})
        self.assertEqual(branding.leer_marca(), anterior)

    def test_identidad_y_logo_en_exportaciones(self):
        salida = io.BytesIO()
        Image.new("RGB", (100, 48), "green").save(salida, "PNG")
        logo = branding.normalizar_logo(salida.getvalue())
        with patch.object(asistente.crear_dueno, "registrar_dueno") as registrar:
            asistente.guardar_tienda(self.datos, {"principal": logo, "secundario": None})
            registrar.call_args.kwargs["guardar_identidad"]()
        marca = branding.leer_marca()
        self.assertEqual(marca.titulo, "Mercado local · Centro")
        self.assertEqual(marca.logo("secundario"), logo)
        datos = {
            "historial_cols": ["folio", "_id_venta_real", "total", "metodo_pago"],
            "historial_rows": [(1, 42, 25.50, "EFECTIVO")],
        }
        args = ("ventas", datos, "2026-01-01", "2026-01-10")
        wb = load_workbook(
            io.BytesIO(exportes._workbook_bytes(exportes._construir_workbook(*args)))
        )
        self.assertEqual(wb["Resumen"]["A3"].value, marca.titulo)
        self.assertEqual(len(wb["Resumen"]._images), 1)
        self.assertEqual(wb["Ventas"]["A3"].value, "Totales")
        self.assertIsNone(wb["Ventas"]["B3"].value)
        self.assertEqual(wb["Ventas"]["C3"].value, "=SUM(C2:C2)")
        self.assertEqual(wb["Ventas"]["D2"].value, "EFECTIVO")
        self.assertIn(b"/Subtype /Image", exportes._pdf_bytes(*args))

    def test_archivo_invalido_no_se_acepta_como_logo(self):
        with self.assertRaises(ValueError):
            branding.normalizar_logo(b"texto")
        with self.assertRaises(ValueError):
            branding.normalizar_logo(b"0" * (branding.MAX_LOGO_BYTES + 1))
