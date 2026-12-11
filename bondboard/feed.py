"""Фоновый поток загрузки данных."""
from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

from PySide6.QtCore import QThread, Signal

from .demo import make_demo_bonds, random_quote
from .finam_api import FinamClient, FinamError
from .models import Bond


RATING_ORDER = {
    "AAA": 20, "AA+": 19, "AA": 18, "AA-": 17,
    "A+": 16,  "A": 15,   "A-": 14,
    "BBB+": 13, "BBB": 12, "BBB-": 11,
    "BB+": 10, "BB": 9,   "BB-": 8,
    "B+": 7,   "B": 6,    "B-": 5,
    "CCC": 4,  "CC": 3,   "C": 2,  "D": 1,
}

MIN_RATING = "B-"
MIN_YTM = 15.0

REFRESH_QUOTES_SEC = 10       # цикл обновления
ORDERBOOK_BATCH = 100         # сколько бумаг стакана за один цикл
ORDERBOOK_THREADS = 8         # параллельных запросов к MOEX


def rating_rank(rating: str) -> int:
    if not rating:
        return 0
    r = str(rating).upper().replace("RU", "").replace(" ", "").strip()
    return RATING_ORDER.get(r, 0)


def _to_decimal(v):
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _to_int(v):
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _parse_date(s):
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


class FeedWorker(QThread):
    loaded = Signal(list)
    details = Signal(str, dict)
    quote = Signal(str, dict)
    status = Signal(str, str)

    def __init__(self, secret: str | None, symbols: list[str] | None = None, demo: bool = False):
        super().__init__()
        self.secret, self.symbols, self.demo = secret, symbols or [], demo
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            if self.demo:
                self._run_demo()
            else:
                self._run_live()
        except FinamError as e:
            self.status.emit("error", str(e))
        except Exception as e:  # noqa: BLE001
            self.status.emit("error", f"{type(e).__name__}: {e}")

    def _run_demo(self) -> None:
        bonds = make_demo_bonds()
        self.loaded.emit(bonds)
        self.status.emit("demo", "Демо-режим: данные не настоящие")
        while not self._stop:
            for b in random.sample(bonds, k=3):
                self.quote.emit(b.symbol, random_quote(b))
            self.msleep(900)

    def _run_live(self) -> None:
        from .ratings import fetch_smartlab_data_cached
        from .moex_quotes import fetch_all_quotes, fetch_orderbook

        client = FinamClient(self.secret or "")

        # 1) Smart-Lab
        self.status.emit("ok", "Загружаю рейтинги со Smart-Lab…")
        smartlab = fetch_smartlab_data_cached()
        self.status.emit("ok", f"Рейтингов со Smart-Lab: {len(smartlab)}")

        # 2) Finam
        self.status.emit("ok", "Загружаю список облигаций из Finam…")
        if self.symbols:
            assets = [{"symbol": s} for s in self.symbols]
        else:
            assets = client.list_bonds()

        # 3) MOEX ISS — справочник и цены
        self.status.emit("ok", "Загружаю данные с MOEX ISS…")
        moex = fetch_all_quotes()
        self.status.emit("ok", f"MOEX ISS: {len(moex)} инструментов")

        # 4) Сборка
        min_rank = rating_rank(MIN_RATING)
        bonds: list[Bond] = []
        no_isin = 0
        no_smartlab = 0
        skipped_rating = 0
        skipped_ytm = 0

        for a in assets:
            if not a.get("symbol"):
                continue
            isin = str(a.get("isin", "")).upper()
            if not isin:
                no_isin += 1
                continue

            sl = smartlab.get(isin)
            if not sl:
                no_smartlab += 1
                continue

            rating = sl.get("rating", "")
            ytm = sl.get("yield")
            rk = rating_rank(rating)
            if rk != 0 and rk < min_rank:
                skipped_rating += 1
                continue
            if ytm is not None and ytm < MIN_YTM:
                skipped_ytm += 1
                continue

            secid = a.get("symbol", "").split("@")[0].upper()
            mq = moex.get(secid, {})

            bonds.append(Bond(
                symbol=a.get("symbol", ""),
                name=a.get("name", "") or mq.get("shortname", ""),
                isin=isin,
                rating=rating,
                ytm_smartlab=ytm,
                face_value=mq.get("face_value"),
                face_unit=mq.get("face_unit", ""),
                maturity=_parse_date(mq.get("matdate")),
                coupon_rate=mq.get("coupon_percent"),
                coupon_freq=mq.get("coupon_freq"),
                bid=_to_decimal(mq.get("bid")),
                ask=_to_decimal(mq.get("ask")),
                last=_to_decimal(mq.get("last")),
                close=_to_decimal(mq.get("close")),
                bid_volume=None,
                ask_volume=None,
            ))

        # 5) Отдаём в UI
        self.loaded.emit(bonds)
        self.status.emit(
            "ok",
            f"Показано {len(bonds)} из {len(assets)} · "
            f"нет ISIN: {no_isin} · нет на Smart-Lab: {no_smartlab} · "
            f"отсеяно по рейтингу: {skipped_rating} · по YTM: {skipped_ytm}"
        )

        # 6) Карта secid → symbol для эмитов
        secid_to_symbol = {b.symbol.split("@")[0].upper(): b.symbol for b in bonds}
        secids = list(secid_to_symbol.keys())
        rotation_idx = 0

        # 7) Цикл обновления
        while not self._stop:
            # ─── 7a. Быстрое обновление цен (1-2 запроса) ───
            try:
                quotes = fetch_all_quotes()
            except Exception as e:
                self.status.emit("error", f"MOEX ISS: {e}")
                quotes = {}

            for secid, sym in secid_to_symbol.items():
                q = quotes.get(secid)
                if not q:
                    continue
                payload = {
                    "bid": _to_decimal(q.get("bid")),
                    "ask": _to_decimal(q.get("ask")),
                    "last": _to_decimal(q.get("last")),
                    "close": _to_decimal(q.get("close")),
                }
                if any(v is not None for v in payload.values()):
                    self.quote.emit(sym, payload)

            # ─── 7b. Обновление стакана (батч в ротации) ───
            batch: list[str] = []
            if secids:
                end = rotation_idx + ORDERBOOK_BATCH
                if end <= len(secids):
                    batch = secids[rotation_idx:end]
                else:
                    batch = secids[rotation_idx:] + secids[:end - len(secids)]
                rotation_idx = end % len(secids)

                with ThreadPoolExecutor(max_workers=ORDERBOOK_THREADS) as pool:
                    futures = {pool.submit(fetch_orderbook, s): s for s in batch}
                    for fut in as_completed(futures):
                        if self._stop:
                            break
                        secid = futures[fut]
                        try:
                            ob = fut.result()
                        except Exception:
                            continue
                        if not ob:
                            continue
                        sym = secid_to_symbol.get(secid)
                        if not sym:
                            continue
                        self.quote.emit(sym, {
                            "bid": _to_decimal(ob.get("bid")),
                            "ask": _to_decimal(ob.get("ask")),
                            "bid_volume": _to_int(ob.get("bid_volume")),
                            "ask_volume": _to_int(ob.get("ask_volume")),
                        })

            self.status.emit(
                "ok",
                f"Показано {len(bonds)} · стакан: {len(batch)} бумаг обновлено"
            )

            for _ in range(REFRESH_QUOTES_SEC * 10):
                if self._stop:
                    return
                self.msleep(100)