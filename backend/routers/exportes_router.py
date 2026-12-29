"""Exportaciones a Excel (openpyxl) y PDF (reportlab).

Los archivos se generan en memoria, sin interfaz gráfica.
"""

from __future__ import annotations

import io
import logging
import re
import sys
import tempfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)
from reportlab.platypus import Table as PdfTable
from reportlab.platypus import TableStyle as PdfTableStyle

from .. import db, fechas, formatos, historial, reportes
from ..auth import require_admin, require_permission
from ..branding import leer_marca
from ..utils import json_safe, texto_excel_seguro

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/exportes", tags=["exportes"])

TIPOS = ("ventas", "compras", "inventario", "reporte", "corte")
MONEY_FORMAT = '"$"#,##0.00'
QTY_FORMAT = "#,##0.##"

BLUE_FILL = PatternFill(fill_type="solid", fgColor="1A73E8")
GRAY_FILL = PatternFill(fill_type="solid", fgColor="F2F2F2")
TOTAL_FILL = PatternFill(fill_type="solid", fgColor="D9E1F2")
HDR_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
BODY_FONT = Font(name="Calibri", size=10)
BOLD_FONT = Font(name="Calibri", size=10, bold=True)
LBL_FONT = Font(name="Calibri", size=10, bold=True)
CENTER = Alignment(horizontal="center", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center", indent=1)
RIGHT = Alignment(horizontal="right", vertical="center")

MONEY_KEYWORDS = (
    "total",
    "precio",
    "costo",
    "importe",
    "monto",
    "pago",
    "cambio",
    "utilidad",
    "descuento",
    "valor",
    "subtotal",
    "diferencia",
    "ahorro",
    "ticket promedio",
)
DATE_KEYWORDS = ("fecha", "dia", "día", "creado en", "actualizado en")

HISTORIAL_CORTE_SQL = """
    SELECT c.id_corte, c.fecha, e.nombre AS empleado,
           c.total_sistema, c.total_fisico, c.diferencia, c.nota
    FROM dbo.corte_caja c
    LEFT JOIN dbo.empleado e ON e.id_empleado = c.id_empleado
    WHERE c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
    ORDER BY c.fecha DESC, c.id_corte DESC;
"""

# Los emojis de los bloques del Excel no existen en Helvetica (fuente del PDF).
_EMOJI_RE = re.compile("[\U0001f000-\U0001faff\u2190-\u2bff\ufe0f\u200d]")


def _fecha_iso(valor: str, nombre: str) -> str:
    texto = (valor or "").strip()
    if not texto:
        return ""
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{nombre} debe tener el formato YYYY-MM-DD.",
        ) from exc


def _rango(desde: str, hasta: str) -> tuple[str, str]:
    inicio, fin = _fecha_iso(desde, "desde"), _fecha_iso(hasta, "hasta")
    if inicio and fin and inicio > fin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha 'desde' no puede ser posterior a 'hasta'.",
        )
    return inicio, fin


def _mx(valor: Any) -> str:
    """Fechas en formato mexicano dd/MM/yyyy (helper del legado)."""
    try:
        return formatos.format_fecha_mx(valor)
    except Exception:  # noqa: BLE001 - el valor puede ser un tipo inesperado
        return str(valor or "")


def _limpiar_headers(columns: Sequence[Any]) -> list[str]:
    """Cabeceras legibles y únicas (openpyxl exige nombres de tabla válidos)."""
    resultado: list[str] = []
    vistos: dict[str, int] = {}
    for indice, columna in enumerate(columns, start=1):
        nombre = str(columna or "").strip() or f"Columna {indice}"
        if nombre in vistos:
            vistos[nombre] += 1
            nombre = f"{nombre} {vistos[nombre]}"
        else:
            vistos[nombre] = 1
        resultado.append(nombre)
    return resultado


def _filas(rows: Iterable[Sequence[Any]], ancho: int) -> list[list[Any]]:
    limpias: list[list[Any]] = []
    for fila in rows:
        valores = list(json_safe(fila))
        valores = (valores + [""] * ancho)[:ancho]
        limpias.append(valores)
    return limpias


def _valor_celda(valor: Any, es_fecha: bool, es_dinero: bool) -> Any:
    if es_fecha:
        return _mx(valor)
    if es_dinero and valor not in ("", None):
        try:
            return float(str(valor).replace(",", "").replace("$", "").strip())
        except (TypeError, ValueError):
            return "" if valor is None else texto_excel_seguro(valor)
    if valor is None:
        return ""
    if isinstance(valor, (datetime, date)):
        return _mx(valor)
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return valor
    return texto_excel_seguro(valor)


def _autosize(ws: Any) -> None:
    for columna in ws.columns:
        if not columna:
            continue
        letra = columna[0].column_letter
        largo = max(len(str(celda.value or "")) for celda in columna)
        ws.column_dimensions[letra].width = min(max(largo + 3, 12), 42)


def _escribir_resumen(
    ws: Any,
    titulo: str,
    desde: str,
    hasta: str,
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]],
) -> None:
    """Hoja Resumen con bloques etiqueta/valor y formatos monetarios MX."""
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 24
    ws.merge_cells("A1:B1")
    celda = ws["A1"]
    celda.value = titulo
    celda.font = TITLE_FONT
    celda.fill = BLUE_FILL
    celda.alignment = CENTER
    ws.row_dimensions[1].height = 26

    ws.cell(row=2, column=1, value="Periodo").font = LBL_FONT
    ws.cell(row=2, column=1).fill = GRAY_FILL
    ws.cell(row=2, column=1).alignment = LEFT
    ws.cell(row=2, column=2, value=f"{_mx(desde)} a {_mx(hasta)}").alignment = LEFT

    fila = 4
    for nombre_bloque, filas in bloques:
        ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
        cabecera = ws.cell(row=fila, column=1, value=nombre_bloque)
        cabecera.font = HDR_FONT
        cabecera.fill = BLUE_FILL
        cabecera.alignment = CENTER
        ws.row_dimensions[fila].height = 22
        fila += 1

        for etiqueta, valor, es_dinero in filas:
            lbl = ws.cell(row=fila, column=1, value=etiqueta)
            lbl.font = LBL_FONT
            lbl.fill = GRAY_FILL
            lbl.alignment = LEFT
            val = ws.cell(row=fila, column=2)
            val.value = _valor_celda(valor, False, es_dinero)
            val.font = BODY_FONT
            val.alignment = RIGHT if es_dinero or isinstance(valor, (int, float)) else LEFT
            if es_dinero and val.value not in ("", None):
                val.number_format = MONEY_FORMAT
            fila += 1
        fila += 1

    ws.freeze_panes = "A3"


def _escribir_detalle(
    ws: Any, indice: int, headers: Sequence[str], rows: Sequence[Sequence[Any]], con_totales: bool
) -> None:
    """Hoja de detalle con estilo Medium9, money/date y fila =SUM()."""
    money, fechas = _columnas_especiales(headers)

    ws.row_dimensions[1].height = 26
    for numero, cabecera in enumerate(headers, start=1):
        celda = ws.cell(row=1, column=numero, value=texto_excel_seguro(cabecera))
        celda.fill = BLUE_FILL
        celda.font = HDR_FONT
        celda.alignment = CENTER

    numericas: set[int] = set()
    for fila_idx, fila in enumerate(rows, start=2):
        ws.row_dimensions[fila_idx].height = 20
        for columna_idx, valor in enumerate(fila, start=1):
            celda = ws.cell(row=fila_idx, column=columna_idx)
            celda.font = BODY_FONT
            if columna_idx in fechas:
                celda.value = _mx(valor)
                celda.alignment = CENTER
            elif columna_idx in money:
                convertido = _valor_celda(valor, False, True)
                celda.value = convertido
                celda.alignment = RIGHT
                if isinstance(convertido, (int, float)):
                    celda.number_format = MONEY_FORMAT
                    numericas.add(columna_idx)
            elif isinstance(valor, (int, float)) and not isinstance(valor, bool):
                celda.value = valor
                celda.number_format = QTY_FORMAT
                celda.alignment = RIGHT
                if headers[columna_idx - 1].casefold() in {"cantidad", "unidades", "piezas"}:
                    numericas.add(columna_idx)
            else:
                celda.value = texto_excel_seguro(valor)
                celda.alignment = LEFT

    if con_totales and rows:
        fila_total = len(rows) + 2
        ws.row_dimensions[fila_total].height = 22
        etiqueta = ws.cell(row=fila_total, column=1, value="Totales")
        etiqueta.font = BOLD_FONT
        etiqueta.fill = TOTAL_FILL
        etiqueta.alignment = LEFT
        for columna_idx in numericas:
            letra = get_column_letter(columna_idx)
            celda = ws.cell(row=fila_total, column=columna_idx)
            celda.value = f"=SUM({letra}2:{letra}{len(rows) + 1})"
            celda.font = BOLD_FONT
            celda.fill = TOTAL_FILL
            celda.number_format = MONEY_FORMAT if columna_idx in money else QTY_FORMAT
            celda.alignment = RIGHT
        for columna_idx in range(2, len(headers) + 1):
            if columna_idx not in numericas:
                ws.cell(row=fila_total, column=columna_idx).fill = TOTAL_FILL

    if rows:
        referencia = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
        tabla = Table(displayName=f"TablaExporte{indice + 1}", ref=referencia)
        tabla.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium9",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        try:
            ws.add_table(tabla)
        except ValueError:
            # Cabeceras duplicadas/inesperadas: se conserva el formato sin tabla.
            pass

    ws.freeze_panes = "A2"
    _autosize(ws)


def _tablas(
    tipo: str, datos: dict[str, Any]
) -> list[tuple[str, Sequence[Any], Sequence[Sequence[Any]], bool]]:
    """Selecta las tablas de detalle; la usan Excel y PDF con el mismo orden."""
    ventas = datos.get("sales", {})
    compras = datos.get("purchases", {})
    inventario = datos.get("inventory", {})
    corte = datos.get("cash", {})

    tablas: list[tuple[str, Sequence[Any], Sequence[Sequence[Any]], bool]] = []
    if tipo in {"ventas", "reporte"}:
        tablas.append(("Top ventas", ventas.get("top_cols", []), ventas.get("top_rows", []), True))
    if tipo in {"compras", "reporte"}:
        tablas.append(
            ("Proveedores", compras.get("prov_cols", []), compras.get("prov_rows", []), True)
        )
    if tipo in {"inventario", "reporte"}:
        tablas.append(
            ("Stock bajo", inventario.get("low_cols", []), inventario.get("low_rows", []), False)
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
    if tipo == "corte" and "historial_cols" in datos:
        tablas.append(("Historial cortes", datos["historial_cols"], datos["historial_rows"], True))
    if tipo == "ventas" and "historial_cols" in datos:
        tablas.insert(0, ("Ventas", datos["historial_cols"], datos["historial_rows"], True))
    if tipo == "compras" and "historial_cols" in datos:
        tablas.insert(0, ("Compras", datos["historial_cols"], datos["historial_rows"], True))
    return tablas


def _construir_workbook(tipo: str, datos: dict[str, Any], desde: str, hasta: str) -> Workbook:
    wb = Workbook()
    resumen = wb.active
    resumen.title = "Resumen"
    _escribir_resumen(resumen, _titulo(tipo), desde, hasta, _bloques(tipo, datos))
    marca = leer_marca()
    wb.properties.creator = marca.titulo
    resumen.merge_cells("A3:B3")
    resumen["A3"] = texto_excel_seguro(marca.titulo)
    resumen["A3"].font = LBL_FONT
    resumen["A3"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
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
        headers = _limpiar_headers(formatos.pretty_cols(list(columnas)))
        _escribir_detalle(ws, indice, headers, _filas(filas, len(headers)), totales)
    return wb


def _titulo(tipo: str) -> str:
    return {
        "ventas": "Reporte de ventas",
        "compras": "Reporte de compras",
        "inventario": "Reporte de inventario",
        "corte": "Corte de caja",
        "reporte": "Reporte de tienda",
    }[tipo]


def _bloques(tipo: str, datos: dict[str, Any]) -> list[tuple[str, list[tuple[str, Any, bool]]]]:
    ventas = datos.get("sales", {})
    compras = datos.get("purchases", {})
    inventario = datos.get("inventory", {})
    corte = datos.get("cash", {})
    anterior = datos.get("cash_prev", {})
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]] = []

    if tipo in {"ventas", "reporte"}:
        bloques.append(
            (
                "💰 Ventas",
                [
                    ("Total vendido", ventas.get("total", 0), True),
                    ("Transacciones", ventas.get("transacciones", 0), False),
                    ("Ticket promedio", ventas.get("ticket_promedio", 0), True),
                    ("Método de pago más usado", ventas.get("metodo_pago", "N/D"), False),
                    ("Utilidad estimada", ventas.get("utilidad", 0), True),
                ],
            )
        )
    if tipo in {"compras", "reporte"}:
        bloques.append(
            (
                "🛒 Compras",
                [
                    ("Total comprado", compras.get("total", 0), True),
                    ("Órdenes", compras.get("ordenes", 0), False),
                ],
            )
        )
    if tipo in {"inventario", "reporte"}:
        bloques.append(
            (
                "📦 Inventario",
                [
                    ("Valor total del inventario", inventario.get("valor_total", 0), True),
                    ("Productos con stock bajo", len(inventario.get("low_rows", [])), False),
                    ("Productos sin movimiento", len(inventario.get("no_move_rows", [])), False),
                ],
            )
        )
    if tipo in {"corte", "reporte"}:
        bloques.append(
            (
                "🏦 Corte de caja",
                [
                    ("Total del periodo", corte.get("total", 0), True),
                ],
            )
        )
    if tipo == "reporte":
        bloques.append(
            (
                "📈 Comparativo",
                [
                    ("Corte periodo anterior", anterior.get("total", 0), True),
                    (
                        "Variación %",
                        fechas.percent_change(
                            float(corte.get("total", 0) or 0), float(anterior.get("total", 0) or 0)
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
            reportes.fetch_cash_summary(anterior_inicio.isoformat(), anterior_fin.isoformat())
        )
    if tipo in {"ventas", "compras"}:
        registros = (
            historial.fetch_sales_history(desde, hasta)
            if tipo == "ventas"
            else historial.fetch_purchase_history(desde, hasta)
        )
        datos["historial_cols"], datos["historial_rows"] = registros
    if tipo == "corte":
        cols, rows = db.fetchall(HISTORIAL_CORTE_SQL, (desde, hasta))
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


def _sin_emoji(texto: Any) -> str:
    """Helvetica no tiene glifos emoji: se descartan antes de dibujar."""
    return _EMOJI_RE.sub("", str(texto or "")).strip()


def _escape_xml(texto: Any) -> str:
    return str(texto or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _logo_reader(imagen: bytes | None = None) -> ImageReader | None:
    """Logo ``2.png`` de la raíz del proyecto (o de ``_MEIPASS`` en el .exe)."""
    if imagen:
        return ImageReader(io.BytesIO(imagen))
    raiz = Path(__file__).resolve().parent.parent.parent
    base = Path(getattr(sys, "_MEIPASS", raiz))
    for ruta in (base / "2.png", raiz / "2.png"):
        if not ruta.is_file():
            continue
        try:
            # reportlab detecta el formato real por contenido (el archivo se
            # llama .png pero es JPEG), así se incrusta sin recodificar.
            lector = ImageReader(str(ruta))
            lector.getSize()
            return lector
        except Exception:  # noqa: BLE001 - fallo de lectura: se recodifica
            try:
                from PIL import Image as PilImage  # dependencia de reportlab

                with PilImage.open(ruta) as original:
                    rgb = original.convert("RGB")
                    buffer = io.BytesIO()
                    rgb.save(buffer, format="PNG")
                buffer.seek(0)
                return ImageReader(buffer)
            except Exception:  # noqa: BLE001 - logo inválido, se omite
                return None
    return None


def _dinero(valor: Any) -> str:
    if valor in ("", None):
        return ""
    try:
        limpio = str(valor).replace(",", "").replace("$", "").strip()
        return f"${float(limpio):,.2f}"
    except (TypeError, ValueError):
        return str(valor)


def _texto_celda(valor: Any, es_fecha: bool, es_dinero: bool) -> str:
    if es_fecha:
        return _mx(valor)
    if es_dinero:
        return _dinero(valor)
    if isinstance(valor, (datetime, date)):
        return _mx(valor)
    return "" if valor is None else str(valor)


def _columnas_especiales(headers: Sequence[str]) -> tuple[set[int], set[int]]:
    dinero, fechas = set[int](), set[int]()
    for numero, cabecera in enumerate(headers, start=1):
        clave = str(cabecera).strip().lower()
        if clave not in {"método de pago", "metodo de pago", "método pago"} and any(
            palabra in clave for palabra in MONEY_KEYWORDS
        ):
            dinero.add(numero)
        if clave in ("dia", "día") or any(palabra in clave for palabra in DATE_KEYWORDS):
            fechas.add(numero)
    return dinero, fechas


def _estilos_pdf() -> dict[str, ParagraphStyle]:
    normal = getSampleStyleSheet()["Normal"]
    return {
        "titulo": ParagraphStyle(
            "pdftitulo",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=colors.HexColor("#1A1A2E"),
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
            textColor=colors.HexColor("#1A1A2E"),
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
            parent=normal,
            fontName="Helvetica",
            fontSize=8.5,
            leading=11,
        ),
        "hdr": ParagraphStyle(
            "pdfhdr",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=9,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "celda": ParagraphStyle(
            "pdfcelda",
            parent=normal,
            fontName="Helvetica",
            fontSize=7.5,
            leading=9,
        ),
        "total": ParagraphStyle(
            "pdftotal",
            parent=normal,
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=9,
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
    canvas.setFillColor(colors.HexColor("#1A1A2E"))
    canvas.rect(0, alto - 30 * mm, ancho, 30 * mm, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#4A90D9"))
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
    canvas.setFillColor(colors.HexColor("#888888"))
    canvas.setFont("Helvetica", 8)
    canvas.drawString(18 * mm, 10 * mm, f"{titulo} - {fecha}")
    canvas.drawRightString(ancho - 18 * mm, 10 * mm, f"Página {doc.page}")
    canvas.restoreState()


def _anchos(
    headers: Sequence[str], filas: Sequence[Sequence[Any]], disponible: float
) -> list[float]:
    """Anchos proporcionales al contenido, con tope para no desbordar la hoja."""
    total_columnas = max(len(headers), 1)
    largos: list[int] = []
    for indice in range(total_columnas):
        largo = len(str(headers[indice])) if indice < len(headers) else 8
        for fila in filas:
            if indice < len(fila):
                largo = max(largo, len(str(fila[indice] or "")))
        largos.append(min(max(largo, 8), 40))
    total = sum(largos) or 1
    anchos = [max(24.0, disponible * largo / total) for largo in largos]
    if sum(anchos) > disponible:
        escala = disponible / sum(anchos)
        anchos = [ancho * escala for ancho in anchos]
    return anchos


def _tabla_resumen_pdf(
    bloques: list[tuple[str, list[tuple[str, Any, bool]]]],
    estilos: dict[str, ParagraphStyle],
) -> list[Any]:
    elementos: list[Any] = []
    for nombre, filas in bloques:
        datos = [[Paragraph(_escape_xml(_sin_emoji(nombre)), estilos["bloque"]), ""]]
        for etiqueta, valor, es_dinero in filas:
            datos.append(
                [
                    Paragraph(_escape_xml(_sin_emoji(etiqueta)), estilos["lbl"]),
                    Paragraph(
                        _escape_xml(_texto_celda(valor, False, es_dinero)),
                        estilos["val"],
                    ),
                ]
            )
        tabla = PdfTable(datos, colWidths=[100 * mm, 60 * mm], hAlign="LEFT")
        tabla.setStyle(
            PdfTableStyle(
                [
                    ("SPAN", (0, 0), (1, 0)),
                    ("BACKGROUND", (0, 0), (1, 0), colors.HexColor("#1A73E8")),
                    ("TEXTCOLOR", (0, 0), (1, 0), colors.white),
                    ("ROWBACKGROUNDS", (0, 1), (0, -1), [colors.HexColor("#F2F2F2"), colors.white]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3E0")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elementos += [tabla, Spacer(1, 5)]
    return elementos


def _tabla_detalle_pdf(
    headers: Sequence[str],
    filas: Sequence[Sequence[Any]],
    con_totales: bool,
    estilos: dict[str, ParagraphStyle],
) -> PdfTable:
    dinero_cols, fecha_cols = _columnas_especiales(headers)
    disponible = letter[0] - 36 * mm  # márgenes de 18 mm a cada lado
    anchos = _anchos(headers, filas, disponible)

    datos = [[Paragraph(_escape_xml(cabecera), estilos["hdr"]) for cabecera in headers]]
    sumas: dict[int, float] = {}
    for fila in filas:
        celdas: list[Any] = []
        for indice, valor in enumerate(fila, start=1):
            texto = _texto_celda(valor, indice in fecha_cols, indice in dinero_cols)
            celdas.append(Paragraph(_escape_xml(texto), estilos["celda"]))
            if indice in dinero_cols and texto:
                try:
                    limpio = str(valor).replace(",", "").replace("$", "").strip()
                    sumas[indice] = sumas.get(indice, 0.0) + float(limpio)
                except (TypeError, ValueError):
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

    tabla = PdfTable(datos, colWidths=anchos, repeatRows=1, hAlign="LEFT")
    estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1A73E8")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3E0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5FA")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if con_totales and filas:
        estilo += [
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#D9E1F2")),
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#1A73E8")),
        ]
    tabla.setStyle(PdfTableStyle(estilo))
    return tabla


def _pdf_bytes(tipo: str, datos: dict[str, Any], desde: str, hasta: str) -> bytes:
    """Genera el PDF profesional con reportlab: funciona sin sesión gráfica."""
    titulo = _titulo(tipo)
    fecha = date.today().strftime("%d/%m/%Y")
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
        subject=f"Periodo {_mx(desde)} a {_mx(hasta)}",
    )

    historia: list[Any] = [
        Paragraph(_escape_xml(titulo), estilos["titulo"]),
        Paragraph(f"Periodo: {_mx(desde)} a {_mx(hasta)}", estilos["subtitulo"]),
        Spacer(1, 8),
        Paragraph("Resumen del periodo", estilos["seccion"]),
    ]
    historia += _tabla_resumen_pdf(_bloques(tipo, datos), estilos)

    historia.append(Paragraph("Detalle", estilos["seccion"]))
    con_detalle = False
    for nombre, columnas, filas, totales in _tablas(tipo, datos):
        headers = _limpiar_headers(formatos.pretty_cols(list(columnas)))
        limpias = _filas(filas, len(headers))
        if not headers or not limpias:
            continue
        con_detalle = True
        historia.append(Paragraph(_escape_xml(_sin_emoji(nombre)), estilos["seccion"]))
        historia.append(_tabla_detalle_pdf(headers, limpias, totales, estilos))
        historia.append(Spacer(1, 8))
    if not con_detalle:
        historia.append(Paragraph("Sin datos de detalle para el periodo.", estilos["nota"]))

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


@router.get("/{tipo}")
def exportar(
    tipo: Annotated[str, PathParam(pattern="^(ventas|compras|inventario|reporte|corte)$")],
    _user: Annotated[dict[str, Any], Depends(require_permission("puede_exportar_reportes"))],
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
    inicio, fin = _rango(desde, hasta)
    datos = _recoger_datos(tipo, inicio, fin)
    fecha = date.today().strftime("%d-%m-%Y")

    try:
        if formato == "xlsx":
            contenido = _workbook_bytes(_construir_workbook(tipo, datos, inicio, fin))
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            contenido = _pdf_bytes(tipo, datos, inicio, fin)
            media_type = "application/pdf"
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("No se pudo generar la exportación %s en formato %s", tipo, formato)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"No se pudo generar el archivo {formato.upper()}.",
        ) from exc

    return _respuesta(contenido, f"{tipo}_{fecha}.{formato}", media_type)
