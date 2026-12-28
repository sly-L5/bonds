from __future__ import annotations

import math
import time
from datetime import date

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont

from . import theme, user_data
from .models import Bond
from . import log as _log
from .ratings import normalize_rating, rating_rank

log = _log.get("table")

# (заголовок, ключ)
COLUMNS = [
    ("Облигация", "name"),
    ("ISIN", "isin"),
    ("Рейтинг", "rating"),
    ("Погашение", "maturity"),
    ("Мес.", "months"),
    ("Цена, %", "price"),
    ("Дох. к погашению", "ytm"),
    ("Аск", "ask"),
    ("Бид", "bid"),
    ("Сделка", "trade_time"),
    ("Тек. дох.", "real_yield"),
    ("Купон %", "coupon_rate"),
    ("Частота", "freq"),
    ("Номинал", "face_value"),
    ("Валюта", "face_unit"),
    ("Изм. %", "change_pct"),
    ("Об.бид", "bid_volume"),
    ("Об.аск", "ask_volume"),
    ("Обновлено", "updated"),
]
KEYS = [k for _, k in COLUMNS]

NUMERIC = {"months", "ytm", "real_yield", "coupon_rate", "face_value", "price",
           "change_pct", "bid", "bid_volume", "ask", "ask_volume"}
MONO = NUMERIC | {"isin", "maturity", "updated"}
MUTED = {"isin", "updated", "face_unit"}
EDITABLE = {"rating"}
FLASH_KEYS = {"price", "ytm", "bid", "ask", "real_yield"}
FLASH_SEC = 0.8

FREQ_TEXT = {1: "Раз в год", 2: "2 раза в год", 3: "3 раза в год", 4: "4 раза в год",
             6: "6 раз в год", 12: "Ежемесячно"}

TOOLTIPS = {
    "ytm": "Доходность MOEX к погашению по последней сделке. Показывается при наличии аска.",
    "trade_time": "Дата и время последней сделки по данным MOEX. Время обновления указано отдельно.",
    "real_yield": "Текущая купонная доходность по аску, без учёта погашения и НКД.",
    "coupon_rate": "Годовая ставка купона. Прочерк означает отсутствие данных о ставке.",
    "rating": "Рейтинг со Smart-Lab. Двойной щелчок — задать свой (пусто — вернуть исходный).",
    "bid": "Лучшая заявка покупателя на MOEX, % от номинала.",
    "ask": "Лучшая заявка продавца на MOEX, % от номинала.",
    "bid_volume": "Объём заявок на покупку по лучшей цене (MOEX). Вне торгов пусто.",
    "ask_volume": "Объём заявок на продажу по лучшей цене (MOEX). Вне торгов пусто.",
    "months": "Полных месяцев до погашения",
    "price": "Цена в процентах от номинала. Выше 100% — дороже номинала.\n"
             "≈ — ориентир по заявкам или предыдущей цене. Наведите на цену для подробностей.",
}


def fmt(value, places: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{places}f}".replace(",", " ")
    except (TypeError, ValueError):
        return str(value)


def fmt_int(value) -> str:
    try:
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def freq_text(freq) -> str:
    if not freq:
        return "—"
    return FREQ_TEXT.get(freq, f"{freq} раз в год")


class BondTableModel(QAbstractTableModel):
    SORT_ROLE = Qt.ItemDataRole.UserRole + 1
    RAW_ROLE = Qt.ItemDataRole.UserRole + 2

    def __init__(self, user_path=user_data.PATH) -> None:
        super().__init__()
        self._bonds: list[Bond] = []
        self._row_of: dict[str, int] = {}
        self._flash: dict[str, tuple[str, float]] = {}   # symbol → (up|down, до какого момента)
        self._user_path = user_path
        self._user = user_data.load(user_path)
        self._mono = QFont()
        self._mono.setFamilies(["JetBrains Mono", "Cascadia Mono", "Consolas", "Menlo", "monospace"])
        self._bold = QFont()
        self._bold.setBold(True)

        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(250)
        self._flash_timer.timeout.connect(self._expire_flash)

    # ---------- загрузка / обновление ----------
    def set_bonds(self, bonds: list[Bond]) -> None:
        log.info("В таблицу загружено %d бумаг", len(bonds))
        self.beginResetModel()
        self._bonds = list(bonds)
        self._flash.clear()
        for b in self._bonds:
            self._apply_user(b)
        self._row_of = {b.symbol: i for i, b in enumerate(self._bonds)}
        self.endResetModel()

    def bonds(self) -> list[Bond]:
        return self._bonds

    def _apply_user(self, bond: Bond) -> None:
        saved = self._user.get(bond.isin) or self._user.get(bond.symbol) or {}
        bond.manual_rating = normalize_rating(saved.get("rating", ""))

    def update_quotes(self, batch: dict) -> None:
        """Пакетное обновление котировок: одно уведомление на непрерывный блок строк."""
        now = time.monotonic()
        changed_rows: list[int] = []
        for symbol, quote in batch.items():
            row = self._row_of.get(symbol)
            if row is None:
                continue
            bond = self._bonds[row]
            old_price = bond.price
            if not bond.apply_quote(quote):
                continue
            changed_rows.append(row)
            price = bond.price
            if old_price is not None and price is not None and price != old_price:
                self._flash[symbol] = ("up" if price > old_price else "down", now + FLASH_SEC)
        if not changed_rows:
            return
        for lo, hi in self._ranges(changed_rows):
            self.dataChanged.emit(self.index(lo, 0), self.index(hi, len(COLUMNS) - 1))
        if self._flash and not self._flash_timer.isActive():
            self._flash_timer.start()

    @staticmethod
    def _ranges(rows: list[int]) -> list[tuple[int, int]]:
        rows = sorted(set(rows))
        out: list[tuple[int, int]] = []
        start = prev = rows[0]
        for r in rows[1:]:
            if r != prev + 1:
                out.append((start, prev))
                start = r
            prev = r
        out.append((start, prev))
        return out

    def _expire_flash(self) -> None:
        now = time.monotonic()
        expired = [s for s, (_, until) in self._flash.items() if until <= now]
        rows = []
        for s in expired:
            del self._flash[s]
            row = self._row_of.get(s)
            if row is not None:
                rows.append(row)
        for lo, hi in (self._ranges(rows) if rows else []):
            self.dataChanged.emit(self.index(lo, 0), self.index(hi, len(COLUMNS) - 1),
                                  [Qt.ItemDataRole.BackgroundRole])
        if not self._flash:
            self._flash_timer.stop()

    # ---------- значения колонок ----------
    @staticmethod
    def _raw(bond: Bond, key: str):
        if key == "rating":
            return bond.shown_rating
        if key == "months":
            return bond.months_to_maturity
        if key == "freq":
            return bond.coupon_freq
        if key == "coupon_rate":
            return bond.effective_coupon_rate
        return getattr(bond, key, None)

    def raw_value(self, row: int, col: int):
        if 0 <= row < len(self._bonds) and 0 <= col < len(COLUMNS):
            return self._raw(self._bonds[row], KEYS[col])
        return None

    @staticmethod
    def _display(key: str, raw) -> str:
        if raw is None or raw == "":
            return "—"
        if key in ("ytm", "real_yield", "coupon_rate"):
            return f"{raw:.2f}%"
        if key == "change_pct":
            return f"{raw:+.2f}%"
        if key in ("bid_volume", "ask_volume", "months"):
            return fmt_int(raw)
        if key == "maturity":
            return raw.strftime("%d.%m.%Y") if isinstance(raw, date) else str(raw)
        if key == "freq":
            return freq_text(raw)
        if key == "face_value":
            return fmt(raw, 0 if float(raw).is_integer() else 2)
        if key in NUMERIC:
            return fmt(raw)
        return str(raw)

    @staticmethod
    def _sort_value(key: str, raw):
        if raw is None or raw == "":
            return float("-inf")
        if key == "rating":
            return float(rating_rank(raw))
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

    # ---------- API модели ----------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._bonds)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if index.isValid() and KEYS[index.column()] in EDITABLE:
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(COLUMNS):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0]
        if role == Qt.ItemDataRole.ToolTipRole:
            return TOOLTIPS.get(KEYS[section])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            align = Qt.AlignmentFlag.AlignRight if KEYS[section] in NUMERIC else Qt.AlignmentFlag.AlignLeft
            return int(align | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._bonds)):
            return None
        bond = self._bonds[index.row()]
        key = KEYS[index.column()]
        raw = self._raw(bond, key)

        if role == Qt.ItemDataRole.DisplayRole:
            if key == "price" and raw is not None and not bond.last:
                return "≈" + fmt(raw)
            return self._display(key, raw)
        if role == Qt.ItemDataRole.EditRole:
            return "" if raw is None else str(raw)
        if role == self.SORT_ROLE:
            return self._sort_value(key, raw)
        if role == self.RAW_ROLE:
            return raw
        if role == Qt.ItemDataRole.TextAlignmentRole:
            align = Qt.AlignmentFlag.AlignRight if key in NUMERIC else Qt.AlignmentFlag.AlignLeft
            return int(align | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.FontRole:
            if key in MONO:
                return self._mono
            if key in ("name", "rating"):
                return self._bold
            return None
        if role == Qt.ItemDataRole.ForegroundRole:
            if raw is None or raw == "":
                return QBrush(QColor(theme.MUTED))
            if key == "ytm":
                return QBrush(QColor(theme.ACCENT))
            if key == "price" and raw > 100:
                return QBrush(QColor(theme.WARN))
            if key == "real_yield":
                return QBrush(QColor(theme.WARN))
            if key == "change_pct":
                return QBrush(QColor(theme.UP if raw > 0 else theme.DOWN if raw < 0 else theme.TEXT_DIM))
            if key == "bid":
                return QBrush(QColor(theme.UP))
            if key == "ask":
                return QBrush(QColor(theme.DOWN))
            if key == "rating" and bond.manual_rating:
                return QBrush(QColor(theme.WARN))
            if key in MUTED:
                return QBrush(QColor(theme.MUTED))
            return None
        if role == Qt.ItemDataRole.BackgroundRole:
            flash = self._flash.get(bond.symbol)
            if flash and key in FLASH_KEYS:
                return QBrush(QColor(theme.UP_FLASH if flash[0] == "up" else theme.DOWN_FLASH))
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            if key == "price" and raw is not None:
                if bond.last:
                    source = "Последняя цена"
                elif bond.bid and bond.ask:
                    source = "Середина между бидом и аском"
                elif bond.ask or bond.bid:
                    source = "Аск" if bond.ask else "Бид"
                else:
                    source = "Цена предыдущего торгового дня"
                tip = f"{source}: {fmt(raw)}% от номинала"
                if bond.face_value and bond.face_unit:
                    tip += f"\nЗа одну бумагу без НКД: {fmt(raw * bond.face_value / 100)} {bond.face_unit}"
                return tip
            if key == "name":
                return f"{bond.symbol}\nДоска: {bond.board or '—'}"
            if key == "ytm":
                if not bond.ask:
                    return "Нет предложения продавца в данных MOEX"
                if not bond.last:
                    return "Нет подтверждённой последней сделки"
                if bond.ytm is None:
                    return "Нет подтверждённой доходности к погашению от MOEX"
                return f"{bond.ytm_source} · сделка {bond.trade_time} по цене {bond.last:g}%"
            if key == "real_yield" and bond.real_yield is not None:
                return f"Ставка {bond.effective_coupon_rate:g}% / аск {bond.ask:g} × 100 = {raw:.2f}%"
            if key == "coupon_rate" and raw is not None:
                return bond.coupon_source if bond.coupon_rate is not None else "Оценка по сумме и частоте выплат"
            if key == "rating" and bond.manual_rating:
                return f"Ваш рейтинг (Smart-Lab: {bond.rating or '—'}). Пусто — вернуть исходный."
            return TOOLTIPS.get(key)
        return None

    def setData(self, index: QModelIndex, value, role: int = Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        bond = self._bonds[index.row()]
        key = KEYS[index.column()]
        saved = self._user.setdefault(bond.isin or bond.symbol, {})

        if key == "rating":
            text = normalize_rating(value)
            bond.manual_rating = text
            if text:
                saved["rating"] = text
            else:
                saved.pop("rating", None)
        else:
            return False

        if not saved:
            self._user.pop(bond.isin or bond.symbol, None)
        if not user_data.save(self._user, self._user_path):
            log.error("Не удалось сохранить ручные данные в %s", self._user_path)
        log.info("Ручное изменение: %s %s = %r", bond.isin or bond.symbol, key, value)
        self.dataChanged.emit(index, index)
        return True


class BondFilterProxy(QSortFilterProxyModel):
    """Поиск + фильтры по рейтингу и доходности. Сортировка идёт по SORT_ROLE."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSortRole(BondTableModel.SORT_ROLE)
        self.setDynamicSortFilter(True)
        self._text = ""
        self._min_rank: int | None = None
        self._min_ytm: float | None = None
        self._currency = ""
        self._frequencies: tuple[int, ...] = ()
        self._min_months: int | None = None
        self._max_months: int | None = None

    def _apply(self, **changes) -> None:
        """Меняет параметры фильтра и пересчитывает видимые строки."""
        begin = getattr(self, "beginFilterChange", None)      # Qt ≥ 6.9
        if begin is not None and hasattr(self, "endFilterChange"):
            begin()
        for name, value in changes.items():
            setattr(self, name, value)
        if begin is not None and hasattr(self, "endFilterChange"):
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self.invalidateFilter()

    # --- настройка фильтров ---
    def set_text(self, text: str) -> None:
        self._apply(_text=text.strip().lower())

    def set_min_rating(self, rating: str | None) -> None:
        self._apply(_min_rank=rating_rank(rating) if rating else None)

    def set_min_ytm(self, value: float | None) -> None:
        self._apply(_min_ytm=value if value and value > 0 else None)

    def set_terms(self, currency: str, frequencies: tuple[int, ...]) -> None:
        self._apply(_currency=currency, _frequencies=frequencies)

    def set_months_range(self, low: int | None, high: int | None) -> None:
        """Месяцев до погашения: от low до high включительно. 0/None — без границы."""
        self._apply(_min_months=low or None, _max_months=high or None)

    # --- логика ---
    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: BondTableModel = self.sourceModel()
        bond = model.bonds()[source_row]
        return self.accepts(bond)

    def accepts(self, bond: Bond) -> bool:
        if self._text and self._text not in f"{bond.name} {bond.isin} {bond.symbol}".lower():
            return False
        if self._min_rank is not None and rating_rank(bond.shown_rating) < self._min_rank:
            return False
        if self._currency and bond.face_unit != self._currency:
            return False
        if self._frequencies and bond.coupon_freq not in self._frequencies:
            return False
        if self._min_ytm is not None and (bond.ytm is None or bond.ytm < self._min_ytm):
            return False
        if self._min_months is not None or self._max_months is not None:
            months = bond.months_to_maturity
            if months is None:
                return False
            if self._min_months is not None and months < self._min_months:
                return False
            if self._max_months is not None and months > self._max_months:
                return False
        return True
