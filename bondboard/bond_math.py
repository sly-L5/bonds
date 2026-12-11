"""Расчёты по облигации: срок до погашения и упрощённая YTM."""
from __future__ import annotations

import math
from datetime import date


def months_left(maturity: date | None, today: date | None = None) -> int | None:
    """Полных месяцев до погашения; если дата уже наступила — 0."""
    if maturity is None:
        return None
    today = today or date.today()
    if maturity <= today:
        return 0
    months = (maturity.year - today.year) * 12 + (maturity.month - today.month)
    if maturity.day < today.day:
        months -= 1
    return max(months, 0)


def _solve_bisection(fn, lo: float, hi: float, iterations: int = 160) -> float | None:
    flo, fhi = fn(lo), fn(hi)
    if math.isnan(flo) or math.isnan(fhi) or flo * fhi > 0:
        return None
    for _ in range(iterations):
        mid = (lo + hi) / 2.0
        fmid = fn(mid)
        if math.isnan(fmid):
            return None
        if abs(fmid) < 1e-11:
            return mid
        if flo * fmid <= 0:
            hi, fhi = mid, fmid
        else:
            lo, flo = mid, fmid
    return (lo + hi) / 2.0


def yield_to_maturity(
    clean_price_pct: float | None,
    coupon_pct: float | None,
    freq: int | None,
    maturity: date | None,
    today: date | None = None,
    next_coupon: date | None = None,
) -> float | None:
    """Эффективная годовая YTM, % годовых.

    При наличии даты ближайшего купона учитывается НКД и календарь купонных
    платежей. Это всё ещё прикладная упрощённая модель: амортизация, оферты и
    будущие изменения плавающего купона не моделируются отдельно.
    """
    if clean_price_pct is None or coupon_pct is None or maturity is None:
        return None
    today = today or date.today()
    if maturity <= today or clean_price_pct <= 0:
        return None

    freq = int(freq or 0)
    if freq <= 0:
        freq = 1

    period_months = max(1, round(12 / freq))
    coupon_cash = coupon_pct / freq

    def add_months(src: date, months: int) -> date:
        total = src.year * 12 + (src.month - 1) + months
        year, month0 = divmod(total, 12)
        month = month0 + 1
        import calendar
        day = min(src.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)

    payment_dates: list[date] = []
    accrued_fraction = 0.0

    if next_coupon is not None and today < next_coupon <= maturity:
        current = next_coupon
        while current < maturity:
            payment_dates.append(current)
            current = add_months(current, period_months)
        if not payment_dates or payment_dates[-1] != maturity:
            payment_dates.append(maturity)
        prev_coupon = add_months(next_coupon, -period_months)
        period_days = max((next_coupon - prev_coupon).days, 1)
        accrued_fraction = min(max((today - prev_coupon).days / period_days, 0.0), 1.0)
    else:
        years = (maturity - today).days / 365.25
        periods = max(1, math.ceil(years * freq - 1e-9))
        # Fallback: равномерный график от текущей даты.
        for k in range(1, periods):
            days = round((365.25 / freq) * k)
            dt = today.fromordinal(today.toordinal() + days)
            if dt < maturity:
                payment_dates.append(dt)
        payment_dates.append(maturity)

    dirty_price = clean_price_pct + coupon_cash * accrued_fraction

    # Для бескупонной бумаги частота не влияет на эффективную доходность.
    if coupon_pct == 0:
        years = (maturity - today).days / 365.25
        if years <= 0:
            return None
        return ((100.0 / clean_price_pct) ** (1.0 / years) - 1.0) * 100.0

    def price_at(period_rate: float) -> float:
        """Приведённая стоимость потока при ставке за период. inf — при переполнении."""
        try:
            log_growth = math.log1p(period_rate)
            total = 0.0
            for dt in payment_dates:
                exponent = max((dt - today).days / 365.25 * freq, 1e-9)
                total += coupon_cash * math.exp(-exponent * log_growth)
            exponent = (maturity - today).days / 365.25 * freq
            return total + 100.0 * math.exp(-exponent * log_growth)
        except (OverflowError, ValueError):
            return math.inf

    root = _solve_bisection(lambda r: price_at(r) - dirty_price, -0.9, 20.0)
    if root is None:
        return None
    return ((1.0 + root) ** freq - 1.0) * 100.0
