"""Impresión de escritorio sin abrir ventanas ni enviar trabajos a Windows."""

import os
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from desktop import impresion

with patch.dict(os.environ, JWT_SECRET=uuid4().hex):
    from backend.routers import impresion_router


class ImpresionTest(unittest.TestCase):
    def test_sin_dispositivos_se_ofrece_impresion_desde_el_visor(self):
        with (
            patch.object(impresion, "sesion_impresion", return_value=nullcontext(([], ""))),
            patch.object(impresion, "imprimir_ticket") as enviar,
        ):
            resultado = impresion_router.imprimir_ticket(12, {"nombre": "Caja"})
        self.assertFalse(resultado["ok"])
        enviar.assert_not_called()

    def test_envio_unico_a_la_impresora_seleccionada(self):
        dispositivos = (["Oficina", "Caja"], "Oficina")
        with (
            patch.dict(os.environ, TICKET_PRINTER_NAME="caja"),
            patch.object(impresion, "sesion_impresion", return_value=nullcontext(dispositivos)),
            patch.object(impresion, "imprimir_ticket", return_value=True) as enviar,
        ):
            resultado = impresion_router.imprimir_ticket(12, {"nombre": "Ana"})
        enviar.assert_called_once_with(12, "Ana", "Caja")
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["impresora"], "Caja")

    def test_fallo_no_confirma_ni_repite_el_envio(self):
        with (
            patch.dict(os.environ, TICKET_PRINTER_NAME="Caja"),
            patch.object(impresion, "sesion_impresion", return_value=nullcontext((["Caja"], "Caja"))),
            patch.object(impresion, "imprimir_ticket", side_effect=RuntimeError("Sin papel")) as enviar,
            self.assertLogs(impresion_router.logger, "ERROR"),
        ):
            resultado = impresion_router.imprimir_ticket(12, {})
        self.assertFalse(resultado["ok"])
        enviar.assert_called_once()

    def test_ticket_termico_sin_ventana_y_con_altura_variable(self):
        with (
            TemporaryDirectory() as carpeta,
            patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"),
            patch.object(impresion, "impresoras_disponibles", return_value=([], "")),
            impresion.sesion_impresion(),
        ):
            from desktop.qt.impresion import QApplication, QPrinter, TicketTermico

            ruta = Path(carpeta) / "ticket.pdf"
            impresora = QPrinter(QPrinter.PrinterResolution)
            impresora.setOutputFormat(QPrinter.PdfFormat)
            impresora.setOutputFileName(str(ruta))
            corto = TicketTermico("Venta")
            largo = TicketTermico("<b>Venta</b><br>" + "Arroz 250 g<br>" * 40)
            self.assertEqual(corto.alto_mm, impresion.PAPEL_ALTO_MIN_MM)
            self.assertGreater(largo.alto_mm, corto.alto_mm)
            self.assertLessEqual(largo.alto_mm, impresion.PAPEL_ALTO_MAX_MM)
            self.assertTrue(largo.dibujar(impresora))
            self.assertTrue(ruta.read_bytes().startswith(b"%PDF"))
            self.assertFalse(QApplication.topLevelWidgets())
