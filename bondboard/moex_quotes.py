"""Котировки и справочные данные облигаций с MOEX ISS."""
from __future__ import annotations

import requests

BOARDS = ["TQCB", "TQOB"]
PAGE_SIZE = 100
TIMEOUT = 15

FACEUNIT_MAP = {
    "SUR": "RUB", "RUB": "RUB", "USD": "USD", "EUR": "EUR",
    "CNY": "CNY", "KZT": "KZT", "BYN": "BYN", "GBP": "GBP",
    "HKD": "HKD", "TRY": "TRY", "CHF": "CHF", "JPY": "JPY",
}

ORDERBOOK_URL = (
    "https://iss.moex.com/iss/engines/stock/markets/bonds/"
    "boards/{board}/securities/{secid}/orderbook.json"
)


def _fetch_board(board: str) -> dict[str, dict]:
    url = f"https://iss.moex.com/iss/engines/stock/markets/bonds/boards/{board}/securities.json"
    result: dict[str, dict] = {}
    start = 0

    while True:
        params = {
            "iss.meta": "off",
            "securities.columns": (
                "SECID,ISIN,SHORTNAME,FACEVALUE,FACEUNIT,MATDATE,"
                "COUPONPERCENT,COUPONPERIOD,LISTLEVEL"
            ),
            "marketdata.columns": "SECID,BID,OFFER,LAST,LASTTOPREVPRICE",
            "limit": PAGE_SIZE,
            "start": start,
        }
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError):
            break

        sec = data.get("securities", {})
        sec_cols = sec.get("columns", [])
        sec_rows = sec.get("data", [])
        md = data.get("marketdata", {})
        md_cols = md.get("columns", [])
        md_rows = md.get("data", [])

        if not sec_rows:
            break

        md_by_secid: dict[str, dict] = {}
        for row in md_rows:
            d = dict(zip(md_cols, row))
            sid = d.get("SECID")
            if sid:
                md_by_secid[sid] = d

        for row in sec_rows:
            d = dict(zip(sec_cols, row))
            secid = d.get("SECID")
            if not secid:
                continue
            q = md_by_secid.get(secid, {})

            cp = d.get("COUPONPERIOD")
            freq = None
            if cp:
                try:
                    freq = round(365 / float(cp)) or None
                except (TypeError, ValueError, ZeroDivisionError):
                    freq = None

            face_unit = d.get("FACEUNIT") or ""
            face_unit = FACEUNIT_MAP.get(face_unit.upper(), face_unit.upper())

            result[secid] = {
                "isin": (d.get("ISIN") or "").upper(),
                "shortname": d.get("SHORTNAME") or "",
                "face_value": d.get("FACEVALUE"),
                "face_unit": face_unit,
                "matdate": d.get("MATDATE"),
                "coupon_percent": d.get("COUPONPERCENT"),
                "coupon_freq": freq,
                "list_level": d.get("LISTLEVEL"),
                "bid": q.get("BID"),
                "ask": q.get("OFFER"),
                "last": q.get("LAST"),
                "close": q.get("LASTTOPREVPRICE"),
                "bid_volume": None,
                "ask_volume": None,
            }

        if len(sec_rows) < PAGE_SIZE:
            break
        start += PAGE_SIZE

    return result


def fetch_all_quotes() -> dict[str, dict]:
    result: dict[str, dict] = {}
    for board in BOARDS:
        result.update(_fetch_board(board))
    return result


def fetch_orderbook(secid: str, board: str = "TQCB") -> dict:
    """Возвращает {bid, ask, bid_volume, ask_volume} — лучший бид/аск и их объём.

    Обходит все уровни стакана и берёт: максимальную цену среди B, минимальную среди S.
    """
    url = ORDERBOOK_URL.format(board=board, secid=secid)
    try:
        r = requests.get(url, params={"iss.meta": "off"}, timeout=8)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return {}

    ob = data.get("orderbook", {})
    cols = ob.get("columns", [])
    rows = ob.get("data", [])
    if not rows or not cols:
        return {}

    try:
        pi = cols.index("PRICE")
        bi = cols.index("BUYSELL")
        qi = cols.index("QUANTITY")
    except ValueError:
        return {}

    best_bid_price = best_bid_vol = None
    best_ask_price = best_ask_vol = None

    for row in rows:
        bs = row[bi]
        price = row[pi]
        qty = row[qi]
        if bs == "B":
            if best_bid_price is None or price > best_bid_price:
                best_bid_price = price
                best_bid_vol = qty
        elif bs == "S":
            if best_ask_price is None or price < best_ask_price:
                best_ask_price = price
                best_ask_vol = qty

    return {
        "bid": best_bid_price,
        "ask": best_ask_price,
        "bid_volume": best_bid_vol,
        "ask_volume": best_ask_vol,
    }