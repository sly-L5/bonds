from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .bond_math import months_left, yield_to_maturity


@dataclass
class Bond:
    symbol: str
    name: str = ""
    isin: str = ""

    # Справочные данные (MOEX ISS)
    face_value: Decimal | None = None
    face_unit: str = ""  # "RUB", "USD", ...
    maturity: date | None = None
    coupon_rate: Decimal | None = None  # ставка купона, %
    coupon_freq: int | None = None  # выплат в год

    # Котировки (MOEX ISS)
    bid: Decimal | None = None
    ask: Decimal | None = None
    last: Decimal | None = None
    prev_last: Decimal | None = None
    close: Decimal | None = None
    bid_volume: int | None = None
    ask_volume: int | None = None

    # Купон
    coupon: Decimal | None = None
    next_coupon: date | None = None

    # Прочее
    quantity: int | None = None
    rating: str = ""
    updated: str = ""

    # YTM со Smart-Lab
    ytm_smartlab: float | None = None

    @property
    def change_pct(self) -> Decimal | None:
        if self.last is None or self.close in (None, Decimal("0")):
            return None
        return (self.last - self.close) / self.close * 100

    @property
    def months_to_maturity(self) -> int | None:
        return months_left(self.maturity)

    # --- Стандартная доходность к погашению ---
    @property
    def ytm(self) -> float | None:
        if self.last is not None and self.coupon is not None and self.maturity is not None:
            return yield_to_maturity(
                float(self.last),
                float(self.coupon),
                self.coupon_freq,
                self.maturity,
                next_coupon=self.next_coupon,
            )
        return self.ytm_smartlab

    # --- Новая реальная доходность (РД = Номинал * Купон / АСК) ---
    @property
    def real_yield(self) -> float | None:
        if (self.face_value is not None
                and self.coupon_rate is not None
                and self.ask is not None
                and self.ask > 0):

            face = float(self.face_value)
            coupon_rub = face * (float(self.coupon_rate) / 100.0)
            ask_rub = face * (float(self.ask) / 100.0)

            if ask_rub > 0:
                return round((coupon_rub / ask_rub) * 100.0, 2)
        return None

    def apply_quote(self, q: dict) -> None:
        new_last = q.get("last")
        if new_last is not None:
            self.prev_last = self.last
            self.last = new_last
        for key in ("bid", "ask", "close", "bid_volume", "ask_volume"):
            if q.get(key) is not None:
                setattr(self, key, q[key])
        if q.get("timestamp"):
            self.updated = str(q["timestamp"])

    def apply_details(self, d: dict) -> None:
        for key in ("name", "isin", "maturity", "coupon", "coupon_freq",
                    "next_coupon", "face_value", "face_unit",
                    "coupon_rate"):
            if key in d and d[key] is not None and d[key] != "":
                setattr(self, key, d[key])
        if d.get("rating") and not self.rating:
            self.rating = d["rating"]