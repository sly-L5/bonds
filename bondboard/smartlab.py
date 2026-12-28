"""Загрузка рейтингов и доходностей облигаций со Smart-Lab.

Таблица на сайте меняется, поэтому колонки ищутся по тексту заголовков, а не по
номерам. Результат — словарь {ISIN: {...}}, кэшируется на диске.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Callable

import requests
from bs4 import BeautifulSoup

from . import log as _log
from .net import ResponseError, describe_error, get_checked, make_session
from .validate import clean_smartlab

log = _log.get("smartlab")
from .ratings import normalize_rating

BASE_URL = "https://smart-lab.ru/q/bonds/order_by_val_to_day/desc/"
MAX_PAGES = 60
CACHE_PATH = Path.home() / ".bondboard" / "smartlab_cache.json"
CACHE_TTL_SEC = 6 * 3600

ISIN_RE = re.compile(r"(RU[A-Z0-9]{10}|[A-Z]{2}[A-Z0-9]{9}\d)", re.IGNORECASE)

# ключ результата -> начало текста заголовка колонки (в нижнем регистре)
HEADER_PREFIXES: dict[str, str] = {
    "name": "имя",
    "yield": "доходн",
    "coupon_rate": "ставка куп",
    "rating": "рейтинг",
    "freq": "частота",
    "price": "цена",
    "next_coupon": "дата купона",
    "maturity": "погашение",
    "years": "лет до погаш",
}


class SmartLabError(RuntimeError):
    pass


def parse_number(text: str) -> float | None:
    """'15,3%' → 15.3; '+0.02%' → 0.02; '-' → None."""
    t = (text or "").replace(" ", " ").replace("%", "").replace(",", ".").strip()
    t = t.replace(" ", "")
    if t in ("", "-", "—", "–", "+"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def parse_short_date(text: str) -> str | None:
    """'07.01.27' или '07.01.2027' → '2027-01-07'; иначе None."""
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})\s*", text or "")
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if year < 100:
        year += 2000
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def map_headers(header_cells: list[str]) -> dict[str, int]:
    """Определяет номера колонок по тексту заголовков."""
    mapping: dict[str, int] = {}
    for idx, raw in enumerate(header_cells):
        text = (raw or "").strip().lower()
        for key, prefix in HEADER_PREFIXES.items():
            if key not in mapping and text.startswith(prefix):
                mapping[key] = idx
    return mapping


def parse_page(html: str, mapping: dict[str, int] | None = None) -> tuple[dict[str, dict], dict[str, int]]:
    """Разбирает одну страницу. Возвращает ({ISIN: данные}, карта колонок)."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        return {}, mapping or {}
    rows = table.find_all("tr")
    if not rows:
        return {}, mapping or {}

    header = [c.get_text(" ", strip=True) for c in rows[0].find_all(["th", "td"])]
    page_map = map_headers(header)
    mapping = page_map if "name" in page_map and "rating" in page_map else (mapping or page_map)
    if "name" not in mapping or "rating" not in mapping:
        raise SmartLabError("не нашёл колонки «Имя»/«Рейтинг» — Smart-Lab изменил таблицу")

    result: dict[str, dict] = {}
    for row in rows[1:]:
        tds = row.find_all("td")
        if len(tds) <= max(mapping.values()):
            continue
        link = tds[mapping["name"]].find("a", href=True)
        if link is None:
            continue
        m = ISIN_RE.search(link["href"]) or ISIN_RE.search(link.get("title", ""))
        if not m:
            continue
        isin = m.group(1).upper()

        def cell(key: str) -> str:
            idx = mapping.get(key)
            return tds[idx].get_text(strip=True) if idx is not None else ""

        freq = parse_number(cell("freq"))
        result[isin] = {
            "rating": normalize_rating(cell("rating")),
            "yield": parse_number(cell("yield")),
            "coupon_rate": parse_number(cell("coupon_rate")),
            "price": parse_number(cell("price")),
            "freq": int(freq) if freq and freq > 0 else None,
            "next_coupon": parse_short_date(cell("next_coupon")),
            "maturity": parse_short_date(cell("maturity")),
        }
    return result, mapping


def _fetch_section(query: str, progress: Callable[[int, int], None] | None = None,
                        should_stop: Callable[[], bool] | None = None) -> dict[str, dict]:
    """Загружает все страницы. Бросает SmartLabError, если не получилось ничего."""
    session = make_session(moex_trust=False, retries=0)
    result: dict[str, dict] = {}
    mapping: dict[str, int] | None = None
    last_error: str | None = None

    for page in range(1, MAX_PAGES + 1):
        if should_stop and should_stop():
            break
        url = BASE_URL if page == 1 else f"{BASE_URL}page{page}/"
        try:
            html = get_checked(session, url + query, what=f"Smart-Lab стр.{page}", kind="html", timeout=8)
            data, mapping = parse_page(html, mapping)
            log.debug("Smart-Lab стр.%d: разобрано %d бумаг", page, len(data))
        except (requests.RequestException, ResponseError, SmartLabError) as exc:
            last_error = describe_error(exc) if isinstance(exc, requests.RequestException) else str(exc)
            break

        new = {k: v for k, v in data.items() if k not in result}
        if not new:
            break
        result.update(new)
        if progress:
            progress(page, len(result))
        time.sleep(0.15)  # не нагружаем сайт

    if not result:
        raise SmartLabError(last_error or "пустой ответ Smart-Lab")
    if last_error:
        log.warning("Smart-Lab: загрузка прервана (%s), получено %d бумаг", last_error, len(result))
    result, _ = clean_smartlab(result)
    return result


def fetch_smartlab_data(progress=None, should_stop=None) -> dict[str, dict]:
    result = _fetch_section("", progress, should_stop)
    if should_stop and should_stop():
        return result
    try:
        floating = _fetch_section("?bonds_variable=1", progress, should_stop)
    except SmartLabError as exc:
        log.warning("Рейтинги флоатеров недоступны: %s", exc)
        return result
    for isin, row in floating.items():
        if isin not in result:
            result[isin] = row
        elif not result[isin].get("rating") and row.get("rating"):
            result[isin]["rating"] = row["rating"]
    log.info("Smart-Lab: после загрузки флоатеров %d выпусков", len(result))
    return result


def _read_cache(path: Path) -> tuple[dict[str, dict], float] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        data, saved_at = payload["data"], float(payload["saved_at"])
        if isinstance(data, dict):
            return data, saved_at
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _write_cache(path: Path, data: dict[str, dict]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved_at": time.time(), "data": data}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def load_smartlab(force: bool = False, path: Path = CACHE_PATH,
                  progress: Callable[[int, int], None] | None = None,
                  should_stop: Callable[[], bool] | None = None) -> tuple[dict[str, dict], str]:
    """Данные Smart-Lab с кэшем. Возвращает (данные, пояснение для статуса).

    Если сайт недоступен, а старый кэш есть — используем его (пояснение это скажет).
    Если нет ни сайта, ни кэша — бросает SmartLabError.
    """
    cached = _read_cache(path)
    if cached and not force and time.time() - cached[1] < CACHE_TTL_SEC:
        log.info("Smart-Lab: беру кэш (%d бумаг, возраст %.1f ч)", len(cached[0]),
                 (time.time() - cached[1]) / 3600)
        return cached[0], "из кэша"
    try:
        data = fetch_smartlab_data(progress, should_stop)
    except SmartLabError:
        if cached:
            hours = (time.time() - cached[1]) / 3600
            log.warning("Smart-Lab недоступен, использую старый кэш (%.0f ч)", hours)
            return cached[0], f"сайт недоступен, взят старый кэш ({hours:.0f} ч)"
        raise
    _write_cache(path, data)
    log.info("Smart-Lab: загружено и сохранено в кэш %d бумаг", len(data))
    return data, "загружено"
