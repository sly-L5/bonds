"""Клиент Finam Trade API (REST).

Клиент использует актуальные REST 2.0 endpoints Finam:
- POST /v1/sessions — обмен secret key на JWT;
- GET /v1/assets — список доступных инструментов;
- GET /v1/assets/{symbol} — базовое описание инструмента;
- GET /v1/bonds/future — календарь будущих событий облигации;
- GET /v1/instruments/{symbol}/quotes/latest — последняя котировка.

Купон, частота и плановые даты погашения не берутся из GetAsset: в текущем API
они находятся в корпоративных событиях облигации (coupon/amortization/offer).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote


import requests
import httpx

BASE_URL = "https://api.finam.ru"
RATE_LIMIT = 200
RATE_WINDOW = 60.0
JWT_TTL = 9 * 60
DEFAULT_EVENT_LIMIT = 100
DETAIL_LOOKAHEAD_DAYS = 18262  # ~50 лет: покрывает длинные ОФЗ и корпоративные облигации
MAX_EVENT_PAGES = 20


class FinamError(RuntimeError):
    """Понятная для пользователя ошибка API/сети."""


class RateLimiter:
    """Скользящее окно: не более `limit` запросов за `window` секунд."""

    def __init__(self, limit: int = RATE_LIMIT - 10, window: float = RATE_WINDOW):
        self.limit, self.window = limit, window
        self._stamps: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._stamps and now - self._stamps[0] >= self.window:
                    self._stamps.popleft()
                if len(self._stamps) < self.limit:
                    self._stamps.append(now)
                    return
                sleep_for = self.window - (now - self._stamps[0]) + 0.05
            time.sleep(max(sleep_for, 0.05))


def to_decimal(value: Any) -> Decimal | None:
    """Принимает Decimal-поле protobuf вида {"value": "123.45"}, строку или число."""
    if isinstance(value, dict):
        value = value.get("value")
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _pick(d: dict, *names: str) -> Any:
    for name in names:
        if name in d and d[name] not in (None, ""):
            return d[name]
    return None


def _nested(d: dict, *names: str) -> dict:
    for name in names:
        value = d.get(name)
        if isinstance(value, dict):
            return value
    return {}


def _error_text(response: requests.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            message = payload.get("message")
            if message:
                return str(message)
    except ValueError:
        pass
    return response.text.strip()[:300]


class FinamClient:
    def __init__(self, secret: str, base_url: str = BASE_URL, timeout: float = 15.0):
        if not secret:
            raise FinamError("Не задан секретный токен Finam API")
        self.secret = secret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.Client(http2=True, timeout=timeout)
        self._jwt: str | None = None
        self._jwt_at = 0.0
        self._limiter = RateLimiter()
        self._auth_lock = threading.Lock()

    # ---------- авторизация ----------
    def _ensure_jwt(self) -> str:
        with self._auth_lock:
            if self._jwt and time.monotonic() - self._jwt_at < JWT_TTL:
                return self._jwt

            self._limiter.wait()
            try:
                response = self._client.post(
                    f"{self.base_url}/v1/sessions",
                    json={"secret": self.secret},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise FinamError(f"Не удалось подключиться к Finam: {exc}") from exc

            if response.status_code in (401, 404):
                raise FinamError(
                    f"Finam не принял токен (HTTP {response.status_code}). "
                    "Нужен secret key из раздела «Токены» api.finam.ru, а не JWT или номер счёта."
                )
            if response.status_code == 429:
                raise FinamError("Finam временно отклонил авторизацию: превышен лимит запросов (HTTP 429).")
            if response.status_code != 200:
                extra = _error_text(response)
                suffix = f": {extra}" if extra else ""
                raise FinamError(f"Авторизация не удалась: HTTP {response.status_code}{suffix}")

            try:
                payload = response.json()
            except ValueError as exc:
                raise FinamError("Finam вернул некорректный JSON при авторизации") from exc
            token = payload.get("token") if isinstance(payload, dict) else None
            if not token:
                raise FinamError("В ответе авторизации нет поля token")
            self._jwt, self._jwt_at = str(token), time.monotonic()
            return self._jwt

    # ---------- HTTP ----------
    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        print(f"DEBUG: GET {url} params={params}")

        last_error = "неизвестная ошибка"
        for attempt in range(4):
            headers = {
                "Authorization": f"Bearer {self._ensure_jwt()}",
                "Accept": "application/json",
            }
            self._limiter.wait()
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                print(f"DEBUG сеть: {exc}")
                last_error = f"сетевая ошибка: {exc}"
                if attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break

            print(f"DEBUG статус: {response.status_code}, http_version={response.http_version}")

            if response.status_code == 401:
                self._jwt = None
                last_error = "JWT истёк"
                continue
            if response.status_code == 429:
                time.sleep(2.0 + attempt * 2.0)
                last_error = "429 слишком часто"
                continue
            if response.status_code in (500, 502, 503, 504):
                print("=" * 60)
                print("URL:", response.url)
                print("STATUS:", response.status_code)
                print("BODY:", response.text[:2000])
                print("=" * 60)
                last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                if attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            if response.status_code != 200:
                extra = response.text[:300]
                raise FinamError(f"GET {path}: HTTP {response.status_code}: {extra}")

            try:
                data = response.json()
            except ValueError as exc:
                raise FinamError(f"GET {path}: некорректный JSON") from exc
            if not isinstance(data, dict):
                raise FinamError(f"GET {path}: неожиданный формат")
            return data

        raise FinamError(f"GET {path}: {last_error}")

    # ---------- данные ----------
    def list_bonds(self) -> list[dict]:
        """Доступные для торговли облигации из /v1/assets."""
        data = self._get("/v1/assets")
        assets = data.get("assets", [])
        if not isinstance(assets, list):
            raise FinamError("/v1/assets: поле assets имеет неожиданный формат")

        out: list[dict] = []
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            kind = str(_pick(asset, "type", "asset_type") or "").upper()
            if "BOND" in kind:
                out.append(asset)
        return out

    def last_quote(self, symbol: str) -> dict:
        path_symbol = quote(symbol, safe="@._-")
        data = self._get(f"/v1/instruments/{path_symbol}/quotes/latest")
        return parse_quote(data)

    def asset_info(self, symbol: str) -> dict:
        """Объединяет GetAsset и календарь будущих событий облигации."""
        path_symbol = quote(symbol, safe="@._-")
        asset = self._get(f"/v1/assets/{path_symbol}")
        details = parse_asset_details(asset)

        try:
            events = self.future_bond_events(symbol)
            details.update(parse_bond_events(events))
        except FinamError:
            # Не блокируем загрузку бумаги, если именно календарь временно недоступен.
            # Название/ISIN из GetAsset всё равно будут показаны.
            details["events_error"] = True
        return details

    def future_bond_events(self, symbol: str) -> list[dict]:
        """Все доступные будущие события облигации в расширенном горизонте с пагинацией."""
        today = date.today()
        date_to = today + timedelta(days=DETAIL_LOOKAHEAD_DAYS)
        path = "/v1/bonds/future"
        events: list[dict] = []
        offset = 0

        for _ in range(MAX_EVENT_PAGES):
            params = {
                "symbol": symbol,
                "date_from.year": today.year,
                "date_from.month": today.month,
                "date_from.day": today.day,
                "date_to.year": date_to.year,
                "date_to.month": date_to.month,
                "date_to.day": date_to.day,
                "sort_direction": "ASC",
                "limit": DEFAULT_EVENT_LIMIT,
                "offset": offset,
            }
            payload = self._get(path, params=params)
            chunk = payload.get("events", [])
            if isinstance(chunk, list):
                events.extend(x for x in chunk if isinstance(x, dict))
            pagination = payload.get("pagination") or {}
            if not isinstance(pagination, dict) or not pagination.get("has_next") or not chunk:
                break
            offset += len(chunk)
        return events


def parse_quote(data: dict) -> dict:
    """Разбирает /quotes/latest. В REST 2.0 поля находятся прямо в корне ответа."""
    q = data.get("quote") if isinstance(data.get("quote"), dict) else data
    return {
        "bid": to_decimal(q.get("bid")),
        "ask": to_decimal(q.get("ask")),
        "last": to_decimal(q.get("last")),
        "open": to_decimal(q.get("open")),
        "close": to_decimal(q.get("close")),
        "high": to_decimal(q.get("high")),
        "low": to_decimal(q.get("low")),
        "volume": to_decimal(q.get("volume")),
        "timestamp": _pick(q, "timestamp", "time"),
    }


def parse_date(value: Any) -> date | None:
    """Дата из ISO-строки или объекта {year, month, day}."""
    if isinstance(value, dict):
        try:
            y = int(value.get("year", 0))
            m = int(value.get("month", 0))
            d = int(value.get("day", 0))
            return date(y, m, d) if y and m and d else None
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def parse_asset_details(data: dict) -> dict:
    """Базовые поля GetAsset. Купон и срок подмешиваются из bond events."""
    bond_details = _nested(data, "bond_details", "bondDetails", "bond")
    return {
        "name": _pick(data, "name"),
        "isin": _pick(data, "isin"),
        "rating": str(_pick(data, "rating", "credit_rating") or ""),
        "face_value": to_decimal(
            _pick(bond_details, "bond_face_value", "face_value", "nominal", "nominal_value")
        ),
        "currency": _pick(bond_details, "currency"),
    }


def infer_coupon_frequency(dates: list[date]) -> int | None:
    if len(dates) < 2:
        return None
    dates = sorted(set(dates))
    diffs = [(b - a).days for a, b in zip(dates, dates[1:]) if (b - a).days > 0]
    if not diffs:
        return None
    median = sorted(diffs)[len(diffs) // 2]
    candidates = (12, 6, 4, 3, 2, 1)
    return min(candidates, key=lambda freq: abs(median - 365.25 / freq))


def parse_bond_events(events: list[dict]) -> dict:
    """Извлекает купон, частоту и дату полного погашения из BondEvent[]."""
    coupon_rates: list[Decimal] = []
    coupon_dates: list[date] = []
    maturity_dates: list[date] = []

    for event in events:
        event_date = parse_date(event.get("date"))
        event_type = str(event.get("type") or "").upper()
        coupon = event.get("coupon_details") if isinstance(event.get("coupon_details"), dict) else {}
        if event_type == "COUPON" or coupon:
            rate = to_decimal(_pick(coupon, "value_percent", "coupon_rate", "rate"))
            if rate is not None:
                coupon_rates.append(rate)
            if event_date is not None:
                coupon_dates.append(event_date)

        amort = event.get("amortization_details")
        if event_type == "AMORTIZATION" and isinstance(amort, dict) and event_date is not None:
            percent = to_decimal(_pick(amort, "amortization_percent", "percent"))
            new_face = to_decimal(_pick(amort, "new_face_value", "remaining_face_value"))
            if (percent is not None and percent >= Decimal("99.9")) or (new_face is not None and new_face <= 0):
                maturity_dates.append(event_date)

    result: dict[str, Any] = {}
    if coupon_rates:
        result["coupon"] = coupon_rates[0]
    freq = infer_coupon_frequency(coupon_dates)
    if freq is not None:
        result["coupon_freq"] = freq
    if coupon_dates:
        result["next_coupon"] = min(coupon_dates)
    if maturity_dates:
        result["maturity"] = min(maturity_dates)
    return result
