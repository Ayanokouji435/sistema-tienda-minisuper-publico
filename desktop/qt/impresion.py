from __future__ import annotations

import logging
from pathlib import Path

from PyQt5.QtCore import QSizeF
from PyQt5.QtGui import QPainter, QTextDocument
from PyQt5.QtPrintSupport import QPrinter, QPrintPreviewDialog
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from backend.tickets import build_sale_ticket_html
from desktop import impresion

logger = logging.getLogger(__name__)


def aplicacion():
    return QApplication.instance() or QApplication([])


def open_sale_ticket_dialog(
    parent, id_venta: int, cashier_name: str = "", title: str | None = None
):
    """Construye y muestra el diálogo de ticket de venta con opción de impresión."""
    html = build_sale_ticket_html(
        int(id_venta),
        cashier_name or "",
        (Path(__file__).resolve().parents[2] / "icono.svg").as_uri(),
    )
    dlg = TicketDialog(html, parent, window_title=title or f"Ticket de venta #{id_venta}")
    dlg.exec_()


def print_sale_ticket_direct(parent, id_venta: int, cashier_name: str = "") -> bool:
    """Imprime el ticket de venta directo en la térmica configurada."""
    html = build_sale_ticket_html(
        int(id_venta),
        cashier_name or "",
        (Path(__file__).resolve().parents[2] / "icono.svg").as_uri(),
    )
    dlg = TicketDialog(html, parent, window_title=f"Ticket de venta #{id_venta}")
    return bool(dlg.print_direct())


class TicketDialog(QDialog):
    """Ventana para visualizar e imprimir tickets de venta o compra."""

    TICKET_WIDTH_MM = impresion.PAPEL_ANCHO_MM
    TICKET_MIN_HEIGHT_MM = impresion.PAPEL_ALTO_MIN_MM
    TICKET_BOTTOM_FEED_MM = impresion.PAPEL_BOTTOM_FEED_MM
    TICKET_MAX_HEIGHT_MM = impresion.PAPEL_ALTO_MAX_MM

    def __init__(self, html: str, parent=None, window_title: str = "Ticket de venta"):
        super().__init__(parent)
        self.ticket_html = html
        self.ticket_height_mm = None
        self.setWindowTitle(window_title)
        self.resize(560, 760)
        layout = QVBoxLayout(self)
        self.editor = QTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setStyleSheet("background:#ececec;")
        self.editor.setHtml(html)
        layout.addWidget(self.editor)
        row = QHBoxLayout()
        row.addStretch()
        btn_print = QPushButton("Vista previa")
        btn_close = QPushButton("Cerrar")
        btn_print.setObjectName("mainButton")
        btn_print.clicked.connect(self.print_ticket)
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_print)
        row.addWidget(btn_close)
        layout.addLayout(row)

    def print_ticket(self):
        """Abre la vista previa real de impresión antes de mandar el ticket."""
        printer = QPrinter(QPrinter.PrinterResolution)
        ticket_height_mm = self._ticket_height_mm()
        self._configure_ticket_printer(printer, ticket_height_mm)
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle("Vista previa de ticket")
        preview.resize(520, 760)
        preview.paintRequested.connect(self._render_ticket_document)
        preview.exec_()

    def print_direct(self):
        """Imprime el ticket sin mostrar diálogos; se usa al cerrar una venta."""
        printer = QPrinter(QPrinter.PrinterResolution)
        ticket_height_mm = self._ticket_height_mm()
        printer_name = self._configure_ticket_printer(printer, ticket_height_mm)
        if not printer_name:
            raise RuntimeError(
                "No hay impresoras instaladas o Windows no reporta ninguna impresora disponible."
            )
        try:
            if hasattr(printer, "isValid") and not printer.isValid():
                raise RuntimeError(f"La impresora de ticket no esta disponible: {printer_name}")
        except RuntimeError:
            raise
        except Exception:
            logger.exception("No se pudo validar impresora antes de imprimir")
        self._render_ticket_document(printer)
        return True

    def _logical_width(self) -> float:
        return self.TICKET_WIDTH_MM * 96.0 / 25.4

    def _logical_height(self, height_mm: float) -> float:
        return height_mm * 96.0 / 25.4

    def _create_ticket_document(self) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setHtml(self.ticket_html)
        try:
            doc.setTextWidth(self._logical_width())
        except RuntimeError:
            pass
        return doc

    def _ticket_height_mm(self) -> float:
        """Calcula el largo real del ticket para no alimentar papel de más."""
        if self.ticket_height_mm is not None:
            return self.ticket_height_mm
        try:
            doc = self._create_ticket_document()
            content_height = max(float(doc.size().height()), 1.0)
            height_mm = (content_height * 25.4 / 96.0) + self.TICKET_BOTTOM_FEED_MM
        except (RuntimeError, ValueError):
            height_mm = 100.0
        height_mm = max(self.TICKET_MIN_HEIGHT_MM, min(height_mm, self.TICKET_MAX_HEIGHT_MM))
        self.ticket_height_mm = height_mm
        return self.ticket_height_mm

    def _choose_ticket_printer_name(self):
        return impresion.elegir_impresora(*impresion.impresoras_disponibles())

    def _configure_ticket_printer(
        self, printer: QPrinter, height_mm: float | None = None
    ) -> str | None:
        """Configura la impresora para ticket térmico de 80 mm y una sola copia."""
        height_mm = height_mm if height_mm is not None else self._ticket_height_mm()
        printer_name = None
        try:
            printer_name = self._choose_ticket_printer_name()
            if printer_name:
                printer.setPrinterName(printer_name)
        except Exception:
            logger.exception("No se pudo seleccionar impresora de ticket")
        try:
            printer.setFullPage(True)
            printer.setPaperSize(QSizeF(self.TICKET_WIDTH_MM, height_mm), QPrinter.Millimeter)
            printer.setPageMargins(0.0, 0.0, 0.0, 0.0, QPrinter.Millimeter)
            printer.setCopyCount(1)
            printer.setFromTo(1, 1)
            printer.setPrintRange(QPrinter.PageRange)
        except Exception:
            logger.exception("No se pudo aplicar tamaño de ticket a la impresora")
        return printer_name

    def _build_ticket_document(self, height_mm: float | None = None) -> QTextDocument:
        """Prepara el documento con el alto justo que ocupa el ticket."""
        height_mm = height_mm if height_mm is not None else self._ticket_height_mm()
        doc = self._create_ticket_document()
        try:
            doc.setPageSize(QSizeF(self._logical_width(), self._logical_height(height_mm)))
        except RuntimeError:
            pass
        return doc

    def _render_ticket_document(self, printer: QPrinter):
        """Dibuja la vista previa o la impresión final con la misma configuración."""
        ticket_height_mm = self._ticket_height_mm()
        printer_name = self._configure_ticket_printer(printer, ticket_height_mm)
        printer.setCopyCount(1)
        doc = self._build_ticket_document(ticket_height_mm)
        try:
            ticket_width = self._logical_width()
            ticket_height = self._logical_height(ticket_height_mm)
            painter = QPainter()
            if not painter.begin(printer):
                raise RuntimeError(
                    f"Windows no permitió abrir la impresora: {printer_name or 'sin nombre'}"
                )
            try:
                painter.setWindow(0, 0, int(ticket_width), int(ticket_height))
                content_height = max(float(doc.size().height()), 1.0)
                scale = min(1.0, ticket_height / content_height)
                if scale < 1.0:
                    painter.translate((ticket_width - ticket_width * scale) / 2.0, 0)
                    painter.scale(scale, scale)
                doc.drawContents(painter)
            finally:
                painter.end()
        except Exception:
            logger.exception(
                "Fallo render optimizado de ticket; se usa impresión directa de QTextDocument"
            )
            doc.print_(printer)
