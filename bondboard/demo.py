"""Демо-режим: правдоподобные данные без интернета и токена, чтобы оценить интерфейс.
Это НЕ реальные котировки."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from .models import Bond

# symbol, название, ISIN, купон %, выплат в год, годы до погашения, цена, рейтинг, ближайший купон (дней)
_SEED = [
    ("SU26238RMFS4@MISX", "ОФЗ 26238", "RU000A1038V6", 7.10, 2, 15.0, 56.80, "AAA", 40),
    ("SU26243RMFS4@MISX", "ОФЗ 26243", "RU000A10BS63", 9.75, 2, 12.0, 79.40, "AAA", 90),
    ("SU26240RMFS8@MISX", "ОФЗ 26240", "RU000A105RB7", 7.00, 2, 10.0, 66.10, "AAA", 25),
    ("SU26233RMFS5@MISX", "ОФЗ 26233", "RU000A104KU3", 6.10, 2, 9.0, 64.25, "AAA", 60),
    ("SU26244RMFS2@MISX", "ОФЗ 26244", "RU000A10B8S4", 13.25, 2, 13.0, 94.60, "AAA", 110),
    ("SU29024RMFS6@MISX", "ОФЗ 29024", "RU000A107UG1", 12.50, 2, 2.0, 97.30, "AAA", 75),
    ("RU000A10AAA1@MISX", "Корпорация А 001P-05", "RU000A10AAA1", 21.00, 12, 1.5, 98.20, "A+", 12),
    ("RU000A10AAB9@MISX", "Корпорация Б БО-03", "RU000A10AAB9", 19.50, 4, 2.4, 96.70, "BBB", 33),
    ("RU000A10AAC7@MISX", "Корпорация В 002P-02", "RU000A10AAC7", 24.00, 12, 1.1, 93.10, "BB+", 8),
    ("RU000A10AAD5@MISX", "Корпорация Г БО-П07", "RU000A10AAD5", 26.50, 12, 0.9, 89.40, "B+", 17),
    ("RU000A10AAE3@MISX", "Корпорация Д 001P-01", "RU000A10AAE3", 17.00, 2, 3.2, 100.20, "", 70),
]

_FACE = 1000.0


def make_demo_bonds() -> list[Bond]:
    today = date.today()
    bonds: list[Bond] = []
    for sym, name, isin, coupon, freq, years, price, rating, nxt in _SEED:
        bonds.append(Bond(
            symbol=sym, name=name, isin=isin, board="DEMO",
            face_value=_FACE, face_unit="RUB",
            coupon_rate=coupon, coupon_freq=freq,
            maturity=today + timedelta(days=int(years * 365.25)),
            next_coupon=today + timedelta(days=nxt),
            last=price, bid=round(price - 0.05, 2), ask=round(price + 0.05, 2),
            bid_volume=random.randint(1, 500) * 10, ask_volume=random.randint(1, 500) * 10,
            change_pct=0.0, rating=rating,
            updated=datetime.now().strftime("%H:%M:%S"),
        ))
    return bonds


def random_quotes(bonds: list[Bond], count: int = 3) -> dict[str, dict]:
    """Небольшие случайные движения цен у нескольких бумаг."""
    out: dict[str, dict] = {}
    for b in random.sample(bonds, k=min(count, len(bonds))):
        step = random.choice([-0.15, -0.10, -0.05, 0.0, 0.05, 0.10, 0.15])
        last = round((b.last or 100.0) + step, 2)
        out[b.symbol] = {
            "last": last, "bid": round(last - 0.05, 2), "ask": round(last + 0.05, 2),
            "bid_volume": random.randint(1, 500) * 10, "ask_volume": random.randint(1, 500) * 10,
            "change_pct": round(b.change_pct + step / last * 100, 2) if b.change_pct is not None else 0.0,
            "updated": datetime.now().strftime("%H:%M:%S"),
        }
    return out
