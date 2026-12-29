from __future__ import annotations

import logging
import os
import time
from decimal import Decimal
from typing import Any

from PyQt5.QtCore import QDate, Qt, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QDateEdit,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend import operaciones
from backend.db import fetchall, sql_cursor
from backend.formatos import (
    format_compact_numeric,
    format_qty_value,
    format_stock_value,
    format_table_cell_value,
    is_granel_product,
    is_granel_unit,
    pretty_cols,
    safe_int,
    ui_price_to_db,
)
from backend.historial import fetch_purchase_detail, fetch_purchase_history
from desktop.qt.componentes import (
    SearchableComboBox,
    StatusBarLite,
    _clear_spinbox_display,
    _set_blank_numeric_input,
    apply_low_stock_alert,
    build_submenu_header,
    enhance_table_visuals,
    selected_row_id,
    show_detail_popup,
)
from desktop.qt.dialogos import (
    autorizar,
    confirm_action,
    friendly_db_error_message,
    show_error,
    show_warn,
)
from desktop.qt.estilos import PAGE_TITLE_STYLE, SECTION_TITLE_STYLE
from desktop.qt.exportar import export_tables_to_excel, table_widget_to_rows

logger = logging.getLogger(__name__)


class PurchaseCreateView(QWidget):
    """Vista para registrar compras, manejar carrito de captura y consultar historial."""

    def __init__(
        self,
        parent=None,
        status: StatusBarLite | None = None,
        id_empleado: int | None = None,
        defer_load: bool = False,
    ):
        super().__init__(parent)
        self.status = status
        self.id_empleado = id_empleado
        self.ver_costos = False
        self.cart: dict[int, dict[str, Any]] = {}
        self._loaded = False

        root = QVBoxLayout()
        title = QLabel("🛒 Compras")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        split = QSplitter(Qt.Vertical)

        hist_wrap = QWidget()
        hist_l = QVBoxLayout()
        rowh = QHBoxLayout()
        rowh.addWidget(QLabel("Historial"))
        rowh.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd/MM/yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        rowh.addWidget(self.date_from)
        rowh.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd/MM/yyyy")
        self.date_to.setDate(QDate.currentDate())
        rowh.addWidget(self.date_to)
        rowh.addStretch()
        self.btn_refresh_hist = QPushButton("Actualizar historial")
        self.btn_refresh_hist.clicked.connect(self.refresh_history)
        rowh.addWidget(self.btn_refresh_hist)
        self.btn_export_hist = QPushButton("Exportar a Excel")
        self.btn_export_hist.clicked.connect(self.export_excel)
        rowh.addWidget(self.btn_export_hist)
        hist_l.addLayout(rowh)

        self.tbl_hist = QTableWidget()
        enhance_table_visuals(self.tbl_hist)
        self.tbl_hist.setAlternatingRowColors(True)
        self.tbl_hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_hist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_hist.verticalHeader().setVisible(False)
        self.tbl_hist.cellDoubleClicked.connect(self._show_purchase_detail_popup)
        hist_l.addWidget(self.tbl_hist)
        hist_wrap.setLayout(hist_l)
        split.addWidget(hist_wrap)

        create_wrap = QWidget()
        create_l = QVBoxLayout()

        title_row = QHBoxLayout()
        self.lbl_new_purchase = QLabel("Nueva compra")
        self.lbl_new_purchase.setStyleSheet(SECTION_TITLE_STYLE)
        title_row.addWidget(self.lbl_new_purchase)
        title_row.addStretch()
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        title_row.addWidget(self.btn_refresh)
        create_l.addLayout(title_row)

        top = QHBoxLayout()
        top.addWidget(QLabel("Proveedor:"))
        self.cmb_prov = SearchableComboBox()
        top.addWidget(self.cmb_prov, 2)

        top.addWidget(QLabel("N° Factura proveedor:"))
        self.txt_factura = QLineEdit()
        self.txt_factura.setPlaceholderText("Ej. FAC-2024-001 o C:\\ruta\\factura.pdf (opcional)")
        self.txt_factura.setMinimumWidth(120)
        top.addWidget(self.txt_factura, 2)
        self.btn_attach_pdf = QPushButton("📄 Adjuntar PDF")
        self.btn_attach_pdf.setToolTip(
            "Selecciona un archivo PDF y copia su ruta absoluta en el campo de factura."
        )

        def _attach_invoice_pdf():
            current_value = self.txt_factura.text().strip()
            if current_value.lower().endswith(".pdf"):
                start_dir = os.path.dirname(current_value) or os.path.expanduser("~")
            elif os.path.isdir(current_value):
                start_dir = current_value
            else:
                start_dir = os.path.expanduser("~")
            pdf_path, _ = QFileDialog.getOpenFileName(
                self,
                "Seleccionar factura PDF",
                start_dir,
                "Archivos PDF (*.pdf)",
            )
            if pdf_path:
                self.txt_factura.setText(os.path.abspath(pdf_path))

        self.btn_attach_pdf.clicked.connect(_attach_invoice_pdf)
        top.addWidget(self.btn_attach_pdf)

        top.addWidget(QLabel("Buscar producto:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / código de barras / marca")
        self.search.setMinimumWidth(140)
        self.search.textChanged.connect(self._filter_catalog)
        self.search.returnPressed.connect(self._handle_product_lookup)
        self._scanner_timer = QTimer(self)
        self._scanner_timer.setSingleShot(True)
        self._scanner_timer.timeout.connect(self._handle_scanner_auto_lookup)
        self._scanner_last_processed = ("", 0.0)
        self.search.textEdited.connect(self._schedule_scanner_lookup)
        top.addWidget(self.search, 3)

        top.addWidget(QLabel("Tipo unidad:"))
        self.cmb_tipo_unidad = SearchableComboBox()
        for _u in [
            "pieza",
            "caja",
            "bulto",
            "costal",
            "paquete",
            "docena",
            "cartón",
            "kilogramo",
            "litro",
            "otro",
        ]:
            self.cmb_tipo_unidad.addItem(_u, _u)
        top.addWidget(self.cmb_tipo_unidad)

        top.addWidget(QLabel("Cantidad:"))
        self.qty_int = QSpinBox()
        self.qty_int.setRange(0, 10000)
        self.qty_int.setSpecialValueText("")
        self.qty_int.setValue(0)
        top.addWidget(self.qty_int)
        _clear_spinbox_display(self.qty_int, "Cantidad")

        self.lbl_grams = QLabel("Gramos:")
        self.lbl_grams.setFixedWidth(62)
        self.lbl_grams.setStyleSheet("color: transparent; background: transparent;")
        top.addWidget(self.lbl_grams)

        self.grams = QSpinBox()
        self.grams.setRange(0, 50000)
        self.grams.setSingleStep(50)
        self.grams.setSpecialValueText("")
        self.grams.setValue(0)
        self.grams.setSuffix(" g")
        self.grams.hide()
        top.addWidget(self.grams)
        _clear_spinbox_display(self.grams, "Gramos")

        self.btn_250g = QPushButton("250 g")
        self.btn_500g = QPushButton("500 g")
        self.btn_1000g = QPushButton("1 kg")
        for _btn, _grams in ((self.btn_250g, 250), (self.btn_500g, 500), (self.btn_1000g, 1000)):
            _btn.hide()
            _btn.clicked.connect(lambda _, g=_grams: self.grams.setValue(g))
            top.addWidget(_btn)

        self.lbl_cost = QLabel("Costo unitario (fijo):")
        top.addWidget(self.lbl_cost)
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0.0, 1e12)
        self.cost.setDecimals(2)
        self.cost.setSpecialValueText("")
        self.cost.setValue(0.0)
        self.cost.setReadOnly(True)
        self.cost.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.cost.setToolTip("Se toma automáticamente del producto seleccionado")
        top.addWidget(self.cost)
        _clear_spinbox_display(self.cost, "Costo unitario")

        self.btn_add = QPushButton("➕ Agregar")
        self.btn_add.setObjectName("mainButton")
        self.btn_add.setFixedWidth(120)
        self.btn_add.clicked.connect(self._add_selected)
        top.addWidget(self.btn_add, 0)
        create_l.addLayout(top)

        inner = QSplitter(Qt.Horizontal)
        self.tbl_catalog = QTableWidget()
        enhance_table_visuals(self.tbl_catalog)
        self.tbl_catalog.setAlternatingRowColors(True)
        self.tbl_catalog.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_catalog.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_catalog.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_catalog.verticalHeader().setVisible(False)
        self.tbl_catalog.itemSelectionChanged.connect(self._sync_cost_from_selected)
        self.tbl_catalog.cellClicked.connect(lambda *_: self._sync_cost_from_selected())
        self.tbl_catalog.itemClicked.connect(lambda *_: self._sync_cost_from_selected())
        inner.addWidget(self.tbl_catalog)

        cart_wrap = QWidget()
        cart_layout = QVBoxLayout()
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Carrito"))
        row2.addStretch()
        self.btn_remove = QPushButton("🗑 Quitar")
        self.btn_remove.clicked.connect(self._remove_cart)
        row2.addWidget(self.btn_remove)
        cart_layout.addLayout(row2)

        self.tbl_cart = QTableWidget()
        enhance_table_visuals(self.tbl_cart)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_cart.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_cart.verticalHeader().setVisible(False)
        cart_layout.addWidget(self.tbl_cart)

        totals = QHBoxLayout()
        totals.addStretch()
        self.lbl_total = QLabel("Total: $0.00")
        self.lbl_total.setStyleSheet("font-size:16px; font-weight:bold;")
        totals.addWidget(self.lbl_total)
        cart_layout.addLayout(totals)

        btm = QHBoxLayout()
        btm.addStretch()
        self.btn_save = QPushButton("Guardar compra")
        self.btn_save.setObjectName("mainButton")
        self.btn_save.clicked.connect(self._save_purchase)
        btm.addWidget(self.btn_save)
        cart_layout.addLayout(btm)

        cart_wrap.setLayout(cart_layout)
        inner.addWidget(cart_wrap)
        inner.setStretchFactor(0, 3)
        inner.setStretchFactor(1, 2)
        create_l.addWidget(inner)
        create_wrap.setLayout(create_l)
        split.addWidget(create_wrap)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        root.addWidget(split)
        self.setLayout(root)

        self._catalog_all: list[dict[str, Any]] = []
        self._catalog_filtered: list[dict[str, Any]] = []
        if not defer_load:
            self._ensure_loaded()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _focus_scanner_input(self):
        """Deja listo el campo donde escribe el lector USB."""
        try:
            self.search.setFocus()
            self.search.selectAll()
        except RuntimeError:
            pass
        self._render_cart()

    def _set_qty_mode(self, unidad: str | None):
        granel = is_granel_unit(unidad)
        self.qty_int.setVisible(not granel)
        self.lbl_grams.setVisible(granel)
        self.grams.setVisible(granel)
        self.btn_250g.setVisible(granel)
        self.btn_500g.setVisible(granel)
        self.btn_1000g.setVisible(granel)
        self.lbl_cost.setText("Costo por kg (fijo):" if granel else "Costo unitario (fijo):")
        self.cost.setPrefix("$ ")
        _clear_spinbox_display(self.cost, "Costo por kg" if granel else "Costo unitario")
        # Siempre resetear AMBOS controles de cantidad al cambiar de modo,
        # para no heredar el dígito del modo anterior (granel→pieza o pieza→granel)
        if granel:
            _set_blank_numeric_input(self.grams, "Gramos")
            _set_blank_numeric_input(self.qty_int, "Cantidad")
        else:
            _set_blank_numeric_input(self.qty_int, "Cantidad")
            _set_blank_numeric_input(self.grams, "Gramos")

    def _current_qty_value(self) -> int:
        d = self._selected_catalog()
        if d and is_granel_product(d):
            return int(self.grams.value())
        return int(self.qty_int.value())

    def _reset_capture_after_save(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._catalog_filtered = list(self._catalog_all)
        self._render_catalog()
        self.tbl_catalog.clearSelection()
        _set_blank_numeric_input(self.qty_int, "Cantidad")
        _set_blank_numeric_input(self.grams, "Gramos")
        _set_blank_numeric_input(self.cost, "Costo unitario")
        self._set_qty_mode(None)

    def _ensure_loaded(self):
        if self._loaded:
            return
        self._load_providers()
        self._load_catalog()
        self.refresh_history()
        self._loaded = True

    def refresh(self):
        """Recarga la información visible de `PurchaseCreateView`."""
        self._ensure_loaded()
        self._load_providers()
        self._load_catalog()
        self.refresh_history()
        if self.status:
            self.status.info("Compras actualizado.")

    def refresh_history(self):
        try:
            fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
            fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
            cols, rows = fetch_purchase_history(fecha_ini, fecha_fin)
            self.tbl_hist._data = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
            self.tbl_hist.setColumnCount(len(cols))
            self.tbl_hist.setHorizontalHeaderLabels(pretty_cols(cols))
            self.tbl_hist.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.tbl_hist.setItem(r, c, QTableWidgetItem(shown))
            self.tbl_hist.resizeColumnsToContents()
            self.tbl_hist.horizontalHeader().setStretchLastSection(True)
        except Exception as e:
            logger.exception("Error al cargar historial de compras")
            show_error(self, "Error ❌", str(e))

    def _show_purchase_detail_popup(self, *_):
        id_compra = selected_row_id(self.tbl_hist, "_id_compra_real")
        if id_compra is None:
            show_warn(
                self, "Selecciona una compra", "Selecciona una fila del historial de compras."
            )
            return
        try:
            cols, rows = fetch_purchase_detail(id_compra)
            show_detail_popup(self, f"Detalle de compra #{id_compra}", cols, rows)
        except Exception as e:
            logger.exception("No se pudo mostrar detalle de compra")
            show_error(self, "Error ❌", str(e))

    def _load_providers(self):
        _, rows = fetchall(
            "SELECT id_proveedor, nombre FROM dbo.proveedor WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;"
        )
        cur = self.cmb_prov.currentData()
        self.cmb_prov.clear()
        self.cmb_prov.addItem("— Selecciona proveedor —", None)
        idx_set = 0
        for i, r in enumerate(rows, start=1):
            self.cmb_prov.addItem(str(r[1]), int(r[0]))
            if cur is not None and r[0] is not None and int(r[0]) == int(cur):
                idx_set = i
        if self.cmb_prov.count() > 0:
            self.cmb_prov.setCurrentIndex(idx_set)

    def _load_catalog(self):
        costos = ", precio_compra, costo_promedio" if self.ver_costos else ""
        cols, rows = fetchall(f"""
            SELECT TOP 2000
                id_producto, nombre, unidad_medida, codigo_barras, marca,
                precio_venta, stock, activo{costos}
            FROM dbo.producto
            WHERE activo = 1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY id_producto DESC;
        """)
        self._catalog_all = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
        self._filter_catalog()

    def _filter_catalog(self):
        q = (self.search.text() or "").strip().lower()
        out = []
        for d in self._catalog_all:
            blob = (
                f"{d.get('nombre', '')} {d.get('codigo_barras', '')} {d.get('marca', '')}".lower()
            )
            if q == "" or q in blob:
                out.append(d)
        self._catalog_filtered = out
        self._render_catalog()

    def _find_product_by_barcode(self, barcode: str) -> dict[str, Any] | None:
        code = str(barcode or "").strip()
        if not code:
            return None
        for d in self._catalog_all:
            if str(d.get("codigo_barras") or "").strip() == code:
                return d
        try:
            costos = ", precio_compra, costo_promedio" if self.ver_costos else ""
            cols, rows = fetchall(
                f"""
                SELECT TOP 1
                    id_producto, nombre, unidad_medida, codigo_barras, marca,
                    precio_venta, stock, activo{costos}
                FROM dbo.producto
                WHERE LTRIM(RTRIM(ISNULL(codigo_barras,'')))=?
                  AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                ORDER BY id_producto DESC;
            """,
                (code,),
            )
            if rows:
                return {cols[i]: rows[0][i] for i in range(len(cols))}
        except Exception:
            logger.exception("No se pudo buscar producto por código de barras en compras")
        return None

    def _select_catalog_product(self, product: dict[str, Any]) -> bool:
        pid = safe_int(product.get("id_producto"))
        if not pid:
            return False
        self._catalog_filtered = [
            d for d in self._catalog_all if safe_int(d.get("id_producto")) == pid
        ]
        if not self._catalog_filtered:
            self._catalog_all.insert(0, product)
            self._catalog_filtered = [product]
        self._render_catalog()
        if not self._catalog_filtered:
            return False
        self.tbl_catalog.selectRow(0)
        self.tbl_catalog.setCurrentCell(0, 0)
        self._sync_cost_from_selected()
        self._focus_purchase_quantity()
        return True

    def _is_probable_barcode(self, text: str) -> bool:
        value = str(text or "").strip()
        compact = "".join(ch for ch in value if ch.isalnum())
        return len(compact) >= 5 and compact.isalnum()

    def _schedule_scanner_lookup(self, text: str):
        """Programa selección automática del escáner aunque no envíe Enter."""
        value = str(text or "").strip()
        timer = getattr(self, "_scanner_timer", None)
        if timer is None:
            return
        if not value or not self._is_probable_barcode(value):
            timer.stop()
            return
        timer.start(180)

    def _handle_scanner_auto_lookup(self):
        query = (self.search.text() or "").strip()
        if not query or not self._is_probable_barcode(query):
            return
        now = time.monotonic()
        last_query, last_time = getattr(self, "_scanner_last_processed", ("", 0.0))
        if query == last_query and (now - float(last_time or 0)) < 0.80:
            return
        product = self._find_product_by_barcode(query)
        if not product:
            return
        self._scanner_last_processed = (query, now)
        self._select_catalog_product(product)

    def _handle_product_lookup(self):
        """Selecciona por código de barras desde compras."""
        query = (self.search.text() or "").strip()
        if not query:
            return
        product = self._find_product_by_barcode(query)
        if product:
            self._scanner_last_processed = (query, time.monotonic())
            self._select_catalog_product(product)
            return
        if self._is_probable_barcode(query):
            show_warn(
                self, "Producto no encontrado", "No encontré un producto con ese código de barras."
            )
            return
        if len(self._catalog_filtered) == 1:
            self._select_catalog_product(self._catalog_filtered[0])

    def _focus_purchase_quantity(self):
        """En compras, después del escaneo deja listo el campo de cantidad."""
        try:
            d = self._selected_catalog()
            if d and is_granel_product(d):
                self.grams.setFocus()
                self.grams.selectAll()
            else:
                self.qty_int.setFocus()
                self.qty_int.selectAll()
        except Exception:
            logger.exception("No se pudo enfocar cantidad después del escaneo en compras")

    def _render_catalog(self):
        cols = [
            "id_producto",
            "nombre",
            "unidad_medida",
            "codigo_barras",
            "marca",
            "precio_compra",
            "precio_venta",
            "stock",
            "activo",
        ]
        if not self.ver_costos:
            cols.remove("precio_compra")
        self.tbl_catalog._data = self._catalog_filtered
        self.tbl_catalog.setColumnCount(len(cols))
        self.tbl_catalog.setHorizontalHeaderLabels(pretty_cols(cols))
        self.tbl_catalog.setRowCount(len(self._catalog_filtered))
        for r, d in enumerate(self._catalog_filtered):
            row_values = []
            for c, col in enumerate(cols):
                val = d.get(col)
                if col == "nombre":
                    unidad = d.get("unidad_medida") or "pieza"
                    display = f"{val} ({'granel' if is_granel_unit(unidad) else unidad})"
                elif col == "unidad_medida":
                    display = "granel" if is_granel_unit(d.get("unidad_medida")) else val
                elif col == "stock":
                    display = format_stock_value(val, d.get("unidad_medida"))
                else:
                    display = format_table_cell_value(col, val, d)
                row_values.append(val)
                self.tbl_catalog.setItem(
                    r, c, QTableWidgetItem("" if display is None else str(display))
                )
            apply_low_stock_alert(self.tbl_catalog, cols, r, row_values)
        self.tbl_catalog.resizeColumnsToContents()
        self.tbl_catalog.horizontalHeader().setStretchLastSection(True)

    def _selected_catalog(self):
        sel = self.tbl_catalog.selectionModel().selectedRows()
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.tbl_catalog, "_data", [])
        return data[idx] if 0 <= idx < len(data) else None

    def _sync_cost_from_selected(self):
        d = self._selected_catalog()
        if not d:
            _set_blank_numeric_input(self.cost, "Costo unitario")
            return
        try:
            self._set_qty_mode(d.get("unidad_medida"))
            candidatos = [d.get("precio_compra"), d.get("costo_promedio"), d.get("precio_venta")]
            precio_base = 0.0
            for cand in candidatos:
                try:
                    val = float(cand)
                    if val > 0:
                        precio_base = val
                        break
                except (TypeError, ValueError, OverflowError):
                    continue
            self.cost.blockSignals(True)
            self.cost.setValue(float(precio_base or 0))
            self.cost.blockSignals(False)
        except Exception:
            logger.exception("No se pudo sincronizar costo desde catálogo")

    def _add_selected(self):
        d = self._selected_catalog()
        if not d:
            return

        pid = int(d["id_producto"])
        qty = int(self._current_qty_value())
        cost = float(self.cost.value())

        if qty <= 0:
            show_warn(self, "Cantidad inválida", "Ingresa una cantidad mayor a 0.")
            return

        if cost <= 0:
            show_warn(self, "Costo inválido", "El costo debe ser mayor a 0.")
            return

        if pid in self.cart:
            self.cart[pid]["cantidad"] += qty
            self.cart[pid]["costo"] = cost
            self.cart[pid]["tipo_unidad_compra"] = self.cmb_tipo_unidad.currentData() or "pieza"
        else:
            self.cart[pid] = {
                "id_producto": pid,
                "nombre": d.get("nombre", ""),
                "unidad_medida": str(d.get("unidad_medida") or "pieza"),
                "cantidad": qty,
                "costo": cost,
                "tipo_unidad_compra": self.cmb_tipo_unidad.currentData() or "pieza",
            }
        self._render_cart()

    def _selected_cart_pid(self):
        sel = self.tbl_cart.selectionModel().selectedRows()
        if not sel:
            return None
        r = sel[0].row()
        data = getattr(self.tbl_cart, "_data", [])
        return int(data[r]["id_producto"]) if 0 <= r < len(data) else None

    def _remove_cart(self):
        pid = self._selected_cart_pid()
        if pid is not None:
            self.cart.pop(pid, None)
            self._render_cart()

    def _clear_cart(self):
        if not self.cart:
            return
        if confirm_action(self, "vaciar el carrito", "Se quitarán todos los productos capturados."):
            self.cart = {}
            self._render_cart()

    def _edit_cart_qty(self, row, _column):
        data = getattr(self.tbl_cart, "_data", [])
        if not (0 <= row < len(data)):
            return
        try:
            pid = int(data[row]["id_producto"])
        except Exception:
            logger.exception("No se pudo obtener id_producto de la fila seleccionada")
            return
        item = self.cart.get(pid)
        if not item:
            return
        item.get("unidad_medida", "pieza")
        actual = safe_int(item.get("cantidad"), 1)
        titulo = "Editar cantidad"
        etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')}:"
        nuevo, ok = QInputDialog.getInt(self, titulo, etiqueta, actual, 0, 50000, 1)
        if not ok:
            return
        if nuevo <= 0:
            if confirm_action(
                self,
                "quitar el producto del carrito",
                f"Producto: {item.get('nombre', 'producto')}",
            ):
                self.cart.pop(pid, None)
                self._render_cart()
            return

        # En compras NO se limita por stock — se está comprando para aumentarlo
        item["cantidad"] = int(nuevo)
        self._render_cart()

    def _render_cart(self):
        cols = ["Producto", "Unidad", "Tipo compra", "Cantidad", "Costo", "Importe"]
        data = []
        total = 0.0
        for pid, it in self.cart.items():
            unidad = it.get("unidad_medida", "pieza")
            imp = float(
                operaciones.total_linea(int(it["cantidad"]), unidad, Decimal(str(it["costo"])))
            )
            total += imp
            cantidad_txt = format_qty_value(it["cantidad"], unidad)
            data.append(
                {
                    "id_producto": pid,
                    "Producto": it["nombre"],
                    "Unidad": "granel" if is_granel_unit(unidad) else unidad,
                    "Tipo compra": it.get("tipo_unidad_compra", "pieza"),
                    "Cantidad": cantidad_txt,
                    "Costo": format_compact_numeric(it["costo"]),
                    "Importe": format_compact_numeric(imp),
                }
            )
        self.tbl_cart._data = data
        self.tbl_cart.setColumnCount(len(cols))
        self.tbl_cart.setHorizontalHeaderLabels(cols)
        self.tbl_cart.setRowCount(len(data))
        for r, d in enumerate(data):
            for c, col in enumerate(cols):
                self.tbl_cart.setItem(r, c, QTableWidgetItem(str(d.get(col, ""))))
        self.tbl_cart.resizeColumnsToContents()
        self.tbl_cart.horizontalHeader().setStretchLastSection(True)
        self.lbl_total.setText(f"Total: ${total:.2f}")

    def export_excel(self):
        """Exporta la información actual de `PurchaseCreateView` a un archivo Excel."""
        if not autorizar(self, self.id_empleado, "puede_crear_compras") or not autorizar(
            self, self.id_empleado, "puede_exportar_reportes"
        ):
            return
        headers, rows = table_widget_to_rows(self.tbl_hist)
        export_tables_to_excel(self, "compras", [("Historial compras", headers, rows, True)])

    def _save_purchase(self):
        """Guarda la compra actual y sus partidas, actualizando el inventario."""
        if not autorizar(self, self.id_empleado, "puede_crear_compras"):
            return
        if not self.cart:
            show_warn(self, "Carrito vacío", "Agrega productos a la compra.")
            return

        for it in self.cart.values():
            if float(it["costo"]) <= 0:
                show_warn(
                    self, "Costo inválido", f"El costo debe ser mayor a 0 para: {it['nombre']}"
                )
                return

        id_proveedor = self.cmb_prov.currentData()
        if id_proveedor is None:
            show_warn(self, "Dato faltante", "Selecciona un proveedor para guardar la compra.")
            return

        detalle = []
        for pid, it in self.cart.items():
            tipo_unidad_compra = str(it.get("tipo_unidad_compra") or "pieza").strip() or "pieza"
            detalle.append(
                {
                    "id_producto": int(pid),
                    "cantidad": round(float(it["cantidad"])),
                    "costo": ui_price_to_db(it["costo"], it.get("unidad_medida")),
                    "tipo_unidad_compra": tipo_unidad_compra,
                }
            )
        numero_factura = self.txt_factura.text().strip() or None
        try:
            with sql_cursor(commit=True) as cur:
                id_compra, _ = operaciones.guardar_compra(
                    cur,
                    proveedor=id_proveedor,
                    empleado=self.id_empleado,
                    detalle=detalle,
                    factura=numero_factura,
                )
        except Exception as e:
            logger.exception("Error al guardar compra")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))
            return

        logger.info("Compra creada ID=%s", id_compra)
        self.cart = {}
        self._render_cart()
        self.refresh()
        self.cmb_prov.setCurrentIndex(0)
        self.txt_factura.clear()
        self._reset_capture_after_save()
        if self.status:
            self.status.info(f"Compra creada: ID Compra = {id_compra}")
