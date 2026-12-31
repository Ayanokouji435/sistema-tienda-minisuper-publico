"""Formato común de las hojas de detalle e inventario."""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import datetime
from math import ceil
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import fechas, formatos
from .branding import leer_marca
from .utils import json_safe, texto_excel_seguro

MARINO = "15314B"
VERDE = "096960"
MONEDA = '"$"#,##0.00;[Red]("$"#,##0.00);"$"0.00'
IMPORTES = {
    "efectivo",
    "electronico",
    "credito",
    "saldo",
    "limite",
    "comision",
    "deposito",
    "reembolsado",
    "total",
    "monto",
    "precio_venta",
    "precio_compra",
    "costo",
    "importe",
    "total_sistema",
    "total_fisico",
    "diferencia",
}
CANTIDADES = {"cantidad", "stock", "stock_minimo", "stock_maximo"}


def filas_exportacion(columnas: Sequence[str], filas: Sequence) -> list[list]:
    """El precio del granel es por kilo. Expresar también sus cantidades en kilos."""
    unidad = columnas.index("unidad_medida") if "unidad_medida" in columnas else None
    cantidades = [i for i, nombre in enumerate(columnas) if nombre in CANTIDADES]
    resultado = []
    for fila in filas:
        valores = list(json_safe(fila))
        if unidad is not None and formatos.is_granel_unit(valores[unidad]):
            valores[unidad] = "kg"
            for i in cantidades:
                if valores[i] is not None:
                    valores[i] = valores[i] / 1000
        resultado.append(valores)
    return resultado


def preparar_hoja(ws, marca: str, periodo: str, pie: str = "") -> None:
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins.left = ws.page_margins.right = 0.35
    ws.oddHeader.left.text = marca[:65].replace("&", "&&")
    ws.oddHeader.right.text = "&A"
    ws.oddFooter.left.text = periodo + "  ·  MXN"
    if pie:
        ws.oddFooter.center.text = pie.replace("&", "&&")
    ws.oddFooter.right.text = "Página &P de &N"
    ws.sheet_properties.tabColor = VERDE


def escribir_detalle(
    ws, indice: int, columnas: Sequence[str], filas: Sequence, totales: bool
) -> None:
    if not columnas:
        ws["A1"] = "Sin registros"
        return
    titulos = formatos.pretty_cols(list(columnas))
    ws.append([texto_excel_seguro(titulo) for titulo in titulos])
    ws.row_dimensions[1].height = 28
    ws.freeze_panes = "A2"
    ws.print_title_rows = "1:1"
    cabecera = PatternFill("solid", fgColor=MARINO)
    blanco = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    centro = Alignment(horizontal="center", vertical="center")
    texto = Alignment(vertical="center", wrap_text=True)
    derecha = Alignment(horizontal="right", vertical="center")
    for celda in ws[1]:
        celda.fill, celda.font, celda.alignment = cabecera, blanco, centro
    anchos = [max(12, len(titulo) + 6) for titulo in titulos]
    for numero, fila in enumerate(filas, 2):
        lineas = 1
        for i, (campo, valor) in enumerate(zip(columnas, fila)):
            celda = ws.cell(numero, i + 1)
            if campo == "fecha" and valor:
                valor = datetime.fromisoformat(str(valor))
                celda.number_format = "dd/mm/yyyy hh:mm"
                celda.alignment = centro
                anchos[i] = max(anchos[i], 23)
            elif campo in IMPORTES:
                celda.number_format = MONEDA
                celda.alignment = derecha
                anchos[i] = max(anchos[i], 18)
            elif campo in CANTIDADES:
                celda.number_format = (
                    "#,##0.000" if isinstance(valor, float) else "#,##0"
                )
                celda.alignment = derecha
            elif isinstance(valor, str):
                celda.alignment = texto
                partes = valor.splitlines() or [""]
                lineas = max(lineas, sum(max(1, ceil(len(p) / 37)) for p in partes))
            celda.value = texto_excel_seguro(valor)
            anchos[i] = max(anchos[i], min(46, len(str(valor or "")) + 4))
        ws.row_dimensions[numero].height = min(400, 17 * lineas + 5)
    for i, ancho in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    if not filas:
        ws["A2"] = "Sin registros"
        return

    fin = len(filas) + 1
    tabla = Table(
        displayName=f"Detalle{indice + 1}",
        ref=f"A1:{get_column_letter(len(columnas))}{fin}",
    )
    tabla.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(tabla)
    if totales:
        # Las cantidades pueden combinar kilos y piezas. Solo sumar importes aditivos.
        banda = PatternFill("solid", fgColor="D7F0EC")
        negrita = Font(name="Calibri", bold=True, color=MARINO)
        ws.row_dimensions[fin + 1].height = 25
        for i, campo in enumerate(columnas, 1):
            celda = ws.cell(fin + 1, i)
            celda.fill, celda.font = banda, negrita
            if i == 1:
                celda.value = "Totales"
            elif campo in IMPORTES:
                letra = get_column_letter(i)
                celda.value = f"=SUBTOTAL(109,{letra}2:{letra}{fin})"
                celda.number_format = MONEDA
                celda.alignment = derecha


def libro_inventario(hoja: str, tabla: dict[str, Any], desde: str, hasta: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = hoja
    identidad = leer_marca()
    marca = identidad.titulo
    wb.properties.creator = marca
    periodo = fechas.get_cdmx_now().strftime("Generado el %d/%m/%Y")
    if desde or hasta:
        periodo = f"{formatos.format_fecha_mx(desde) or 'Inicio'} a {formatos.format_fecha_mx(hasta) or 'hoy'}"
    preparar_hoja(ws, marca, periodo, identidad.pie_reporte)
    columnas = tabla["columns"]
    escribir_detalle(ws, 0, columnas, filas_exportacion(columnas, tabla["rows"]), False)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
