from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .bond_math import months_left, yield_to_maturity

MAX_SANE_YTM = 100.0  # выше — не доходность, а артефакт: погашение через дни или дефолтная бумага


@dataclass
class Bond:
    symbol: str                      # тикер@MIC, например SU26238RMFS4@MISX
    name: str = ""
    isin: str = ""
    board: str = ""

    # Справочные данные (MOEX ISS)
    face_value: float | None = None
    face_unit: str = ""
    maturity: date | None = None
    coupon_rate: float | None = None     # годовая ставка купона, % от номинала
    coupon_value: float | None = None    # размер текущего купона, в валюте номинала
    coupon_freq: int | None = None       # выплат в год
    next_coupon: date | None = None
    prev_price: float | None = None      # цена предыдущего дня, % от номинала

    # Котировки (% от номинала)
    bid: float | None = None
    ask: float | None = None
    last: float | None = None
    bid_volume: int | None = None
    ask_volume: int | None = None
    change_pct: float | None = None      # изменение цены за день, %
    updated: str = ""
    trade_time: str = ""

    # Внешние оценки доходности
    coupon_source: str = "Ставка MOEX"
    ytm_moex: float | None = None

    # Рейтинг: из Smart-Lab; ручной ввод пользователя важнее
    rating: str = ""
    manual_rating: str = ""

    # Вычисляемое (обновляется в recalc)
    ytm: float | None = None
    ytm_source: str = ""
    real_yield: float | None = None

    def __post_init__(self) -> None:
        self.recalc()

    # --- производные значения ---
    @property
    def shown_rating(self) -> str:
        return self.manual_rating or self.rating

    @property
    def price(self) -> float | None:
        """Цена для расчётов: последняя сделка → середина спреда → цена вчера."""
        if self.last:
            return self.last
        if self.bid and self.ask:
            return (self.bid + self.ask) / 2.0
        return self.ask or self.bid or self.prev_price

    @property
    def months_to_maturity(self) -> int | None:
        return months_left(self.maturity)

    @property
    def effective_coupon_rate(self) -> float | None:
        """Ставка из справочника имеет приоритет над приближением по выплате."""
        if self.coupon_rate is not None:
            return self.coupon_rate
        if self.coupon_value and self.face_value and self.coupon_freq:
            return self.coupon_value * self.coupon_freq / self.face_value * 100.0
        return None

    def recalc(self) -> None:
        self.ytm, self.ytm_source, self.real_yield = None, "", None
        if not self.ask:
            return
        coupon = self.effective_coupon_rate
        if coupon is not None:
            self.real_yield = round(coupon / self.ask * 100.0, 2)
        if not self.last:
            return
        if self.board != "DEMO":
            # В боевом режиме используем только биржевую доходность последней сделки.
            if self.ytm_moex is not None and abs(self.ytm_moex) <= MAX_SANE_YTM:
                self.ytm, self.ytm_source = self.ytm_moex, "MOEX"
            return
        if coupon is not None and self.maturity:
            estimate = yield_to_maturity(self.last, coupon, self.coupon_freq, self.maturity,
                                         next_coupon=self.next_coupon)
            if estimate is not None and abs(estimate) <= MAX_SANE_YTM:
                self.ytm, self.ytm_source = estimate, "расчёт по цене"

    # --- обновления ---
    def apply_quote(self, q: dict) -> bool:
        """Применяет котировку. True, если что-то изменилось."""
        changed = False
        for key in ("bid", "ask", "last", "bid_volume", "ask_volume", "change_pct", "updated", "trade_time"):
            if key in q and getattr(self, key) != q[key]:
                setattr(self, key, q[key])
                changed = True
        if "last" in q and "moex_yield" not in q and self.ytm_moex is not None:
            self.ytm_moex = None
            changed = True
        if "moex_yield" in q and q["moex_yield"] != self.ytm_moex:
            self.ytm_moex = q["moex_yield"]
            changed = True
        if changed:
            self.recalc()
        return changed
