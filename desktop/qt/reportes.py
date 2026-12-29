from __future__ import annotations

import logging
from typing import Any

from PyQt5.QtCore import QDate, Qt
from PyQt5.QtGui import QBrush, QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.db import execute, fetchall, fetchone
from backend.fechas import (
    daterange_to_str,
    get_cdmx_now_naive,
    get_period_dates,
    percent_change,
    previous_period_range,
)
from backend.formatos import (
    format_fecha_mx,
    format_report_cell,
    format_table_cell_value,
    pretty_cols,
    safe_float,
    safe_int,
)
from backend.reportes import (
    fetch_cash_summary,
    fetch_inventory_summary,
    fetch_purchase_summary,
    fetch_sales_summary,
)
from desktop.qt.componentes import (
    SearchableComboBox,
    StatusBarLite,
    build_submenu_header,
    enhance_table_visuals,
)
from desktop.qt.dashboard import ReportSummaryCard
from desktop.qt.dialogos import autorizar, show_error
from desktop.qt.estilos import DARK_BORDER, DARK_FIELD, DARK_TEXT, PAGE_TITLE_STYLE
from desktop.qt.exportar import (
    export_report_to_excel,
    export_tables_to_excel,
    export_text_to_pdf,
    table_widget_to_rows,
)
from desktop.qt.tareas import DataWorker, start_coalesced_worker

logger = logging.getLogger(__name__)


class SalesVsPurchasesChart(QWidget):
    """Widget visual que compara ventas vs compras del periodo con barras horizontales."""

    def __init__(self, parent=None):
        """Inicializa el widget con valores en cero."""
        super().__init__(parent)
        self._ventas = 0.0
        self._compras = 0.0
        self._utilidad = 0.0
        self._label = ""
        self.setMinimumHeight(175)
        self.setStyleSheet(
            f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; border-radius:12px;"
        )

    def set_values(self, ventas: float, compras: float, utilidad: float, label: str = ""):
        """Actualiza los valores y redibuja el widget."""
        self._ventas = max(ventas, 0.0)
        self._compras = max(compras, 0.0)
        self._utilidad = utilidad
        self._label = label
        self.update()

    def paintEvent(self, event):
        """Dibuja las dos barras horizontales con etiquetas y el resultado de utilidad."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        outer = self.rect().adjusted(4, 4, -4, -4)
        p.setPen(QPen(QColor(DARK_BORDER)))
        p.setBrush(QBrush(QColor(DARK_FIELD)))
        p.drawRoundedRect(outer, 12, 12)

        # Título del periodo
        font_t = p.font()
        font_t.setBold(True)
        font_t.setPointSize(10)
        p.setFont(font_t)
        p.setPen(QColor(DARK_TEXT))
        title_txt = (
            f"💰 Ventas vs 🛒 Compras  —  {self._label}"
            if self._label
            else "💰 Ventas vs 🛒 Compras"
        )
        p.drawText(
            outer.adjusted(14, 10, -14, -outer.height() + 36),
            Qt.AlignLeft | Qt.AlignVCenter,
            title_txt,
        )

        # Sin datos
        if self._ventas == 0 and self._compras == 0:
            font_nd = p.font()
            font_nd.setBold(False)
            font_nd.setPointSize(10)
            p.setFont(font_nd)
            p.setPen(QColor(DARK_TEXT))
            p.drawText(
                outer.adjusted(0, 36, 0, 0),
                Qt.AlignCenter,
                "Sin datos para el periodo seleccionado",
            )
            return

        # Geometría
        BAR_H = 32
        LEFT_LBL = 90  # ancho reservado para la etiqueta izquierda
        RIGHT_W = 120  # ancho reservado para el valor monetario derecho
        SPACING = 20
        ca_x = outer.left() + LEFT_LBL + 10
        ca_w = outer.width() - LEFT_LBL - RIGHT_W - 24
        row1_y = outer.top() + 46
        row2_y = row1_y + BAR_H + SPACING

        max_val = max(self._ventas, self._compras, 1.0)

        font_lbl = p.font()
        font_lbl.setBold(True)
        font_lbl.setPointSize(9)
        font_val = p.font()
        font_val.setBold(True)
        font_val.setPointSize(9)
        font_mono = p.font()
        font_mono.setBold(False)
        font_mono.setPointSize(9)

        rows = [
            ("Ventas", self._ventas, QColor("#1a73e8"), QColor("#e8f0fe")),
            ("Compras", self._compras, QColor("#ea4335"), QColor("#fce8e6")),
        ]

        for idx, (lbl, val, color_bar, color_bg) in enumerate(rows):
            row_y = row1_y if idx == 0 else row2_y

            # Etiqueta izquierda
            p.setFont(font_lbl)
            p.setPen(QColor(DARK_TEXT))
            p.drawText(
                outer.left() + 10, row_y, LEFT_LBL - 4, BAR_H, Qt.AlignRight | Qt.AlignVCenter, lbl
            )

            # Fondo de pista
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(color_bg))
            p.drawRoundedRect(ca_x, row_y, ca_w, BAR_H, BAR_H // 2, BAR_H // 2)

            # Barra rellena
            fill_w = max(int((val / max_val) * ca_w), 8 if val > 0 else 0)
            if fill_w > 0:
                p.setBrush(QBrush(color_bar))
                p.drawRoundedRect(ca_x, row_y, fill_w, BAR_H, BAR_H // 2, BAR_H // 2)

            # Valor a la derecha
            val_txt = f"${val:,.2f}"
            p.setFont(font_val)
            p.setPen(color_bar)
            p.drawText(
                ca_x + ca_w + 8, row_y, RIGHT_W - 10, BAR_H, Qt.AlignLeft | Qt.AlignVCenter, val_txt
            )

        # Línea separadora y resultado utilidad
        sep_y = row2_y + BAR_H + 6
        p.setPen(QPen(QColor(DARK_BORDER)))
        p.drawLine(outer.left() + 10, sep_y, outer.right() - 10, sep_y)

        util_color = QColor("#34a853") if self._utilidad >= 0 else QColor("#ea4335")
        icon = "✅" if self._utilidad >= 0 else "⚠️"
        util_txt = f"{icon}  Utilidad estimada del periodo:  ${self._utilidad:,.2f}"
        font_u = p.font()
        font_u.setBold(True)
        font_u.setPointSize(10)
        p.setFont(font_u)
        p.setPen(util_color)
        p.drawText(
            outer.adjusted(14, sep_y - outer.top() + 4, -14, -4),
            Qt.AlignLeft | Qt.AlignVCenter,
            util_txt,
        )


class ReportsView(QWidget):
    """Vista de reportes por periodo con resumen, tablas analíticas y exportaciones."""

    def __init__(self, parent=None, status: StatusBarLite | None = None, defer_load: bool = False):
        super().__init__(parent)
        self.status = status
        self.current_data = None
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        title = QLabel("📊 Reportes")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Periodo:"))
        self.cmb_period = SearchableComboBox()
        self.cmb_period.addItem("Hoy", "HOY")
        self.cmb_period.addItem("Esta semana", "SEMANA")
        self.cmb_period.addItem("Quincena actual", "QUINCENA")
        self.cmb_period.addItem("Este mes", "MES")
        self.cmb_period.addItem("Mes anterior", "MES_ANTERIOR")
        self.cmb_period.addItem("Rango personalizado", "CUSTOM")
        self.cmb_period.currentIndexChanged.connect(self._toggle_custom)
        top.addWidget(self.cmb_period)
        top.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addDays(-7))
        top.addWidget(self.date_from)
        top.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        top.addWidget(self.date_to)
        self.btn_run = QPushButton("Generar")
        self.btn_run.setObjectName("mainButton")
        self.btn_run.clicked.connect(self.refresh)
        top.addWidget(self.btn_run)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        self.btn_pdf = QPushButton("Exportar PDF")
        self.btn_pdf.clicked.connect(self.export_pdf)
        top.addWidget(self.btn_pdf)
        top.addStretch()
        root.addLayout(top)

        self.sales_vs_purchases = SalesVsPurchasesChart()
        root.addWidget(self.sales_vs_purchases)

        # Gráfica diaria removida por solicitud del usuario.

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        cards_row.setSpacing(16)
        self.card_total_vendido = ReportSummaryCard("💰 Total vendido")
        self.card_total_comprado = ReportSummaryCard("🛒 Total comprado")
        self.card_utilidad = ReportSummaryCard("📈 Utilidad estimada")
        self.card_corte = ReportSummaryCard("🏦 Corte de caja vs periodo anterior")
        for card in (
            self.card_total_vendido,
            self.card_total_comprado,
            self.card_utilidad,
            self.card_corte,
        ):
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        # ── Fila superior: Top ventas  |  Stock bajo ─────────────────────────────
        tables_top = QHBoxLayout()
        tables_top.setSpacing(16)

        box_left = QGroupBox("🏆 Top ventas del periodo")
        box_left.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_left = QVBoxLayout(box_left)
        lay_left.setContentsMargins(10, 14, 10, 10)
        self.tbl_left = QTableWidget()
        enhance_table_visuals(self.tbl_left)
        self.tbl_left.setAlternatingRowColors(True)
        self.tbl_left.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_left.verticalHeader().setVisible(False)
        self.tbl_left.setMinimumHeight(180)
        lay_left.addWidget(self.tbl_left)
        tables_top.addWidget(box_left, 1)

        box_right = QGroupBox("⚠️ Productos con stock bajo")
        box_right.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_right = QVBoxLayout(box_right)
        lay_right.setContentsMargins(10, 14, 10, 10)
        self.tbl_right = QTableWidget()
        enhance_table_visuals(self.tbl_right)
        self.tbl_right.setAlternatingRowColors(True)
        self.tbl_right.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_right.verticalHeader().setVisible(False)
        self.tbl_right.setMinimumHeight(180)
        lay_right.addWidget(self.tbl_right)
        tables_top.addWidget(box_right, 1)

        root.addLayout(tables_top)

        # ── Fila inferior: Proveedores (ancho completo) ────────────────────────
        box_extra = QGroupBox("🏭 Proveedores por monto comprado")
        box_extra.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_extra = QVBoxLayout(box_extra)
        lay_extra.setContentsMargins(10, 14, 10, 10)
        self.tbl_extra = QTableWidget()
        enhance_table_visuals(self.tbl_extra)
        self.tbl_extra.setAlternatingRowColors(True)
        self.tbl_extra.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_extra.verticalHeader().setVisible(False)
        self.tbl_extra.setMinimumHeight(180)
        lay_extra.addWidget(self.tbl_extra)
        root.addWidget(box_extra)

        self._toggle_custom()
        if not defer_load:
            self.refresh()

    def _toggle_custom(self):
        custom = self.cmb_period.currentData() == "CUSTOM"
        self.date_from.setEnabled(custom)
        self.date_to.setEnabled(custom)

    def _populate_table(self, table: QTableWidget, cols: list[str], rows: list[tuple[Any, ...]]):
        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(pretty_cols(cols))
        table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            for c_idx, val in enumerate(row):
                shown = format_report_cell(cols[c_idx] if c_idx < len(cols) else "", val)
                table.setItem(r_idx, c_idx, QTableWidgetItem(shown))
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)

    def refresh(self):
        """Reconstruye el reporte del periodo en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Generando reportes…")
        start_date, end_date, label = get_period_dates(
            self.cmb_period.currentData(),
            self.date_from.date().toPyDate(),
            self.date_to.date().toPyDate(),
        )
        fecha_ini, fecha_fin = daterange_to_str(start_date, end_date)
        prev_ini, prev_fin = previous_period_range(start_date, end_date)
        prev_ini_s, prev_fin_s = daterange_to_str(prev_ini, prev_fin)

        def _load():
            sales = fetch_sales_summary(fecha_ini, fecha_fin)
            purchases = fetch_purchase_summary(fecha_ini, fecha_fin)
            inventory = fetch_inventory_summary(fecha_ini, fecha_fin)
            cash = fetch_cash_summary(fecha_ini, fecha_fin)
            cash_prev = fetch_cash_summary(prev_ini_s, prev_fin_s)
            _chart_cols, chart_rows = fetchall(
                """
                SELECT CAST(fecha AS date) AS dia, ISNULL(SUM(total), 0) AS total
                FROM dbo.venta
                WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
                GROUP BY CAST(fecha AS date)
                ORDER BY dia;
            """,
                (fecha_ini, fecha_fin),
            )
            return {
                "sales": sales,
                "purchases": purchases,
                "inventory": inventory,
                "cash": cash,
                "cash_prev": cash_prev,
                "chart_rows": chart_rows,
                "start_date": start_date,
                "end_date": end_date,
                "fecha_ini": fecha_ini,
                "fecha_fin": fecha_fin,
                "label": label,
            }

        worker = DataWorker(_load)
        start_coalesced_worker(
            self,
            "_worker_rep",
            worker,
            self._apply_report_data,
            lambda e: (
                logger.error("Error al generar reportes: %s", e),
                show_error(self, "Error ❌", e),
            ),
        )

    def _apply_report_data(self, d):
        """Actualiza widgets de reportes con los datos del worker."""
        try:
            sales, purchases, inventory = d["sales"], d["purchases"], d["inventory"]
            cash, cash_prev = d["cash"], d["cash_prev"]
            cmp_pct = percent_change(cash["total"], cash_prev["total"])

            self.sales_vs_purchases.set_values(
                ventas=sales["total"],
                compras=purchases["total"],
                utilidad=sales["utilidad"],
                label=d.get("label", ""),
            )

            self.card_total_vendido.set_content(
                "💰 Total vendido",
                f"${sales['total']:,.2f}",
                f"{sales['transacciones']} transacciones · ticket promedio ${sales['ticket_promedio']:,.2f}",
            )
            self.card_total_comprado.set_content(
                "🛒 Total comprado",
                f"${purchases['total']:,.2f}",
                f"{purchases['ordenes']} órdenes registradas",
            )
            self.card_utilidad.set_content(
                "📈 Utilidad estimada",
                f"${sales['utilidad']:,.2f}",
                f"Método de pago más usado: {sales['metodo_pago']}",
            )
            self.card_corte.set_content(
                "🏦 Corte de caja vs periodo anterior",
                f"${cash['total']:,.2f}",
                f"Anterior ${cash_prev['total']:,.2f} · variación {cmp_pct:+.2f}%",
            )

            fi, ff, lbl = d["fecha_ini"], d["fecha_fin"], d["label"]
            # Formato mexicano dd/MM/yyyy para el resumen
            fi_mx = format_fecha_mx(fi)
            ff_mx = format_fecha_mx(ff)
            summary = (
                f"Periodo: {lbl} ({fi_mx} a {ff_mx})\n\n"
                f"Reporte de ventas\n"
                f"- Total vendido: ${sales['total']:,.2f}\n"
                f"- Transacciones: {sales['transacciones']}\n"
                f"- Ticket promedio: ${sales['ticket_promedio']:,.2f}\n"
                f"- Método de pago más usado: {sales['metodo_pago']}\n"
                f"- Utilidad estimada: ${sales['utilidad']:,.2f}\n\n"
                f"Reporte de compras\n"
                f"- Total comprado: ${purchases['total']:,.2f}\n"
                f"- Órdenes: {purchases['ordenes']}\n\n"
                f"Reporte de inventario\n"
                f"- Valor total inventario: ${inventory['valor_total']:,.2f}\n"
                f"- Productos stock bajo: {len(inventory['low_rows'])}\n"
                f"- Productos sin movimiento: {len(inventory['no_move_rows'])}\n\n"
                f"Corte de caja\n"
                f"- Total periodo: ${cash['total']:,.2f}\n"
                f"- Comparativa vs periodo anterior: {cmp_pct:.2f}%\n"
            )
            self.current_data = {
                "sales": sales,
                "purchases": purchases,
                "inventory": inventory,
                "cash": cash,
                "summary": summary,
            }
            self._populate_table(self.tbl_left, sales["top_cols"], sales["top_rows"])
            self._populate_table(self.tbl_right, inventory["low_cols"], inventory["low_rows"])
            self._populate_table(self.tbl_extra, purchases["prov_cols"], purchases["prov_rows"])

            if self.status:
                self.status.info("Reportes actualizados.")
        except Exception as e:
            logger.exception("Error al aplicar datos de reportes")
            show_error(self, "Error ❌", str(e))

    def export_excel(self):
        """Exporta la información actual de `ReportsView` a un archivo Excel.

        La hoja 'Resumen' se construye desde los datos estructurados (sales, purchases,
        inventory, cash), no desde el texto de pantalla, para evitar que el bloque
        multilinea quede en una sola celda. Las hojas de detalle se pasan tal cual.
        """
        if not self.current_data:
            self.refresh()
        data = self.current_data
        # Hojas de detalle: sin la hoja "Resumen" de texto plano.
        # El resumen estructurado lo escribe export_report_to_excel internamente.
        detail_sheets = [
            ("Top ventas", pretty_cols(data["sales"]["top_cols"]), data["sales"]["top_rows"], True),
            (
                "Proveedores",
                pretty_cols(data["purchases"]["prov_cols"]),
                data["purchases"]["prov_rows"],
                True,
            ),
            (
                "Stock bajo",
                pretty_cols(data["inventory"]["low_cols"]),
                data["inventory"]["low_rows"],
                False,
            ),
            (
                "Sin movimiento",
                pretty_cols(data["inventory"]["no_move_cols"]),
                data["inventory"]["no_move_rows"],
                False,
            ),
            ("Corte", pretty_cols(data["cash"]["cols"]), data["cash"]["rows"], True),
        ]
        export_report_to_excel(self, data, detail_sheets)

    def export_pdf(self):
        """Exporta la información actual de `ReportsView` a un archivo PDF."""
        if not self.current_data:
            self.refresh()
        export_text_to_pdf(
            self, "reportes", "Reporte de tienda", self.current_data.get("summary", "")
        )


class CashClosureView(QWidget):
    """Vista para revisar y ejecutar cortes de caja."""

    def __init__(
        self,
        id_empleado: int,
        parent=None,
        status: StatusBarLite | None = None,
        defer_load: bool = False,
    ):
        super().__init__(parent)
        self.id_empleado = id_empleado
        self.status = status
        self._loaded = False
        root = QVBoxLayout(self)
        title = QLabel("🏪 Corte de Caja")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        self.lbl_summary = QLabel("Resumen del turno")
        self.lbl_summary.setStyleSheet(
            f"background:{DARK_FIELD}; color:{DARK_TEXT}; border:1px solid {DARK_BORDER}; border-radius:8px; padding:10px;"
        )
        root.addWidget(self.lbl_summary)

        form = QHBoxLayout()
        form.addWidget(QLabel("Monto físico contado:"))
        self.total_fisico = QDoubleSpinBox()
        self.total_fisico.setRange(0.0, 1e12)
        self.total_fisico.setDecimals(2)
        form.addWidget(self.total_fisico)
        form.addWidget(QLabel("Nota:"))
        self.nota = QLineEdit()
        form.addWidget(self.nota, 3)
        self.btn_cut = QPushButton("Realizar Corte")
        self.btn_cut.setObjectName("mainButton")
        self.btn_cut.clicked.connect(self.perform_cut)
        form.addWidget(self.btn_cut)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        form.addWidget(self.btn_export)
        root.addLayout(form)

        hist_row = QHBoxLayout()
        hist_row.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        hist_row.addWidget(self.date_from)
        hist_row.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        hist_row.addWidget(self.date_to)
        self.btn_refresh = QPushButton("Actualizar historial")
        self.btn_refresh.clicked.connect(self.refresh)
        hist_row.addWidget(self.btn_refresh)
        hist_row.addStretch()
        root.addLayout(hist_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)
        if not defer_load:
            self.refresh()

    def _today_summary(self):
        hoy = get_cdmx_now_naive().date().isoformat()
        rows = fetchall(
            "SELECT metodo_pago, ISNULL(SUM(total),0) total FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date)) GROUP BY metodo_pago;",
            (hoy, hoy),
        )[1]
        breakdown = {str(r[0]).upper(): safe_float(r[1]) for r in rows}
        sales_count = safe_int(
            (
                fetchone(
                    "SELECT COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
                    (hoy, hoy),
                )
                or [0]
            )[0]
        )
        first_last = fetchone(
            "SELECT MIN(fecha), MAX(fecha) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
            (hoy, hoy),
        )
        return breakdown, sales_count, first_last

    def refresh(self):
        """Recarga la información visible de `CashClosureView`."""
        self._loaded = True
        breakdown, sales_count, first_last = self._today_summary()
        self.lbl_summary.setText(
            f"Efectivo: ${breakdown.get('EFECTIVO', 0):.2f} | Tarjeta: ${breakdown.get('TARJETA', 0):.2f} | Transferencia: ${breakdown.get('TRANSFERENCIA', 0):.2f} | Ventas: {sales_count}\n"
            f"Primera venta: {first_last[0] if first_last and first_last[0] else 'N/D'} | Última venta: {first_last[1] if first_last and first_last[1] else 'N/D'}"
        )
        fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
        fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
        cols, rows = fetchall(
            """
            SELECT id_corte, fecha, id_empleado, total_sistema, total_fisico, diferencia, nota
            FROM dbo.corte_caja
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY id_corte DESC;
        """,
            (fecha_ini, fecha_fin),
        )
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.status:
            self.status.info("Corte de caja actualizado.")

    def perform_cut(self):
        """Ejecuta el corte de caja y registra el resultado."""
        if not autorizar(self, self.id_empleado):
            return
        breakdown, _, _ = self._today_summary()
        total_sistema = breakdown.get("EFECTIVO", 0.0)
        total_fisico = float(self.total_fisico.value())
        diferencia = total_fisico - total_sistema
        try:
            execute(
                "INSERT INTO dbo.corte_caja(fecha, id_empleado, total_sistema, total_fisico, diferencia, nota) VALUES(?, ?, ?, ?, ?, ?);",
                (
                    get_cdmx_now_naive(),
                    self.id_empleado,
                    round(total_sistema, 2),
                    round(total_fisico, 2),
                    round(diferencia, 2),
                    self.nota.text().strip() or None,
                ),
            )
            QMessageBox.information(
                self, "Corte guardado", f"Corte realizado. Diferencia: ${diferencia:.2f}"
            )
            self.refresh()
        except Exception as e:
            logger.exception("Error al realizar corte")
            show_error(self, "Error ❌", str(e))

    def export_excel(self):
        """Exporta la información actual de `CashClosureView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "corte_caja", [("Cortes", headers, rows, True)])
