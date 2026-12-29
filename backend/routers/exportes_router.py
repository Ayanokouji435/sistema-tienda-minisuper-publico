"""Exportaciones a Excel (openpyxl) y PDF (reportlab).

Los archivos se generan en memoria, sin interfaz gráfica.
"""

from __future__ import annotations

import io
import logging
import tempfile
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)
from reportlab.platypus import Table as PdfTable
from reportlab.platypus import TableStyle as PdfTableStyle

from .. import db, fechas, formatos, historial, reportes
from .filtros import rango_fechas
from ..auth import require_admin, require_permission
from ..branding import leer_marca
from ..excel import (
    IMPORTES,
    MARINO,
    MONEDA,
    VERDE,
    escribir_detalle,
    filas_exportacion,
    preparar_hoja,
)
from ..utils import json_safe, texto_excel_seguro

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/exportes", tags=["exportes"])

TIPOS = ("ventas", "compras", "inventario", "reporte", "corte")
SECTION_FILL = PatternFill(fill_type="solid", fgColor=VERDE)
GRAY_FILL = PatternFill(fill_type="solid", fgColor="EDF3F8")
HDR_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
BODY_FONT = Font(name="Calibri", size=10)
LBL_FONT = Font(name="Calibri", size=10, bold=True)
CENTER = Alignment(horizontal="center", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center", indent=1)
RIGHT = Alignment(horizontal="right", vertical="center")

def _escribir_resumen(
    ws: Any,
    titulo: str,
    desde: str,
    hasta: str,
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]],
) -> None:
    """Hoja Resumen con bloques etiqueta/valor y formatos monetarios MX."""
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 32
    ws.merge_cells("A1:B1")
    celda = ws["A1"]
    celda.value = titulo
    celda.font = TITLE_FONT
    celda.fill = PatternFill("solid", fgColor=MARINO)
    celda.alignment = CENTER
    ws.row_dimensions[1].height = 26

    ws.cell(row=2, column=1, value="Periodo  ·  importes en MXN").font = LBL_FONT
    ws.cell(row=2, column=1).fill = GRAY_FILL
    ws.cell(row=2, column=1).alignment = LEFT
    ws.cell(row=2, column=2, value=f"{formatos.fecha_mx_segura(desde)} a {formatos.fecha_mx_segura(hasta)}").alignment = LEFT

    fila = 4
    for nombre_bloque, filas in bloques:
        ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
        cabecera = ws.cell(row=fila, column=1, value=nombre_bloque)
        cabecera.font = HDR_FONT
        cabecera.fill = SECTION_FILL
        cabecera.alignment = CENTER
        ws.row_dimensions[fila].height = 22
        fila += 1

        for etiqueta, valor, es_dinero in filas:
            lbl = ws.cell(row=fila, column=1, value=etiqueta)
            lbl.font = LBL_FONT
            lbl.fill = GRAY_FILL
            lbl.alignment = LEFT
            val = ws.cell(row=fila, column=2)
            val.value = texto_excel_seguro(valor)
            val.font = BODY_FONT
            val.alignment = (
                RIGHT if es_dinero or isinstance(valor, (int, float)) else LEFT
            )
            if es_dinero and val.value not in ("", None):
                val.number_format = MONEDA
                val.font = Font(name="Calibri", size=11, bold=True, color=MARINO)
            elif etiqueta == "Variación %":
                val.value = valor / 100
                val.number_format = "0.00%;[Red](0.00%);0.00%"
            ws.row_dimensions[fila].height = 20
            fila += 1
        fila += 1

    ws.freeze_panes = "A4"


def _tablas(
    tipo: str, datos: dict[str, Any]
) -> list[tuple[str, Sequence[Any], Sequence[Sequence[Any]], bool]]:
    """Excel y PDF comparten el mismo orden y las mismas filas."""
    ventas = datos.get("sales", {})
    compras = datos.get("purchases", {})
    inventario = datos.get("inventory", {})
    corte = datos.get("cash", {})

    tablas: list[tuple[str, Sequence[Any], Sequence[Sequence[Any]], bool]] = []
    if tipo in {"ventas", "reporte"}:
        tablas.append(
            ("Top ventas", ventas.get("top_cols", []), ventas.get("top_rows", []), True)
        )
    if tipo in {"compras", "reporte"}:
        tablas.append(
            (
                "Proveedores",
                compras.get("prov_cols", []),
                compras.get("prov_rows", []),
                True,
            )
        )
    if tipo in {"inventario", "reporte"}:
        tablas.append(
            (
                "Stock bajo",
                inventario.get("low_cols", []),
                inventario.get("low_rows", []),
                False,
            )
        )
        tablas.append(
            (
                "Sin movimiento",
                inventario.get("no_move_cols", []),
                inventario.get("no_move_rows", []),
                False,
            )
        )
    if tipo in {"corte", "reporte"}:
        tablas.append(("Corte", corte.get("cols", []), corte.get("rows", []), True))
    if datos.get("devoluciones_rows"):
        tablas.append(("Devoluciones", datos["devoluciones_cols"], datos["devoluciones_rows"], False))
    if tipo == "corte" and "historial_cols" in datos:
        tablas.append(
            (
                "Historial cortes",
                datos["historial_cols"],
                datos["historial_rows"],
                False,
            )
        )
    if tipo in {"ventas", "compras"} and "historial_cols" in datos:
        columnas, filas = datos["historial_cols"], datos["historial_rows"]
        # Las vistas reservan Estado para la interfaz, actualmente siempre NULL.
        if "estado" in columnas:
            pos = columnas.index("estado")
            if all(fila[pos] is None for fila in filas):
                columnas = [c for i, c in enumerate(columnas) if i != pos]
                filas = [[v for i, v in enumerate(fila) if i != pos] for fila in filas]
        tablas.insert(0, (tipo.capitalize(), columnas, filas, True))
    return tablas


_GRAFICAS = {
    "ventas": "Top ventas",
    "compras": "Proveedores",
    "corte": "Corte",
    "reporte": "Corte",
}
_TITULOS = {
    "Top ventas": "Productos con mayores ventas · Top 10",
    "Proveedores": "Proveedores por importe · Top 5",
    "Corte": "Ventas por método de pago",
    "Historial cortes": "Conteos de efectivo · acumulados del día",
    "Stock bajo": "Stock bajo y agotado · existencias actuales",
    "Sin movimiento": "Sin compras ni ventas en el periodo",
}


def _grafica_excel(resumen, ws, nombre, columnas, cantidad):
    grafica = BarChart()
    grafica.type = "bar"
    grafica.title = _TITULOS[nombre] + " (MXN)"
    grafica.legend = None
    grafica.width = 15
    grafica.height = max(7, min(11, cantidad + 2))
    columna = columnas.index("total" if nombre == "Corte" else "monto") + 1
    grafica.add_data(Reference(ws, min_col=columna, min_row=2, max_row=cantidad + 1))
    grafica.set_categories(Reference(ws, min_col=1, min_row=2, max_row=cantidad + 1))
    grafica.series[0].graphicalProperties.solidFill = VERDE
    grafica.y_axis.numFmt = '"$"#,##0'
    resumen.add_chart(grafica, "C5")


def _construir_workbook(
    tipo: str, datos: dict[str, Any], desde: str, hasta: str
) -> Workbook:
    wb = Workbook()
    resumen = wb.active
    resumen.title = "Resumen"
    _escribir_resumen(resumen, _titulo(tipo), desde, hasta, _bloques(tipo, datos))
    marca = leer_marca()
    periodo = f"{formatos.fecha_mx_segura(desde)} a {formatos.fecha_mx_segura(hasta)}"
    preparar_hoja(resumen, marca.titulo, periodo)
    resumen.sheet_properties.tabColor = MARINO
    resumen.page_setup.fitToHeight = 1
    wb.properties.creator = marca.titulo
    resumen.merge_cells("A3:B3")
    resumen["A3"] = texto_excel_seguro(marca.titulo)
    resumen["A3"].font = LBL_FONT
    resumen["A3"].fill = GRAY_FILL
    resumen["A3"].alignment = Alignment(
        horizontal="center", vertical="center", wrap_text=True
    )
    resumen.row_dimensions[3].height = 18 * (1 + len(marca.titulo) // 48)
    if logo := marca.logo("secundario"):
        imagen = ExcelImage(io.BytesIO(logo))
        escala = min(120 / imagen.width, 72 / imagen.height)
        imagen.width *= escala
        imagen.height *= escala
        resumen.column_dimensions["C"].width = 19
        resumen.add_image(imagen, "C1")

    for indice, (nombre, columnas, filas, totales) in enumerate(_tablas(tipo, datos)):
        ws = wb.create_sheet(title=nombre[:31])
        preparar_hoja(ws, marca.titulo, periodo)
        escribir_detalle(
            ws, indice, columnas, filas_exportacion(columnas, filas), totales
        )
        if filas and nombre == _GRAFICAS.get(tipo):
            _grafica_excel(resumen, ws, nombre, columnas, len(filas))
    return wb


def _titulo(tipo: str) -> str:
    return {
        "ventas": "Reporte de ventas",
        "compras": "Reporte de compras",
        "inventario": "Reporte de inventario",
        "corte": "Corte de caja",
        "reporte": "Reporte de tienda",
    }[tipo]


def _bloques(
    tipo: str, datos: dict[str, Any]
) -> list[tuple[str, list[tuple[str, Any, bool]]]]:
    ventas = datos.get("sales", {})
    compras = datos.get("purchases", {})
    inventario = datos.get("inventory", {})
    corte = datos.get("cash", {})
    anterior = datos.get("cash_prev", {})
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]] = []

    if tipo in {"ventas", "reporte"}:
        bloques.append(
            (
                "Ventas",
                [
                    ("Ventas netas", ventas.get("total", 0), True),
                    ("Transacciones", ventas.get("transacciones", 0), False),
                    ("Ticket promedio", ventas.get("ticket_promedio", 0), True),
                    (
                        "Método de pago más usado",
                        ventas.get("metodo_pago", "N/D"),
                        False,
                    ),
                    ("Utilidad estimada", ventas.get("utilidad", 0), True),
                ],
            )
        )
    if tipo in {"compras", "reporte"}:
        bloques.append(
            (
                "Compras",
                [
                    ("Total comprado", compras.get("total", 0), True),
                    ("Órdenes", compras.get("ordenes", 0), False),
                ],
            )
        )
    if tipo in {"inventario", "reporte"}:
        bloques.append(
            (
                "Inventario",
                [
                    (
                        "Valor actual a precio de venta",
                        inventario.get("valor_total", 0),
                        True,
                    ),
                    (
                        "Stock bajo y agotado",
                        len(inventario.get("low_rows", [])),
                        False,
                    ),
                    (
                        "Sin compras ni ventas",
                        len(inventario.get("no_move_rows", [])),
                        False,
                    ),
                ],
            )
        )
    if tipo in {"corte", "reporte"}:
        bloques.append(
            (
                "Cobros por ventas",
                [
                    ("Ventas de todos los métodos", corte.get("total", 0), True),
                ],
            )
        )
    if tipo == "corte" and datos.get("historial_rows"):
        # Cada registro incluye el efectivo desde el inicio del día. El historial
        # viene ordenado por fecha e id descendentes, incluso en caso de empate.
        columnas = datos["historial_cols"]
        ultimos = {}
        fecha = columnas.index("fecha")
        for fila in datos["historial_rows"]:
            dia = str(fila[fecha])[:10]
            ultimos.setdefault(dia, fila)

        def suma(campo: str) -> float:
            indice = columnas.index(campo)
            return float(
                sum(Decimal(str(fila[indice] or 0)) for fila in ultimos.values())
            )

        bloques.append(
            (
                "Efectivo · último conteo de cada día",
                [
                    ("Días con conteo", len(ultimos), False),
                    ("Efectivo en sistema", suma("total_sistema"), True),
                    ("Efectivo contado", suma("total_fisico"), True),
                    ("Diferencia", suma("diferencia"), True),
                ],
            )
        )
    if tipo == "reporte":
        bloques.append(
            (
                "Comparativo",
                [
                    ("Ventas del periodo anterior", anterior.get("total", 0), True),
                    (
                        "Variación %",
                        fechas.percent_change(
                            float(corte.get("total", 0) or 0),
                            float(anterior.get("total", 0) or 0),
                        ),
                        False,
                    ),
                ],
            )
        )
    return bloques


def _recoger_datos(tipo: str, desde: str, hasta: str) -> dict[str, Any]:
    datos: dict[str, Any] = {}
    if tipo in {"ventas", "reporte"}:
        datos["sales"] = json_safe(reportes.fetch_sales_summary(desde, hasta))
    if tipo in {"compras", "reporte"}:
        datos["purchases"] = json_safe(reportes.fetch_purchase_summary(desde, hasta))
    if tipo in {"inventario", "reporte"}:
        datos["inventory"] = json_safe(reportes.fetch_inventory_summary(desde, hasta))
    if tipo in {"corte", "reporte"}:
        datos["cash"] = json_safe(reportes.fetch_cash_summary(desde, hasta))
    if tipo == "reporte":
        inicio = date.fromisoformat(desde)
        fin = date.fromisoformat(hasta)
        anterior_inicio, anterior_fin = fechas.previous_period_range(inicio, fin)
        datos["cash_prev"] = json_safe(
            reportes.fetch_cash_summary(
                anterior_inicio.isoformat(), anterior_fin.isoformat()
            )
        )
    if tipo in {"ventas", "compras"}:
        registros = (
            historial.fetch_sales_history(desde, hasta)
            if tipo == "ventas"
            else historial.fetch_purchase_history(desde, hasta)
        )
        datos["historial_cols"], datos["historial_rows"] = registros
    if tipo in {"ventas", "corte", "reporte"}:
        datos["devoluciones_cols"], datos["devoluciones_rows"] = db.fetchall(
            "SELECT d.id_devolucion, d.fecha, d.id_venta, d.tipo, d.efectivo, d.electronico, "
            "d.credito, d.efectivo + d.electronico + d.credito AS total, e.nombre AS empleado "
            "FROM dbo.devolucion d JOIN dbo.empleado e ON e.id_empleado=d.id_empleado "
            "WHERE d.fecha >= CAST(? AS date) AND d.fecha < DATEADD(day,1,CAST(? AS date)) "
            "ORDER BY d.fecha DESC,d.id_devolucion DESC", (desde, hasta),
        )
    if tipo == "corte":
        cols, rows = historial.fetch_cash_history(desde, hasta)
        datos["historial_cols"], datos["historial_rows"] = cols, rows
    return datos


def _workbook_bytes(wb: Workbook) -> bytes:
    """Guarda en memoria; si falla, reintenta con archivo temporal (fallback legado)."""
    try:
        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()
    except (PermissionError, OSError):
        ruta = (
            Path(tempfile.gettempdir())
            / f"exporte_{date.today():%d-%m-%Y}_{datetime.now():%H%M%S}.xlsx"
        )
        try:
            wb.save(ruta)
            return ruta.read_bytes()
        finally:
            ruta.unlink(missing_ok=True)


# ───────────────────────────── PDF con reportlab ─────────────────────────────


def _escape_xml(texto: Any) -> str:
    return (
        str("" if texto is None else texto)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _logo_reader(imagen: bytes | None = None) -> ImageReader | None:
    return ImageReader(io.BytesIO(imagen)) if imagen else None


def _dinero(valor: Any) -> str:
    if valor in ("", None):
        return ""
    try:
        limpio = str(valor).replace(",", "").replace("$", "").strip()
        return f"${Decimal(limpio):,.2f}"
    except (TypeError, ValueError, InvalidOperation):
        return str(valor)


def _texto_celda(valor: Any, es_fecha: bool, es_dinero: bool) -> str:
    if es_fecha:
        return formatos.fecha_mx_segura(valor)
    if es_dinero:
        return _dinero(valor)
    if isinstance(valor, (datetime, date)):
        return formatos.fecha_mx_segura(valor)
    return "" if valor is None else str(valor)


def _estilos_pdf() -> dict[str, ParagraphStyle]:
    normal = getSampleStyleSheet()["Normal"]
    return {
        "titulo": ParagraphStyle(
            "pdftitulo",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=colors.HexColor("#15314B"),
            spaceAfter=2,
        ),
        "subtitulo": ParagraphStyle(
            "pdfsubtitulo",
            parent=normal,
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#5A6774"),
        ),
        "seccion": ParagraphStyle(
            "pdfseccion",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=colors.HexColor("#15314B"),
            spaceBefore=8,
            spaceAfter=4,
        ),
        "bloque": ParagraphStyle(
            "pdfbloque",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=11,
            textColor=colors.white,
        ),
        "lbl": ParagraphStyle(
            "pdflbl",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
        ),
        "val": ParagraphStyle(
            "pdfval",
            alignment=TA_RIGHT,
            parent=normal,
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
        ),
        "hdr": ParagraphStyle(
            "pdfhdr",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "celda": ParagraphStyle(
            "pdfcelda",
            parent=normal,
            fontName="Helvetica",
            fontSize=8,
            leading=10,
        ),
        "numero": ParagraphStyle(
            "pdfnumero",
            parent=normal,
            fontName="Helvetica",
            fontSize=8,
            leading=10,
            alignment=TA_RIGHT,
        ),
        "total": ParagraphStyle(
            "pdftotal",
            alignment=TA_RIGHT,
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
        ),
        "nota": ParagraphStyle(
            "pdfnota",
            parent=normal,
            fontName="Helvetica-Oblique",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#7A8794"),
        ),
    }


def _dibujar_cabecera(
    canvas: Any, doc: Any, logo: ImageReader | None, fecha: str, nombre: str
) -> None:
    """Banda oscura con logo, nombre de la tienda y fecha de generación."""
    ancho, alto = letter
    canvas.saveState()
    canvas.setFillColor(colors.HexColor("#15314B"))
    canvas.rect(0, alto - 30 * mm, ancho, 30 * mm, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#24B7A3"))
    canvas.rect(0, alto - 30 * mm - 2, ancho, 2, fill=1, stroke=0)

    x = 18 * mm
    if logo is not None:
        try:
            ancho_img, alto_img = logo.getSize()
            altura = min(20 * mm, 34 * mm * alto_img / ancho_img)
            ancho_dibujo = ancho_img * altura / alto_img
            canvas.drawImage(
                logo,
                x,
                alto - 15 * mm - altura / 2,
                width=ancho_dibujo,
                height=altura,
                mask="auto",
            )
            x += ancho_dibujo + 6 * mm
        except Exception:
            logger.exception("No se pudo dibujar el logo en el PDF")

    canvas.setFillColor(colors.white)
    ancho_nombre = stringWidth(nombre, "Helvetica-Bold", 12)
    tamano = min(12, 12 * (ancho - x - 18 * mm) / max(ancho_nombre, 1))
    canvas.setFont("Helvetica-Bold", tamano)
    canvas.drawString(x, alto - 13 * mm, nombre)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#AAD4F5"))
    canvas.drawString(x, alto - 20 * mm, f"Generado el {fecha}")
    canvas.restoreState()


def _dibujar_pie(canvas: Any, doc: Any, titulo: str, fecha: str) -> None:
    ancho, _ = letter
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#DDDDDD"))
    canvas.setLineWidth(0.5)
    canvas.line(18 * mm, 14 * mm, ancho - 18 * mm, 14 * mm)
    canvas.setFillColor(colors.HexColor("#546678"))
    canvas.setFont("Helvetica", 8)
    canvas.drawString(18 * mm, 10 * mm, f"{titulo} - {fecha}")
    canvas.drawRightString(ancho - 18 * mm, 10 * mm, f"Página {doc.page}")
    canvas.restoreState()


ANCHO_PDF = letter[0] - 36 * mm - 12  # márgenes y relleno del marco


class _Barras(Flowable):
    """Importes comparables con una escala común, en pesos."""

    def __init__(self, titulo: str, valores: list[tuple[str, float]]):
        super().__init__()
        self.titulo = titulo
        self.valores = valores
        self.width = ANCHO_PDF
        self.height = 32 + 17 * len(valores)

    def draw(self):
        c = self.canv
        c.setFillColor(colors.HexColor("#EDF3F8"))
        c.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#15314B"))
        c.setFont("Helvetica-Bold", 10)
        c.drawString(10, self.height - 15, self.titulo)
        maximo = max(abs(valor) for _, valor in self.valores) or 1
        for i, (etiqueta, valor) in enumerate(self.valores):
            y = self.height - 32 - i * 17
            c.setFont("Helvetica", 8.5)
            c.setFillColor(colors.HexColor("#15314B"))
            c.drawString(10, y, etiqueta)
            c.drawRightString(self.width - 10, y, _dinero(valor))
            c.setFillColor(colors.HexColor("#096960" if i == 0 else "#39649B"))
            ancho = (self.width - 245) * abs(valor) / maximo
            if valor < 0:
                c.setFillColor(colors.HexColor("#AE3646"))
            c.rect(130, y, ancho, 7, fill=1, stroke=0)


def _barras_resumen(tipo, datos):
    if tipo == "reporte":
        return _Barras(
            "Operaciones del periodo",
            [
                ("Ventas", datos.get("sales", {}).get("total", 0)),
                ("Compras", datos.get("purchases", {}).get("total", 0)),
            ],
        )
    if tipo == "corte":
        filas = datos.get("cash", {}).get("rows", [])
        if filas and len(filas) <= 6:
            return _Barras(
                "Distribución de las ventas",
                [(str(m or "Sin método")[:20], float(v)) for m, v in filas],
            )
    return None


def _anchos(
    headers: Sequence[str], filas: Sequence[Sequence[Any]], disponible: float
) -> list[float]:
    """Reservar espacio para las palabras de cada título antes de repartir el resto."""
    minimos = []
    pesos = []
    for i, nombre in enumerate(headers):
        palabras = nombre.split() + (["Totales"] if i == 0 else [])
        minimo = max(stringWidth(p, "Helvetica-Bold", 8) for p in palabras) + 11
        if nombre == "Fecha":
            minimo = 76
        elif nombre == "Método de pago":
            minimo = stringWidth("TRANSFERENCIA", "Helvetica", 8) + 12
        elif nombre in {"Folio de venta", "Folio de compra"}:
            minimo = 48
        elif nombre.startswith("Total") or nombre in {
            "Monto",
            "Diferencia",
            "Precio venta",
        }:
            minimo = 68
        minimos.append(minimo)
        largo = max((len(str(fila[i] or "")) for fila in filas), default=1)
        pesos.append(max(1, min(40, largo) - int(minimo / 5)))
    sobrante = disponible - sum(minimos)
    if sobrante < 0:
        return [ancho * disponible / sum(minimos) for ancho in minimos]
    return [ancho + sobrante * peso / sum(pesos) for ancho, peso in zip(minimos, pesos)]


def _tabla_resumen_pdf(
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]],
    estilos: dict[str, ParagraphStyle],
) -> list[Any]:
    elementos: list[Any] = []
    for nombre, filas in bloques:
        datos = [[Paragraph(_escape_xml(nombre), estilos["bloque"]), ""]]
        for etiqueta, valor, es_dinero in filas:
            texto = (
                f"{valor:.2f} %"
                if etiqueta == "Variación %"
                else _texto_celda(valor, False, es_dinero)
            )
            datos.append(
                [
                    Paragraph(_escape_xml(etiqueta), estilos["lbl"]),
                    Paragraph(
                        _escape_xml(texto),
                        estilos["val"],
                    ),
                ]
            )
        tabla = PdfTable(
            datos, colWidths=[ANCHO_PDF * 0.61, ANCHO_PDF * 0.39], hAlign="LEFT"
        )
        tabla.setStyle(
            PdfTableStyle(
                [
                    ("SPAN", (0, 0), (1, 0)),
                    ("BACKGROUND", (0, 0), (1, 0), colors.HexColor("#096960")),
                    ("TEXTCOLOR", (0, 0), (1, 0), colors.white),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (0, -1),
                        [colors.HexColor("#EDF3F8"), colors.white],
                    ),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3E0")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elementos += [KeepTogether([tabla]), Spacer(1, 5)]
    return elementos


def _tabla_detalle_pdf(
    titulo: str,
    headers: Sequence[str],
    filas: Sequence[Sequence[Any]],
    con_totales: bool,
    estilos: dict[str, ParagraphStyle],
) -> PdfTable:
    dinero_cols = {i for i, campo in enumerate(headers, 1) if campo in IMPORTES}
    fecha_cols = {i for i, campo in enumerate(headers, 1) if campo == "fecha"}
    headers = formatos.pretty_cols(list(headers))
    disponible = ANCHO_PDF
    anchos = _anchos(headers, filas, disponible)

    datos = [
        [Paragraph(_escape_xml(titulo), estilos["seccion"])]
        + [""] * (len(headers) - 1),
        [Paragraph(_escape_xml(cabecera), estilos["hdr"]) for cabecera in headers],
    ]
    sumas: dict[int, Decimal] = {}
    for fila in filas:
        celdas: list[Any] = []
        for indice, valor in enumerate(fila, start=1):
            texto = _texto_celda(valor, indice in fecha_cols, indice in dinero_cols)
            estilo = (
                "numero"
                if isinstance(valor, (int, float)) and not isinstance(valor, bool)
                else "celda"
            )
            celdas.append(Paragraph(_escape_xml(texto), estilos[estilo]))
            if indice in dinero_cols and texto:
                try:
                    limpio = str(valor).replace(",", "").replace("$", "").strip()
                    sumas[indice] = sumas.get(indice, Decimal(0)) + Decimal(limpio)
                except (TypeError, ValueError, InvalidOperation):
                    pass
        datos.append(celdas)

    if con_totales and filas:
        fila_total: list[Any] = [Paragraph("Totales", estilos["total"])]
        for indice in range(2, len(headers) + 1):
            fila_total.append(
                Paragraph(_escape_xml(_dinero(sumas[indice])), estilos["total"])
                if indice in sumas
                else ""
            )
        datos.append(fila_total)

    tabla = PdfTable(datos, colWidths=anchos, repeatRows=2, hAlign="LEFT")
    estilo = [
        ("SPAN", (0, 0), (-1, 0)),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#096960")),
        ("GRID", (0, 1), (-1, -1), 0.4, colors.HexColor("#C9D3E0")),
        (
            "ROWBACKGROUNDS",
            (0, 2),
            (-1, -1),
            [colors.white, colors.HexColor("#F2F5FA")],
        ),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, 0), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if con_totales and filas:
        estilo += [
            ("NOSPLIT", (0, -2), (-1, -1)),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#D7F0EC")),
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#096960")),
        ]
    tabla.setStyle(PdfTableStyle(estilo))
    return tabla


def _pdf_bytes(tipo: str, datos: dict[str, Any], desde: str, hasta: str) -> bytes:
    """Genera el PDF profesional con reportlab: funciona sin sesión gráfica."""
    titulo = _titulo(tipo)
    fecha = fechas.get_cdmx_now().strftime("%d/%m/%Y")
    marca = leer_marca()
    logo = _logo_reader(marca.logo("secundario"))
    estilos = _estilos_pdf()

    buffer = io.BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=34 * mm,
        bottomMargin=20 * mm,
        title=f"{titulo} - {marca.titulo}",
        author=marca.titulo,
        subject=f"Periodo {formatos.fecha_mx_segura(desde)} a {formatos.fecha_mx_segura(hasta)}",
    )

    historia: list[Any] = [
        Paragraph(_escape_xml(titulo), estilos["titulo"]),
        Paragraph(
            f"{formatos.fecha_mx_segura(desde)} a {formatos.fecha_mx_segura(hasta)}  ·  Importes en pesos mexicanos (MXN)",
            estilos["subtitulo"],
        ),
        Spacer(1, 8),
    ]
    if grafica := _barras_resumen(tipo, datos):
        historia.extend([grafica, Spacer(1, 9)])
    historia += _tabla_resumen_pdf(_bloques(tipo, datos), estilos)

    con_detalle = False
    for nombre, columnas, filas, totales in _tablas(tipo, datos):
        headers = columnas
        limpias = filas_exportacion(columnas, filas)
        if not headers or not limpias:
            continue
        con_detalle = True
        historia.append(
            _tabla_detalle_pdf(
                _TITULOS.get(nombre, nombre), headers, limpias, totales, estilos
            )
        )
        historia.append(Spacer(1, 8))
    if not con_detalle:
        historia.append(
            Paragraph("Sin datos de detalle para el periodo.", estilos["nota"])
        )

    def dibujar(canvas: Any, doc: Any) -> None:
        _dibujar_cabecera(canvas, doc, logo, fecha, marca.titulo)
        _dibujar_pie(canvas, doc, titulo, fecha)

    documento.build(historia, onFirstPage=dibujar, onLaterPages=dibujar)
    return buffer.getvalue()


def _respuesta(contenido: bytes, nombre: str, media_type: str) -> StreamingResponse:
    return StreamingResponse(
        iter([contenido]),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get("/catalogo/clientes")
def catalogo_clientes(_user: Annotated[dict[str, Any], Depends(require_admin)]) -> StreamingResponse:
    """Lista pública de precios generada por el dueño. Solo contiene datos de venta."""
    fecha = fechas.get_cdmx_now()
    _, filas = db.fetchall("""
        SELECT c.nombre, p.nombre, CASE WHEN p.unidad_medida='granel' THEN 'kg' ELSE 'pieza' END,
               p.precio_venta
        FROM dbo.producto p JOIN dbo.categoria c ON p.id_categoria=c.id_categoria
        WHERE p.activo=1 AND p.id_estatus=1 AND ISNULL(p.eliminado,0)=0 AND p.precio_venta>0
          AND p.stock>ISNULL((SELECT SUM(saldo) FROM dbo.lote_producto l
                             WHERE l.id_producto=p.id_producto AND caducidad<?),0)
        ORDER BY c.nombre,p.nombre,p.id_producto
    """, (fecha.date(),))
    if not filas:
        raise HTTPException(409, "No hay productos disponibles con precio de venta.")
    marca = leer_marca()
    logo = _logo_reader(marca.logo("secundario"))
    estilos = _estilos_pdf()
    buffer = io.BytesIO()
    titulo = "Catálogo de productos"
    documento = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=18*mm, rightMargin=18*mm, topMargin=34*mm,
        bottomMargin=20*mm, title=titulo, author=marca.titulo,
    )
    def dibujar(canvas, doc):
        _dibujar_cabecera(canvas, doc, logo, fecha.strftime("%d/%m/%Y"), marca.titulo)
        _dibujar_pie(canvas, doc, titulo, fecha.strftime("%d/%m/%Y"))

    documento.build([
        Paragraph(titulo, estilos["titulo"]),
        Paragraph("Precios de lista en MXN. Confirma disponibilidad y promociones al hacer tu pedido.", estilos["subtitulo"]),
        Spacer(1, 9),
        _tabla_detalle_pdf("Productos disponibles en Matriz", ["categoria", "producto", "unidad", "precio_venta"],
                           [list(f) for f in filas], False, estilos),
    ], onFirstPage=dibujar, onLaterPages=dibujar)
    return _respuesta(buffer.getvalue(), "Catalogo-" + fecha.strftime("%Y-%m-%d") + ".pdf", "application/pdf")


@router.get("/{tipo}")
def exportar(
    tipo: Annotated[
        str, PathParam(pattern="^(ventas|compras|inventario|reporte|corte)$")
    ],
    _user: Annotated[
        dict[str, Any], Depends(require_permission("puede_exportar_reportes"))
    ],
    desde: Annotated[str, Query()] = "2020-01-01",
    hasta: Annotated[str, Query()] = "2030-12-31",
    formato: Annotated[str, Query(pattern="^(xlsx|pdf)$")] = "xlsx",
) -> StreamingResponse:
    """Descarga un Excel o un PDF real del tipo indicado.

    Requiere ``puede_exportar_reportes`` (DUENO siempre permitido) tanto para
    XLSX como para PDF: ``formato`` solo cambia el tipo de respuesta.
    """
    # Exportar no da acceso a datos de otra sección.
    if tipo in {"corte", "reporte"}:
        require_admin(_user)
    else:
        permiso = {
            "ventas": "puede_ver_ventas",
            "compras": "puede_crear_compras",
            "inventario": "puede_ver_stock",
        }[tipo]
        require_permission(permiso)(_user)
    inicio, fin = rango_fechas(desde, hasta)
    datos = _recoger_datos(tipo, inicio, fin)
    fecha = fechas.get_cdmx_now().strftime("%d-%m-%Y")

    try:
        if formato == "xlsx":
            contenido = _workbook_bytes(_construir_workbook(tipo, datos, inicio, fin))
            media_type = (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        else:
            contenido = _pdf_bytes(tipo, datos, inicio, fin)
            media_type = "application/pdf"
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "No se pudo generar la exportación %s en formato %s", tipo, formato
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"No se pudo generar el archivo {formato.upper()}.",
        ) from exc

    return _respuesta(contenido, f"{tipo}_{fecha}.{formato}", media_type)
