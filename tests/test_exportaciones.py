"""Regresiones de formato con datos sintéticos, sin conexión a SQL Server."""

import io
import unittest
from datetime import datetime
from unittest.mock import patch

from fastapi import HTTPException
from openpyxl import load_workbook

from backend import db, reportes
from backend.branding import Marca
from backend.excel import libro_inventario
from backend.routers import catalogos_router, exportes_router, operaciones_router, reportes_router


class ExportacionesTest(unittest.TestCase):
    def test_fechas_de_informes_se_validan_antes_de_consultar_sql(self):
        from backend.routers import historial_router

        for desde, hasta in (("0001-01-01", "2026-01-01"), ("2026-01-01", "9999-12-31"),
                             ("2026-03-01", "2026-02-28"), ("2025-02-29", "2025-03-01")):
            for consulta in (historial_router.historial_ventas, historial_router.historial_compras,
                             lambda a, b: reportes_router.comparativo({}, a, b),
                             lambda a, b: exportes_router.exportar("reporte", {"rol": "DUENO"}, a, b)):
                with self.subTest(desde=desde, hasta=hasta), self.assertRaises(HTTPException) as error:
                    consulta(desde, hasta)
                self.assertEqual(error.exception.status_code, 400)
        with self.assertRaises(HTTPException):
            reportes_router.comparativo({}, "1753-01-01", "1753-01-02")

    def test_pdf_no_fragmenta_palabras_ni_importes_del_historial(self):
        e = exportes_router
        columnas = ["folio", "fecha", "total", "estado", "metodo_pago", "cliente", "empleado",
                    "canal", "referencia", "efectivo", "electronico", "reembolsado"]
        fila = [1, "2026-12-30", 2252, "CERRADA", "TRANSFERENCIA", "Público general", "Pruebas",
                "Terminal", "QA1234", 2252, 0, 0]
        tabla = e._tabla_detalle_pdf("Ventas", columnas, [fila, fila], True, e._estilos_pdf())
        tabla.wrap(tabla.minWidth(), 900)
        self.assertGreater(tabla.minWidth(), e.ANCHO_PDF)
        for i, ancho in enumerate(tabla._colWidths):
            for fila in tabla._cellvalues[1:]:
                if fila[i]:
                    self.assertLessEqual(fila[i][0].minWidth(), ancho - 8)

    def test_variacion_sin_base_y_redondeo_a_centavos(self):
        self.assertIsNone(reportes.variacion_caja({"total": 30}, {"total": 0}))
        self.assertEqual(reportes.variacion_caja({"total": -20}, {"total": -40}), 50)
        self.assertEqual(reportes.promedio_ticket(20.01, 2), 10.01)
        wb = self.libro("reporte", {"cash": {"total": -10}, "cash_prev": {"total": 0}})
        self.assertEqual(dict(wb["Resumen"].values)["Variación %"], "Sin base de comparación")

    def test_comparativo_y_exportacion_comparten_periodo_anterior(self):
        with (
            patch.object(reportes, "fetch_sales_summary", return_value={"total": 150}),
            patch.object(reportes, "fetch_purchase_summary", return_value={}),
            patch.object(reportes, "fetch_inventory_summary", return_value={}),
            patch.object(reportes, "fetch_cash_summary", side_effect=[
                {"total": 150}, {"total": 100}, {"total": 150}, {"total": 100},
            ]) as caja,
            patch.object(db, "fetchall", return_value=([], [])),
        ):
            vista = reportes_router.comparativo({}, " 2024-03-01 ", "2024-03-02 ")
            datos = exportes_router._recoger_datos("reporte", "2024-03-01", "2024-03-02")
        self.assertEqual(vista["variacion_pct"], 50)
        self.assertEqual(vista["corte_actual"], datos["cash"])
        self.assertEqual(vista["corte_anterior"], datos["cash_prev"])
        self.assertEqual([llamada.args for llamada in caja.call_args_list], [
            ("2024-03-01", "2024-03-02"), ("2024-02-28", "2024-02-29"),
        ] * 2)

    def test_resumen_individual_solo_consulta_su_seccion(self):
        with (
            patch.object(reportes, "fetch_sales_summary") as ventas,
            patch.object(reportes, "fetch_purchase_summary", return_value={"total": 8}) as compras,
            patch.object(reportes, "fetch_inventory_summary") as inventario,
            patch.object(reportes, "fetch_cash_summary") as caja,
        ):
            self.assertEqual(reportes_router.resumen({}, "compras"), {"total": 8})
            compras.assert_called_once_with("2020-01-01", "2030-12-31")
            for consulta in (ventas, inventario, caja):
                consulta.assert_not_called()

    def libro(self, tipo, datos):
        args = (tipo, datos, "2026-01-01", "2026-01-31")
        with patch.object(exportes_router, "leer_marca", return_value=Marca()):
            salida = exportes_router._construir_workbook(*args)
            contenido = exportes_router._workbook_bytes(salida)
            self.assertTrue(exportes_router._pdf_bytes(*args).startswith(b"%PDF"))
        return load_workbook(io.BytesIO(contenido))

    def test_historial_exporta_una_sola_vez_el_folio_repetido(self):
        datos = {
            "historial_cols": ["folio", "_id_venta_real", "total", "estado"],
            "historial_rows": [(55, 55, 30, "CERRADA")],
        }
        libro = self.libro("ventas", datos)
        self.assertEqual(tuple(libro["Ventas"].values)[1], (55, 30, "CERRADA"))
        self.assertEqual(libro["Ventas"]["B3"].value, "=SUBTOTAL(109,B2:B2)")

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
        self.assertEqual(resumen["Cobros netos sin crédito"], 150)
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
                        self.assertIn("p.stock > 0", sql)
                        self.assertIn("THEN p.stock_minimo ELSE 5 END", sql)
            operaciones_router.productos_inventario(usuario)
            self.assertIn("SELECT TOP 1000", consulta.call_args.args[0])
            for entidad in catalogos_router.CATALOGOS:
                for inactivos in (True, False):
                    catalogos_router.listar(entidad, usuario, inactivos, completo=True)
                    self.assertNotIn("SELECT TOP", consulta.call_args.args[0])
