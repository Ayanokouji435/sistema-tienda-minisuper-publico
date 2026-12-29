from __future__ import annotations

import logging
from typing import Any

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QBrush, QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.formatos import format_table_cell_value, pretty_cols, safe_float, safe_int
from backend.reportes import fetch_dashboard_metrics
from desktop.qt.componentes import StatusBarLite, enhance_table_visuals
from desktop.qt.dialogos import show_error
from desktop.qt.estilos import DARK_BORDER, DARK_FIELD, DARK_TEXT, PAGE_TITLE_STYLE
from desktop.qt.tareas import DataWorker, start_coalesced_worker

logger = logging.getLogger(__name__)


class SimpleBarChart(QWidget):
    """Widget de gráfica de barras simple dibujado manualmente con QPainter."""

    def __init__(self, title: str = "", money: bool = False, parent=None):
        super().__init__(parent)
        self.title = title
        self.money = money
        self.series: list[tuple[str, float]] = []
        self.setMinimumHeight(220)
        self.setStyleSheet(
            f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; border-radius:12px;"
        )

    def set_series(self, title: str, series: list[tuple[str, float]], money: bool = False):
        self.title = title
        self.series = list(series or [])
        self.money = money
        self.update()

    def paintEvent(self, event):
        """Dibuja la gráfica de barras con ejes, cuadrícula y etiquetas inteligentes."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Fondo con borde redondeado
        outer = self.rect().adjusted(4, 4, -4, -4)
        painter.setPen(QPen(QColor(DARK_BORDER)))
        painter.setBrush(QBrush(QColor(DARK_FIELD)))
        painter.drawRoundedRect(outer, 12, 12)

        # Título
        font_title = painter.font()
        font_title.setBold(True)
        font_title.setPointSize(10)
        painter.setFont(font_title)
        painter.setPen(QColor(DARK_TEXT))
        painter.drawText(
            outer.adjusted(14, 8, -14, -outer.height() + 32),
            Qt.AlignLeft | Qt.AlignVCenter,
            self.title,
        )

        if not self.series:
            font_no = painter.font()
            font_no.setBold(False)
            font_no.setPointSize(10)
            painter.setFont(font_no)
            painter.setPen(QColor(DARK_TEXT))
            painter.drawText(
                outer.adjusted(0, 36, 0, 0),
                Qt.AlignCenter,
                "Sin datos para el periodo seleccionado",
            )
            return

        # Área de dibujo: margen izq para eje Y, margen inf para etiquetas X
        MARGIN_LEFT = 68
        MARGIN_RIGHT = 16
        MARGIN_TOP = 44
        MARGIN_BOTTOM = 38
        ca_x = outer.left() + MARGIN_LEFT
        ca_y = outer.top() + MARGIN_TOP
        ca_w = outer.width() - MARGIN_LEFT - MARGIN_RIGHT
        ca_h = outer.height() - MARGIN_TOP - MARGIN_BOTTOM
        base_y = ca_y + ca_h

        max_val = max((float(v) for _, v in self.series), default=1.0)
        max_val = max(max_val, 1.0)

        # ── Cuadrícula horizontal + eje Y ──────────────────────────────────────
        grid_steps = [0.25, 0.5, 0.75, 1.0]
        font_small = painter.font()
        font_small.setBold(False)
        font_small.setPointSize(8)
        painter.setFont(font_small)

        for frac in grid_steps:
            gy = int(base_y - frac * ca_h)
            # Línea de cuadrícula
            pen_grid = QPen(QColor("#e0e0e0"))
            pen_grid.setStyle(Qt.DashLine)
            painter.setPen(pen_grid)
            painter.drawLine(ca_x, gy, ca_x + ca_w, gy)
            # Etiqueta del eje Y
            y_val = max_val * frac
            if self.money:
                if y_val >= 1_000:
                    y_lbl = f"${y_val / 1000:.1f}k"
                else:
                    y_lbl = f"${y_val:.0f}"
            else:
                y_lbl = f"{y_val:,.0f}"
            painter.setPen(QColor(DARK_TEXT))
            painter.drawText(
                outer.left(), gy - 9, MARGIN_LEFT - 6, 18, Qt.AlignRight | Qt.AlignVCenter, y_lbl
            )

        # Eje base
        painter.setPen(QPen(QColor(DARK_BORDER), 1))
        painter.drawLine(ca_x, base_y, ca_x + ca_w, base_y)
        # Eje vertical izquierdo
        painter.drawLine(ca_x, ca_y, ca_x, base_y)

        # ── Barras ──────────────────────────────────────────────────────────────
        count = len(self.series)
        gap = max(2, min(8, int(ca_w / count / 5)))
        bw = max(6, int((ca_w - gap * (count + 1)) / count))
        # Si las barras son muy estrechas, reducir gap
        if bw < 6:
            gap = 2
            bw = max(4, int((ca_w - gap * (count + 1)) / count))

        show_labels = bw >= 22  # Mostrar etiquetas X sólo si hay espacio
        show_vals = bw >= 26  # Mostrar valor encima de la barra
        # Si hay muchas barras, mostrar sólo cada N etiquetas
        label_step = max(1, count // 12) if not show_labels else 1

        BAR_COLOR = QColor("#1a73e8")
        BAR_COLOR_DARK = QColor("#1558b0")

        for i, (label, value) in enumerate(self.series):
            fval = float(value)
            x_bar = ca_x + gap + i * (bw + gap)
            height = int((fval / max_val) * ca_h) if max_val > 0 else 0
            height = max(height, 3)
            y_bar = base_y - height

            # Barra con gradiente visual (más oscuro abajo)
            radius = min(5, bw // 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(BAR_COLOR))
            painter.drawRoundedRect(x_bar, y_bar, bw, height, radius, radius)
            # Franja inferior más oscura para profundidad
            stripe_h = min(height // 3, 12)
            if stripe_h > 0:
                painter.setBrush(QBrush(BAR_COLOR_DARK))
                painter.drawRect(x_bar, base_y - stripe_h, bw, stripe_h)
                # Repasar esquinas superiores con color normal para no romper bordes
                painter.setBrush(QBrush(BAR_COLOR))
                painter.drawRect(x_bar, base_y - stripe_h, bw, radius)

            # Valor encima de la barra
            if show_vals and height > 14:
                if self.money:
                    v_lbl = f"${fval:,.0f}" if fval < 1_000 else f"${fval / 1000:.1f}k"
                else:
                    v_lbl = f"{fval:,.0f}"
                painter.setPen(QColor(DARK_TEXT))
                painter.setFont(font_small)
                painter.drawText(x_bar - 4, y_bar - 18, bw + 8, 16, Qt.AlignCenter, v_lbl)

            # Etiqueta eje X
            painter.setPen(QColor(DARK_TEXT))
            painter.setFont(font_small)
            if i % label_step == 0:
                lbl_txt = str(label)[:10]
                painter.drawText(
                    x_bar - 2, base_y + 4, bw + 4, 30, Qt.AlignHCenter | Qt.AlignTop, lbl_txt
                )


class DashboardMetricCard(QFrame):
    """Tarjeta visual de indicador para el dashboard principal."""

    def __init__(self, icon: str, parent=None):
        super().__init__(parent)
        self._click_handler = None
        self._bg = DARK_FIELD
        self._border = DARK_BORDER
        self.setObjectName("dashboardMetricCard")
        self.setCursor(Qt.ArrowCursor)
        self.setMinimumHeight(150)
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(6)

        self.lbl_icon = QLabel(icon)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setStyleSheet("font-size:30px; background:transparent; border:none;")

        self.lbl_value = QLabel("0")
        self.lbl_value.setAlignment(Qt.AlignCenter)
        self.lbl_value.setStyleSheet(
            f"font-size:28px; font-weight:800; color:{DARK_TEXT}; background:transparent; border:none;"
        )

        self.lbl_subtext = QLabel("")
        self.lbl_subtext.setAlignment(Qt.AlignCenter)
        self.lbl_subtext.setWordWrap(True)
        self.lbl_subtext.setStyleSheet(
            f"font-size:12px; color:{DARK_TEXT}; background:transparent; border:none;"
        )

        lay.addWidget(self.lbl_icon)
        lay.addWidget(self.lbl_value)
        lay.addWidget(self.lbl_subtext)
        self._apply_style()

    def _apply_style(self):
        self.setStyleSheet(
            f"QFrame#dashboardMetricCard {{"
            f"background:{self._bg};"
            f"border:1px solid {self._border};"
            f"border-radius:16px;"
            f"}}"
        )

    def set_click_handler(self, handler):
        self._click_handler = handler
        self.setCursor(Qt.PointingHandCursor if callable(handler) else Qt.ArrowCursor)

    def set_content(
        self, value_text: str, subtext: str, bg: str | None = None, border: str | None = None
    ):
        """Actualiza el contenido visual mostrado por `DashboardMetricCard`."""
        self.lbl_value.setText(value_text)
        self.lbl_subtext.setText(subtext)
        self._bg = bg or DARK_FIELD
        self._border = border or DARK_BORDER
        self._apply_style()

    def mousePressEvent(self, event):
        """Atiende la interacción de clic del usuario sobre `DashboardMetricCard`."""
        if event.button() == Qt.LeftButton and callable(self._click_handler):
            self._click_handler()
        super().mousePressEvent(event)


class ReportSummaryCard(QFrame):
    """Tarjeta visual para mostrar métricas resumidas dentro de reportes."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("reportSummaryCard")
        self._bg = DARK_FIELD
        self._border = DARK_BORDER

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)

        self.lbl_title = QLabel(title)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.lbl_title.setStyleSheet(
            f"font-size:12px; font-weight:700; color:{DARK_TEXT}; background:transparent; border:none;"
        )

        self.lbl_value = QLabel("$0.00")
        self.lbl_value.setWordWrap(True)
        self.lbl_value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_value.setStyleSheet(
            f"font-size:24px; font-weight:800; color:{DARK_TEXT}; background:transparent; border:none;"
        )

        self.lbl_footer = QLabel("")
        self.lbl_footer.setWordWrap(True)
        self.lbl_footer.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.lbl_footer.setStyleSheet(
            f"font-size:11px; color:{DARK_TEXT}; background:transparent; border:none;"
        )

        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_value)
        lay.addWidget(self.lbl_footer)
        lay.addStretch()
        self._apply_style()

    def _apply_style(self):
        self.setStyleSheet(
            f"QFrame#reportSummaryCard {{"
            f"background:{self._bg};"
            f"border:1px solid {self._border};"
            f"border-radius:14px;"
            f"}}"
        )

    def set_content(
        self,
        title: str,
        value_text: str,
        footer_text: str = "",
        bg: str | None = None,
        border: str | None = None,
    ):
        """Actualiza el contenido visual mostrado por `ReportSummaryCard`."""
        self.lbl_title.setText(title)
        self.lbl_value.setText(value_text)
        self.lbl_footer.setText(footer_text)
        self._bg = bg or DARK_FIELD
        self._border = border or DARK_BORDER
        self._apply_style()


class DashboardView(QWidget):
    """Panel ejecutivo con métricas, tablas y gráficas rápidas del día."""

    def __init__(
        self,
        parent=None,
        status: StatusBarLite | None = None,
        goto_inventory_low=None,
        goto_inventory_out=None,
        goto_sales_today=None,
        defer_load: bool = False,
    ):
        super().__init__(parent)
        self.status = status
        self.goto_inventory_low = goto_inventory_low
        self.goto_inventory_out = goto_inventory_out
        self.goto_sales_today = goto_sales_today
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        title = QLabel("📊 Mini Super Doña Delfi Y Don Martin")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(title)

        cards = QGridLayout()
        cards.setHorizontalSpacing(12)
        cards.setVerticalSpacing(12)

        self.card_total = DashboardMetricCard("💰")
        self.card_sales = DashboardMetricCard("🧾")
        self.card_low = DashboardMetricCard("⚠️")
        self.card_out = DashboardMetricCard("🚫")
        self.card_total.set_click_handler(self._go_sales_today)
        self.card_sales.set_click_handler(self._go_sales_today)
        self.card_low.set_click_handler(self._go_low_stock)
        self.card_out.set_click_handler(self._go_out_stock)

        cards.addWidget(self.card_total, 0, 0)
        cards.addWidget(self.card_sales, 0, 1)
        cards.addWidget(self.card_low, 0, 2)
        cards.addWidget(self.card_out, 0, 3)
        root.addLayout(cards)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_update = QPushButton("Actualizar")
        self.btn_update.setObjectName("mainButton")
        self.btn_update.clicked.connect(self.refresh)
        btn_row.addWidget(self.btn_update)
        root.addLayout(btn_row)

        self.chart_week = SimpleBarChart("📅 Ventas de los últimos 7 días", money=True)
        root.addWidget(self.chart_week)

        tables_row = QHBoxLayout()
        tables_row.setSpacing(12)

        _box_style = (
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 6px; padding-top: 6px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
        )

        box_pay = QGroupBox("💳 Top métodos de pago")
        box_pay.setStyleSheet(_box_style)
        lay_pay = QVBoxLayout(box_pay)
        lay_pay.setContentsMargins(6, 10, 6, 6)
        self.tbl_pay = QTableWidget()
        enhance_table_visuals(self.tbl_pay)
        self.tbl_pay.setAlternatingRowColors(True)
        self.tbl_pay.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_pay.verticalHeader().setVisible(False)
        self.tbl_pay.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_pay.setFocusPolicy(Qt.NoFocus)
        self.tbl_pay.setMinimumHeight(200)
        lay_pay.addWidget(self.tbl_pay)
        tables_row.addWidget(box_pay, 3)

        box_top = QGroupBox("🏅 Productos más vendidos hoy")
        box_top.setStyleSheet(_box_style)
        lay_top = QVBoxLayout(box_top)
        lay_top.setContentsMargins(6, 10, 6, 6)
        self.tbl_top = QTableWidget()
        enhance_table_visuals(self.tbl_top)
        self.tbl_top.setAlternatingRowColors(True)
        self.tbl_top.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_top.verticalHeader().setVisible(False)
        self.tbl_top.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_top.setFocusPolicy(Qt.NoFocus)
        self.tbl_top.setMinimumHeight(200)
        lay_top.addWidget(self.tbl_top)
        tables_row.addWidget(box_top, 3)

        box_last = QGroupBox("🕐 Últimas 5 ventas del día")
        box_last.setStyleSheet(_box_style)
        lay_last = QVBoxLayout(box_last)
        lay_last.setContentsMargins(6, 10, 6, 6)
        self.tbl_last = QTableWidget()
        enhance_table_visuals(self.tbl_last)
        self.tbl_last.setAlternatingRowColors(True)
        self.tbl_last.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_last.verticalHeader().setVisible(False)
        self.tbl_last.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_last.setFocusPolicy(Qt.NoFocus)
        self.tbl_last.setMinimumHeight(200)
        lay_last.addWidget(self.tbl_last)
        tables_row.addWidget(box_last, 4)

        root.addLayout(tables_row)

        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(5 * 60 * 1000)
        self._auto_timer.timeout.connect(self.refresh)
        self._auto_timer.start()

        if not defer_load:
            self.refresh()

    def _populate_dashboard_table(
        self, table: QTableWidget, cols: list[str], rows: list[tuple[Any, ...]]
    ):
        """Rellena la tabla del dashboard sin provocar saltos visuales al actualizar."""
        # Congela la UI y guarda posición del scroll para que no salte
        table.setUpdatesEnabled(False)
        v_pos = table.verticalScrollBar().value()
        h_pos = table.horizontalScrollBar().value()
        table.setSortingEnabled(False)

        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(pretty_cols(cols))
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_map = {cols[i]: row[i] for i in range(len(cols))}
            for c, val in enumerate(row):
                shown = format_table_cell_value(cols[c], val, row_map)
                item = QTableWidgetItem(shown)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(r, c, item)

        # Ajustar columnas solo la primera vez (cuando aún no tienen ancho)
        header = table.horizontalHeader()
        if header.sectionSize(0) <= header.defaultSectionSize():
            table.resizeColumnsToContents()
        header.setStretchLastSection(True)

        # Restaurar posición y reactivar dibujo
        table.verticalScrollBar().setValue(v_pos)
        table.horizontalScrollBar().setValue(h_pos)
        table.setUpdatesEnabled(True)

    def _go_low_stock(self):
        if callable(self.goto_inventory_low):
            self.goto_inventory_low()

    def _go_out_stock(self):
        if callable(self.goto_inventory_out):
            self.goto_inventory_out()

    def _go_sales_today(self):
        if callable(self.goto_sales_today):
            self.goto_sales_today()

    def refresh(self):
        """Recarga métricas, tablas y gráficas del dashboard en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Cargando dashboard…")
        worker = DataWorker(fetch_dashboard_metrics)
        start_coalesced_worker(
            self,
            "_worker_dash",
            worker,
            self._apply_dashboard_data,
            lambda e: (
                logger.error("Error al cargar dashboard: %s", e),
                show_error(self, "Error ❌", e),
            ),
        )

    def _apply_dashboard_data(self, data):
        """Actualiza los widgets del dashboard con los datos recibidos del worker."""
        try:
            pct = safe_float(data.get("comparativa_pct", 0.0))
            low_stock = safe_int(data.get("stock_bajo", 0))
            out_stock = safe_int(data.get("agotados", 0))

            self.card_total.set_content(
                f"${safe_float(data.get('total_hoy', 0.0)):,.2f}",
                f"Total vendido hoy · vs ayer {pct:+.2f}%",
            )
            self.card_sales.set_content(
                str(safe_int(data.get("ventas_hoy", 0))), "Ventas registradas hoy"
            )
            self.card_low.set_content(
                str(low_stock),
                "Productos con stock bajo",
                bg="#fff4ce" if low_stock > 0 else DARK_FIELD,
                border="#d6b656" if low_stock > 0 else DARK_BORDER,
            )
            self.card_out.set_content(
                str(out_stock),
                "Productos agotados",
                bg="#fde7e9" if out_stock > 0 else DARK_FIELD,
                border="#d13438" if out_stock > 0 else DARK_BORDER,
            )

            self.chart_week.set_series(
                "📅 Ventas de los últimos 7 días", data.get("chart_week", []), money=True
            )
            self._populate_dashboard_table(
                self.tbl_pay, data.get("pay_cols", []), data.get("pay_rows", [])
            )
            self._populate_dashboard_table(
                self.tbl_top, data.get("top_cols", []), data.get("top_rows", [])
            )
            self._populate_dashboard_table(
                self.tbl_last, data.get("ult_cols", []), data.get("ult_rows", [])
            )

            if self.status:
                self.status.info("Panel principal actualizado.")
        except Exception as e:
            logger.exception("Error al aplicar datos del dashboard")
            show_error(self, "Error ❌", str(e))
