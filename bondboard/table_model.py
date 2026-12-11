from __future__ import annotations

from datetime import date
from decimal import Decimal
import math

RATING_ORDER = {
    "AAA": 20, "AA+": 19, "AA": 18, "AA-": 17,
    "A+": 16,  "A": 15,   "A-": 14,
    "BBB+": 13, "BBB": 12, "BBB-": 11,
    "BB+": 10, "BB": 9,   "BB-": 8,
    "B+": 7,   "B": 6,    "B-": 5,
    "CCC": 4,  "CC": 3,   "C": 2,  "D": 1,
}


def rating_rank(rating: str) -> int:
    if not rating:
        return 0
    r = str(rating).upper().replace("RU", "").replace(" ", "").strip()
    return RATING_ORDER.get(r, 0)


from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont

from . import theme, user_data
from .models import Bond

# Добавили колонку "Реал. дох."
COLUMNS = [
    ("Облигация", "name"),
    ("ISIN", "isin"),
    ("Номинал", "face_value"),
    ("Валюта", "face_unit"),
    ("Количество", "ask_volume"),
    ("Погашение", "maturity"),
    ("Доходность к погашению", "ytm"),
    ("Реал. дох.", "real_yield"),     # <--- НОВЫЙ СТОЛБЕЦ
    ("Купон %", "coupon_rate"),
    ("Частота", "freq"),
    ("Рейтинг", "rating"),
    ("Цена", "last"),
    ("Бид", "bid"),
    ("Об.бид", "bid_volume"),
    ("Аск", "ask"),
    ("Об.аск", "ask_volume"),
]

NUMERIC = {"ask_volume", "bid_volume", "ytm", "real_yield", "last", "bid", "ask",
           "face_value", "coupon_rate"}
MONO = NUMERIC | {"isin"}
MUTED = {"isin"}
EDITABLE = {"rating"}
FLASH_MS = 700

FREQ_TEXT = {
    1: "Раз в год", 2: "2 раза в год", 3: "3 раза в год",
    4: "4 раза в год", 6: "6 раз в год", 12: "Ежемесячно",
}


def fmt(value, places: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{places}f}".replace(",", " ")
    except (TypeError, ValueError):
        return str(value)


def freq_text(freq) -> str:
    if not freq:
        return "—"
    return FREQ_TEXT.get(freq, f"{freq} раз в год")


class BondTableModel(QAbstractTableModel):
    SORT_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(self) -> None:
        super().__init__()
        self._bonds: list[Bond] = []
        self._index: dict[str, int] = {}
        self._flash: dict[str, str] = {}
        self._user = user_data.load()
        self._mono = QFont()
        self._mono.setFamilies(["JetBrains Mono", "Cascadia Mono", "Consolas", "Menlo", "monospace"])

        self._all_bonds: list[Bond] = []
        self._min_rating_rank: int | None = None
        self._min_ytm: float | None = None

    # --- загрузка / обновление ---
    def set_bonds(self, bonds: list[Bond]) -> None:
        self.beginResetModel()
        self._all_bonds = list(bonds)
        for b in self._all_bonds:
            self._apply_user(b)
        self._rebuild_visible()
        self.endResetModel()

    def _rebuild_visible(self) -> None:
        self._bonds = [b for b in self._all_bonds if self._passes_filters(b)]
        self._index = {b.symbol: i for i, b in enumerate(self._bonds)}

    def _passes_filters(self, bond: Bond) -> bool:
        if self._min_rating_rank is not None:
            rank = rating_rank(bond.rating)
            if rank != 0 and rank < self._min_rating_rank:
                return False
        if self._min_ytm is not None:
            ytm = bond.ytm
            if ytm is not None and ytm < self._min_ytm:
                return False
        return True

    def set_min_rating(self, rating: str | None) -> None:
        self.beginResetModel()
        self._min_rating_rank = RATING_ORDER.get(rating.upper(), 0) if rating else None
        self._rebuild_visible()
        self.endResetModel()

    def set_min_ytm(self, value: float | None) -> None:
        self.beginResetModel()
        self._min_ytm = value
        self._rebuild_visible()
        self.endResetModel()

    def _apply_user(self, bond: Bond) -> None:
        saved = self._user.get(bond.symbol, {})
        if saved.get("rating"):
            bond.rating = saved["rating"]

    def update_quote(self, symbol: str, quote: dict) -> None:
        bond = next((b for b in self._all_bonds if b.symbol == symbol), None)
        if bond is None:
            return
        bond.apply_quote(quote)
        if bond.prev_last is not None and bond.last is not None and bond.last != bond.prev_last:
            direction = "up" if bond.last > bond.prev_last else "down"
            self._flash[symbol] = direction
            QTimer.singleShot(FLASH_MS, lambda s=symbol: self._clear_flash(s))
        row = self._index.get(symbol)
        if row is not None:
            self._emit_row(row)

    def update_details(self, symbol: str, details: dict) -> None:
        bond = next((b for b in self._all_bonds if b.symbol == symbol), None)
        if bond is None:
            return
        bond.apply_details(details)
        self._apply_user(bond)
        row = self._index.get(symbol)
        if row is not None:
            self._emit_row(row)

    def _clear_flash(self, symbol: str) -> None:
        if self._flash.pop(symbol, None) is not None:
            row = self._index.get(symbol)
            if row is not None:
                self._emit_row(row)

    def _emit_row(self, row: int) -> None:
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    # --- значения колонок ---
    @staticmethod
    def _raw(bond: Bond, key: str):
        if key == "ytm":
            return bond.ytm
        if key == "real_yield":
            return bond.real_yield  # <--- Подтягиваем новое значение
        if key == "freq":
            return bond.coupon_freq
        return getattr(bond, key, None)

    def raw_value(self, row: int, col: int):
        if row < 0 or row >= len(self._bonds):
            return None
        bond = self._bonds[row]
        key = COLUMNS[col][1]
        return self._raw(bond, key)

    @staticmethod
    def _display(key: str, raw) -> str:
        if raw is None or raw == "":
            return "—"
        if key in ("ytm", "real_yield"):  # <--- Выводим как проценты
            return f"{raw:.2f}%"
        if key == "coupon_rate":
            return f"{raw:.2f}%"
        if key in ("ask_volume", "bid_volume"):
            try:
                return f"{int(raw):,}".replace(",", " ")
            except (TypeError, ValueError):
                return str(raw)
        if key == "maturity":
            return raw.strftime("%d.%m.%Y") if isinstance(raw, date) else str(raw)
        if key == "freq":
            return freq_text(raw)
        if key in NUMERIC:
            return fmt(raw)
        return str(raw)

    @staticmethod
    def _sort_value(key: str, raw):
        if raw is None or raw == "":
            return float("-inf")
        if isinstance(raw, float) and math.isnan(raw):
            return float("-inf")
        if key == "maturity":
            return raw.toordinal() if isinstance(raw, date) else 0
        if key in NUMERIC or key == "freq":
            try:
                return float(raw)
            except (TypeError, ValueError):
                return float("-inf")
        return str(raw).lower()

    # --- API модели ---
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._bonds)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if index.isValid() and COLUMNS[index.column()][1] in EDITABLE:
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section][0]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                key = COLUMNS[section][1]
                align = Qt.AlignmentFlag.AlignRight if key in NUMERIC else Qt.AlignmentFlag.AlignLeft
                return int(align | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        bond = self._bonds[index.row()]
        key = COLUMNS[index.column()][1]
        raw = self._raw(bond, key)

        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(key, raw)
        if role == Qt.ItemDataRole.EditRole:
            return "" if raw is None else str(raw)
        if role == self.SORT_ROLE:
            return self._sort_value(key, raw)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            align = Qt.AlignmentFlag.AlignRight if key in NUMERIC else Qt.AlignmentFlag.AlignLeft
            return int(align | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.FontRole:
            if key in MONO:
                return self._mono
            if key == "name":
                f = QFont(); f.setBold(True); return f
            return None
        if role == Qt.ItemDataRole.ForegroundRole:
            if raw is None or raw == "":
                return QBrush(QColor(theme.MUTED))
            if key == "ytm":
                return QBrush(QColor(theme.ACCENT))
            if key == "real_yield":
                return QBrush(QColor("#fbbf24"))  # Желтоватый цвет для новой колонки
            if key == "bid":
                return QBrush(QColor(theme.UP))
            if key == "ask":
                return QBrush(QColor(theme.DOWN))
            if key in MUTED:
                return QBrush(QColor(theme.MUTED))
            return None
        if role == Qt.ItemDataRole.BackgroundRole:
            flash = self._flash.get(bond.symbol)
            if flash and key in ("last", "ytm", "bid", "ask"):
                return QBrush(QColor(theme.UP_FLASH if flash == "up" else theme.DOWN_FLASH))
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            if key == "name":
                return bond.symbol
            if key in EDITABLE:
                return "Двойной щелчок — изменить"
            if key == "ytm":
                return "YTM со Smart-Lab или расчёт по цене"
            if key == "real_yield":
                return "Реальная доходность: (Номинал * Купон) / АСК"
            if key == "ask_volume":
                return "Объём на лучшей цене продажи (из стакана)"
            if key == "bid_volume":
                return "Объём на лучшей цене покупки (из стакана)"
        return None

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        bond = self._bonds[index.row()]
        key = COLUMNS[index.column()][1]
        text = str(value).strip()

        if key == "rating":
            bond.rating = text
        else:
            return False

        saved = self._user.setdefault(bond.symbol, {})
        saved["rating"] = bond.rating
        user_data.save(self._user)
        self.dataChanged.emit(index, index)
        return True