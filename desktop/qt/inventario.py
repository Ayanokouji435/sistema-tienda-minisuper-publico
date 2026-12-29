from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, ClassVar

from PyQt5.QtCore import QDate, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.db import fetch_first_working, fetchall, fetchone, sql_cursor
from backend.fechas import get_cdmx_now_naive
from backend.formatos import (
    format_qty_value,
    format_stock_value,
    format_table_cell_value,
    is_granel_unit,
    pretty_cols,
    safe_int,
)
from backend.permisos import AJUSTAR
from desktop.qt.componentes import (
    SearchableComboBox,
    StatusBarLite,
    apply_low_stock_alert,
    build_submenu_header,
    enhance_table_visuals,
)
from desktop.qt.dialogos import (
    autorizar,
    confirm_action,
    friendly_db_error_message,
    show_error,
    show_warn,
)
from desktop.qt.estilos import (
    DARK_ACCENT,
    DARK_ALT_ROW,
    DARK_BORDER,
    DARK_FIELD,
    DARK_TEXT,
    PAGE_TITLE_STYLE,
)
from desktop.qt.exportar import export_tables_to_excel, table_widget_to_rows
from desktop.qt.tareas import DataWorker, start_coalesced_worker

logger = logging.getLogger(__name__)


class InventoryView(QWidget):
    """Vista de consulta de inventario con filtros, alertas y exportación."""

    def __init__(self, parent=None, status: StatusBarLite | None = None, defer_load: bool = False):
        super().__init__(parent)
        self.status = status
        self.stock_filter = "ALL"
        self._loaded = False
        self._worker_inv = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self.refresh)

        root = QVBoxLayout()
        title = QLabel("📦 Inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / marca / código de barras")
        self.search.textChanged.connect(self.schedule_refresh)
        top.addWidget(self.search, 4)
        top.addWidget(QLabel("Filtro:"))
        self.cmb_stock = SearchableComboBox()
        self.cmb_stock.addItem("Todos", "ALL")
        self.cmb_stock.addItem("Stock bajo (1-5)", "LOW")
        self.cmb_stock.addItem("Agotados (0)", "OUT")
        self.cmb_stock.currentIndexChanged.connect(self._on_filter_changed)
        top.addWidget(self.cmb_stock)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        root.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        if not defer_load:
            self.refresh()

    def _on_filter_changed(self):
        self.stock_filter = str(self.cmb_stock.currentData())
        self.refresh()

    def set_stock_filter(self, mode: str):
        for i in range(self.cmb_stock.count()):
            if self.cmb_stock.itemData(i) == mode:
                self.cmb_stock.setCurrentIndex(i)
                break
        self.stock_filter = mode
        self.refresh()

    def schedule_refresh(self, *_):
        """Agrupa cambios rapidos de busqueda para no consultar SQL por cada tecla."""
        self._refresh_timer.start()

    def refresh(self):
        """Recarga el inventario en un hilo secundario para no congelar la UI."""
        self._loaded = True
        q = (self.search.text() or "").strip()
        like = f"%{q}%"
        extra = ""
        if self.stock_filter == "LOW":
            extra = " AND p.stock BETWEEN 1 AND 5"
        elif self.stock_filter == "OUT":
            extra = " AND p.stock = 0"

        sql = f"""
            SELECT TOP 1000
                p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                c.nombre AS categoria,
                p.precio_venta, p.stock, p.activo
            FROM dbo.producto p
            LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
            WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
              AND (? = '' OR p.nombre LIKE ? OR p.marca LIKE ? OR p.codigo_barras LIKE ?){extra}
            ORDER BY p.nombre;
        """
        if self.status:
            self.status.info("Cargando inventario…")
        worker = DataWorker(fetchall, sql, (q, like, like, like))
        start_coalesced_worker(
            self,
            "_worker_inv",
            worker,
            self._apply_inventory_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_inventory_data(self, result):
        """Rellena la tabla de inventario con los datos del worker."""
        cols, rows = result
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_values = list(row)
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
                apply_low_stock_alert(self.table, cols, r, row_values)
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.status:
            self.status.info("Inventario actualizado.")

    def export_excel(self):
        """Exporta la información actual de `InventoryView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "inventario", [("Inventario", headers, rows, False)])


class MovementView(QWidget):
    """Vista de movimientos de inventario para seguimiento de entradas, salidas y ajustes."""

    def __init__(self, parent=None, status: StatusBarLite | None = None, defer_load: bool = False):
        super().__init__(parent)
        self.status = status
        self._loaded = False
        self._all_rows: list[tuple] = []
        self._all_cols: list[str] = []

        root = QVBoxLayout()
        title = QLabel("🔁 Movimiento de inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        # ── fila de filtros ────────────────────────────────────────────────────
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd/MM/yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        filter_row.addWidget(self.date_from)

        filter_row.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd/MM/yyyy")
        self.date_to.setDate(QDate.currentDate())
        filter_row.addWidget(self.date_to)

        filter_row.addWidget(QLabel("Producto:"))
        self.txt_producto = QLineEdit()
        self.txt_producto.setPlaceholderText("Buscar por nombre…")
        self.txt_producto.setMinimumWidth(160)
        self.txt_producto.textChanged.connect(self._apply_filters)
        filter_row.addWidget(self.txt_producto, 2)

        filter_row.addWidget(QLabel("Tipo:"))
        self.cmb_tipo = SearchableComboBox()
        self.cmb_tipo.addItem("Todos", "")
        self.cmb_tipo.addItem("E – Entrada", "E")
        self.cmb_tipo.addItem("S – Salida", "S")
        self.cmb_tipo.addItem("A – Ajuste", "A")
        self.cmb_tipo.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.cmb_tipo)

        filter_row.addWidget(QLabel("Referencia:"))
        self.cmb_ref = SearchableComboBox()
        self.cmb_ref.addItem("Todos", "")
        self.cmb_ref.addItem("VENTA", "VENTA")
        self.cmb_ref.addItem("COMPRA", "COMPRA")
        self.cmb_ref.addItem("AJUSTE", "AJUSTE")
        self.cmb_ref.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.cmb_ref)

        filter_row.addStretch()
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        filter_row.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        filter_row.addWidget(self.btn_export)
        root.addLayout(filter_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        # conectar fechas DESPUÉS de construir la tabla
        self.date_from.dateChanged.connect(self._apply_filters)
        self.date_to.dateChanged.connect(self._apply_filters)
        if not defer_load:
            self.refresh()

    def refresh(self):
        """Recarga los movimientos de inventario en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Cargando movimientos…")

        def _load():
            return fetch_first_working(
                [
                    (
                        """
                    SELECT TOP 3000
                        ROW_NUMBER() OVER (ORDER BY fecha DESC, id_movimiento DESC) AS id_movimiento,
                        fecha, producto, unidad_medida, tipo, cantidad,
                        referencia_tipo, referencia_id, empleado, nota
                    FROM dbo.v_movimientos_inventario
                    ORDER BY fecha DESC, referencia_id DESC;
                """,
                        (),
                    ),
                    (
                        """
                    SELECT TOP 3000
                        ROW_NUMBER() OVER (ORDER BY mi.fecha DESC, mi.id_movimiento DESC) AS id_movimiento,
                        mi.fecha, p.nombre AS producto, p.unidad_medida, mi.tipo, mi.cantidad,
                        mi.referencia_tipo, mi.referencia_id, e.nombre AS empleado, mi.nota
                    FROM dbo.movimiento_inventario mi
                    LEFT JOIN dbo.producto p ON p.id_producto = mi.id_producto
                    LEFT JOIN dbo.empleado e ON e.id_empleado = mi.id_empleado
                    ORDER BY mi.fecha DESC, mi.referencia_id DESC;
                """,
                        (),
                    ),
                ],
                [
                    "id_movimiento",
                    "fecha",
                    "producto",
                    "unidad_medida",
                    "tipo",
                    "cantidad",
                    "referencia_tipo",
                    "referencia_id",
                    "empleado",
                    "nota",
                ],
            )

        worker = DataWorker(_load)
        start_coalesced_worker(
            self,
            "_worker_mov",
            worker,
            self._apply_movement_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_movement_data(self, result):
        """Almacena los datos del worker y aplica los filtros activos."""
        cols, rows = result
        self._all_cols = list(cols)
        self._all_rows = list(rows)
        self._apply_filters()
        if self.status:
            self.status.info("Movimientos actualizados.")

    def _apply_filters(self):
        """Filtra la tabla de movimientos según los controles activos."""
        cols = self._all_cols
        rows = self._all_rows
        if not cols:
            self.table.clearContents()
            self.table.setRowCount(0)
            return

        def _normalize_text(value: Any) -> str:
            return str(value or "").strip().casefold()

        def _to_date(value: Any) -> date | None:
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
            txt = str(value or "").strip()
            if not txt:
                return None
            candidates = [txt]
            if "T" in txt:
                candidates.append(txt.replace("T", " "))
            if txt.endswith("Z"):
                candidates.append(txt[:-1] + "+00:00")
                candidates.append(txt[:-1])
            normalized_candidates = []
            seen_candidates = set()
            for candidate in candidates:
                for variant in (candidate, candidate.split(".")[0], candidate[:19], candidate[:10]):
                    variant = variant.strip()
                    if variant and variant not in seen_candidates:
                        seen_candidates.add(variant)
                        normalized_candidates.append(variant)
            for candidate in normalized_candidates:
                try:
                    return datetime.fromisoformat(candidate).date()
                except ValueError:
                    pass
                for fmt in (
                    "%Y-%m-%d",
                    "%Y/%m/%d",
                    "%d/%m/%Y",
                    "%Y-%m-%d %H:%M:%S",
                    "%d/%m/%Y %H:%M:%S",
                ):
                    try:
                        return datetime.strptime(candidate, fmt).date()
                    except ValueError:
                        continue
            return None

        fecha_desde = self.date_from.date().toPyDate()
        fecha_hasta = self.date_to.date().toPyDate()
        txt_prod = _normalize_text(self.txt_producto.text())
        tipo_sel = _normalize_text(self.cmb_tipo.currentData())
        ref_sel = _normalize_text(self.cmb_ref.currentData())

        idx_fecha = cols.index("fecha") if "fecha" in cols else None
        idx_prod = cols.index("producto") if "producto" in cols else None
        idx_tipo = cols.index("tipo") if "tipo" in cols else None
        idx_ref = cols.index("referencia_tipo") if "referencia_tipo" in cols else None
        idx_unit = cols.index("unidad_medida") if "unidad_medida" in cols else None
        idx_qty = cols.index("cantidad") if "cantidad" in cols else None

        filtered = []
        for row in rows:
            if idx_fecha is not None:
                row_date = _to_date(row[idx_fecha])
                if row_date is None or not (fecha_desde <= row_date <= fecha_hasta):
                    continue
            if txt_prod and idx_prod is not None and txt_prod not in _normalize_text(row[idx_prod]):
                continue
            if tipo_sel and idx_tipo is not None and _normalize_text(row[idx_tipo]) != tipo_sel:
                continue
            if ref_sel and idx_ref is not None and _normalize_text(row[idx_ref]) != ref_sel:
                continue
            filtered.append(row)

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(filtered))
            for r, row in enumerate(filtered):
                unit = row[idx_unit] if idx_unit is not None else None
                for c, val in enumerate(row):
                    shown = (
                        format_qty_value(val, unit) if idx_qty is not None and c == idx_qty else val
                    )
                    self.table.setItem(r, c, QTableWidgetItem("" if shown is None else str(shown)))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)

    def export_excel(self):
        """Exporta la información actual de `MovementView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "movimientos", [("Movimientos", headers, rows, False)])


class EmployeeConsultView(QWidget):
    """Vista de consulta de empleados con exportación y filtros."""

    def __init__(
        self,
        parent=None,
        status: StatusBarLite | None = None,
        defer_load: bool = False,
        *,
        ver_stock: bool = False,
    ):
        super().__init__(parent)
        self.status = status
        self.ver_stock = ver_stock
        self._loaded = False
        self._worker_consult = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self.refresh)

        root = QVBoxLayout()
        title = QLabel("Consulta de productos")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / marca / código de barras")
        self.search.textChanged.connect(self.schedule_refresh)
        top.addWidget(self.search, 4)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        root.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        if not defer_load:
            self.refresh()

    def schedule_refresh(self, *_):
        """Agrupa busquedas rapidas para no bloquear la UI por cada tecla."""
        self._refresh_timer.start()

    def refresh(self):
        """Recarga la información visible de `EmployeeConsultView`."""
        self._loaded = True
        q = (self.search.text() or "").strip()
        like = f"%{q}%"
        stock = ", stock" if self.ver_stock else ""
        sql = f"""
            SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta{stock}, activo
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 AND (? = '' OR nombre LIKE ? OR marca LIKE ? OR codigo_barras LIKE ?)
            ORDER BY nombre;
        """
        worker = DataWorker(fetchall, sql, (q, like, like, like))
        start_coalesced_worker(
            self,
            "_worker_consult",
            worker,
            self._apply_consult_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_consult_data(self, result):
        """Rellena la consulta en tabla sin repintar por cada celda."""
        cols, rows = result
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
            self.status.info("Consulta actualizada.")

    def export_excel(self):
        """Exporta la información actual de `EmployeeConsultView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(
            self, "consulta_productos", [("Consulta productos", headers, rows, False)]
        )


class InventoryAdjustmentView(QWidget):
    """Vista para aplicar ajustes manuales de inventario con trazabilidad."""

    # Descripción de cada tipo de ajuste: visible en pantalla para orientar al usuario
    _TIPO_INFO: ClassVar[dict[str, tuple[str, str]]] = {
        "ENTRADA": (
            "📦  Entrada manual",
            (
                "Recibiste mercancía sin compra formal (donación, corrección de conteo, préstamo de proveedor). "
                "Suma al stock."
            ),
        ),
        "SALIDA": (
            "📤  Salida manual",
            (
                "Retiraste producto sin registrarlo como venta (uso interno, muestra, préstamo). "
                "Resta al stock."
            ),
        ),
        "MERMA": (
            "🗑️  Merma",
            (
                "Producto dañado, vencido, derramado o perdido que ya no puede venderse. "
                "Resta al stock y queda registrado como pérdida."
            ),
        ),
        "AJUSTE_POS": (
            "➕  Ajuste positivo",
            (
                "Al hacer conteo físico encontraste MÁS unidades de las que tiene el sistema. "
                "Se suma la diferencia para cuadrar el inventario."
            ),
        ),
        "AJUSTE_NEG": (
            "➖  Ajuste negativo",
            (
                "Al hacer conteo físico encontraste MENOS unidades de las que tiene el sistema. "
                "Se resta la diferencia para cuadrar el inventario."
            ),
        ),
    }
    _TIPO_COLOR: ClassVar[dict[str, str]] = {
        "ENTRADA": "#1a73e8",
        "SALIDA": "#e67e22",
        "MERMA": "#d13438",
        "AJUSTE_POS": "#27ae60",
        "AJUSTE_NEG": "#d13438",
    }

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
        title = QLabel("🛠 Ajuste manual de inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        # ── Tarjeta de captura ────────────────────────────────────────────
        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; "
            f"border-radius:10px; padding:4px; }}"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setSpacing(10)
        card_layout.setContentsMargins(14, 12, 14, 12)

        # Fila 1 — Producto + stock actual
        row1 = QHBoxLayout()
        lbl_prod = QLabel("Producto:")
        lbl_prod.setFixedWidth(70)
        row1.addWidget(lbl_prod)
        self.cmb_producto = SearchableComboBox()
        self.cmb_producto.currentIndexChanged.connect(self._sync_product_info)
        row1.addWidget(self.cmb_producto, 4)
        self.lbl_stock_actual = QLabel("Stock actual: —")
        self.lbl_stock_actual.setStyleSheet(
            f"color:{DARK_ACCENT}; font-weight:bold; font-size:14px; padding-left:12px;"
        )
        row1.addWidget(self.lbl_stock_actual)
        row1.addStretch()
        card_layout.addLayout(row1)

        # Fila 2 — Tipo de ajuste
        row2 = QHBoxLayout()
        lbl_tipo = QLabel("Tipo de ajuste:")
        lbl_tipo.setFixedWidth(100)
        row2.addWidget(lbl_tipo)
        self.cmb_tipo = SearchableComboBox()
        for data, (label, _) in self._TIPO_INFO.items():
            self.cmb_tipo.addItem(label, data)
        self.cmb_tipo.currentIndexChanged.connect(self._update_tipo_desc)
        row2.addWidget(self.cmb_tipo, 2)
        row2.addStretch()
        card_layout.addLayout(row2)

        # Caja de descripción dinámica — explica qué hace cada tipo
        self.lbl_tipo_desc = QLabel()
        self.lbl_tipo_desc.setWordWrap(True)
        self.lbl_tipo_desc.setMinimumHeight(40)
        card_layout.addWidget(self.lbl_tipo_desc)

        # Fila 3 — Cantidad + nota + botón
        row3 = QHBoxLayout()
        lbl_cant = QLabel("Cantidad:")
        lbl_cant.setFixedWidth(70)
        row3.addWidget(lbl_cant)
        self.qty = QSpinBox()
        self.qty.setRange(1, 100000)
        self.qty.setValue(1)
        self.qty.setFixedWidth(110)
        row3.addWidget(self.qty)
        lbl_nota = QLabel("Nota / motivo:")
        lbl_nota.setFixedWidth(100)
        row3.addWidget(lbl_nota)
        self.txt_nota = QLineEdit()
        self.txt_nota.setPlaceholderText(
            "Ej: producto caducado, conteo físico, ajuste de apertura…"
        )
        row3.addWidget(self.txt_nota, 3)
        self.btn_apply = QPushButton("✅  Aplicar ajuste")
        self.btn_apply.setObjectName("mainButton")
        self.btn_apply.clicked.connect(self.apply_adjustment)
        row3.addWidget(self.btn_apply)
        card_layout.addLayout(row3)

        root.addWidget(card)

        # ── Historial ────────────────────────────────────────────────────
        hist = QHBoxLayout()
        hist.addWidget(QLabel("Historial — Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        hist.addWidget(self.date_from)
        hist.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        hist.addWidget(self.date_to)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        hist.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        hist.addWidget(self.btn_export)
        hist.addStretch()
        root.addLayout(hist)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self._update_tipo_desc()

        if not defer_load:
            self._load_products()
            self.refresh()

    def _load_products(self):
        current = self.cmb_producto.currentData()
        self.cmb_producto.clear()
        _cols, rows = fetchall("""
            SELECT id_producto, nombre, unidad_medida
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
        """)
        idx_set = 0
        for i, row in enumerate(rows):
            label = f"{row[1]} ({row[2] or 'pieza'})"
            self.cmb_producto.addItem(label, int(row[0]))
            if current is not None and int(row[0]) == int(current):
                idx_set = i
        if self.cmb_producto.count():
            self.cmb_producto.setCurrentIndex(idx_set)
        self._sync_qty_suffix()

    def _sync_product_info(self):
        """Actualiza el sufijo de cantidad y muestra el stock actual al cambiar de producto."""
        pid = self.cmb_producto.currentData()
        unit = None
        if pid is not None:
            row = fetchone(
                "SELECT unidad_medida, stock FROM dbo.producto WHERE id_producto=?;", (int(pid),)
            )
            if row:
                unit = row[0]
                stock_txt = format_stock_value(row[1], unit)
                self.lbl_stock_actual.setText(f"Stock actual: {stock_txt}")
            else:
                self.lbl_stock_actual.setText("Stock actual: —")
        else:
            self.lbl_stock_actual.setText("Stock actual: —")
        self.qty.setSuffix(" g" if is_granel_unit(unit) else "")
        self.qty.setSingleStep(50 if is_granel_unit(unit) else 1)
        if is_granel_unit(unit) and self.qty.value() < 50:
            self.qty.setValue(50)

    def _sync_qty_suffix(self):
        """Alias de compatibilidad — delega a _sync_product_info."""
        self._sync_product_info()

    def _update_tipo_desc(self):
        """Actualiza la descripción visible según el tipo de ajuste seleccionado."""
        data = str(self.cmb_tipo.currentData() or "ENTRADA")
        _, desc = self._TIPO_INFO.get(data, ("", ""))
        color = self._TIPO_COLOR.get(data, DARK_TEXT)
        self.lbl_tipo_desc.setText(desc)
        self.lbl_tipo_desc.setStyleSheet(
            f"color:{color}; font-size:13px; font-weight:500; padding:6px 10px; "
            f"background:{DARK_ALT_ROW}; border-radius:6px; border-left:3px solid {color};"
        )

    def apply_adjustment(self):
        """Valida campos, confirma ajustes destructivos y aplica el cambio de stock en la BD."""

        # 1. Validacion: producto seleccionado
        if not autorizar(self, self.id_empleado, *AJUSTAR):
            return
        pid = self.cmb_producto.currentData()
        if pid is None:
            show_warn(self, "Dato faltante", "El producto es obligatorio.")
            self.cmb_producto.setFocus()
            return

        # 2. Validacion: tipo de ajuste
        tipo = self.cmb_tipo.currentData()
        if not tipo:
            show_warn(self, "Dato faltante", "El tipo de ajuste es obligatorio.")
            self.cmb_tipo.setFocus()
            return
        tipo = str(tipo)
        tipo_label = self._TIPO_INFO.get(tipo, (tipo, ""))[0]

        # 3. Validacion: cantidad mayor a cero
        qty = int(self.qty.value())
        if qty <= 0:
            show_warn(self, "Cantidad inválida", "La cantidad ingresada no es válida.")
            self.qty.setFocus()
            return

        # 4. Validacion: nota obligatoria para mermas y salidas
        nota = self.txt_nota.text().strip()
        if tipo in {"MERMA", "SALIDA", "AJUSTE_NEG"} and not nota:
            show_warn(
                self,
                "Nota requerida",
                "La nota o motivo es obligatorio para " + tipo_label + ".\n\n"
                "Ejemplos: producto caducado, diferencia en conteo físico,"
                " muestra para cliente.",
            )
            self.txt_nota.setFocus()
            return
        nota_db = nota or None

        # 5. Consultar estado actual del producto (fuera del bloque commit)
        try:
            row = fetchone(
                "SELECT stock, nombre, unidad_medida"
                " FROM dbo.producto WHERE id_producto=? AND ISNULL(id_estatus,1)=1;",
                (int(pid),),
            )
        except Exception as e:
            logger.exception("Error al consultar producto para ajuste")
            show_error(self, "Error de conexión", "No se pudo leer el producto. " + str(e))
            return

        if not row:
            show_warn(
                self,
                "Producto no encontrado",
                "El producto ya no existe o fue desactivado. La lista se actualizará.",
            )
            self._load_products()
            return

        current_stock = safe_int(row[0])
        nombre = str(row[1])
        unit = row[2]
        signed_qty = qty if tipo in {"ENTRADA", "AJUSTE_POS"} else -qty
        new_stock = current_stock + signed_qty

        # 6. Validacion: el resultado no puede quedar negativo
        if new_stock < 0:
            show_warn(
                self,
                "Cantidad insuficiente en inventario",
                "No puedes restar "
                + format_qty_value(qty, unit)
                + " porque el stock actual de "
                + nombre
                + " es "
                + format_stock_value(current_stock, unit)
                + ".\n\nReduce la cantidad (máximo: "
                + format_qty_value(current_stock, unit)
                + ").",
            )
            self.qty.setFocus()
            return

        # 7. Alerta si la cantidad es inusualmente alta
        if tipo in {"ENTRADA", "AJUSTE_POS"} and qty > max(current_stock * 3, 500):
            resp = QMessageBox.question(
                self,
                "Cantidad inusual",
                "Estás sumando "
                + format_qty_value(qty, unit)
                + " al producto "
                + nombre
                + ".\nStock actual: "
                + format_stock_value(current_stock, unit)
                + "\nStock resultante: "
                + format_stock_value(new_stock, unit)
                + "\n\n¿La cantidad es correcta?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                self.qty.setFocus()
                return

        # 8. Confirmacion obligatoria para ajustes destructivos
        if tipo in {"MERMA", "SALIDA", "AJUSTE_NEG"}:
            detalle = (
                "Tipo:             "
                + tipo_label
                + "\n"
                + "Producto:         "
                + nombre
                + "\n"
                + "Stock actual:     "
                + format_stock_value(current_stock, unit)
                + "\n"
                + "Cantidad restada: "
                + format_qty_value(qty, unit)
                + "\n"
                + "Stock resultante: "
                + format_stock_value(new_stock, unit)
            )
            if not confirm_action(
                self,
                "aplicar este ajuste de inventario",
                detalle,
            ):
                return

        # La existencia pudo cambiar mientras se confirmaba el ajuste.
        fecha = get_cdmx_now_naive()
        try:
            with sql_cursor(commit=True) as cur:
                cur.execute(
                    "UPDATE dbo.producto SET stock=stock+?, actualizado_en=? "
                    "WHERE id_producto=? AND stock=? AND id_estatus=1 AND eliminado=0;",
                    (signed_qty, fecha, int(pid), current_stock),
                )
                if cur.rowcount != 1:
                    raise ValueError(
                        "El producto cambió. Actualiza las existencias y vuelve a intentarlo."
                    )
                cur.execute(
                    "INSERT dbo.inventario_ajuste"
                    "(fecha, id_producto, id_empleado, tipo, cantidad, nota, creado_por) "
                    "OUTPUT INSERTED.id_ajuste VALUES(?, ?, ?, ?, ?, ?, ?);",
                    (
                        fecha,
                        int(pid),
                        self.id_empleado,
                        tipo,
                        signed_qty,
                        nota_db,
                        self.id_empleado,
                    ),
                )
                id_ajuste = cur.fetchval()
                cur.execute(
                    "INSERT dbo.movimiento_inventario"
                    "(fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, id_empleado, nota)"
                    " VALUES(?, ?, 'A', ?, 'AJUSTE', ?, ?, ?);",
                    (fecha, int(pid), qty, id_ajuste, self.id_empleado, nota_db),
                )
        except Exception as e:
            logger.exception("Error al aplicar ajuste de inventario")
            msg = friendly_db_error_message(e)
            show_error(self, "Error al guardar", msg or str(e))
            return

        # 10. Retroalimentacion al usuario
        signo = "+" if signed_qty >= 0 else ""
        QMessageBox.information(
            self,
            "Ajuste aplicado",
            "Producto:       "
            + nombre
            + "\n"
            + "Tipo:           "
            + tipo_label
            + "\n"
            + "Stock anterior: "
            + format_stock_value(current_stock, unit)
            + "\n"
            + "Cantidad:       "
            + signo
            + format_qty_value(abs(signed_qty), unit)
            + "\n"
            + "Stock nuevo:    "
            + format_stock_value(new_stock, unit),
        )
        self.txt_nota.clear()
        self._sync_product_info()
        self.refresh()
        if self.status:
            self.status.info(
                "Ajuste aplicado: "
                + nombre
                + "  "
                + format_stock_value(current_stock, unit)
                + " -> "
                + format_stock_value(new_stock, unit)
            )

    def refresh(self):
        """Recarga la información visible de `InventoryAdjustmentView`."""
        if not self._loaded:
            self._load_products()
            self._loaded = True
        else:
            self._load_products()
        fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
        fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
        cols, rows = fetchall(
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY ia.fecha DESC, ia.id_ajuste DESC) AS folio,
                   ia.id_ajuste, ia.fecha, p.nombre AS producto, p.unidad_medida, ia.tipo, ia.cantidad, ia.nota, ISNULL(e.nombre,'Sistema') AS empleado
            FROM dbo.inventario_ajuste ia
            LEFT JOIN dbo.producto p ON p.id_producto = ia.id_producto
            LEFT JOIN dbo.empleado e ON e.id_empleado = ia.id_empleado
            WHERE ia.fecha >= CAST(? AS date) AND ia.fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY ia.fecha DESC, ia.id_ajuste DESC;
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
            self.status.info("Ajustes de inventario actualizados.")

    def export_excel(self):
        """Exporta la información actual de `InventoryAdjustmentView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "ajustes_inventario", [("Ajustes", headers, rows, False)])
