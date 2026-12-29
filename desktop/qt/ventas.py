from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend import sql_comun
from backend import operaciones
from backend.db import (
    fetchone,
    sql_cursor,
)
from backend.formatos import (
    format_compact_numeric,
    format_display_value,
    format_qty_value,
    is_granel_product,
    is_granel_unit,
    safe_float,
    safe_int,
    ui_price_to_db,
)
from backend.productos import categoria_general, insertar_producto
from backend.promociones import mejor_promocion
from desktop.qt.catalogos.comun import opciones
from desktop.qt.carrito import VistaCarrito
from desktop.qt.componentes import (
    SearchableComboBox,
    StatusBarLite,
    _clear_spinbox_display,
    _set_blank_numeric_input,
    build_submenu_header,
    enhance_table_visuals,
    selected_row_id,
)
from desktop.qt.dialogos import (
    autorizar,
    confirm_action,
    friendly_db_error_message,
    show_error,
    show_warn,
)
from desktop.qt.estilos import (
    DANGER,
    DARK_ACCENT,
    PAGE_TITLE_STYLE,
    SECTION_TITLE_STYLE,
)
from desktop.qt.impresion import open_sale_ticket_dialog, print_sale_ticket_direct

logger = logging.getLogger(__name__)


class SalesView(VistaCarrito):
    """Vista principal de ventas con buscador, carrito, métodos de pago y generación de ticket."""

    def __init__(
        self,
        parent=None,
        status: StatusBarLite | None = None,
        id_empleado: int | None = None,
        cashier_name: str = "",
        defer_load: bool = False,
    ):
        super().__init__(parent)
        self.status = status
        self.id_empleado = id_empleado
        self.ver_historial = True
        self.nombre_cajero = cashier_name or "Cajero"
        self.cart: dict[int, dict[str, Any]] = {}
        self._loaded = False

        root = QVBoxLayout()
        title = QLabel("💰 Ventas")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        split = QSplitter(Qt.Vertical)

        split.addWidget(self._crear_historial())

        create_wrap = QWidget()
        create_l = QVBoxLayout()

        section_row = QHBoxLayout()
        self.lbl_new_sale = QLabel("Nueva venta")
        self.lbl_new_sale.setStyleSheet(SECTION_TITLE_STYLE)
        section_row.addWidget(self.lbl_new_sale)
        section_row.addStretch()
        create_l.addLayout(section_row)

        top = QHBoxLayout()
        top.addWidget(QLabel("Cliente:"))
        self.cmb_cliente = SearchableComboBox()
        top.addWidget(self.cmb_cliente, 2)

        top.addWidget(QLabel("Método de pago:"))
        self.cmb_pago = SearchableComboBox()
        self.cmb_pago.addItem("Efectivo", "EFECTIVO")
        self.cmb_pago.addItem("Tarjeta", "TARJETA")
        self.cmb_pago.addItem("Transferencia", "TRANSFERENCIA")
        self.cmb_pago.addItem("Otro", "OTRO")
        self.cmb_pago.currentIndexChanged.connect(self._toggle_pago_widgets)
        self.cmb_pago.setFixedWidth(120)
        top.addWidget(self.cmb_pago, 0)

        top.addWidget(QLabel("Buscar producto:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / código de barras / marca")
        self._configurar_lector()
        top.addWidget(self.search, 3)

        self.lbl_qty_mode = QLabel("Cantidad:")
        self.lbl_qty_mode.setFixedWidth(62)
        top.addWidget(self.lbl_qty_mode)

        self.qty_stack = QStackedWidget()
        self.qty_stack.setMinimumWidth(0)
        self.qty_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.qty = QSpinBox()
        self.qty.setRange(1, 10000)
        self.qty.setSingleStep(1)
        self.qty.setValue(1)
        self.qty.setFixedWidth(110)
        self.qty_stack.addWidget(self.qty)

        grams_wrap = QWidget()
        grams_row = QHBoxLayout(grams_wrap)
        grams_row.setContentsMargins(0, 0, 0, 0)
        grams_row.setSpacing(6)

        self.grams = QSpinBox()
        self.grams.setRange(1, 50000)
        self.grams.setSingleStep(50)
        self.grams.setValue(250)
        self.grams.setSuffix(" g")
        self.grams.setFixedWidth(110)
        self.grams.valueChanged.connect(self._sync_grams_to_qty)
        grams_row.addWidget(self.grams)

        self.lbl_disponible = QLabel("")
        self.lbl_disponible.setMinimumWidth(110)
        self.lbl_disponible.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        grams_row.addWidget(self.lbl_disponible)

        self.btn_250g = QPushButton("250 g")
        self.btn_500g = QPushButton("500 g")
        self.btn_1000g = QPushButton("1 kg")
        for _btn, _grams in ((self.btn_250g, 250), (self.btn_500g, 500), (self.btn_1000g, 1000)):
            _btn.setFixedWidth(60)
            _btn.clicked.connect(lambda _, g=_grams: self._set_sales_grams(g))
            grams_row.addWidget(_btn)

        self.qty_stack.addWidget(grams_wrap)
        self.qty_stack.setCurrentIndex(0)
        top.addWidget(self.qty_stack)

        self.lbl_price = QLabel("Precio fijo:")
        self.lbl_price.setFixedWidth(150)
        top.addWidget(self.lbl_price)
        self.price = QDoubleSpinBox()
        self.price.setRange(0.0, 1e12)
        self.price.setDecimals(2)
        self.price.setSpecialValueText("")
        self.price.setValue(0.0)
        self.price.setReadOnly(True)
        self.price.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.price.setToolTip("Se toma automáticamente del producto seleccionado")
        self.price.setFixedWidth(110)
        top.addWidget(self.price, 0)
        _clear_spinbox_display(self.price)

        self.btn_add = QPushButton("➕ Agregar")
        self.btn_add.setObjectName("mainButton")
        self.btn_add.clicked.connect(self._add_selected)
        top.addWidget(self.btn_add)
        create_l.addLayout(top)

        inner = QSplitter(Qt.Horizontal)

        self.tbl_catalog = QTableWidget()
        enhance_table_visuals(self.tbl_catalog)
        self.tbl_catalog.setAlternatingRowColors(True)
        self.tbl_catalog.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_catalog.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_catalog.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_catalog.verticalHeader().setVisible(False)
        self.tbl_catalog.itemSelectionChanged.connect(self._sync_price_from_selected)
        inner.addWidget(self.tbl_catalog)

        cart_side = QWidget()
        cart_l = QVBoxLayout()
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Carrito"))
        r2.addStretch()
        self.btn_remove = QPushButton("🗑 Quitar")
        self.btn_remove.clicked.connect(self._remove_cart)
        r2.addWidget(self.btn_remove)
        self.btn_clear = QPushButton("🗑 Vaciar todo")
        self.btn_clear.clicked.connect(self._clear_cart)
        r2.addWidget(self.btn_clear)
        cart_l.addLayout(r2)

        self.tbl_cart = QTableWidget()
        enhance_table_visuals(self.tbl_cart)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_cart.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_cart.verticalHeader().setVisible(False)
        self.tbl_cart.cellDoubleClicked.connect(self._edit_cart_qty)
        cart_l.addWidget(self.tbl_cart)

        tot = QHBoxLayout()
        tot.addStretch()
        self.lbl_total = QLabel("Total: $0.00")
        self.lbl_total.setStyleSheet("font-size:16px; font-weight:bold;")
        tot.addWidget(self.lbl_total)
        cart_l.addLayout(tot)

        # ── Pago recibido (solo visible en efectivo) ──
        self.pago_row = QHBoxLayout()
        self.pago_row.addStretch()
        self.lbl_pago_label = QLabel("Pago recibido: $")
        self.lbl_pago_label.setFixedWidth(110)
        self.pago_row.addWidget(self.lbl_pago_label)
        self.spin_pago = QLineEdit()
        self.spin_pago.setFixedWidth(120)
        self.spin_pago.setPlaceholderText("Pagó con")
        self.spin_pago.setToolTip("Escribe cuánto entrega el cliente")
        self.spin_pago.clear()
        self.spin_pago.textChanged.connect(self._update_cambio)
        self.pago_row.addWidget(self.spin_pago)
        cart_l.addLayout(self.pago_row)

        # ── Cambio ──
        self.cambio_row = QHBoxLayout()
        self.cambio_row.addStretch()
        self.lbl_cambio = QLabel("Cambio: $0.00")
        self.lbl_cambio.setFixedWidth(190)
        self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DARK_ACCENT};")
        self.cambio_row.addWidget(self.lbl_cambio)
        cart_l.addLayout(self.cambio_row)

        btm = QHBoxLayout()
        btm.addStretch()
        self.btn_save = QPushButton("Guardar venta")
        self.btn_save.setObjectName("mainButton")
        self.btn_save.clicked.connect(self._save_sale)
        self.spin_pago.returnPressed.connect(self.btn_save.click)
        btm.addWidget(self.btn_save)
        cart_l.addLayout(btm)

        cart_side.setLayout(cart_l)
        inner.addWidget(cart_side)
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
        self._render_cart()
        # Estado inicial: mostrar pago/cambio solo si es efectivo
        self._toggle_pago_widgets()
        if not defer_load:
            self._ensure_loaded()

    def _ensure_loaded(self):
        if self._loaded:
            return
        self._load_clients()
        self._load_catalog()
        self.refresh_history()
        self._loaded = True

    @staticmethod
    def _importe(it):
        return float(
            operaciones.total_linea(
                int(it["cantidad"]),
                it.get("unidad_medida"),
                Decimal(str(it["precio"])),
                Decimal(str(it.get("descuento_aplicado") or 0)),
            )
        )

    def _current_total(self) -> float:
        total = 0.0
        for it in self.cart.values():
            total += self._importe(it)
        return total

    def _get_active_promo_for_product(self, id_producto, cantidad, precio_ui, unidad):
        try:
            with sql_cursor() as cur:
                return mejor_promocion(cur, id_producto, cantidad, Decimal(str(precio_ui)), unidad)
        except Exception:
            logger.exception("No se pudieron consultar promociones activas")
            return None

    def _decorate_cart_item_with_promo(self, item: dict[str, Any]) -> dict[str, Any]:
        pid = safe_int(item.get("id_producto"))
        cantidad = safe_int(item.get("cantidad"))
        unidad = item.get("unidad_medida")
        precio = safe_float(item.get("precio"))
        promo = self._get_active_promo_for_product(pid, cantidad, precio, unidad)
        if promo:
            item["id_promocion"] = promo.get("id_promocion")
            item["descuento_aplicado"] = safe_float(promo.get("descuento_aplicado"), 0.0)
            item["promo_nombre"] = promo.get("promo_nombre") or "Promoción"
            item["promo_tipo"] = promo.get("tipo")
            item["promo_valor"] = promo.get("valor")
        else:
            item["id_promocion"] = None
            item["descuento_aplicado"] = 0.0
            item["promo_nombre"] = ""
            item["promo_tipo"] = None
            item["promo_valor"] = 0.0
        return item

    def _toggle_pago_widgets(self):
        """Mantiene estable la fila de pago al alternar entre efectivo y otros métodos."""
        if not all(
            hasattr(self, attr)
            for attr in ("cmb_pago", "lbl_pago_label", "spin_pago", "lbl_cambio")
        ):
            return
        efectivo = self.cmb_pago.currentData() == "EFECTIVO"
        self.lbl_pago_label.setVisible(efectivo)
        self.spin_pago.setVisible(efectivo)
        self.lbl_cambio.setVisible(efectivo)
        if efectivo:
            self._update_cambio()
        else:
            self.spin_pago.blockSignals(True)
            self.spin_pago.clear()
            self.spin_pago.blockSignals(False)
            self.lbl_cambio.setText("Cambio: —")

    def _update_cambio(self):
        """Recalcula y muestra el cambio al cliente en tiempo real."""
        # Solo actúa si el método de pago es efectivo
        if self.cmb_pago.currentData() != "EFECTIVO":
            return
        total = self._current_total()
        pago = safe_float(self.spin_pago.text())
        cambio = pago - total
        if cambio < 0:
            self.lbl_cambio.setText(f"Cambio: —  (faltan ${abs(cambio):.2f})")
            self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DANGER};")
        else:
            self.lbl_cambio.setText(f"Cambio: ${cambio:.2f}")
            self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DARK_ACCENT};")

    def refresh_all(self):
        self._ensure_loaded()
        self._load_clients()
        self._load_catalog()
        self.refresh_history()
        if self.status:
            self.status.info("Ventas actualizado.")
        QTimer.singleShot(0, self._focus_scanner_input)

    def _reset_capture_after_save(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._catalog_filtered = list(self._catalog_all)
        self._render_catalog()
        self.tbl_catalog.clearSelection()
        self.qty.setValue(1)
        self.grams.setValue(250)
        _set_blank_numeric_input(self.price)
        self.lbl_price.setText("Precio fijo:")
        self.spin_pago.clear()
        self._set_sales_qty_mode(None)
        self._update_cambio()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _load_clients(self):
        self.cmb_cliente.clear()
        for indice, (nombre, clave) in enumerate(opciones(sql_comun.CLIENTES, obligatorio=True)):
            self.cmb_cliente.addItem(nombre, clave)
            if nombre.strip().lower() in ("público general", "publico general"):
                self.cmb_cliente.setCurrentIndex(indice)

    def _quick_category_items(self) -> list[tuple[str, Any]]:
        items = opciones(sql_comun.CATEGORIAS)
        if not items:
            try:
                fila = categoria_general()
                if fila:
                    items.append((str(fila[1]), int(fila[0])))
            except Exception:
                logger.exception("No se pudo crear/cargar categoría General")
        return items

    def _open_quick_product_dialog(self, barcode: str):
        """Alta rápida desde ventas con el código escaneado ya capturado."""
        if not autorizar(self, self.id_empleado, "puede_crear_ventas", precio_libre=True):
            return
        existing = fetchone(
            sql_comun.NOMBRE_POR_CODIGO,
            (barcode,),
        )
        if existing:
            show_warn(
                self,
                "Código ya registrado",
                f"El código pertenece a un producto no disponible: {existing[0]}",
            )
            return

        categories = self._quick_category_items()
        if not categories:
            show_warn(
                self,
                "Categoría faltante",
                "No hay categorías disponibles para guardar el producto.",
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Alta rápida de producto")
        dlg.resize(420, 360)
        layout = QVBoxLayout(dlg)
        info = QLabel(f"Código no encontrado:\n{barcode}")
        info.setStyleSheet("font-weight:bold;")
        layout.addWidget(info)

        form = QFormLayout()
        txt_nombre = QLineEdit()
        txt_nombre.setPlaceholderText("Nombre del producto")
        txt_codigo = QLineEdit(barcode)
        txt_codigo.setReadOnly(True)
        txt_marca = QLineEdit()
        cmb_categoria = SearchableComboBox()
        for label, value in categories:
            cmb_categoria.addItem(label, value)
        cmb_unidad = SearchableComboBox()
        cmb_unidad.addItem("pieza", "pieza")
        cmb_unidad.addItem("granel", "granel")
        precio_venta = QDoubleSpinBox()
        precio_venta.setRange(0, 1e12)
        precio_venta.setDecimals(2)
        precio_venta.setPrefix("$")
        precio_compra = QDoubleSpinBox()
        precio_compra.setRange(0, 1e12)
        precio_compra.setDecimals(2)
        precio_compra.setPrefix("$")
        stock = QSpinBox()
        stock.setRange(0, 1000000)
        stock.setValue(1)

        form.addRow("Nombre:", txt_nombre)
        form.addRow("Código:", txt_codigo)
        form.addRow("Marca:", txt_marca)
        form.addRow("Categoría:", cmb_categoria)
        form.addRow("Unidad:", cmb_unidad)
        form.addRow("Precio venta:", precio_venta)
        form.addRow("Precio compra:", precio_compra)
        form.addRow("Stock inicial:", stock)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Guardar y agregar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        layout.addWidget(buttons)

        def save_quick_product():
            nombre = txt_nombre.text().strip()
            if not nombre:
                show_warn(dlg, "Dato faltante", "Escribe el nombre del producto.")
                txt_nombre.setFocus()
                return
            if precio_venta.value() <= 0:
                show_warn(dlg, "Dato faltante", "Captura el precio de venta.")
                precio_venta.setFocus()
                return
            vals = {
                "nombre": nombre,
                "codigo_barras": barcode,
                "marca": txt_marca.text().strip() or None,
                "id_categoria": cmb_categoria.currentData(),
                "unidad_medida": cmb_unidad.currentData() or "pieza",
                "precio_compra": precio_compra.value(),
                "precio_venta": precio_venta.value(),
                "stock": stock.value(),
            }
            try:
                if not autorizar(self, self.id_empleado, "puede_crear_ventas", precio_libre=True):
                    return
                new_id = insertar_producto(vals)
            except Exception as exc:
                logger.exception("No se pudo guardar producto desde escáner")
                msg = friendly_db_error_message(exc)
                show_error(dlg, "Error al guardar", msg or str(exc))
                return
            dlg.done(int(new_id) if new_id else QDialog.Accepted)

        buttons.accepted.connect(save_quick_product)
        buttons.rejected.connect(dlg.reject)
        txt_nombre.setFocus()

        result = dlg.exec_()
        if result == QDialog.Rejected:
            self.search.setFocus()
            self.search.selectAll()
            return

        new_id = safe_int(result)
        self._load_catalog()
        product = None
        for d in self._catalog_all:
            if (
                safe_int(d.get("id_producto")) == new_id
                or str(d.get("codigo_barras") or "").strip() == barcode
            ):
                product = d
                break
        if product and self._select_catalog_product(product):
            self._add_selected()
        else:
            self.search.setFocus()
            self.search.selectAll()

    def _sync_grams_to_qty(self):
        d = self._selected_catalog()
        if is_granel_product(d):
            self.qty.blockSignals(True)
            self.qty.setValue(max(1, int(self.grams.value())))
            self.qty.blockSignals(False)

    def _set_sales_grams(self, grams: int):
        d = self._selected_catalog()
        value = max(1, int(grams))
        if is_granel_product(d):
            stock = max(0, safe_int((d or {}).get("stock", 0) or 0))
            if stock > 0:
                value = min(value, stock)
        self.grams.setValue(value)

    def _update_sales_available(self, prod: dict[str, Any] | None = None):
        if not hasattr(self, "lbl_disponible"):
            return
        d = prod or self._selected_catalog()
        if is_granel_product(d):
            stock = max(0, safe_int((d or {}).get("stock", 0) or 0))
            self.lbl_disponible.setText(f"Disponible: {format_qty_value(stock, 'granel')}")
        else:
            self.lbl_disponible.setText("")

    def _set_sales_qty_mode(self, prod: dict[str, Any] | None):
        if is_granel_product(prod):
            stock = max(0, safe_int((prod or {}).get("stock", 0) or 0))
            self.lbl_qty_mode.setText("Gramos:")
            self.qty_stack.setCurrentIndex(1)
            self.grams.blockSignals(True)
            self.grams.setRange(1, max(1, stock if stock > 0 else 50000))
            sugerido = 250 if stock >= 250 else max(1, stock)
            self.grams.setValue(sugerido)
            self.grams.blockSignals(False)
            self._sync_grams_to_qty()
            self._update_sales_available(prod)
            return

        self.lbl_qty_mode.setText("Cantidad:")
        self.qty_stack.setCurrentIndex(0)
        self.grams.setRange(1, 50000)
        self.lbl_disponible.setText("")
        # Siempre resetear a 1 al cambiar a modo pieza,
        # para no heredar el número de gramos del producto anterior
        self.qty.blockSignals(True)
        self.qty.setValue(1)
        self.qty.blockSignals(False)

    def _sync_price_from_selected(self):
        d = self._selected_catalog()
        if not d:
            _set_blank_numeric_input(self.price)
            self.lbl_price.setText("Precio fijo:")
            return
        if d.get("precio_venta") is not None:
            try:
                self.price.setValue(float(d["precio_venta"]))
                self.lbl_price.setText(
                    "Precio por kg (fijo):" if is_granel_product(d) else "Precio fijo:"
                )
                self.lbl_price.setToolTip(
                    "Precio por kg" if is_granel_product(d) else "Precio fijo"
                )
                self._set_sales_qty_mode(d)
                self._update_sales_available(d)
            except Exception:
                logger.exception("No se pudo sincronizar precio desde catálogo")

    def _cart_qty_for(self, pid: int) -> int:
        return safe_int(self.cart[pid]["cantidad"]) if pid in self.cart else 0

    def _add_selected(self):
        """Agrega el producto seleccionado al carrito respetando inventario y reglas de captura."""
        d = self._selected_catalog()
        if not d:
            show_warn(
                self,
                "Selecciona un producto",
                "Primero selecciona un producto del catálogo para agregarlo.",
            )
            return
        pid = int(d["id_producto"])
        name = str(d.get("nombre", ""))
        unidad = str(d.get("unidad_medida") or "pieza")
        stock = max(0, safe_int(d.get("stock", 0) or 0))
        qty_add = int(self.grams.value()) if is_granel_product(d) else int(self.qty.value())

        if stock <= 0:
            show_warn(self, "Sin stock", f"El producto '{name}' no tiene stock disponible.")
            return

        already = self._cart_qty_for(pid)
        wanted = already + qty_add
        if wanted > stock:
            disponible = max(stock - already, 0)
            if is_granel_product(d) and disponible > 0:
                self._set_sales_grams(disponible)
            unidad_txt = format_display_value(
                "unidad_medida", "granel" if is_granel_product(d) else unidad
            )
            show_warn(
                self,
                "Cantidad insuficiente en inventario",
                f"No puedes vender más de la existencia disponible.\n\n"
                f"Producto: {name}\n"
                f"Unidad: {unidad_txt}\n"
                f"Disponible: {format_qty_value(stock, unidad)}\n"
                f"Ya en carrito: {format_qty_value(already, unidad)}\n"
                f"Intentas agregar: {format_qty_value(qty_add, unidad)}",
            )
            return
        price = float(self.price.value())
        if pid in self.cart:
            item = self.cart[pid]
            item["cantidad"] = wanted
            item["precio"] = price
        else:
            item = {
                "id_producto": pid,
                "nombre": name,
                "unidad_medida": unidad,
                "cantidad": qty_add,
                "precio": price,
            }
            self.cart[pid] = item
        self._decorate_cart_item_with_promo(item)
        self._render_cart()
        self.search.clear()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _edit_cart_qty(self, row, _column):
        """Permite editar la cantidad de un producto ya capturado dentro del carrito."""
        data = getattr(self.tbl_cart, "_data", [])
        if not (0 <= row < len(data)):
            return
        try:
            pid = int(data[row]["id_producto"])
        except (KeyError, IndexError, TypeError, ValueError):
            return
        item = self.cart.get(pid)
        if not item:
            return
        unidad = str(item.get("unidad_medida") or "pieza")
        actual = safe_int(item.get("cantidad"), 0)
        if is_granel_unit(unidad):
            titulo = "Editar gramos"
            etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')} (gramos):"
            minimo = 1
            maximo = 50000
            paso = 50
        else:
            titulo = "Editar cantidad"
            etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')}:"
            minimo = 0
            maximo = 100000
            paso = 1
        nuevo, ok = QInputDialog.getInt(self, titulo, etiqueta, actual, minimo, maximo, paso)
        if not ok:
            return
        if nuevo <= 0:
            quitar = confirm_action(
                self,
                "quitar el producto del carrito",
                f"Producto: {item.get('nombre', 'producto')}",
            )
            if quitar:
                self.cart.pop(pid, None)
                self._render_cart()
                self._update_cambio()
            return
        item["cantidad"] = nuevo
        self._decorate_cart_item_with_promo(item)
        self._render_cart()
        self._update_cambio()

    def _render_cart(self):
        """Redibuja la tabla del carrito con cantidades, importes y promociones aplicadas."""
        cols = [
            "Producto",
            "Unidad",
            "Cantidad",
            "Precio",
            "Promo",
            "Valor promo",
            "Ahorro",
            "Importe",
        ]
        data = []
        total = 0.0
        for pid, it in self.cart.items():
            unidad = it.get("unidad_medida", "pieza")
            self._decorate_cart_item_with_promo(it)
            descuento = safe_float(it.get("descuento_aplicado", 0.0))
            imp = self._importe(it)
            total += imp

            cantidad_txt = format_qty_value(it["cantidad"], unidad)
            promo_nombre = str(it.get("promo_nombre") or "")
            promo_tipo = str(it.get("promo_tipo") or "").strip().upper()
            promo_valor = safe_float(it.get("promo_valor"), 0.0)
            if promo_nombre:
                if promo_tipo == "PORCENTAJE":
                    valor_promo_txt = f"{format_compact_numeric(promo_valor)}%"
                elif promo_tipo == "FIJO":
                    valor_promo_txt = f"${format_compact_numeric(promo_valor)}"
                else:
                    valor_promo_txt = ""
            else:
                valor_promo_txt = ""

            data.append(
                {
                    "id_producto": pid,
                    "Producto": it["nombre"],
                    "Unidad": "granel" if is_granel_unit(unidad) else unidad,
                    "Cantidad": cantidad_txt,
                    "Precio": format_compact_numeric(it["precio"]),
                    "Promo": promo_nombre,
                    "Valor promo": valor_promo_txt,
                    "Ahorro": format_compact_numeric(descuento),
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
        self._update_cambio()

    def _show_sale_detail_popup(self, *_):
        if not autorizar(self, self.id_empleado, "puede_ver_ventas"):
            return
        id_venta = selected_row_id(self.tbl_hist, "_id_venta_real")
        if id_venta is None:
            show_warn(self, "Selecciona una venta", "Selecciona una fila del historial de ventas.")
            return
        try:
            open_sale_ticket_dialog(
                self, int(id_venta), self.nombre_cajero, title=f"Ticket de venta #{id_venta}"
            )
        except Exception as e:
            logger.exception("No se pudo mostrar detalle de venta")
            show_error(self, "Error ❌", str(e))

    def _save_sale(self):
        """Valida el carrito, prepara el pago, guarda la venta en base de datos y emite el ticket."""
        if not autorizar(self, self.id_empleado, "puede_crear_ventas"):
            return
        if not self.cart:
            show_warn(self, "Carrito vacío", "Agrega productos a la venta.")
            return

        # Validar pago en efectivo suficiente
        metodo = str(self.cmb_pago.currentData())
        if metodo == "EFECTIVO":
            total = self._current_total()
            pago = safe_float(self.spin_pago.text()) or 0.0
            if pago < total - 0.001:
                show_warn(
                    self,
                    "Pago insuficiente 💵",
                    f"El pago recibido (${pago:.2f}) es menor al total (${total:.2f}).\n"
                    f"Faltan: ${total - pago:.2f}",
                )
                return

        for pid, it in self.cart.items():
            row = fetchone(
                "SELECT stock, precio_venta FROM dbo.producto "
                "WHERE id_producto=? AND activo=1 AND id_estatus=1 AND eliminado=0;",
                (int(pid),),
            )
            if not row or Decimal(str(it["precio"])) != row[1]:
                show_warn(
                    self,
                    "Catálogo actualizado",
                    "El producto o su precio ha cambiado. Vuelve a agregarlo al carrito.",
                )
                self._load_catalog()
                return
            stock_db = safe_int(row[0]) if row else 0
            if round(float(it["cantidad"])) > stock_db:
                show_warn(
                    self,
                    "Cantidad insuficiente en inventario",
                    f"No puedes vender más de la existencia disponible.\n\nProducto: {it['nombre']}\nStock: {stock_db}\nIntentas vender: {it['cantidad']}",
                )
                return
        id_cliente = self.cmb_cliente.currentData()
        if id_cliente is None:
            row_cliente = fetchone(
                "SELECT TOP 1 id_cliente FROM dbo.cliente WHERE nombre IN ('Público general','Publico general') AND ISNULL(eliminado,0)=0 ORDER BY id_cliente;"
            )
            id_cliente = int(row_cliente[0]) if row_cliente else None
        if id_cliente is None:
            show_warn(
                self,
                "Cliente faltante",
                "No hay un cliente disponible para registrar la venta. Revisa que exista 'Público general'.",
            )
            return

        metodo = str(self.cmb_pago.currentData())
        detalle = []
        for pid, it in self.cart.items():
            self._decorate_cart_item_with_promo(it)
            detalle.append(
                {
                    "id_producto": int(pid),
                    "cantidad": round(float(it["cantidad"])),
                    "precio": ui_price_to_db(it["precio"], it.get("unidad_medida")),
                    "id_promocion": safe_int(it.get("id_promocion")) or None,
                    "descuento_aplicado": round(safe_float(it.get("descuento_aplicado", 0.0)), 2),
                }
            )
        total = Decimal(str(round(self._current_total(), 2)))
        pago = Decimal(str(safe_float(self.spin_pago.text()))) if metodo == "EFECTIVO" else total
        if pago < total:
            show_warn(
                self, "Pago insuficiente", "Verifica el total después de aplicar promociones."
            )
            return
        cambio_final = pago - total
        try:
            with sql_cursor(commit=True) as cur:
                id_venta = operaciones.guardar_venta(
                    cur,
                    empleado=self.id_empleado,
                    cliente=id_cliente,
                    metodo=metodo,
                    detalle=detalle,
                    pago=pago,
                    cambio=cambio_final,
                )
        except Exception as e:
            logger.exception("Error al guardar venta")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))
            return
        logger.info("Venta creada ID=%s", id_venta)
        self.cart = {}
        self._render_cart()
        self.refresh_all()
        self._reset_capture_after_save()
        if self.status:
            self.status.info(f"Venta creada: ID Venta = {id_venta}")
        if id_venta is not None:
            try:
                printed = print_sale_ticket_direct(self, int(id_venta), self.nombre_cajero)
                if not printed:
                    raise RuntimeError("La impresora de ticket no confirmo la impresion.")
                if metodo == "EFECTIVO":
                    QMessageBox.information(
                        self,
                        "💵 Cambio al cliente",
                        f"Cambio a entregar:\n\n  ${cambio_final:.2f}",
                        QMessageBox.Ok,
                    )
            except Exception as exc:
                logger.exception("No se pudo imprimir ticket de venta")
                show_warn(
                    self,
                    "Ticket no impreso",
                    "La venta se guardo, pero no se pudo mandar el ticket a la impresora termica.\n\n"
                    f"{exc}\n\nSe abrira el ticket para que puedas reintentar la impresion.",
                )
                try:
                    open_sale_ticket_dialog(
                        self,
                        int(id_venta),
                        self.nombre_cajero,
                        title=f"Ticket de venta #{id_venta}",
                    )
                except Exception:
                    logger.exception("No se pudo abrir ticket despues de error de impresion")
