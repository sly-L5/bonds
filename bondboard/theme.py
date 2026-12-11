"""Цвета и общий QSS-стиль приложения.

Используется тёмная палитра в стиле современных трейдинг-терминалов:
- фон:   #0f1420 (глубокий тёмно-синий)
- панель: #171d2e
- акцент: #6ea8fe (мягкий голубой)
- рост:  #4ade80 (зелёный)
- падение: #f87171 (мягкий красный)
"""

# --- Палитра ---
BG          = "#0f1420"
BG_PANEL    = "#171d2e"
BG_ALT      = "#1c2338"
BG_HOVER    = "#232b45"
BG_SELECT   = "#2a3a5f"

BORDER      = "#242c44"
BORDER_SOFT = "#1e2538"

TEXT        = "#e6edf7"
TEXT_DIM    = "#8b97b3"
MUTED       = "#6b7692"

ACCENT      = "#6ea8fe"
ACCENT_DIM  = "#3d5c94"

UP          = "#4ade80"
UP_FLASH    = "#1e4630"
DOWN        = "#f87171"
DOWN_FLASH  = "#4a2028"

WARN        = "#fbbf24"

# --- Стили ---
STYLESHEET = f"""
* {{
    font-family: "Inter", "SF Pro Display", "Segoe UI", "Helvetica Neue", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}

QWidget#root {{
    background-color: {BG};
}}

/* --- Заголовок --- */
QLabel#title {{
    font-size: 26px;
    font-weight: 700;
    color: {TEXT};
    padding: 0;
}}
QLabel#subtitle {{
    font-size: 12px;
    color: {TEXT_DIM};
}}

/* --- Строка поиска и спинбоксы --- */
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 10px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {BG};
}}
QLineEdit:hover, QComboBox:hover, QDoubleSpinBox:hover, QSpinBox:hover {{
    border: 1px solid {ACCENT_DIM};
}}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {TEXT_DIM};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
    color: {TEXT};
    selection-background-color: {BG_SELECT};
    selection-color: {TEXT};
    outline: none;
}}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button {{
    background-color: transparent;
    border: none;
    width: 14px;
}}
QDoubleSpinBox::up-arrow, QSpinBox::up-arrow {{
    border-left: 3px solid transparent;
    border-right: 3px solid transparent;
    border-bottom: 4px solid {TEXT_DIM};
}}
QDoubleSpinBox::down-arrow, QSpinBox::down-arrow {{
    border-left: 3px solid transparent;
    border-right: 3px solid transparent;
    border-top: 4px solid {TEXT_DIM};
}}

/* --- Кнопки --- */
QPushButton {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 16px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {BG_HOVER};
    border: 1px solid {ACCENT_DIM};
}}
QPushButton:pressed {{
    background-color: {BG_SELECT};
}}
QPushButton:default {{
    background-color: {ACCENT};
    color: {BG};
    border: 1px solid {ACCENT};
}}
QPushButton:default:hover {{
    background-color: {ACCENT_DIM};
}}

/* --- Таблица --- */
QTableView {{
    background-color: {BG_PANEL};
    alternate-background-color: {BG_ALT};
    gridline-color: {BORDER_SOFT};
    border: 1px solid {BORDER};
    border-radius: 10px;
    selection-background-color: {BG_SELECT};
    selection-color: {TEXT};
    outline: none;
}}
QTableView::item {{
    padding: 4px 8px;
    border: none;
}}
QTableView::item:hover {{
    background-color: {BG_HOVER};
}}
QTableView::item:selected {{
    background-color: {BG_SELECT};
    color: {TEXT};
}}

QHeaderView {{
    background-color: {BG_PANEL};
    border: none;
}}
QHeaderView::section {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {BORDER};
    font-weight: 600;
    font-size: 11px;
    text-transform: uppercase;
}}
QHeaderView::section:hover {{
    background-color: {BG_ALT};
    color: {TEXT};
}}
QTableCornerButton::section {{
    background-color: {BG_PANEL};
    border: none;
}}

/* --- Скроллбар --- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 4px 2px 4px 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    min-height: 30px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ACCENT_DIM};
}}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px 4px 2px 4px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER};
    min-width: 30px;
    border-radius: 5px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {ACCENT_DIM};
}}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {{
    width: 0;
}}

/* --- Статус-бар --- */
QStatusBar {{
    background-color: {BG_PANEL};
    color: {TEXT_DIM};
    border-top: 1px solid {BORDER};
    padding: 4px 8px;
}}
QStatusBar::item {{
    border: none;
}}

/* --- Тултипы --- */
QToolTip {{
    background-color: {BG_HOVER};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 10px;
}}

/* --- Диалоги / меню --- */
QDialog, QInputDialog {{
    background-color: {BG};
}}
QMenu {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 16px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {BG_SELECT};
}}

/* --- Чекбоксы --- */
QCheckBox {{
    spacing: 6px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {BORDER};
    border-radius: 4px;
    background-color: {BG_PANEL};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT_DIM};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
"""
