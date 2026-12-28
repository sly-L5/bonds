"""Справочник и котировки облигаций с MOEX ISS (бесплатный, без токена).

Факты, проверенные на живом API:
- `securities.json` по доске отдаёт ВЕСЬ список одним ответом, параметр `start`
  игнорируется — листать страницы не нужно (и нельзя: получится бесконечный цикл).
- Блок `marketdata` тоже приходит целиком; в нём есть лучшие цены и объёмы
  по ним (BIDDEPTH/OFFERDEPTH), поэтому отдельный запрос стакана не нужен.
- Стакан (`orderbook.json`) без авторизации отдаёт HTML-заглушку.
"""
from __future__ import annotations

from datetime import date

import requests

from . import log as _log
from .net import ResponseError, get_checked, make_session

log = _log.get("moex")

BOARDS = ("TQCB", "TQOB")
URL = "https://iss.moex.com/iss/engines/stock/markets/bonds/boards/{board}/securities.json"
TIMEOUT = 25

SECURITY_COLUMNS = (
    "SECID,BOARDID,ISIN,SHORTNAME,FACEVALUE,FACEUNIT,CURRENCYID,MATDATE,"
    "COUPONPERCENT,COUPONPERIOD,COUPONVALUE,NEXTCOUPON,ACCRUEDINT,PREVPRICE,"
    "OFFERDATE,LISTLEVEL"
)
MARKET_COLUMNS = (
    "SECID,BID,OFFER,BIDDEPTH,OFFERDEPTH,LAST,NUMTRADES,TIME,"
    "LASTCHANGEPRCNT,YIELD,UPDATETIME,TRADINGSTATUS"
)

FACEUNIT_MAP = {"SUR": "RUB", "RUR": "RUB"}


MoexError = ResponseError   # совместимость: ошибка ответа MOEX


def parse_date(value) -> date | None:
    """ISO-дата из ISS; '0000-00-00' и пустое значение → None."""
    if not value or not isinstance(value, str) or value.startswith("0000"):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def num(value) -> float | None:
    """Число или None. Нули и отрицательные цены трактуются вызывающим кодом."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def positive(value) -> float | None:
    v = num(value)
    return v if v is not None and v > 0 else None


def _rows(block: dict | None) -> list[dict]:
    if not isinstance(block, dict):
        return []
    cols = block.get("columns") or []
    return [dict(zip(cols, row)) for row in (block.get("data") or []) if isinstance(row, list)]


def parse_securities(payload: dict) -> dict[str, dict]:
    """Справочные данные: {SECID: {...}}."""
    result: dict[str, dict] = {}
    for d in _rows(payload.get("securities")):
        secid = d.get("SECID")
        if not secid:
            continue
        period = positive(d.get("COUPONPERIOD"))
        freq = None
        if period:
            freq = round(365 / period) or None
        unit = str(d.get("FACEUNIT") or d.get("CURRENCYID") or "").upper()
        prev = positive(d.get("PREVPRICE"))
        result[secid] = {
            "secid": secid,
            "board": d.get("BOARDID") or "",
            "isin": str(d.get("ISIN") or "").upper(),
            "name": d.get("SHORTNAME") or "",
            "face_value": positive(d.get("FACEVALUE")),
            "face_unit": FACEUNIT_MAP.get(unit, unit),
            "maturity": parse_date(d.get("MATDATE")),
            "offer_date": parse_date(d.get("OFFERDATE")),
            "coupon_rate": num(d.get("COUPONPERCENT")),
            "coupon_freq": freq,
            "coupon_value": positive(d.get("COUPONVALUE")),
            "next_coupon": parse_date(d.get("NEXTCOUPON")),
            "prev_price": prev,
            "list_level": d.get("LISTLEVEL"),
        }
    return result


def parse_market(payload: dict) -> dict[str, dict]:
    """Котировки: {SECID: {bid, ask, last, ...}}. Нулевые цены считаются отсутствием."""
    result: dict[str, dict] = {}
    yields = {row["SECID"]: row for row in _rows(payload.get("marketdata_yields")) if row.get("SECID")}
    for d in _rows(payload.get("marketdata")):
        secid = d.get("SECID")
        if not secid:
            continue
        last = positive(d.get("LAST"))
        if "NUMTRADES" in d and not positive(d["NUMTRADES"]):
            last = None
        info = yields.get(secid, {})
        matched = last is not None and last == positive(info.get("PRICE"))
        moment = str(info.get("TRADEMOMENT") or "") if matched else ""
        rate = num(d.get("YIELD")) if last else None
        if not matched or info.get("YIELDDATETYPE") != "MATDATE":
            rate = None
        result[secid] = {
            "bid": positive(d.get("BID")),
            "ask": positive(d.get("OFFER")),
            "bid_volume": _volume(d.get("BIDDEPTH")),
            "ask_volume": _volume(d.get("OFFERDEPTH")),
            "last": last,
            "change_pct": num(d.get("LASTCHANGEPRCNT")) if last else None,
            "moex_yield": rate,
            "trade_time": (moment or str(d.get("TIME") or "")) if last else "",
            "updated": str(d.get("UPDATETIME") or ""),
        }
    return result


def _volume(value) -> int | None:
    v = num(value)
    return int(v) if v is not None and v > 0 else None


def _get_json(session: requests.Session, url: str, params: dict, what: str) -> dict:
    return get_checked(session, url, params=params, what=what, timeout=TIMEOUT)


def fetch_securities(session: requests.Session | None = None) -> dict[str, dict]:
    """Справочник по всем доскам. Бросает requests.RequestException/MoexError."""
    session = session or make_session()
    result: dict[str, dict] = {}
    for board in BOARDS:
        payload = _get_json(session, URL.format(board=board), {
            "iss.meta": "off", "iss.only": "securities", "securities.columns": SECURITY_COLUMNS,
        }, f"MOEX справочник {board}")
        parsed = parse_securities(payload)
        log.info("MOEX справочник %s: разобрано %d бумаг", board, len(parsed))
        result.update(parsed)
    if not result:
        raise MoexError("MOEX не вернул ни одной облигации")
    return result


def fetch_market(session: requests.Session | None = None) -> dict[str, dict]:
    """Котировки по всем доскам одним запросом на доску."""
    session = session or make_session()
    result: dict[str, dict] = {}
    for board in BOARDS:
        payload = _get_json(session, URL.format(board=board), {
            "iss.meta": "off", "iss.only": "marketdata,marketdata_yields",
            "marketdata.columns": MARKET_COLUMNS,
            "marketdata_yields.columns": "SECID,PRICE,YIELDDATETYPE,TRADEMOMENT",
        }, f"MOEX котировки {board}")
        parsed = parse_market(payload)
        log.debug("MOEX котировки %s: разобрано %d записей", board, len(parsed))
        result.update(parsed)
    return result
