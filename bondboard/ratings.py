"""Загрузка рейтингов и доходностей облигаций с Smart-Lab.

Smart-Lab отдаёт таблицу со всеми рейтингами, доходностями и ISIN в ссылке.
Сопоставляем с облигациями Finam по ISIN.
"""
from __future__ import annotations

import re
import requests
from bs4 import BeautifulSoup

SMARTLAB_URL = "https://smart-lab.ru/q/bonds/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# Индексы колонок в таблице Smart-Lab (уточнено опытным путём)
IDX_NAME = 1      # «Имя» + ссылка с ISIN
IDX_YIELD = 4     # «Доходн»
IDX_RATING = 7    # «Рейтинг»

ISIN_RE = re.compile(r"(RU[A-Z0-9]{10})", re.IGNORECASE)


def normalize_rating(raw: str) -> str:
    """ruAAA → AAA, BBB+(ru) → BBB+, BBB- → BBB-."""
    if not raw:
        return ""
    s = str(raw).strip()
    s = s.replace("(ru)", "").replace("ru", "").replace("RU", "")
    s = s.replace("(", "").replace(")", "").strip().upper()
    return s


def parse_yield(raw: str) -> float | None:
    """'15,3%' → 15.3; '—' → None."""
    if not raw or raw in ("—", "-", ""):
        return None
    try:
        return float(raw.replace(",", ".").replace("%", "").strip())
    except ValueError:
        return None


def fetch_smartlab_data(max_pages: int = 20, min_yield: float | None = None) -> dict[str, dict]:
    """
    Загружает все страницы Smart-Lab через пагинацию.

    Args:
        max_pages: предохранитель от зацикливания
        min_yield: если задан — остановить пагинацию, когда доходность
                   на текущей странице стала ниже этого значения

    Returns:
        {ISIN: {'rating': 'AAA', 'yield': 15.3}}
    """
    result: dict[str, dict] = {}
    base = "https://smart-lab.ru/q/bonds/order_by_val_to_day/desc/"

    for page in range(1, max_pages + 1):
        url = base if page == 1 else f"{base}page{page}/"

        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f"[smartlab] Страница {page}: ошибка {e}")
            break

        soup = BeautifulSoup(r.text, "html.parser")
        table = soup.find("table")
        if not table:
            print(f"[smartlab] Страница {page}: таблица не найдена")
            break

        rows = table.find_all("tr")
        added = 0
        last_yield_on_page = None

        for row in rows[1:]:
            tds = row.find_all("td")
            if len(tds) <= IDX_RATING:
                continue

            name_cell = tds[IDX_NAME]
            link = name_cell.find("a")
            isin = ""
            if link and link.get("href"):
                m = ISIN_RE.search(link["href"])
                if m:
                    isin = m.group(1).upper()

            if not isin or isin in result:
                continue

            rating = normalize_rating(tds[IDX_RATING].get_text(strip=True))
            yld = parse_yield(tds[IDX_YIELD].get_text(strip=True))
            last_yield_on_page = yld

            result[isin] = {"rating": rating, "yield": yld}
            added += 1

        print(f"[smartlab] Страница {page}: +{added} (всего {len(result)}), "
              f"последняя доходность: {last_yield_on_page}%")

        if added == 0:
            break

        # Ранний выход: если мы уже ушли ниже порога по доходности
        if min_yield is not None and last_yield_on_page is not None:
            if last_yield_on_page < min_yield:
                print(f"[smartlab] Достигли порога {min_yield}% — останавливаю пагинацию")
                break

    print(f"[smartlab] Итого: {len(result)} бумаг")
    return result


def fetch_ratings_by_isin() -> dict[str, str]:
    """Совместимость: возвращает {ISIN: 'AAA'}."""
    return {isin: d["rating"] for isin, d in fetch_smartlab_data().items() if d["rating"]}


import json
from pathlib import Path
from datetime import datetime, timedelta

CACHE_FILE = Path.home() / ".bondboard_smartlab_cache.json"
CACHE_TTL_HOURS = 6


def fetch_smartlab_data_cached(min_yield: float | None = None) -> dict[str, dict]:
    """С кэшем на 6 часов."""
    if CACHE_FILE.exists():
        age = datetime.now() - datetime.fromtimestamp(CACHE_FILE.stat().st_mtime)
        if age < timedelta(hours=CACHE_TTL_HOURS):
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                print(f"[smartlab] Из кэша: {len(data)} бумаг (возраст {age.total_seconds() / 3600:.1f}ч)")
                return data
            except (json.JSONDecodeError, OSError):
                pass

    data = fetch_smartlab_data(min_yield=min_yield)
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError as e:
        print(f"[smartlab] Кэш не сохранён: {e}")
    return data