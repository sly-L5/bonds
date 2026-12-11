"""Проверка и очистка данных между сервером и таблицей.

Путь данных: сервер → перехват ответа (net.get_checked) → разбор (moex/smartlab)
→ **проверка здесь** → список Bond → таблица. В таблицу попадают только значения,
прошедшие проверку; всё сомнительное отбрасывается и записывается в лог с причиной.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from . import log as _log
from .ratings import normalize_rating

log = _log.get("validate")

ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}\d$")

MAX_PRICE = 1000.0          # цена в % от номинала; выше — почти наверняка мусор
MAX_COUPON_PCT = 100.0
MAX_YIELD_PCT = 1000.0
MAX_PRICE_JUMP = 0.5        # скачок цены между двумя обновлениями > 50% — подозрительно
MIN_BATCH_SHARE = 0.5       # ответ короче 50% предыдущего — считаем неполным
MIN_YEAR, MAX_YEAR = 2000, 2200


_last_summary: dict[str, str] = {}   # what → прошлая сводка, чтобы не повторять одно и то же


class Report:
    """Счётчик принятых/отклонённых записей с причинами — для одной строки в логе."""

    def __init__(self, what: str) -> None:
        self.what = what
        self.accepted = 0
        self.rejected = 0
        self.fixed = Counter()       # поле → сколько значений обнулено/исправлено
        self.examples: list[str] = []

    def fix(self, field: str, key: str, value, reason: str) -> None:
        self.fixed[f"{field}: {reason}"] += 1
        if len(self.examples) < 5:
            self.examples.append(f"{key}.{field}={value!r} — {reason}")

    def reject(self, key: str, reason: str) -> None:
        self.rejected += 1
        self.fixed[f"запись отброшена: {reason}"] += 1
        if len(self.examples) < 5:
            self.examples.append(f"{key} отброшена — {reason}")

    def log_summary(self) -> None:
        if not self.fixed:
            log.info("%s: проверка пройдена, записей %d, замечаний нет", self.what, self.accepted)
            return
        details = "; ".join(f"{k} ×{n}" for k, n in self.fixed.most_common())
        text = f"принято {self.accepted}, отброшено {self.rejected}. Замечания: {details}"
        repeat = _last_summary.get(self.what) == text
        _last_summary[self.what] = text
        # одинаковые замечания в каждом цикле обновления — только на уровне DEBUG
        log.log(_log.logging.DEBUG if repeat else _log.logging.WARNING, "%s: %s%s", self.what, text,
                " (без изменений)" if repeat else "")
        for ex in self.examples:
            log.debug("%s: пример: %s", self.what, ex)


# ───────────────────────── отдельные значения ─────────────────────────
def _num_in(value, low: float, high: float, *, strict_low: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    if value != value:                                    # NaN
        return False
    return (value > low if strict_low else value >= low) and value <= high


def _date_ok(value) -> bool:
    return isinstance(value, date) and MIN_YEAR <= value.year <= MAX_YEAR


# ───────────────────────── справочник MOEX ─────────────────────────
def clean_securities(raw: dict[str, dict]) -> tuple[dict[str, dict], Report]:
    rep = Report("MOEX справочник")
    out: dict[str, dict] = {}
    for secid, rec in raw.items():
        if not secid or not isinstance(rec, dict):
            rep.reject(str(secid), "нет тикера")
            continue
        r = dict(rec)

        isin = str(r.get("isin") or "").upper()
        if isin and not ISIN_RE.match(isin):
            rep.fix("isin", secid, isin, "неверный формат ISIN")
            isin = ""
        r["isin"] = isin

        if r.get("face_value") is not None and not _num_in(r["face_value"], 0, 1e9, strict_low=True):
            rep.fix("face_value", secid, r["face_value"], "номинал вне допустимого диапазона")
            r["face_value"] = None
        if r.get("maturity") is not None and not _date_ok(r["maturity"]):
            rep.fix("maturity", secid, r["maturity"], "нереальная дата погашения")
            r["maturity"] = None
        if r.get("next_coupon") is not None and not _date_ok(r["next_coupon"]):
            rep.fix("next_coupon", secid, r["next_coupon"], "нереальная дата купона")
            r["next_coupon"] = None
        if r.get("coupon_rate") is not None and not _num_in(r["coupon_rate"], 0, MAX_COUPON_PCT):
            rep.fix("coupon_rate", secid, r["coupon_rate"], f"купон вне 0…{MAX_COUPON_PCT:g}%")
            r["coupon_rate"] = None
        if r.get("coupon_value") is not None and not _num_in(r["coupon_value"], 0, 1e9, strict_low=True):
            rep.fix("coupon_value", secid, r["coupon_value"], "размер купона вне диапазона")
            r["coupon_value"] = None
        freq = r.get("coupon_freq")
        if freq is not None and not (isinstance(freq, int) and 1 <= freq <= 12):
            rep.fix("coupon_freq", secid, freq, "частота вне 1…12")
            r["coupon_freq"] = None
        if r.get("prev_price") is not None and not _num_in(r["prev_price"], 0, MAX_PRICE, strict_low=True):
            rep.fix("prev_price", secid, r["prev_price"], "цена вне диапазона")
            r["prev_price"] = None

        out[secid] = r
        rep.accepted += 1
    rep.log_summary()
    return out, rep


# ───────────────────────── котировки MOEX ─────────────────────────
def clean_quote(secid: str, q: dict, rep: Report) -> dict:
    """Проверяет одну котировку; сомнительные поля обнуляет."""
    r = dict(q)
    for field in ("bid", "ask", "last"):
        v = r.get(field)
        if v is not None and not _num_in(v, 0, MAX_PRICE, strict_low=True):
            rep.fix(field, secid, v, f"цена вне 0…{MAX_PRICE:g}")
            r[field] = None
    if r.get("bid") is not None and r.get("ask") is not None and r["bid"] > r["ask"]:
        rep.fix("bid/ask", secid, (r["bid"], r["ask"]), "перекрещённый спред (бид > аск)")
        r["bid"] = r["ask"] = None
    for field in ("bid_volume", "ask_volume"):
        v = r.get(field)
        if v is not None and not (isinstance(v, int) and v >= 0):
            rep.fix(field, secid, v, "некорректный объём")
            r[field] = None
    v = r.get("change_pct")
    if v is not None and not _num_in(v, -100, 100):
        rep.fix("change_pct", secid, v, "изменение вне ±100%")
        r["change_pct"] = None
    v = r.get("moex_yield")
    if v is not None and not _num_in(v, 0, MAX_YIELD_PCT, strict_low=True):
        rep.fix("moex_yield", secid, v, "доходность вне диапазона")
        r["moex_yield"] = None
    return r


class QuoteGuard:
    """Проверяет котировки и хранит предыдущие значения: ловит неполные ответы и
    нереальные скачки цены. Один экземпляр на загрузку."""

    def __init__(self) -> None:
        self._prev_last: dict[str, float] = {}
        self._pending: dict[str, float] = {}   # отклонённое значение, ждёт подтверждения
        self._prev_count = 0

    def check(self, raw: dict[str, dict], what: str = "MOEX котировки") -> dict[str, dict] | None:
        """Возвращает проверенный пакет или None, если весь ответ не заслуживает доверия."""
        if self._prev_count >= 100 and len(raw) < self._prev_count * MIN_BATCH_SHARE:
            log.error("%s: ответ неполный (%d записей против %d ранее) — отбрасываю целиком, "
                      "в таблице остаются прежние цены", what, len(raw), self._prev_count)
            return None

        rep = Report(what)
        out: dict[str, dict] = {}
        for secid, q in raw.items():
            if not isinstance(q, dict):
                rep.reject(str(secid), "запись не словарь")
                continue
            clean = clean_quote(secid, q, rep)
            last, prev = clean.get("last"), self._prev_last.get(secid)
            if last is not None and prev is not None and abs(last / prev - 1) > MAX_PRICE_JUMP:
                pending = self._pending.get(secid)
                if pending is not None and abs(last / pending - 1) < 0.01:
                    # то же значение пришло второй раз подряд — это не сбой, цена правда сдвинулась
                    log.info("%s: %s: цена %s→%s подтверждена повторно, принимаю", what, secid, prev, last)
                    self._prev_last[secid] = last
                    self._pending.pop(secid, None)
                else:
                    rep.fix("last", secid, f"{prev}→{last}", f"скачок цены более {MAX_PRICE_JUMP:.0%}")
                    self._pending[secid] = last
                    clean["last"] = None
                    clean["change_pct"] = None
            elif last is not None:
                self._prev_last[secid] = last
                self._pending.pop(secid, None)
            out[secid] = clean
            rep.accepted += 1

        self._prev_count = len(raw)
        rep.log_summary()
        return out


# ───────────────────────── Smart-Lab ─────────────────────────
def clean_smartlab(raw: dict[str, dict]) -> tuple[dict[str, dict], Report]:
    rep = Report("Smart-Lab")
    out: dict[str, dict] = {}
    for isin, rec in raw.items():
        isin = str(isin).upper()
        if not ISIN_RE.match(isin) or not isinstance(rec, dict):
            rep.reject(isin, "неверный ISIN")
            continue
        r = dict(rec)
        r["rating"] = normalize_rating(r.get("rating"))
        if r.get("yield") is not None and not _num_in(r["yield"], -50, MAX_YIELD_PCT):
            rep.fix("yield", isin, r["yield"], "доходность вне диапазона")
            r["yield"] = None
        if r.get("coupon_rate") is not None and not _num_in(r["coupon_rate"], 0, MAX_COUPON_PCT):
            rep.fix("coupon_rate", isin, r["coupon_rate"], "купон вне диапазона")
            r["coupon_rate"] = None
        if r.get("price") is not None and not _num_in(r["price"], 0, MAX_PRICE, strict_low=True):
            rep.fix("price", isin, r["price"], "цена вне диапазона")
            r["price"] = None
        out[isin] = r
        rep.accepted += 1
    rep.log_summary()
    return out, rep
