from __future__ import annotations

import logging
import os
import subprocess
from datetime import date, datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from PyQt5.QtGui import QTextDocument
from PyQt5.QtPrintSupport import QPrinter
from PyQt5.QtWidgets import QFileDialog, QMessageBox, QTableWidget

from backend.formatos import format_fecha_mx

logger = logging.getLogger(__name__)

BLUE_FILL = PatternFill(fill_type="solid", fgColor="1A73E8")

GRAY_FILL = PatternFill(fill_type="solid", fgColor="F1F3F4")

WHITE_FONT = Font(color="FFFFFF", bold=True)

BOLD_FONT = Font(bold=True)


def ensure_folder_and_open(folder_path: str):
    """Garantiza que una carpeta exista y luego abre un archivo o ruta destino."""
    os.makedirs(folder_path, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(folder_path)
        else:
            subprocess.Popen(["xdg-open", folder_path])
    except Exception:
        logger.exception("No se pudo abrir carpeta %s", folder_path)


def autosize_ws(ws):
    """Ajusta el ancho de columnas según contenido (omite fila de encabezado para tabla)."""
    for col in ws.columns:
        col_letter = col[0].column_letter
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 42)


_XL_MONEY_HDRS = {
    "monto",
    "total",
    "importe",
    "precio",
    "precio compra",
    "precio venta",
    "costo",
    "costo promedio",
    "valor",
    "ticket promedio",
    "utilidad",
    "descuento",
    "ahorro",
    "pago recibido",
    "cambio",
    "total sistema",
    "total físico",
    "total fisico",
    "diferencia",
    "subtotal",
    "valor descuento",
    "pago con",
}

_XL_DATE_HDRS = {
    "fecha",
    "fecha inicio",
    "fecha fin",
    "creado en",
    "actualizado en",
    "día",
    "dia",
    "fecha compra",
    "fecha venta",
    "fecha corte",
}


def _safe_xl_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def _normalize_sheet_rows(
    headers: list[str], rows: list[tuple[Any, ...]]
) -> tuple[list[str], list[tuple[Any, ...]]]:
    clean_headers = [str(h or "").strip() for h in headers]
    if len(clean_headers) == 1 and clean_headers[0].strip().lower() == "resumen":
        base = [
            "Periodo",
            "Total vendido",
            "Transacciones",
            "Ticket promedio",
            "Método de pago más usado",
            "Utilidad estimada",
            "Total comprado",
            "Órdenes",
        ]
        merged = []
        for row in rows:
            parts = [_safe_xl_text(v) for v in row if _safe_xl_text(v)]
            if len(parts) == 1 and len(base) > 1:
                raw = parts[0]
                if "-" in raw and ":" in raw:
                    parts = [p.strip() for p in raw.split("-") if p.strip()]
            mapped = [""] * len(base)
            extras = []
            for idx, part in enumerate(parts):
                if idx < len(base):
                    mapped[idx] = part
                else:
                    extras.append(part)
            for extra in extras:
                low = extra.lower()
                if low.startswith("periodo:"):
                    mapped[0] = extra
                elif low.startswith(("reporte de ventas", "total vendido")):
                    mapped[1] = extra
                elif low.startswith("transacciones"):
                    mapped[2] = extra
                elif low.startswith("ticket promedio"):
                    mapped[3] = extra
                elif low.startswith(("método de pago", "metodo de pago")):
                    mapped[4] = extra
                elif low.startswith("utilidad estimada"):
                    mapped[5] = extra
                elif low.startswith(("reporte de compras", "total comprado")):
                    mapped[6] = extra
                elif low.startswith(("órdenes", "ordenes")):
                    mapped[7] = extra
            merged.append(tuple(mapped))
        return base, merged
    return clean_headers, rows


def _apply_summary_layout(
    ws, headers: list[str], rows: list[tuple[Any, ...]], hdr_font, body_font, hdr_fill, center, left
):
    if [str(h).strip().lower() for h in headers] != [
        "periodo",
        "total vendido",
        "transacciones",
        "ticket promedio",
        "método de pago más usado",
        "utilidad estimada",
        "total comprado",
        "órdenes",
    ] or not rows:
        return False

    values = [rows[0][i] if i < len(rows[0]) else "" for i in range(len(headers))]
    widths = [20, 18, 15, 18, 24, 18, 18, 12]

    ws.delete_rows(1, ws.max_row)
    ws.merge_cells("A1:H1")
    title = ws["A1"]
    title.value = "Resumen del reporte"
    title.font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    title.fill = hdr_fill
    title.alignment = center
    ws.row_dimensions[1].height = 24

    for idx, head in enumerate(headers, start=1):
        c = ws.cell(row=2, column=idx, value=head)
        c.font = hdr_font
        c.fill = hdr_fill
        c.alignment = center

    for idx, val in enumerate(values, start=1):
        c = ws.cell(row=3, column=idx, value=_safe_xl_text(val))
        c.font = body_font
        c.alignment = left if idx in (1, 5) else center

    ws.freeze_panes = "A3"
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + idx)].width = width
    return True


def _write_report_summary_sheet(ws, data: dict) -> None:
    """Escribe la hoja 'Resumen' del reporte anual/periódico directamente desde datos estructurados.

    Construye cuatro bloques fijos (Ventas, Compras, Inventario, Corte de caja) con celdas
    reales de etiqueta/valor, sin parsear texto. Si mañana se agrega un bloque nuevo basta
    con añadirlo aquí; el resto del sistema no se ve afectado.
    """
    BLUE = PatternFill(fill_type="solid", fgColor="1A73E8")
    GRAY = PatternFill(fill_type="solid", fgColor="F2F2F2")
    HDR = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    LBL = Font(name="Calibri", size=10, bold=True)
    VAL = Font(name="Calibri", size=10)
    CENTER = Alignment(horizontal="center", vertical="center")
    LEFT = Alignment(horizontal="left", vertical="center", indent=1)
    RIGHT = Alignment(horizontal="right", vertical="center")
    MONEY = '"$"#,##0.00'

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 22

    sales = data.get("sales", {})
    purchases = data.get("purchases", {})
    inventory = data.get("inventory", {})
    cash = data.get("cash", {})

    # Cada bloque es: (título, [(etiqueta, valor, es_monetario), ...])
    blocks = [
        (
            "💰 Ventas",
            [
                ("Total vendido", sales.get("total", 0), True),
                ("Transacciones", sales.get("transacciones", 0), False),
                ("Ticket promedio", sales.get("ticket_promedio", 0), True),
                ("Método de pago más usado", sales.get("metodo_pago", "N/D"), False),
                ("Utilidad estimada", sales.get("utilidad", 0), True),
            ],
        ),
        (
            "🛒 Compras",
            [
                ("Total comprado", purchases.get("total", 0), True),
                ("Órdenes", purchases.get("ordenes", 0), False),
            ],
        ),
        (
            "📦 Inventario",
            [
                ("Valor total del inventario", inventory.get("valor_total", 0), True),
                ("Productos con stock bajo", len(inventory.get("low_rows", [])), False),
                ("Productos sin movimiento", len(inventory.get("no_move_rows", [])), False),
            ],
        ),
        (
            "🏦 Corte de caja",
            [
                ("Total del periodo", cash.get("total", 0), True),
            ],
        ),
    ]

    row = 1
    for titulo, filas in blocks:
        # Encabezado del bloque
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        c = ws.cell(row=row, column=1, value=titulo)
        c.font = HDR
        c.fill = BLUE
        c.alignment = CENTER
        ws.row_dimensions[row].height = 22
        row += 1

        for etiqueta, valor, es_monetario in filas:
            ws.row_dimensions[row].height = 18
            lbl_cell = ws.cell(row=row, column=1, value=etiqueta)
            lbl_cell.font = LBL
            lbl_cell.fill = GRAY
            lbl_cell.alignment = LEFT

            val_cell = ws.cell(row=row, column=2)
            val_cell.font = VAL
            if es_monetario:
                try:
                    val_cell.value = float(valor)
                except (TypeError, ValueError):
                    val_cell.value = valor
                val_cell.number_format = MONEY
                val_cell.alignment = RIGHT
            else:
                val_cell.value = valor
                val_cell.alignment = LEFT if isinstance(valor, str) else RIGHT

            row += 1

        row += 1  # Espacio entre bloques


def export_report_to_excel(
    parent, data: dict, detail_sheets: list[tuple[str, list[str], list[tuple[Any, ...]], bool]]
):
    """Exporta el reporte completo a Excel con una hoja de Resumen estructurada.

    La hoja 'Resumen' se construye desde los diccionarios de datos (sales, purchases,
    inventory, cash), no desde el texto de pantalla. Las hojas de detalle se delegan
    a export_tables_to_excel para no duplicar lógica de formato.

    Esta función reemplaza la llamada directa a export_tables_to_excel en ReportsView
    para evitar que un bloque de texto multilinea se convierta en una sola celda de Excel.
    """
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_filename = f"reportes_{fecha_hoy.strftime('%d-%m-%Y')}"
    default_path = os.path.join(folder, f"{base_filename}.xlsx")

    # ── Construir workbook: primero el Resumen, luego las hojas de detalle ──
    wb = Workbook()
    ws_resumen = wb.active
    ws_resumen.title = "Resumen"
    _write_report_summary_sheet(ws_resumen, data)

    # Hojas de detalle: reutilizamos los estilos de export_tables_to_excel
    HDR_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    BODY_FONT = Font(name="Calibri", size=10)
    TOTAL_FONT = Font(name="Calibri", size=10, bold=True)
    TOTAL_FILL = PatternFill(fill_type="solid", fgColor="D9E1F2")
    C_CENTER = Alignment(horizontal="center", vertical="center")
    C_RIGHT = Alignment(horizontal="right", vertical="center")
    C_LEFT = Alignment(horizontal="left", vertical="center", indent=1)

    for sheet_idx, (sheet_name, headers, rows, with_totals) in enumerate(detail_sheets):
        ws = wb.create_sheet(title=sheet_name[:31])
        headers, rows = _normalize_sheet_rows(headers, rows)

        money_col_idxs: set = set()
        date_col_idxs: set = set()
        for c_idx, h in enumerate(headers, start=1):
            h_l = str(h or "").strip().lower()
            if h_l in _XL_MONEY_HDRS or any(
                kw in h_l
                for kw in (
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
                )
            ):
                money_col_idxs.add(c_idx)
            if h_l in _XL_DATE_HDRS or h_l.startswith("fecha") or h_l == "dia" or h_l == "día":
                date_col_idxs.add(c_idx)

        ws.row_dimensions[1].height = 26
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.fill = BLUE_FILL
            cell.font = HDR_FONT
            cell.alignment = C_CENTER

        numeric_cols: set = set()
        for r_idx, row in enumerate(rows, start=2):
            ws.row_dimensions[r_idx].height = 20
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.font = BODY_FONT

                if c_idx in date_col_idxs:
                    cell.value = format_fecha_mx(val)
                    cell.alignment = C_CENTER
                elif c_idx in money_col_idxs:
                    num_val = None
                    try:
                        if val not in ("", None):
                            num_val = float(str(val).replace(",", "").replace("$", "").strip())
                    except (ValueError, TypeError):
                        pass
                    if num_val is not None:
                        cell.value = num_val
                        cell.number_format = '"$"#,##0.00'
                        cell.alignment = C_RIGHT
                        numeric_cols.add(c_idx)
                    else:
                        cell.value = "" if val is None else str(val)
                        cell.alignment = C_RIGHT
                elif isinstance(val, (int, float)):
                    cell.value = val
                    cell.number_format = "#,##0.##"
                    cell.alignment = C_RIGHT
                    numeric_cols.add(c_idx)
                else:
                    cell.value = "" if val is None else str(val)
                    cell.alignment = C_LEFT

        if with_totals and rows:
            total_row_idx = len(rows) + 2
            ws.row_dimensions[total_row_idx].height = 22
            tc = ws.cell(row=total_row_idx, column=1, value="Totales")
            tc.font = TOTAL_FONT
            tc.fill = TOTAL_FILL
            tc.alignment = C_LEFT
            for c_idx in numeric_cols:
                col_letter = get_column_letter(c_idx)
                c = ws.cell(row=total_row_idx, column=c_idx)
                c.value = f"=SUM({col_letter}2:{col_letter}{len(rows) + 1})"
                c.font = TOTAL_FONT
                c.fill = TOTAL_FILL
                c.number_format = '"$"#,##0.00' if c_idx in money_col_idxs else "#,##0.##"
                c.alignment = C_RIGHT
            for c_idx in range(2, len(headers) + 1):
                if c_idx not in numeric_cols:
                    ec = ws.cell(row=total_row_idx, column=c_idx)
                    if not ec.fill or ec.fill.fill_type in (None, "none"):
                        ec.fill = TOTAL_FILL

        if rows:
            last_data_row = len(rows) + 1
            last_col = len(headers)
            tbl_ref = f"A1:{get_column_letter(last_col)}{last_data_row}"
            tbl = Table(displayName=f"TablaReporte{sheet_idx + 1}", ref=tbl_ref)
            tbl.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium9",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            ws.add_table(tbl)

        ws.freeze_panes = "A2"
        autosize_ws(ws)

    # ── Guardar con el mismo mecanismo de fallback que export_tables_to_excel ──
    try:
        path = default_path
        wb.save(path)
    except PermissionError:
        logger.exception("No se pudo guardar el reporte en: %s", default_path)
        alt_filename = f"{base_filename}_{datetime.now().strftime('%H%M%S')}.xlsx"
        alt_path = os.path.join(folder, alt_filename)
        try:
            wb.save(alt_path)
            path = alt_path
            QMessageBox.warning(
                parent,
                "Archivo en uso",
                "El archivo original estaba abierto o bloqueado. Se guardó una copia con otro nombre.",
            )
        except PermissionError:
            logger.exception("No se pudo guardar con nombre alterno: %s", alt_path)
            save_path, _ = QFileDialog.getSaveFileName(
                parent, "Guardar archivo Excel", alt_path, "Archivos Excel (*.xlsx)"
            )
            if not save_path:
                QMessageBox.information(parent, "Exportación cancelada", "No se guardó el archivo.")
                return None
            if not save_path.lower().endswith(".xlsx"):
                save_path += ".xlsx"
            wb.save(save_path)
            path = save_path

    QMessageBox.information(parent, "Excel generado", f"Archivo guardado en:\n{path}")
    ensure_folder_and_open(os.path.dirname(path))
    return path


def export_tables_to_excel(
    parent, file_prefix: str, sheets: list[tuple[str, list[str], list[tuple[Any, ...]], bool]]
):
    """Exporta una o varias tablas del sistema a un archivo Excel con formato profesional."""
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_filename = f"{file_prefix}_{fecha_hoy.strftime('%d-%m-%Y')}"
    default_path = os.path.join(folder, f"{base_filename}.xlsx")

    # Estilos
    HDR_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    BODY_FONT = Font(name="Calibri", size=10)
    TOTAL_FONT = Font(name="Calibri", size=10, bold=True)
    TOTAL_FILL = PatternFill(fill_type="solid", fgColor="D9E1F2")
    C_CENTER = Alignment(horizontal="center", vertical="center")
    C_RIGHT = Alignment(horizontal="right", vertical="center")
    C_LEFT = Alignment(horizontal="left", vertical="center", indent=1)

    wb = Workbook()
    first = True
    for sheet_idx, (sheet_name, headers, rows, with_totals) in enumerate(sheets):
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = sheet_name[:31]

        headers, rows = _normalize_sheet_rows(headers, rows)

        # Detectar columnas monetarias y de fecha por encabezado
        money_col_idxs: set = set()
        date_col_idxs: set = set()
        for c_idx, h in enumerate(headers, start=1):
            h_l = str(h or "").strip().lower()
            if h_l in _XL_MONEY_HDRS or any(
                kw in h_l
                for kw in (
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
                )
            ):
                money_col_idxs.add(c_idx)
            if h_l in _XL_DATE_HDRS or h_l.startswith("fecha") or h_l == "dia" or h_l == "día":
                date_col_idxs.add(c_idx)

        if _apply_summary_layout(
            ws, headers, rows, HDR_FONT, BODY_FONT, BLUE_FILL, C_CENTER, C_LEFT
        ):
            continue

        # Encabezados
        ws.row_dimensions[1].height = 26
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.fill = BLUE_FILL
            cell.font = HDR_FONT
            cell.alignment = C_CENTER

        # Datos
        numeric_cols: set = set()
        for r_idx, row in enumerate(rows, start=2):
            ws.row_dimensions[r_idx].height = 20
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.font = BODY_FONT

                if c_idx in date_col_idxs:
                    # Guardar como texto con formato mexicano
                    cell.value = format_fecha_mx(val)
                    cell.alignment = C_CENTER

                elif c_idx in money_col_idxs:
                    # Convertir a número real para que Excel pueda filtrar y sumar
                    num_val = None
                    try:
                        if val not in ("", None):
                            num_val = float(str(val).replace(",", "").replace("$", "").strip())
                    except (ValueError, TypeError):
                        pass
                    if num_val is not None:
                        cell.value = num_val
                        cell.number_format = '"$"#,##0.00'
                        cell.alignment = C_RIGHT
                        numeric_cols.add(c_idx)
                    else:
                        cell.value = "" if val is None else str(val)
                        cell.alignment = C_RIGHT

                elif isinstance(val, (int, float)):
                    cell.value = val
                    cell.number_format = "#,##0.##"
                    cell.alignment = C_RIGHT
                    numeric_cols.add(c_idx)

                else:
                    cell.value = "" if val is None else str(val)
                    cell.alignment = C_LEFT

        # Fila de totales
        if with_totals and rows:
            total_row = len(rows) + 2
            ws.row_dimensions[total_row].height = 22
            tc = ws.cell(row=total_row, column=1, value="Totales")
            tc.font = TOTAL_FONT
            tc.fill = TOTAL_FILL
            tc.alignment = C_LEFT
            for c_idx in numeric_cols:
                col_letter = get_column_letter(c_idx)
                c = ws.cell(row=total_row, column=c_idx)
                c.value = f"=SUM({col_letter}2:{col_letter}{len(rows) + 1})"
                c.font = TOTAL_FONT
                c.fill = TOTAL_FILL
                if c_idx in money_col_idxs:
                    c.number_format = '"$"#,##0.00'
                    c.alignment = C_RIGHT
                else:
                    c.number_format = "#,##0.##"
                    c.alignment = C_RIGHT
            # Rellenar el resto de la fila de totales con el fill
            for c_idx in range(2, len(headers) + 1):
                if c_idx not in numeric_cols:
                    ec = ws.cell(row=total_row, column=c_idx)
                    if not ec.fill or ec.fill.fill_type in (None, "none"):
                        ec.fill = TOTAL_FILL

        # Tabla estructurada de Excel (banding + filtros automáticos)
        if rows:
            last_data_row = len(rows) + 1  # encabezado + datos (sin fila total)
            last_col = len(headers)
            tbl_ref = f"A1:{get_column_letter(last_col)}{last_data_row}"
            tbl = Table(displayName=f"Tabla{sheet_idx + 1}", ref=tbl_ref)
            tbl.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium9",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            ws.add_table(tbl)

        # Congelar encabezado
        ws.freeze_panes = "A2"
        autosize_ws(ws)

    # Guardar archivo
    try:
        path = default_path
        wb.save(path)
    except PermissionError:
        logger.exception("No se pudo guardar el Excel en la ruta por defecto: %s", default_path)
        alt_filename = f"{base_filename}_{datetime.now().strftime('%H%M%S')}.xlsx"
        alt_path = os.path.join(folder, alt_filename)
        try:
            wb.save(alt_path)
            path = alt_path
            QMessageBox.warning(
                parent,
                "Archivo en uso",
                "El archivo original estaba abierto o bloqueado. Se guardó una copia con otro nombre.",
            )
        except PermissionError:
            logger.exception("No se pudo guardar ni siquiera con nombre alterno en: %s", alt_path)
            save_path, _ = QFileDialog.getSaveFileName(
                parent, "Guardar archivo Excel", alt_path, "Archivos Excel (*.xlsx)"
            )
            if not save_path:
                QMessageBox.information(parent, "Exportación cancelada", "No se guardó el archivo.")
                return None
            if not save_path.lower().endswith(".xlsx"):
                save_path += ".xlsx"
            wb.save(save_path)
            path = save_path

    QMessageBox.information(parent, "Excel generado", f"Archivo guardado en:\n{path}")
    ensure_folder_and_open(os.path.dirname(path))
    return path


def table_widget_to_rows(table: QTableWidget) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Convierte una QTableWidget en una estructura de filas para exportación."""
    headers = []
    for c in range(table.columnCount()):
        item = table.horizontalHeaderItem(c)
        headers.append(item.text() if item else f"Columna {c + 1}")
    rows = []
    for r in range(table.rowCount()):
        row = []
        for c in range(table.columnCount()):
            item = table.item(r, c)
            row.append(item.text() if item else "")
        rows.append(tuple(row))
    return headers, rows


def _open_file_directly(file_path: str):
    """Abre un archivo directamente con la aplicación predeterminada del sistema."""
    try:
        if os.name == "nt":
            os.startfile(file_path)
        else:
            subprocess.Popen(["xdg-open", file_path])
    except Exception:
        logger.exception("No se pudo abrir el archivo: %s", file_path)


def export_text_to_pdf(parent, file_prefix: str, title: str, text_content: str):
    """Genera un PDF con formato profesional y lo abre automáticamente."""
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_name = f"{file_prefix}_{fecha_hoy.strftime('%d-%m-%Y')}"
    path = os.path.join(folder, f"{base_name}.pdf")
    alt_path = (
        path
        if not os.path.exists(path)
        else os.path.join(folder, f"{base_name}_{datetime.now().strftime('%H%M%S')}.pdf")
    )

    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(alt_path)
    printer.setPageSize(QPrinter.Letter)

    # ── Construir HTML con estilo profesional ──────────────────────────────────
    escaped = text_content.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Convertir líneas de sección (sin guión) en sub-encabezados y el resto en
    # párrafos con viñeta para mayor legibilidad dentro del PDF.
    html_lines = []
    for raw_line in escaped.splitlines():
        line = raw_line.strip()
        if not line:
            html_lines.append("<br/>")
        elif line.startswith("- "):
            html_lines.append(
                f"<p style='margin:2px 0 2px 18px; color:#333;'>&#8226; {line[2:]}</p>"
            )
        elif ":" not in line and len(line) < 60:
            html_lines.append(
                f"<p style='margin:10px 0 3px 0; font-size:11pt; font-weight:bold;"
                f" color:#1a1a2e; border-bottom:1px solid #cccccc; padding-bottom:2px;'>"
                f"{line}</p>"
            )
        else:
            html_lines.append(f"<p style='margin:2px 0; color:#444;'>{line}</p>")
    body_html = "\n".join(html_lines)

    fecha_impresion = fecha_hoy.strftime("%d/%m/%Y")
    safe_html = f"""
    <html>
    <head>
      <meta charset='utf-8'/>
      <style>
        body  {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt;
                 color: #222; margin: 0; padding: 0; }}
        .hdr  {{ background:#1a1a2e; color:#ffffff; padding:12px 16px 8px 16px;
                 border-bottom:3px solid #4a90d9; }}
        .hdr h1 {{ margin:0; font-size:15pt; }}
        .hdr .sub {{ font-size:9pt; color:#aad4f5; margin-top:3px; }}
        .content {{ padding: 14px 18px; }}
        .footer {{ font-size:8pt; color:#999; text-align:right;
                   border-top:1px solid #ddd; padding: 6px 18px; }}
      </style>
    </head>
    <body>
      <div class='hdr'>
        <h1>{title}</h1>
        <div class='sub'>Generado el {fecha_impresion}</div>
      </div>
      <div class='content'>
        {body_html}
      </div>
      <div class='footer'>{title} &mdash; {fecha_impresion}</div>
    </body>
    </html>
    """

    doc = QTextDocument()
    doc.setHtml(safe_html)
    doc.print_(printer)

    QMessageBox.information(parent, "PDF generado", f"Archivo guardado en:\n{alt_path}")
    # Abrir el PDF directamente (no solo la carpeta)
    _open_file_directly(alt_path)
    return alt_path
