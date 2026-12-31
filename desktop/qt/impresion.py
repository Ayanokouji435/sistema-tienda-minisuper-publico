"""Adaptador de impresión sin ventanas para tickets térmicos de 80 mm."""

from PyQt5.QtCore import QSizeF
from PyQt5.QtGui import QPainter, QTextDocument
from PyQt5.QtPrintSupport import QPrinter
from PyQt5.QtWidgets import QApplication

from desktop import impresion


def aplicacion():
    return QApplication.instance() or QApplication([])


class TicketTermico:
    """Mide y dibuja el mismo documento, con una única configuración por envío."""

    PIXELES_POR_MM = 96.0 / 25.4

    def __init__(self, html: str):
        self.documento = QTextDocument()
        self.documento.setDocumentMargin(0)
        self.documento.setHtml(html)
        self.ancho = impresion.PAPEL_ANCHO_MM * self.PIXELES_POR_MM
        self.documento.setTextWidth(self.ancho)
        contenido = max(float(self.documento.size().height()), 1.0)
        largo = contenido / self.PIXELES_POR_MM + impresion.PAPEL_BOTTOM_FEED_MM
        self.alto_mm = max(impresion.PAPEL_ALTO_MIN_MM, min(largo, impresion.PAPEL_ALTO_MAX_MM))
        self.alto = self.alto_mm * self.PIXELES_POR_MM
        self.documento.setPageSize(QSizeF(self.ancho, self.alto))

    def imprimir(self, nombre: str) -> bool:
        if not nombre:
            raise RuntimeError("No se seleccionó una impresora de tickets.")
        impresora = QPrinter(QPrinter.PrinterResolution)
        impresora.setPrinterName(nombre)
        if not impresora.isValid() or impresora.printerName().casefold() != nombre.casefold():
            raise RuntimeError(f"La impresora de tickets no está disponible: {nombre}")
        return self.dibujar(impresora)

    def dibujar(self, impresora: QPrinter) -> bool:
        impresora.setFullPage(True)
        impresora.setPaperSize(QSizeF(impresion.PAPEL_ANCHO_MM, self.alto_mm), QPrinter.Millimeter)
        impresora.setPageMargins(0.0, 0.0, 0.0, 0.0, QPrinter.Millimeter)
        impresora.setCopyCount(impresion.COPIAS)
        impresora.setFromTo(1, 1)
        impresora.setPrintRange(QPrinter.PageRange)
        pintor = QPainter()
        if not pintor.begin(impresora):
            raise RuntimeError("No se pudo iniciar la impresión del ticket.")
        try:
            pintor.setWindow(0, 0, int(self.ancho), int(self.alto))
            escala = min(1.0, self.alto / max(float(self.documento.size().height()), 1.0))
            if escala < 1.0:
                pintor.translate(self.ancho * (1 - escala) / 2.0, 0)
                pintor.scale(escala, escala)
            self.documento.drawContents(pintor)
        finally:
            terminado = pintor.end()
        return terminado
