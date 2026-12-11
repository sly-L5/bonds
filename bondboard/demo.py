"""Демо-источник: правдоподобные данные без токена, чтобы можно было
оценить интерфейс. Это НЕ реальные котировки."""
from __future__ import annotations

import random
from datetime import date, datetime
from decimal import Decimal

from .models import Bond

# symbol, name, isin, coupon %, выплат в год, погашение, цена, рейтинг, количество
_SEED = [
    ("SU26238RMFS4@MISX", "ОФЗ 26238",  "RU000A1038V6", "7.10",  2, date(2041, 5, 15),  "56.80", "ruAAA", 120),
    ("SU26243RMFS4@MISX", "ОФЗ 26243",  "RU000A10BS63", "9.75",  2, date(2038, 5, 19),  "95.40", "ruAAA", 50),
    ("SU26240RMFS8@MISX", "ОФЗ 26240",  "RU000A105RB7", "7.00",  2, date(2036, 7, 30),  "78.10", "ruAAA", None),
    ("SU26233RMFS5@MISX", "ОФЗ 26233",  "RU000A104KU3", "6.10",  2, date(2035, 7, 18),  "71.25", "ruAAA", None),
    ("SU26244RMFS2@MISX", "ОФЗ 26244",  "RU000A10B8S4", "13.25", 2, date(2039, 3, 15),  "104.60", "ruAAA", 30),
    ("SU29024RMFS6@MISX", "ОФЗ 29024",  "RU000A107UG1", "12.50", 2, date(2028, 10, 4),  "97.30", "ruAAA", None),
    ("SU52005RMFS0@MISX", "ОФЗ 52005",  "RU000A1099B3", "0.00",  1, date(2029, 6, 13),  "62.10", "ruAAA", None),
    ("RU000A10AAA1@MISX", "Корпоративная облигация А", "RU000A10AAA1", "15.00", 12, date(2027, 3, 22), "100.20", "ruAA+", 200),
]


def make_demo_bonds() -> list[Bond]:
    bonds = []
    for sym, name, isin, coupon, freq, mat, px, rating, qty in _SEED:
        p = Decimal(px)
        bonds.append(Bond(
            symbol=sym, name=name, isin=isin, coupon=Decimal(coupon), coupon_freq=freq,
            maturity=mat, rating=rating, quantity=qty,
            last=p, close=p, bid=p - Decimal("0.05"), ask=p + Decimal("0.05"),
            updated=datetime.now().strftime("%H:%M:%S"),
        ))
    return bonds


def random_quote(b: Bond) -> dict:
    step = Decimal(random.choice(["-0.15", "-0.10", "-0.05", "0", "0.05", "0.10", "0.15"]))
    last = (b.last or Decimal("100")) + step
    return {
        "last": last, "bid": last - Decimal("0.05"), "ask": last + Decimal("0.05"),
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }
