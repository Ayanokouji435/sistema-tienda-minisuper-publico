from __future__ import annotations

import base64
from decimal import Decimal
from html import escape

from backend import sql_comun
from backend.branding import leer_marca
from backend.db import fetchone
from backend.formatos import (
    format_qty_value,
    is_granel_unit,
    safe_float,
)
from backend.historial import fetch_sale_detail
from backend.operaciones import total_linea as importe_linea


class VentaNoEncontrada(LookupError):
    pass


def build_sale_ticket_html(id_venta: int, cashier_name: str, logo_uri: str = "", *,
                           resumen: list[str] | None = None) -> str:
    marca = leer_marca()
    row = fetchone(
        """
        SELECT TOP 1
            v.id_venta,
            v.fecha,
            v.total,
            v.metodo_pago,
            ISNULL(c.nombre,'Público general'),
            ISNULL(e.nombre, ?),
            v.pago_recibido,
            v.cambio,
            v.efectivo_mixto,
            v.estado,
            (SELECT SUM(efectivo+electronico+credito) FROM dbo.devolucion WHERE id_venta=v.id_venta),
            (SELECT SUM(ganados) FROM dbo.puntos WHERE id_venta=v.id_venta),
            (SELECT SUM(usados) FROM dbo.puntos WHERE id_venta=v.id_venta)
        FROM dbo.venta v
        LEFT JOIN dbo.cliente c ON c.id_cliente = v.id_cliente
        LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
        WHERE v.id_venta=?;
    """,
        (cashier_name, id_venta),
    )

    if row is None:
        raise VentaNoEncontrada("Venta no encontrada")
    cols, rows = fetch_sale_detail(id_venta)

    fecha = row[1]
    fecha_txt = fecha.strftime("%d/%m/%Y") if fecha else ""
    hora_txt = fecha.strftime("%H:%M:%S") if fecha else ""
    folio_txt = f"{int(id_venta):06d}" if str(id_venta).isdigit() else str(id_venta)
    if resumen is not None:
        resumen.extend([marca.titulo, f"Ticket #{folio_txt} · {fecha_txt} {hora_txt}"])

    total_header = safe_float(row[2])
    metodo = str(row[3] or "")
    metodo_label = metodo.replace("_", " ").strip().title() if metodo else "N/D"
    comprobante = ""
    if metodo == "CREDITO":
        metodo_label = "Crédito · Fiado"
        saldo = fetchone(sql_comun.SALDO_VENTA, (id_venta,))
        comprobante = f'<tr><td class="label">Saldo actual</td><td class="value">${saldo[0]:.2f}</td></tr>'
    ajuste = ""
    if len(row) > 10 and row[10] is not None:
        estado = "VENTA CANCELADA" if row[9] == "CANCELADA" else "DEVOLUCIÓN"
        ajuste = f'<div class="badge">{estado} · Ajuste ${row[10]:.2f}</div>'
    if metodo in ("TARJETA", "TRANSFERENCIA"):
        if row[8]:
            comprobante = (
                f'<tr><td class="label">Efectivo</td><td class="value">${row[8]:.2f}</td></tr>'
                f'<tr><td class="label">{metodo_label}</td><td class="value">${row[2]-row[8]:.2f}</td></tr>'
            )
            metodo_label = "Mixto"
        registro = fetchone(
            "IF OBJECT_ID(N'dbo.cobro_electronico', N'U') IS NOT NULL "
            "SELECT referencia FROM dbo.cobro_electronico WHERE id_venta=?", (id_venta,),
        )
        if registro:
            comprobante += (
                '<tr><td class="label">Referencia</td>'
                f'<td class="value" style="overflow-wrap:anywhere">{escape(str(registro[0]))}</td></tr>'
            )

    if len(row) > 12 and row[11] is not None:
        comprobante += (
            f'<tr><td class="label">Puntos ganados</td><td class="value">{row[11]}</td></tr>'
            f'<tr><td class="label">Puntos canjeados</td><td class="value">{row[12]}</td></tr>'
        )
    pago = f"${safe_float(row[6]):.2f}" if row[6] is not None else "N/D"
    cambio = f"${safe_float(row[7]):.2f}" if row[7] is not None else "N/D"

    if marca.principal:
        logo_uri = "data:image/png;base64," + base64.b64encode(marca.principal).decode("ascii")
    logo_html = (
        f'<div class="logo"><img src="{escape(logo_uri)}" width="100" style="max-width:100px; height:auto;"></div>'
        if logo_uri
        else ""
    )

    html = f"""
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        @page {{
            size: 80mm auto;
            margin: 0;
        }}
        html {{
            margin: 0;
            padding: 0;
            width: 80mm;
            background: #ffffff;
        }}
        * {{
            box-sizing: border-box;
        }}
        body {{
            font-family: "Courier New", monospace;
            font-size: 7pt;
            line-height: 1.06;
            width: 68mm;
            margin: 0 auto;
            padding: 1mm 2mm 1.5mm 2mm;
            box-sizing: border-box;
            color: #111111;
            background: #ffffff;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            table-layout: fixed;
        }}
        td {{
            padding: 0;
            vertical-align: top;
            overflow-wrap: anywhere;
            word-break: break-word;
        }}
        .logo {{
            text-align: center;
            margin: 0 0 1mm 0;
        }}
        .center {{ text-align: center; }}
        .right {{ text-align: right; }}
        .bold {{ font-weight: bold; }}
        .store {{
            text-align: center;
            overflow-wrap: anywhere;
            font-size: 8pt;
            font-weight: bold;
            letter-spacing: 0;
            margin: 0;
        }}
        .subtle {{
            text-align: center;
            font-size: 6.5pt;
            margin: 0;
        }}
        .badge {{
            text-align: center;
            font-size: 7pt;
            font-weight: bold;
            border-top: 1px dashed #000;
            border-bottom: 1px dashed #000;
            padding: 1px 0;
            margin: 1mm 0;
        }}
        .line {{
            border-top: 1px dashed #000;
            margin: 1mm 0;
        }}
        .meta td {{
            font-size: 6.7pt;
            line-height: 1.06;
            vertical-align: top;
        }}
        .meta .label {{
            width: 32%;
            font-weight: bold;
        }}
        .meta .value {{
            width: 68%;
            text-align: right;
        }}
        .section {{
            text-align: center;
            font-size: 6.8pt;
            font-weight: bold;
            letter-spacing: 0;
            margin: 1mm 0;
        }}
        .total {{
            font-size: 9pt;
            font-weight: bold;
        }}
        .item-name {{
            font-weight: bold;
            margin-top: 1mm;
            font-size: 6.9pt;
            line-height: 1.06;
            overflow-wrap: anywhere;
            word-break: break-word;
        }}
        .item-row td {{
            padding: 0;
            font-size: 6.7pt;
            line-height: 1.04;
        }}
        .item-row .desc {{
            width: 70%;
        }}
        .item-row .amount {{
            width: 30%;
            text-align: right;
            white-space: nowrap;
        }}
        .total-box {{
            border-top: 1px solid #000;
            border-bottom: 1px solid #000;
            padding: 1mm 0;
            margin: 1.5mm 0 1mm 0;
        }}
        .thanks {{
            text-align: center;
            font-size: 7pt;
            line-height: 1.08;
            font-weight: bold;
            margin-top: 1mm;
        }}
        .foot {{
            text-align: center;
            font-size: 6.5pt;
            margin-top: 0.5mm;
        }}
    </style>
    </head>
    <body>

        {logo_html}

        <div class="store">{escape(marca.titulo)}</div>
        <div class="badge">FOLIO #{folio_txt}</div>
        {ajuste}

        <table width="100%" cellspacing="0" cellpadding="0" class="meta">
            <tr>
                <td class="label">Fecha</td>
                <td class="value">{fecha_txt} {hora_txt}</td>
            </tr>
            <tr>
                <td class="label">Pago</td>
                <td class="value">{escape(metodo_label)}</td>
            </tr>
            {comprobante}
            <tr>
                <td class="label">Recibido</td>
                <td class="value">{pago}</td>
            </tr>
            <tr>
                <td class="label">Cambio</td>
                <td class="value">{cambio}</td>
            </tr>
        </table>

        <div class="line"></div>
        <div class="section">ARTÍCULOS</div>
    """

    detail_total = Decimal(0)
    idx_nombre = cols.index("nombre") if "nombre" in cols else None
    idx_unidad = cols.index("unidad_medida") if "unidad_medida" in cols else None
    idx_cantidad = cols.index("cantidad") if "cantidad" in cols else None
    idx_precio = cols.index("precio") if "precio" in cols else None
    idx_desc = cols.index("descuento_aplicado") if "descuento_aplicado" in cols else None
    idx_importe = cols.index("importe") if "importe" in cols else None

    for r in rows:
        nombre = escape(str(r[idx_nombre])) if idx_nombre is not None else "Producto"
        unidad = r[idx_unidad] if idx_unidad is not None else None
        cantidad = safe_float(r[idx_cantidad]) if idx_cantidad is not None else 0.0
        # fetch_sale_detail() ya normaliza el precio para pantalla.
        # En granel, el detalle se guarda en BD por gramo para que SQL calcule bien,
        # pero aquí ya viene convertido nuevamente a precio por kg. No volver a usar
        # db_price_to_ui(), porque eso multiplica el precio por 1000 otra vez y provoca
        # importes de miles de pesos en el ticket.
        precio = safe_float(r[idx_precio]) if idx_precio is not None else 0.0
        descuento = safe_float(r[idx_desc]) if idx_desc is not None else 0.0
        total_linea = Decimal(str(r[idx_importe])) if idx_importe is not None else importe_linea(
            int(cantidad), unidad, Decimal(str(precio)), Decimal(str(descuento))
        )
        detail_total += total_linea
        cantidad_txt = format_qty_value(cantidad, unidad)
        if resumen is not None:
            resumen.append(f"{cantidad_txt} · {r[idx_nombre] if idx_nombre is not None else 'Producto'} · ${total_linea:.2f}")
        precio_txt = f"${precio:.2f}/kg" if is_granel_unit(unidad) else f"${precio:.2f}"

        html += f"""
        <div class="item-name">{nombre}</div>
        <table width="100%" cellspacing="0" cellpadding="0" class="item-row">
            <tr>
                <td class="desc">{cantidad_txt} x {precio_txt}</td>
                <td class="amount">${total_linea:.2f}</td>
            </tr>
        </table>
        """
        if descuento > 0:
            html += f"""
        <table width="100%" cellspacing="0" cellpadding="0" class="item-row">
            <tr>
                <td>Descuento aplicado</td>
                <td align="right">-${descuento:.2f}</td>
            </tr>
        </table>
            """

    total = round(detail_total, 2) if detail_total > 0 else round(total_header, 2)
    if resumen is not None:
        resumen.append(f"Total original ${total:.2f} MXN · {metodo_label}")
        if ajuste:
            resumen.append(f"{estado} · Ajuste ${row[10]:.2f} · Neto ${row[2]-row[10]:.2f}")
        if metodo == "CREDITO":
            resumen.append(f"Saldo pendiente ${saldo[0]:.2f}")

    html += f"""
        <div class="total-box">
            <table width="100%" cellspacing="0" cellpadding="0" class="total">
                <tr>
                    <td>TOTAL</td>
                    <td align="right">${total:.2f}</td>
                </tr>
            </table>
        </div>

        <div class="thanks">GRACIAS POR TU COMPRA</div>
        <div class="foot">{escape(marca.pie_ticket)}</div>

    </body>
    </html>
    """

    return html
