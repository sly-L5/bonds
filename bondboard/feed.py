"""Фоновая загрузка данных: Smart-Lab (рейтинги) + MOEX ISS (справочник и цены)
+ Finam (необязательно: ограничивает список бумагами, доступными в Finam)."""
from __future__ import annotations

import threading
from datetime import date, datetime

import requests
from PySide6.QtCore import QThread, Signal

from . import moex, smartlab
from .demo import make_demo_bonds, random_quotes
from .finam_api import FinamClient, FinamError
from .models import Bond
from . import log as _log
from .net import ResponseError, describe_error, make_session
from .validate import QuoteGuard, clean_securities

log = _log.get("feed")

REFRESH_SEC = 10          # период обновления котировок
RETRY_MIN_SEC = 5         # пауза после ошибки (растёт до RETRY_MAX_SEC)
RETRY_MAX_SEC = 60


def _iso_to_date(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def build_bonds(
    securities: dict[str, dict],
    market: dict[str, dict],
    sl_data: dict[str, dict],
    finam_assets: list[dict] | None = None,
    only_tickers: set[str] | None = None,
    today: date | None = None,
) -> list[Bond]:
    """Собирает список облигаций из трёх источников. Чистая функция — удобно тестировать."""
    today = today or date.today()
    finam_by_isin: dict[str, dict] | None = None
    if finam_assets is not None:
        finam_by_isin = {str(a.get("isin", "")).upper(): a for a in finam_assets if a.get("isin")}

    bonds: list[Bond] = []
    seen_isins: set[str] = set()
    skipped = {"не в списке Finam": 0, "погашена": 0, "нет цены": 0, "дубль ISIN": 0, "вне BOND_SYMBOLS": 0}
    for secid, sec in securities.items():
        isin = sec.get("isin", "")
        if only_tickers is not None and secid.upper() not in only_tickers:
            skipped["вне BOND_SYMBOLS"] += 1
            continue
        if isin and isin in seen_isins:      # одна бумага на двух досках — берём первую
            skipped["дубль ISIN"] += 1
            continue

        symbol = f"{secid}@MISX"
        name = sec.get("name", "")
        if finam_by_isin is not None:
            asset = finam_by_isin.get(isin)
            if asset is None:
                skipped["не в списке Finam"] += 1
                continue
            symbol = str(asset.get("symbol") or symbol)
            name = name or str(asset.get("name") or "")

        sl = sl_data.get(isin, {})
        maturity = sec.get("maturity") or _iso_to_date(sl.get("maturity"))
        if maturity is not None and maturity <= today:
            skipped["погашена"] += 1
            continue                           # уже погашена

        quote = market.get(secid, {})
        coupon_rate = sec.get("coupon_rate")
        if coupon_rate is None and sl.get("coupon_rate"):
            coupon_rate = sl["coupon_rate"]

        bond = Bond(
            symbol=symbol, name=name or secid, isin=isin, board=sec.get("board", ""),
            face_value=sec.get("face_value"), face_unit=sec.get("face_unit", ""),
            maturity=maturity, coupon_rate=coupon_rate,
            coupon_value=sec.get("coupon_value"),
            coupon_freq=sec.get("coupon_freq") or sl.get("freq"),
            next_coupon=sec.get("next_coupon") or _iso_to_date(sl.get("next_coupon")),
            prev_price=sec.get("prev_price"),
            rating=sl.get("rating", ""),
            coupon_source="Ставка MOEX" if sec.get("coupon_rate") is not None else "Ставка Smart-Lab",
            bid=quote.get("bid"), ask=quote.get("ask"), last=quote.get("last"),
            bid_volume=quote.get("bid_volume"), ask_volume=quote.get("ask_volume"),
            change_pct=quote.get("change_pct"), ytm_moex=quote.get("moex_yield"),
            updated=quote.get("updated", ""), trade_time=quote.get("trade_time", ""),
        )
        if bond.price is None:                 # нет ни цены, ни котировок — показывать нечего
            skipped["нет цены"] += 1
            continue
        if isin:
            seen_isins.add(isin)
        bonds.append(bond)
    log.info("Сборка списка: в таблицу %d бумаг; пропущено: %s", len(bonds),
             ", ".join(f"{k} {v}" for k, v in skipped.items() if v) or "ничего")
    return bonds


def book_note(quotes: dict[str, dict]) -> tuple[int, str]:
    """Сколько бумаг с заявками (бид/аск) и пояснение для статуса. Вне торгов MOEX их не публикует."""
    with_book = sum(1 for q in quotes.values() if q.get("bid") or q.get("ask"))
    if quotes and with_book == 0:
        return 0, " · нет заявок в данных MOEX · доходность скрыта"
    return with_book, ""


class FeedWorker(QThread):
    loaded = Signal(list)      # list[Bond] — полный список (после загрузки)
    quotes = Signal(dict)      # {symbol: {bid, ask, last, ...}} — обновления котировок
    status = Signal(str, str)  # (состояние: ok|warn|error|demo|busy, текст)

    def __init__(self, secret: str | None, only_tickers: list[str] | None = None,
                 demo: bool = False, force_refresh: bool = False) -> None:
        super().__init__()
        self.secret = secret or ""
        self.only = {t.strip().split("@")[0].upper() for t in (only_tickers or []) if t.strip()} or None
        self.demo = demo
        self.force_refresh = force_refresh
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # ---------- основной цикл ----------
    def run(self) -> None:
        log.info("Поток загрузки запущен (демо=%s, токен Finam=%s)", self.demo, bool(self.secret))
        try:
            if self.demo:
                self._run_demo()
            else:
                self._run_live()
        except Exception as exc:  # noqa: BLE001 — поток не должен падать молча
            log.exception("Необработанный сбой потока загрузки")
            if not self.stopped:
                self.status.emit("error", f"Сбой загрузки: {type(exc).__name__}: {exc}")

    def _run_demo(self) -> None:
        bonds = make_demo_bonds()
        self.loaded.emit(bonds)
        self.status.emit("demo", "Демо-режим: данные не настоящие")
        while not self._stop.wait(0.9):
            self.quotes.emit(random_quotes(bonds))

    def _retry(self, what: str, func):
        """Выполняет func, пока не получится (с растущей паузой). None — если остановили."""
        delay = RETRY_MIN_SEC
        while not self.stopped:
            try:
                return func()
            except (requests.RequestException, ResponseError, smartlab.SmartLabError) as exc:
                log.warning("%s: сбой загрузки, попытка повторить: %s", what, exc)
                text = describe_error(exc) if isinstance(exc, requests.RequestException) else str(exc)
                self.status.emit("error", f"{what}: {text}. Повтор через {delay} с…")
                if self._stop.wait(delay):
                    return None
                delay = min(delay * 2, RETRY_MAX_SEC)
        return None

    def _run_live(self) -> None:
        session = make_session()

        # 1) Рейтинги (необязательно: без них бумаги показываются без рейтинга)
        self.status.emit("busy", "Загружаю рейтинги со Smart-Lab…")
        sl_data: dict[str, dict] = {}
        try:
            sl_data, how = smartlab.load_smartlab(
                force=self.force_refresh,
                progress=lambda page, n: self.status.emit("busy", f"Smart-Lab: страница {page}, бумаг {n}…"),
                should_stop=lambda: self.stopped,
            )
            sl_note = f"Smart-Lab: {len(sl_data)} ({how})"
        except smartlab.SmartLabError as exc:
            sl_note = f"Smart-Lab недоступен ({exc}) — рейтинги не загружены"
        if self.stopped:
            return

        # 2) Список бумаг Finam (необязательно)
        finam_assets = None
        finam_note = ""
        if self.secret:
            self.status.emit("busy", "Загружаю список облигаций Finam…")
            try:
                finam_assets = FinamClient(self.secret).list_bonds()
                finam_note = f" · Finam: {len(finam_assets)}"
            except FinamError as exc:
                finam_note = f" · Finam: {exc} — показываю все бумаги MOEX"
        if self.stopped:
            return

        # 3) MOEX: справочник и цены (обязательно)
        self.status.emit("busy", "Загружаю справочник и цены с MOEX…")
        securities = self._retry("MOEX", lambda: moex.fetch_securities(session))
        if securities is None:
            return
        securities, _ = clean_securities(securities)
        market = self._retry("MOEX", lambda: moex.fetch_market(session))
        if market is None:
            return
        guard = QuoteGuard()
        market = guard.check(market, "MOEX котировки (первичные)") or {}
        with_book, closed_note = book_note(market)
        log.info("Бид/аск: есть у %d из %d бумаг%s", with_book, len(market),
                 "" if with_book else " (торги закрыты или заявок нет)")

        bonds = build_bonds(securities, market, sl_data, finam_assets, self.only)
        log.info("Передаю в таблицу %d бумаг", len(bonds))
        self.loaded.emit(bonds)
        degraded = "недоступен" in sl_note or "показываю все" in finam_note
        self.status.emit("warn" if degraded else "ok",
                         f"{sl_note}{finam_note} · бумаг: {len(bonds)}{closed_note}")
        if self.stopped:
            return

        # 4) Обновление котировок
        secid_to_symbol = {b.symbol.split("@")[0]: b.symbol for b in bonds}
        empty_quote = dict(ask=None, bid=None, last=None, ask_volume=None, bid_volume=None,
                           moex_yield=None, trade_time="", change_pct=None, updated="")
        clear_book = {symbol: {"ask": None, "bid": None, "ask_volume": None, "bid_volume": None}
                      for symbol in secid_to_symbol.values()}
        failures = 0
        while not self._stop.wait(REFRESH_SEC if not failures else min(RETRY_MIN_SEC * failures, RETRY_MAX_SEC)):
            try:
                fresh = moex.fetch_market(session)
            except (requests.RequestException, ResponseError) as exc:
                failures += 1
                text = describe_error(exc) if isinstance(exc, requests.RequestException) else str(exc)
                self.quotes.emit(clear_book)
                self.status.emit("error", f"MOEX: {text}. Показаны последние цены, повторяю…")
                continue
            failures = 0
            checked = guard.check(fresh)
            if checked is None:
                self.quotes.emit(clear_book)
                self.status.emit("warn", "MOEX вернул неполные данные — оставляю прежние цены")
                continue
            batch = {symbol: checked.get(secid, empty_quote)
                     for secid, symbol in secid_to_symbol.items()}
            if batch:
                self.quotes.emit(batch)
            with_book, closed_note = book_note(checked)
            log.info("Котировки: в таблицу передано %d обновлений; бид/аск есть у %d бумаг",
                     len(batch), with_book)
            self.status.emit("ok", f"Котировки обновлены в {datetime.now():%H:%M:%S}{closed_note}")
