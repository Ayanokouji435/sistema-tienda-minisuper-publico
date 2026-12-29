"""Regresiones de formato con datos sintéticos, sin conexión a SQL Server."""

import io
import unittest
from datetime import datetime
from unittest.mock import patch

from openpyxl import load_workbook

from backend import db
from backend.branding import Marca
from backend.excel import libro_inventario
from backend.routers import catalogos_router, exportes_router, operaciones_router


class ExportacionesTest(unittest.TestCase):
    def libro(self, tipo, datos):
        args = (tipo, datos, "2026-01-01", "2026-01-31")
        with patch.object(exportes_router, "leer_marca", return_value=Marca()):
            salida = exportes_router._construir_workbook(*args)
            contenido = exportes_router._workbook_bytes(salida)
            self.assertTrue(exportes_router._pdf_bytes(*args).startswith(b"%PDF"))
        return load_workbook(io.BytesIO(contenido))

    def test_conteos_acumulados_no_se_suman_dos_veces(self):
        datos = {
            "cash": {
                "cols": ["metodo_pago", "total"],
                "rows": [["EFECTIVO", 120], ["TARJETA", 30]],
                "total": 150,
            },
            "historial_cols": [
                "id_corte",
                "fecha",
                "total_sistema",
                "total_fisico",
                "diferencia",
            ],
            "historial_rows": [
                [3, "2026-01-02T18:00:00", 100, 98, -2],
                [2, "2026-01-02T12:00:00", 60, 59, -1],
                [1, "2026-01-01T18:00:00", 20, 20, 0],
            ],
        }
        wb = self.libro("corte", datos)
        resumen = dict(wb["Resumen"].values)
        self.assertEqual(resumen["Ventas de todos los métodos"], 150)
        self.assertEqual(resumen["Días con conteo"], 2)
        self.assertEqual(resumen["Efectivo en sistema"], 120)
        self.assertEqual(resumen["Efectivo contado"], 118)
        self.assertEqual(resumen["Diferencia"], -2)
        self.assertEqual(wb["Historial cortes"].max_row, 4)
        self.assertEqual(wb["Historial cortes"]["B2"].value, datetime(2026, 1, 2, 18))
        self.assertEqual(wb["Corte"]["B4"].value, "=SUBTOTAL(109,B2:B3)")

    def test_unidades_separadas_e_importes_filtrables(self):
        datos = {
            "sales": {
                "top_cols": ["nombre", "cantidad", "monto", "unidad_medida"],
                "top_rows": [["Frijol", 1501, 90, "granel"], ["Leche", 3, 60, "pieza"]],
            },
        }
        wb = self.libro("ventas", datos)
        hoja = wb["Top ventas"]
        self.assertEqual(hoja["B2"].value, 1.501)
        self.assertEqual(hoja["D2"].value, "kg")
        self.assertEqual(hoja["B3"].value, 3)
        self.assertIsNone(hoja["B4"].value)
        self.assertEqual(hoja["C4"].value, "=SUBTOTAL(109,C2:C3)")
        self.assertEqual(hoja.tables["Detalle1"].ref, "A1:D3")
        self.assertEqual(len(wb["Resumen"]._charts), 1)

    def test_porcentaje_nativo_y_sin_movimientos(self):
        wb = self.libro(
            "reporte", {"cash": {"total": 150}, "cash_prev": {"total": 133}}
        )
        valor = next(b for a, b in wb["Resumen"].rows if a.value == "Variación %")
        self.assertAlmostEqual(valor.value, 17 / 133)
        self.assertIn("0.00%", valor.number_format)
        self.assertEqual(wb["Sin movimiento"]["A1"].value, "Sin registros")

    def test_inventario_conserva_codigos_y_neutraliza_formulas(self):
        tabla = {
            "columns": [
                "nombre",
                "codigo_barras",
                "unidad_medida",
                "stock",
                "precio_venta",
            ],
            "rows": [["=Nombre", "00123", "granel", 1, 32.5]],
        }
        with patch("backend.excel.leer_marca", return_value=Marca()):
            archivo = libro_inventario("Inventario", tabla, "", "")
        ws = load_workbook(io.BytesIO(archivo)).active
        self.assertEqual(ws["A2"].data_type, "s")
        self.assertEqual(ws["B2"].value, "00123")
        self.assertEqual(ws["D2"].value, 0.001)
        self.assertEqual(ws["E2"].value, 32.5)
        self.assertIn("$", ws["E2"].number_format)

    def test_descarga_completa_conserva_filtros_y_limites_de_pantalla(self):
        usuario = {"rol": "DUENO"}
        with patch.object(db, "fetchall", return_value=(["nombre"], [])) as consulta:
            for vista in operaciones_router.VISTAS_EXPORT:
                with self.subTest(vista=vista):
                    operaciones_router.exportar_inventario_xlsx(
                        usuario, vista, q="arroz", stock="LOW", producto="arroz"
                    )
                    sql, params = consulta.call_args.args
                    self.assertNotIn("SELECT TOP", sql)
                    if vista != "ajustes":
                        self.assertIn("%arroz%", params)
                    if vista == "productos":
                        self.assertIn("p.stock BETWEEN 1 AND 5", sql)
            operaciones_router.productos_inventario(usuario)
            self.assertIn("SELECT TOP 1000", consulta.call_args.args[0])
            for entidad in catalogos_router.CATALOGOS:
                for inactivos in (True, False):
                    catalogos_router.listar(entidad, usuario, inactivos, completo=True)
                    self.assertNotIn("SELECT TOP", consulta.call_args.args[0])
