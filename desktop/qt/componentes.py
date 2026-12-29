from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from PyQt5.QtCore import QDate, QSize, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.formatos import (
    format_qty_value,
    format_table_cell_value,
    is_granel_unit,
    pretty_cols,
)
from desktop.qt.dialogos import show_warn
from desktop.qt.estilos import DARK_BORDER, DARK_FIELD, DARK_TEXT, PAGE_TITLE_STYLE

logger = logging.getLogger(__name__)

APP_TITLE = "Mini Super Doña Delfi Y Don Martin"

LOGO_FILENAME = "icono.svg"

_LOGO_PIXMAP_CACHE: QPixmap | None = None

_BLENDED_LOGO_CACHE: dict[str, QPixmap] = {}


def resolve_logo_path() -> str | None:
    logo = Path(__file__).resolve().parents[2] / LOGO_FILENAME
    return str(logo) if logo.is_file() else None


def _render_svg_pixmap(path: str, size: int = 1024) -> QPixmap | None:
    """Renderiza un archivo SVG como QPixmap de tamaño fijo usando QSvgRenderer."""
    try:
        renderer = QSvgRenderer(path)
        if not renderer.isValid():
            return None
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        return pix if not pix.isNull() else None
    except Exception:
        logger.exception("No se pudo renderizar SVG: %s", path)
        return None


def _get_logo_pixmap() -> QPixmap | None:
    """Carga el logotipo como QPixmap y lo mantiene en caché para mejorar el rendimiento."""
    global _LOGO_PIXMAP_CACHE
    if _LOGO_PIXMAP_CACHE is not None and not _LOGO_PIXMAP_CACHE.isNull():
        return _LOGO_PIXMAP_CACHE
    logo_path = resolve_logo_path()
    if not logo_path:
        return None
    if logo_path.lower().endswith(".svg"):
        pix = _render_svg_pixmap(logo_path)
    else:
        pix = QPixmap(logo_path)
    if pix is None or pix.isNull():
        return None
    _LOGO_PIXMAP_CACHE = pix
    return _LOGO_PIXMAP_CACHE


def _blend_logo_background(pixmap: QPixmap, tolerance: int = 28) -> QPixmap:
    """Fusiona el fondo del logotipo con el color del tema para que la imagen se vea integrada en la interfaz."""
    if pixmap.isNull():
        return pixmap
    cache_key = f"{pixmap.cacheKey()}::{tolerance}::{DARK_FIELD}"
    cached = _BLENDED_LOGO_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    bg = QColor(DARK_FIELD)
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() == 0:
                continue
            if (
                abs(pixel.red() - bg.red()) <= tolerance
                and abs(pixel.green() - bg.green()) <= tolerance
                and abs(pixel.blue() - bg.blue()) <= tolerance
            ):
                pixel.setAlpha(0)
                image.setPixelColor(x, y, pixel)
    blended = QPixmap.fromImage(image)
    _BLENDED_LOGO_CACHE[cache_key] = blended
    return blended


def build_logo_label(height: int = 160, width: int | None = None, center: bool = True) -> QLabel:
    """Construye un QLabel listo para mostrar el logotipo con tamaño, alineación y estilos consistentes."""
    lbl = QLabel()
    lbl.setObjectName("brandLogo")
    lbl.setStyleSheet("background: transparent; border: none;")
    if center:
        lbl.setAlignment(Qt.AlignCenter)
    pix = _get_logo_pixmap()
    if pix and not pix.isNull():
        pix = _blend_logo_background(pix)
        if width:
            scaled = pix.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            scaled = pix.scaledToHeight(height, Qt.SmoothTransformation)
        lbl.setPixmap(scaled)
        lbl.setMinimumHeight(height)
        return lbl
    lbl.setText("LOGO")
    lbl.setMinimumHeight(height)
    lbl.setStyleSheet(
        f"font-size:14px; font-weight:700; color:{DARK_TEXT}; border:1px dashed {DARK_BORDER}; border-radius:10px; padding:10px;"
    )
    return lbl


def _available_screen_geometry(widget: QWidget | None = None):
    """Obtiene el area visible del monitor disponible para una ventana."""
    app = QApplication.instance()
    screen = None
    try:
        if widget is not None and widget.screen() is not None:
            screen = widget.screen()
    except (RuntimeError, AttributeError):
        screen = None
    if screen is None and app is not None and widget is not None:
        try:
            center_point = widget.mapToGlobal(widget.rect().center())
            screen = app.screenAt(center_point)
        except (RuntimeError, AttributeError):
            screen = None
    if screen is None and app is not None:
        try:
            screen = app.primaryScreen()
        except RuntimeError:
            screen = None
    return screen.availableGeometry() if screen is not None else None


def center_window_on_screen(window: QWidget | None):
    """Centra una ventana dentro del area visible del monitor."""
    if window is None:
        return
    geometry = _available_screen_geometry(window)
    if geometry is None:
        return
    frame = window.frameGeometry()
    frame.moveCenter(geometry.center())
    top_left = frame.topLeft()
    x = max(geometry.left(), min(top_left.x(), geometry.right() - frame.width() + 1))
    y = max(geometry.top(), min(top_left.y(), geometry.bottom() - frame.height() + 1))
    window.move(x, y)


def fit_window_to_screen(
    window: QWidget | None,
    width_ratio: float = 0.92,
    height_ratio: float = 0.90,
    min_width: int = 1000,
    min_height: int = 680,
):
    """Redimensiona y centra una ventana para que quede bien acomodada en pantalla."""
    if window is None:
        return
    geometry = _available_screen_geometry(window)
    if geometry is None:
        return
    target_w = min(geometry.width(), max(min_width, int(geometry.width() * width_ratio)))
    target_h = min(geometry.height(), max(min_height, int(geometry.height() * height_ratio)))
    window.resize(target_w, target_h)
    center_window_on_screen(window)


class AdaptiveStackedWidget(QStackedWidget):
    """QStackedWidget que calcula el tamaño usando la vista actual y evita mínimos gigantes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(lambda *_: self.updateGeometry())
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    @staticmethod
    def _clamp_hint(
        hint: QSize, max_width: int, max_height: int, min_width: int, min_height: int
    ) -> QSize:
        if hint is None or not hint.isValid():
            return QSize(min_width, min_height)
        width = max(min_width, min(hint.width(), max_width))
        height = max(min_height, min(hint.height(), max_height))
        return QSize(width, height)

    def sizeHint(self) -> QSize:
        current = self.currentWidget()
        if current is not None:
            return self._clamp_hint(current.sizeHint(), 1500, 940, 720, 460)
        return self._clamp_hint(super().sizeHint(), 1500, 940, 720, 460)

    def minimumSizeHint(self) -> QSize:
        current = self.currentWidget()
        if current is not None:
            return self._clamp_hint(current.minimumSizeHint(), 1120, 760, 640, 420)
        return self._clamp_hint(super().minimumSizeHint(), 1120, 760, 640, 420)


def build_submenu_header(
    title_label: QLabel, logo_height: int = 160, logo_width: int | None = 270
) -> QWidget:
    """Construye el encabezado estándar para submenús con título y soporte visual."""
    wrap = QWidget()
    row = QHBoxLayout(wrap)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    row.addWidget(title_label, 1, Qt.AlignVCenter | Qt.AlignLeft)
    row.addStretch()
    row.addWidget(
        build_logo_label(height=logo_height, width=logo_width, center=True),
        0,
        Qt.AlignTop | Qt.AlignRight,
    )
    return wrap


def selected_row_id(table: QTableWidget, data_key: str) -> int | None:
    """Obtiene el identificador del registro actualmente seleccionado en una tabla Qt."""
    sel = table.selectionModel().selectedRows() if table.selectionModel() else []
    if not sel:
        return None
    row_idx = sel[0].row()
    data = getattr(table, "_data", [])
    if 0 <= row_idx < len(data):
        try:
            return int(data[row_idx][data_key])
        except Exception:
            logger.exception("No se pudo obtener ID de la fila seleccionada")
    return None


def apply_low_stock_alert(
    table: QTableWidget, cols: list[str], row_idx: int, row_values: list[Any]
):
    """Aplica formato visual a tablas para destacar productos con stock bajo."""
    stock_idx = next((i for i, c in enumerate(cols) if c.lower() == "stock"), None)
    if stock_idx is None or stock_idx >= len(row_values):
        return
    try:
        stock = int(float(row_values[stock_idx] or 0))
    except (TypeError, ValueError, IndexError, OverflowError):
        return

    bg = None
    fg = None
    tip = None
    if stock <= 0:
        bg = QColor("#d13438")
        fg = QColor("white")
        tip = "Producto agotado"
    elif 1 <= stock <= 5:
        bg = QColor("#fbbc05")
        fg = QColor("black")
        tip = "Stock bajo: entre 1 y 5 unidades"
    else:
        return

    for c in range(len(cols)):
        item = table.item(row_idx, c)
        if item is not None:
            item.setBackground(bg)
            if fg is not None:
                item.setForeground(fg)
            if tip:
                item.setToolTip(tip)


def show_detail_popup(parent, title: str, headers: list[str], rows: list[tuple[Any, ...]]):
    """Muestra un detalle tabular en una ventana con desplazamiento."""
    if not rows:
        QMessageBox.information(parent, title, "No se encontraron productos para este registro.")
        return

    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setSizeGripEnabled(True)
    layout = QVBoxLayout(dlg)

    table = QTableWidget()
    enhance_table_visuals(table)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(pretty_cols(headers))
    table.setRowCount(len(rows))

    unit_idx = headers.index("unidad_medida") if "unidad_medida" in headers else None
    for r, row in enumerate(rows):
        row_map = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        unit = row[unit_idx] if unit_idx is not None and unit_idx < len(row) else None
        for c, h in enumerate(headers):
            value = row[c] if c < len(row) else None
            shown = (
                format_qty_value(value, unit)
                if h == "cantidad"
                else format_table_cell_value(h, value, row_map)
            )
            item = QTableWidgetItem("" if shown is None else str(shown))
            item.setToolTip(item.text())
            table.setItem(r, c, item)

    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(False)
    layout.addWidget(table)

    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    close_btn = buttons.button(QDialogButtonBox.Close)
    if close_btn is not None:
        close_btn.setText("Cerrar")
    buttons.rejected.connect(dlg.accept)
    layout.addWidget(buttons)

    geometry = _available_screen_geometry(parent if isinstance(parent, QWidget) else dlg)
    if geometry is not None:
        dlg.resize(min(980, int(geometry.width() * 0.86)), min(620, int(geometry.height() * 0.76)))
    else:
        dlg.resize(900, 560)
    center_window_on_screen(dlg)
    dlg.exec_()


def _clear_spinbox_display(spin: QAbstractSpinBox | None, placeholder: str = ""):
    """Limpia la representación visual de un spinbox para que no muestre valores por defecto."""
    if spin is None:
        return
    try:
        le = spin.lineEdit()
        if le is not None:
            if placeholder:
                le.setPlaceholderText(placeholder)
            le.clear()
    except RuntimeError:
        pass


def _set_blank_numeric_input(spin: QAbstractSpinBox | None, placeholder: str = ""):
    """Deja en blanco un control numérico hasta que el usuario capture información."""
    if spin is None:
        return
    try:
        if hasattr(spin, "setMinimum"):
            spin.setMinimum(0)
        if hasattr(spin, "setSpecialValueText"):
            spin.setSpecialValueText("")
        if hasattr(spin, "setValue"):
            bloqueado = spin.blockSignals(True)
            try:
                spin.setValue(0)
            finally:
                spin.blockSignals(bloqueado)
        _clear_spinbox_display(spin, placeholder)
    except RuntimeError:
        pass


def bind_product_form_unit_labels(form_view: FormView):
    """Sincroniza etiquetas y unidades visibles en formularios de productos."""
    cmb = form_view.get_field("unidad_medida")
    if not isinstance(cmb, QComboBox):
        return

    def _apply(*_):
        """Actualiza etiquetas de precio y stock según si la unidad es granel (kg) o pieza."""
        granel = is_granel_unit(cmb.currentData())
        suffix = " (por kg):" if granel else ":"
        stock_suffix = " (gramos):" if granel else ":"
        mapping = {
            "precio_compra": "Precio compra",
            "precio_venta": "Precio venta",
            "costo_promedio": "Costo promedio",
            "stock": "Stock inicial"
            if form_view.title.text().startswith("🧺 Agregar producto")
            else "Stock",
            "stock_minimo": "Stock mínimo",
            "stock_maximo": "Stock máximo",
        }
        for key, base in mapping.items():
            widget = form_view.get_field(key)
            if widget is None:
                continue
            label_widget = form_view.form.labelForField(widget)
            if label_widget is None:
                continue
            label_widget.setText(base + (stock_suffix if key.startswith("stock") else suffix))

    _apply()
    cmb.currentIndexChanged.connect(_apply)


def qdate_to_date(qd: QDate) -> date:
    """Convierte QDate a date de Python."""
    return date(qd.year(), qd.month(), qd.day())


class StatusBarLite(QLabel):
    """Barra de estado ligera para mostrar mensajes rápidos en pantalla."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText("Listo.")
        self.setStyleSheet(f"color:{DARK_TEXT}; padding:6px; background:transparent;")

    def info(self, msg: str):
        self.setText(msg)


def enhance_table_visuals(table: QTableWidget | None, row_height: int = 34):
    """Aplica estilo y desplazamiento a tablas con contenido ancho."""
    if table is None:
        return
    try:
        table.setStyleSheet("font-size:16px;")
        table.verticalHeader().setDefaultSectionSize(row_height)
        table.horizontalHeader().setMinimumHeight(38)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        table.setWordWrap(False)
        table.setTextElideMode(Qt.ElideRight)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    except Exception:
        logger.exception("No se pudo mejorar el estilo de la tabla")


class SearchableComboBox(QComboBox):
    """Combo que abre una ventana de busqueda cuando las opciones no caben."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._picker_title = "Seleccionar opcion"
        self._dialog_min_items = 8
        self._dialog_min_chars = 24
        self._dialog_enabled = True
        self.setMaxVisibleItems(18)
        self.setMinimumContentsLength(14)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.currentIndexChanged.connect(self._sync_current_tooltip)

    def set_picker_title(self, title: str):
        title = str(title or "").strip().rstrip(":")
        if title:
            self._picker_title = title

    def set_dialog_picker_enabled(
        self, enabled: bool = True, min_items: int | None = None, min_chars: int | None = None
    ):
        self._dialog_enabled = bool(enabled)
        if min_items is not None:
            self._dialog_min_items = max(1, int(min_items))
        if min_chars is not None:
            self._dialog_min_chars = max(1, int(min_chars))

    def _text_width(self, text: str) -> int:
        metrics = self.fontMetrics()
        try:
            return metrics.horizontalAdvance(text)
        except AttributeError:
            return metrics.width(text)

    def _item_is_enabled(self, index: int) -> bool:
        try:
            model_index = self.model().index(index, self.modelColumn(), self.rootModelIndex())
            return bool(self.model().flags(model_index) & Qt.ItemIsEnabled)
        except (RuntimeError, AttributeError, TypeError):
            return True

    def _sync_current_tooltip(self, *_):
        text = self.currentText()
        self.setToolTip(text if text else "")

    def _should_open_dialog(self) -> bool:
        if not self._dialog_enabled or self.count() <= 0:
            return False
        longest_text = ""
        longest_width = 0
        for i in range(self.count()):
            txt = self.itemText(i)
            width = self._text_width(txt)
            if width > longest_width:
                longest_width = width
                longest_text = txt
        available_width = max(80, self.width() - 44)
        return (
            self.count() > self._dialog_min_items
            or len(longest_text) >= self._dialog_min_chars
            or longest_width > available_width
        )

    def showPopup(self):
        if self._should_open_dialog():
            self._open_picker_dialog()
            return
        super().showPopup()

    def _open_picker_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(self._picker_title)
        dlg.setSizeGripEnabled(True)
        layout = QVBoxLayout(dlg)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Buscar:"))
        search = QLineEdit()
        search.setPlaceholderText("Escribe para filtrar")
        search_row.addWidget(search)
        layout.addLayout(search_row)

        options = QListWidget()
        options.setAlternatingRowColors(True)
        options.setSelectionMode(QAbstractItemView.SingleSelection)
        options.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        options.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        options.setTextElideMode(Qt.ElideNone)
        layout.addWidget(options, 1)

        empty_label = QLabel("Sin opciones")
        empty_label.setAlignment(Qt.AlignCenter)
        empty_label.hide()
        layout.addWidget(empty_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.Ok)
        cancel_btn = buttons.button(QDialogButtonBox.Cancel)
        if ok_btn is not None:
            ok_btn.setText("Seleccionar")
        if cancel_btn is not None:
            cancel_btn.setText("Cancelar")
        layout.addWidget(buttons)

        def fill_options():
            query = search.text().strip().casefold()
            options.clear()
            selected_row = -1
            for i in range(self.count()):
                text = self.itemText(i)
                if query and query not in text.casefold():
                    continue
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, i)
                item.setToolTip(text)
                if not self._item_is_enabled(i):
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
                if i == self.currentIndex():
                    selected_row = options.count()
                options.addItem(item)
            empty_label.setVisible(options.count() == 0)
            options.setVisible(options.count() > 0)
            if selected_row >= 0:
                options.setCurrentRow(selected_row)
            elif options.count() > 0:
                options.setCurrentRow(0)

        def accept_selected():
            item = options.currentItem()
            if item is None:
                return
            idx = item.data(Qt.UserRole)
            if idx is None or not self._item_is_enabled(int(idx)):
                return
            self.setCurrentIndex(int(idx))
            dlg.accept()

        search.textChanged.connect(fill_options)
        search.returnPressed.connect(accept_selected)
        options.itemDoubleClicked.connect(lambda *_: accept_selected())
        buttons.accepted.connect(accept_selected)
        buttons.rejected.connect(dlg.reject)

        fill_options()
        longest_width = max(
            (self._text_width(self.itemText(i)) for i in range(self.count())), default=360
        )
        geometry = _available_screen_geometry(self)
        if geometry is not None:
            width = min(max(520, longest_width + 120), int(geometry.width() * 0.82))
            height = min(max(360, 120 + min(self.count(), 12) * 34), int(geometry.height() * 0.72))
        else:
            width = max(520, min(900, longest_width + 120))
            height = max(360, min(620, 120 + min(self.count(), 12) * 34))
        dlg.resize(width, height)
        center_window_on_screen(dlg)
        search.setFocus()
        search.selectAll()
        dlg.exec_()


class TableView(QWidget):
    """Componente reutilizable para tablas con filtros, renderizado y acciones configurables."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all_cols: list[str] = []
        self._all_rows: list[tuple[Any, ...]] = []
        self._action_handler = None

        layout = QVBoxLayout()
        self.title = QLabel("Tabla")
        self.title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(build_submenu_header(self.title))

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Buscar por nombre:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Escribe un nombre")
        self.search.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search)
        self.action_btn = QPushButton("Acción")
        self.action_btn.setObjectName("mainButton")
        self.action_btn.hide()
        self.action_btn.clicked.connect(self._run_action)
        search_row.addWidget(self.action_btn)
        layout.addLayout(search_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        self.setLayout(layout)

    def set_data(self, title: str, cols: list[str], rows: list[tuple[Any, ...]]):
        """Asigna y prepara datos para su visualización en `TableView`."""
        self.title.setText(title)
        self._all_cols = cols
        self._all_rows = rows
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.configure_action(None, None)
        self._render_rows(rows)

    def configure_action(self, text: str | None, handler=None):
        self._action_handler = handler
        if text and callable(handler):
            self.action_btn.setText(text)
            self.action_btn.show()
        else:
            self.action_btn.hide()

    def _run_action(self):
        if callable(self._action_handler):
            self._action_handler()

    def _render_rows(self, rows: list[tuple[Any, ...]]):
        cols = self._all_cols
        self.table._data = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
        visible = [(i, c) for i, c in enumerate(cols) if not c.startswith("_")]
        visible_idx = [i for i, _ in visible]
        visible_cols = [c for _, c in visible]

        self.table.clear()
        self.table.setColumnCount(len(visible_cols))
        self.table.setHorizontalHeaderLabels(pretty_cols(visible_cols))
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_values = [row[i] for i in visible_idx]
            row_map = {cols[i]: row[i] for i in range(len(cols))}
            for c, src_idx in enumerate(visible_idx):
                col = cols[src_idx]
                val = row[src_idx]
                shown = format_table_cell_value(col, val, row_map)
                self.table.setItem(r, c, QTableWidgetItem(shown))
            apply_low_stock_alert(self.table, visible_cols, r, row_values)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    def _apply_filter(self):
        q = self.search.text().strip().lower()
        if not q:
            self._render_rows(self._all_rows)
            return

        nombre_idxs = [i for i, c in enumerate(self._all_cols) if c.lower() == "nombre"]
        if not nombre_idxs:
            nombre_idxs = [i for i, c in enumerate(self._all_cols) if "nombre" in c.lower()]

        if not nombre_idxs:
            filtered = self._all_rows
        else:
            idx = nombre_idxs[0]
            filtered = [
                row for row in self._all_rows if idx < len(row) and q in str(row[idx]).lower()
            ]
        self._render_rows(filtered)


class RecordPickerDialog(QDialog):
    """Diálogo genérico para buscar y seleccionar registros desde una tabla."""

    def __init__(self, title: str, cols: list[str], rows: list[tuple[Any, ...]], parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(980, 620)
        self._all_cols = cols
        self._all_rows = rows

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Escribe para filtrar")
        self.search.textChanged.connect(self._apply_filter)
        top.addWidget(self.search)
        layout.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(lambda *_: self._accept_selected())
        layout.addWidget(self.table)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_ok = QPushButton("Seleccionar")
        self.btn_ok.setObjectName("mainButton")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._accept_selected)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_ok)
        layout.addLayout(btns)

        self._render_rows(rows)

    def _render_rows(self, rows: list[tuple[Any, ...]]):
        self.table._data = [
            {self._all_cols[i]: row[i] for i in range(len(self._all_cols))} for row in rows
        ]
        visible = [(i, c) for i, c in enumerate(self._all_cols) if not c.startswith("_")]
        visible_idx = [i for i, _ in visible]
        visible_cols = [c for _, c in visible]

        self.table.clear()
        self.table.setColumnCount(len(visible_cols))
        self.table.setHorizontalHeaderLabels(pretty_cols(visible_cols))
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_values = [row[i] for i in visible_idx]
            row_map = {self._all_cols[i]: row[i] for i in range(len(self._all_cols))}
            for c, src_idx in enumerate(visible_idx):
                col = self._all_cols[src_idx]
                val = row[src_idx]
                shown = format_table_cell_value(col, val, row_map)
                self.table.setItem(r, c, QTableWidgetItem(shown))
            apply_low_stock_alert(self.table, visible_cols, r, row_values)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    def _apply_filter(self):
        q = self.search.text().strip().lower()
        if not q:
            self._render_rows(self._all_rows)
            return
        visible_idx = [i for i, c in enumerate(self._all_cols) if not c.startswith("_")]
        filtered = []
        for row in self._all_rows:
            blob = " ".join("" if row[i] is None else str(row[i]) for i in visible_idx).lower()
            if q in blob:
                filtered.append(row)
        self._render_rows(filtered)

    def selected_record(self) -> dict[str, Any] | None:
        sel = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.table, "_data", [])
        return data[idx] if 0 <= idx < len(data) else None

    def _accept_selected(self):
        if not self.selected_record():
            show_warn(self, "Selecciona un registro", "Selecciona una fila de la tabla.")
            return
        self.accept()


class FormView(QWidget):
    """Formulario base reutilizable para altas, edición y captura de datos."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on_save = None
        self._on_cancel = None
        self.fields: dict[str, QWidget] = {}

        root = QVBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Formulario")
        self.title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(self.title))

        # Contenedor con scroll para que todos los campos sean visibles
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(12)
        self.form_widget = QWidget()
        self.form_widget.setLayout(self.form)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setWidget(self.form_widget)
        root.addWidget(self._scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_save = QPushButton("Guardar")
        self.btn_save.setObjectName("mainButton")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_save.clicked.connect(self._save)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_save)
        root.addLayout(btns)

        self.setLayout(root)

    def clear_fields(self):
        """Limpia los campos capturados en `FormView`."""
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}

    def set_handlers(self, on_save, on_cancel):
        self._on_save = on_save
        self._on_cancel = on_cancel

    def get_field(self, key: str):
        return self.fields.get(key)

    def add_lineedit(
        self,
        key: str,
        label: str,
        placeholder: str = "",
        default: str = "",
        is_password: bool = False,
        read_only: bool = False,
    ):
        w = QLineEdit()
        w.setPlaceholderText(placeholder)
        w.setText(default)
        if is_password:
            w.setEchoMode(QLineEdit.Password)
        w.setReadOnly(read_only)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_combobox(
        self,
        key: str,
        label: str,
        items: list[tuple[str, Any]],
        default_value=None,
        enabled: bool = True,
    ):
        w = SearchableComboBox()
        if hasattr(w, "set_picker_title"):
            w.set_picker_title(label.rstrip(":"))
        for text, val in items:
            w.addItem(text, val)
        if default_value is not None:
            matched = False
            for i in range(w.count()):
                if w.itemData(i) == default_value:
                    w.setCurrentIndex(i)
                    matched = True
                    break
            if not matched:
                for i in range(w.count()):
                    if w.itemText(i) == str(default_value):
                        w.setCurrentIndex(i)
                        break
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_spinint(
        self,
        key: str,
        label: str,
        default: int = 0,
        minv: int = 0,
        maxv: int = 10**9,
        enabled: bool = True,
    ):
        w = QSpinBox()
        w.setRange(minv, maxv)
        w.setValue(default)
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_spindouble(
        self,
        key: str,
        label: str,
        default: float = 0.0,
        minv: float = 0.0,
        maxv: float = 1e12,
        decimals: int = 2,
        enabled: bool = True,
    ):
        blank_value = 0.0 if minv <= 0.0 <= maxv else float(minv)
        allow_blank_visual = minv <= 0.0 <= maxv and blank_value == float(minv)

        class _BlankableDoubleSpinBox(QDoubleSpinBox):
            def __init__(self, empty_value: float, keep_blank_visual: bool, parent=None):
                super().__init__(parent)
                self._empty_value = float(empty_value)
                self._keep_blank_visual = bool(keep_blank_visual)

            def _raw_text(self) -> str:
                le = self.lineEdit()
                return le.text().strip() if le is not None else ""

            def _empty_tokens(self) -> set:
                decimal = str(self.locale().decimalPoint() or ".")
                negative = str(self.locale().negativeSign() or "-")
                return {
                    "",
                    "-",
                    ".",
                    "-.",
                    ",",
                    "-,",
                    decimal,
                    f"{negative}{decimal}",
                    f"-{decimal}",
                }

            def _normalize_empty_state(self):
                self.blockSignals(True)
                self.setValue(self._empty_value)
                self.blockSignals(False)

            def focusOutEvent(self, event):
                if self._raw_text() in self._empty_tokens():
                    self._normalize_empty_state()
                super().focusOutEvent(event)
                if self._keep_blank_visual and abs(float(self.value()) - self._empty_value) < 1e-12:
                    le = self.lineEdit()
                    if le is not None:
                        le.clear()

        w = _BlankableDoubleSpinBox(blank_value, allow_blank_visual)
        w.setRange(minv, maxv)
        w.setDecimals(decimals)
        if allow_blank_visual:
            w.setSpecialValueText("")
        w.setValue(default)
        w.setEnabled(enabled)

        self.form.addRow(label, w)
        self.fields[key] = w

    def add_date(self, key: str, label: str, default: QDate | None = None, enabled: bool = True):
        w = QDateEdit()
        w.setCalendarPopup(True)
        w.setDisplayFormat("dd/MM/yyyy")
        w.setDate(default if default is not None else QDate.currentDate())
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_checkbox(
        self, key: str, label: str, default_checked: bool = False, enabled: bool = True
    ):
        w = QCheckBox()
        w.setChecked(default_checked)
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def values(self) -> dict[str, Any]:
        out = {}
        for k, w in self.fields.items():
            if isinstance(w, QLineEdit):
                out[k] = w.text().strip()
            elif isinstance(w, QComboBox):
                out[k] = w.currentData()
            elif isinstance(w, QSpinBox):
                out[k] = int(w.value())
            elif isinstance(w, QDoubleSpinBox):
                out[k] = float(w.value())
            elif isinstance(w, QDateEdit):
                out[k] = w.date().toString("yyyy-MM-dd")
            elif isinstance(w, QCheckBox):
                out[k] = bool(w.isChecked())
        return out

    def _save(self):
        if callable(self._on_save):
            self._on_save(self.values())

    def _cancel(self):
        if callable(self._on_cancel):
            self._on_cancel()
