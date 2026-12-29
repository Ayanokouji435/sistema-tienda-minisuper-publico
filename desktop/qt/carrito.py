"""Catálogo, lectura de códigos y selección de partidas de la interfaz Qt."""

from __future__ import annotations

import logging
import time
from typing import Any

from PyQt5.QtCore import QDate, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView, QDateEdit, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from backend import db
from backend.formatos import format_qty_value, format_table_cell_value, is_granel_unit, pretty_cols, safe_int
from backend.historial import fetch_purchase_history, fetch_sales_history
from desktop.qt.componentes import apply_low_stock_alert, enhance_table_visuals, llenar_tabla, selected_row_id
from desktop.qt.dialogos import autorizar, confirm_action, show_error, show_warn
from desktop.qt.exportar import exportar_tabla

logger = logging.getLogger(__name__)


class VistaCarrito(QWidget):
    es_compra = False

    def _crear_historial(self):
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
        actualizar = QPushButton("Actualizar historial" if self.es_compra else "Actualizar")
        actualizar.clicked.connect(self.refresh_history if self.es_compra else self.refresh_all)
        exportar = QPushButton("Exportar a Excel")
        exportar.clicked.connect(self.export_excel)
        if self.es_compra:
            self.btn_refresh_hist, self.btn_export_hist = actualizar, exportar
        else:
            self.btn_refresh, self.btn_export = actualizar, exportar
        rowh.addWidget(actualizar)
        rowh.addWidget(exportar)
        hist_l.addLayout(rowh)

        self.tbl_hist = QTableWidget()
        enhance_table_visuals(self.tbl_hist)
        self.tbl_hist.setAlternatingRowColors(True)
        self.tbl_hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_hist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_hist.verticalHeader().setVisible(False)
        self.tbl_hist.cellDoubleClicked.connect(
            self._show_purchase_detail_popup if self.es_compra else self._show_sale_detail_popup
        )
        hist_l.addWidget(self.tbl_hist)
        hist_wrap.setLayout(hist_l)
        return hist_wrap

    def _configurar_lector(self):
        self.search.textChanged.connect(self._filter_catalog)
        self.search.returnPressed.connect(self._handle_product_lookup)
        self._scanner_timer = QTimer(self)
        self._scanner_timer.setSingleShot(True)
        self._scanner_timer.timeout.connect(self._handle_scanner_auto_lookup)
        self._scanner_last_processed = ("", 0.0)
        self.search.textEdited.connect(self._schedule_scanner_lookup)

    def _focus_scanner_input(self):
        """Deja listo el campo donde escribe el lector USB."""
        try:
            self.search.setFocus()
            self.search.selectAll()
        except RuntimeError:
            pass

    def _schedule_scanner_lookup(self, text: str):
        """Programa la lectura automática del escáner incluso si no envía Enter."""
        value = str(text or "").strip()
        timer = getattr(self, "_scanner_timer", None)
        if timer is None:
            return
        if not value or not self._is_probable_barcode(value):
            timer.stop()
            return
        timer.start(180)

    def _is_probable_barcode(self, text: str) -> bool:
        value = str(text or "").strip()
        compact = "".join(ch for ch in value if ch.isalnum())
        return len(compact) >= 5 and compact.isalnum()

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
        self._procesar_producto(product)

    def _handle_product_lookup(self):
        query = (self.search.text() or "").strip()
        if not query:
            return
        product = self._find_product_by_barcode(query)
        if product:
            self._scanner_last_processed = (query, time.monotonic())
            self._procesar_producto(product)
        elif self._is_probable_barcode(query):
            if self.es_compra:
                show_warn(
                    self, "Producto no encontrado", "No encontré un producto con ese código de barras."
                )
            else:
                self._open_quick_product_dialog(query)
        elif len(self._catalog_filtered) == 1:
            self._procesar_producto(self._catalog_filtered[0])
        elif not self.es_compra:
            show_warn(
                self,
                "Producto no encontrado",
                "No encontré un producto exacto. Escanea el código de barras o selecciona un producto de la lista.",
            )

    def _procesar_producto(self, product):
        # En compras el usuario todavía debe capturar la cantidad y el costo.
        if self._select_catalog_product(product) and not self.es_compra:
            self._add_selected()

    def _consultar_catalogo(self, codigo: str | None = None):
        costos = ", precio_compra, costo_promedio" if self.es_compra and self.ver_costos else ""
        # Compras permite recuperar por código un producto inactivo.
        activo = "" if codigo and self.es_compra else "AND activo=1"
        filtro = "AND LTRIM(RTRIM(ISNULL(codigo_barras,'')))=?" if codigo else ""
        columnas, filas = db.fetchall(
            f"""
            SELECT TOP {1 if codigo else 2000}
                id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock, activo{costos}
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 {activo} {filtro}
            ORDER BY id_producto DESC;
            """,
            (codigo,) if codigo else (),
        )
        return db.filas_como_dict(columnas, filas)

    def _load_catalog(self):
        self._catalog_all = self._consultar_catalogo()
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

    def _render_catalog(self):
        cols = ["id_producto", "nombre", "unidad_medida", "codigo_barras", "marca"]
        if self.es_compra and self.ver_costos:
            cols.append("precio_compra")
        cols.extend(["precio_venta", "stock"])
        if self.es_compra:
            cols.append("activo")

        tabla = self.tbl_catalog
        tabla._data = self._catalog_filtered
        tabla.setColumnCount(len(cols))
        tabla.setHorizontalHeaderLabels(pretty_cols(cols))
        tabla.setRowCount(len(self._catalog_filtered))
        for r, producto in enumerate(self._catalog_filtered):
            unidad = producto.get("unidad_medida")
            if is_granel_unit(unidad):
                unidad = "granel"
            for c, col in enumerate(cols):
                valor = producto.get(col)
                if col == "nombre":
                    texto = f"{valor} ({unidad or 'pieza'})"
                elif col == "unidad_medida":
                    texto = unidad
                elif col == "stock":
                    texto = format_qty_value(valor, unidad)
                else:
                    texto = format_table_cell_value(col, valor, producto)
                tabla.setItem(r, c, QTableWidgetItem("" if texto is None else str(texto)))
            apply_low_stock_alert(tabla, cols, r, [producto.get(col) for col in cols])
        tabla.resizeColumnsToContents()
        tabla.horizontalHeader().setStretchLastSection(True)

    def refresh_history(self):
        if not self.es_compra:
            if not self.ver_historial:
                return
            if not autorizar(self, self.id_empleado, "puede_ver_ventas"):
                self.tbl_hist.setRowCount(0)
                self.tbl_hist._data = []
                return
        try:
            consulta = fetch_purchase_history if self.es_compra else fetch_sales_history
            cols, rows = consulta(
                self.date_from.date().toString("yyyy-MM-dd"),
                self.date_to.date().toString("yyyy-MM-dd"),
            )
            self.tbl_hist._data = db.filas_como_dict(cols, rows)
            llenar_tabla(self.tbl_hist, cols, rows)
        except Exception as exc:
            logger.exception("Error al cargar historial de %s", "compras" if self.es_compra else "ventas")
            show_error(self, "Error ❌", str(exc))

    def export_excel(self):
        permiso = "puede_crear_compras" if self.es_compra else "puede_ver_ventas"
        if not autorizar(self, self.id_empleado, permiso) or not autorizar(
            self, self.id_empleado, "puede_exportar_reportes"
        ):
            return
        tipo = "compras" if self.es_compra else "ventas"
        exportar_tabla(self, self.tbl_hist, tipo, f"Historial {tipo}", totales=True)

    def _find_product_by_barcode(self, barcode: str) -> dict[str, Any] | None:
        code = str(barcode or "").strip()
        if not code:
            return None
        for d in self._catalog_all:
            if str(d.get("codigo_barras") or "").strip() == code:
                return d
        try:
            productos = self._consultar_catalogo(code)
            return productos[0] if productos else None
        except Exception:
            logger.exception("No se pudo buscar el producto por código de barras")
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
        if self.es_compra:
            self._sync_cost_from_selected()
            self._focus_purchase_quantity()
        else:
            self._sync_price_from_selected()
        return True

    def _selected_catalog(self):
        sel = self.tbl_catalog.selectionModel().selectedRows()
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.tbl_catalog, "_data", [])
        return data[idx] if 0 <= idx < len(data) else None

    def _selected_cart_pid(self):
        return selected_row_id(self.tbl_cart, "id_producto")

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
