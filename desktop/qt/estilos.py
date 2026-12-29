from __future__ import annotations

DARK_BG = "#f3f3f3"

DARK_TEXT = "#202020"

DARK_FIELD = "#ffffff"

DARK_ACCENT = "#1a73e8"

DARK_BORDER = "#d0d0d0"

DARK_HOVER = "#e8f0fe"

DARK_HEADER = "#f5f7fa"

DARK_ALT_ROW = "#fafafa"

DANGER = "#d13438"

DANGER_HOVER = "#b3262d"

PAGE_TITLE_STYLE = "font-size:24px; font-weight:700; margin-bottom:6px;"

SECTION_TITLE_STYLE = "font-size:18px; font-weight:700; margin-top:2px; margin-bottom:4px;"

STYLE = f"""
QMainWindow {{
    background-color: {DARK_BG};
}}

QWidget {{
    font-family: Segoe UI;
    font-size: 14px;
    color: {DARK_TEXT};
}}

QTableWidget, QTableView {{
    font-size: 16px;
}}

QFrame#sidebar {{
    background-color: {DARK_FIELD};
    border-right: 1px solid {DARK_BORDER};
}}

QLabel {{
    color: {DARK_TEXT};
    background: transparent;
}}

QPushButton {{
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    border: 1px solid #d6d6d6;
    border-radius: 10px;
    padding: 10px;
    text-align: left;
}}

QPushButton:hover {{
    background-color: {DARK_HOVER};
    border: 1px solid {DARK_ACCENT};
}}

QPushButton#mainButton {{
    background-color: {DARK_ACCENT};
    color: white;
    text-align: center;
    font-weight: bold;
    border: 1px solid {DARK_ACCENT};
}}

QPushButton#mainButton:hover {{
    background-color: #1669c1;
    border: 1px solid #1669c1;
}}

QPushButton#logoutButton {{
    background-color: {DANGER};
    color: white;
    font-weight: bold;
    text-align: center;
    border: 1px solid {DANGER};
}}

QPushButton#logoutButton:hover {{
    background-color: {DANGER_HOVER};
    border: 1px solid {DANGER_HOVER};
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTextEdit, QPlainTextEdit {{
    padding: 8px;
    border-radius: 8px;
    border: 1px solid #cfcfcf;
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    selection-background-color: {DARK_ACCENT};
    selection-color: white;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 2px solid {DARK_ACCENT};
}}

QComboBox::drop-down {{
    border: none;
    background: transparent;
}}

QAbstractItemView {{
    background-color: {DARK_FIELD};
    alternate-background-color: {DARK_ALT_ROW};
    color: {DARK_TEXT};
    selection-background-color: {DARK_ACCENT};
    selection-color: white;
    gridline-color: #dcdcdc;
}}

QTableWidget {{
    background-color: {DARK_FIELD};
    alternate-background-color: {DARK_ALT_ROW};
    color: {DARK_TEXT};
    border: 1px solid #dcdcdc;
    border-radius: 8px;
    gridline-color: #dcdcdc;
    font-size: 16px;
}}

QTableWidget::item:selected {{
    background-color: {DARK_ACCENT};
    color: white;
}}

QHeaderView::section {{
    background-color: {DARK_HEADER};
    color: {DARK_TEXT};
    padding: 8px;
    border: 1px solid #dcdcdc;
    font-weight: bold;
    font-size: 15px;
}}

QMenu {{
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    border: 1px solid {DARK_BORDER};
}}

QMenu::item {{
    padding: 10px 22px;
    font-size: 14px;
}}

QMenu::item:selected {{
    background-color: {DARK_HOVER};
    color: {DARK_TEXT};
}}

QMessageBox {{
    background-color: {DARK_BG};
}}

QScrollBar:vertical, QScrollBar:horizontal {{
    background-color: {DARK_BG};
    border: none;
}}

QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background-color: #d0d0d0;
    border-radius: 6px;
    min-height: 24px;
    min-width: 24px;
}}

QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background-color: #bdbdbd;
}}
"""
