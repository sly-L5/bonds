"""Минимальный клиент Finam Trade API (REST).

Нужен для одного: получить список облигаций, доступных в Finam
(`GET /v1/assets`, тип BOND). Цены, купоны и сроки берутся с MOEX ISS.

- POST /v1/sessions — обмен secret key на короткоживущий JWT;
- GET  /v1/assets   — список инструментов.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import requests

from .net import describe_error, make_session

BASE_URL = "https://api.finam.ru"
RATE_LIMIT = 200          # запросов в минуту по правилам Finam
RATE_WINDOW = 60.0
JWT_TTL = 9 * 60          # JWT живёт 15 минут, обновляем заранее


class FinamError(RuntimeError):
    """Понятная пользователю ошибка Finam API."""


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


def _error_text(response: requests.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict) and payload.get("message"):
            return str(payload["message"])
    except ValueError:
        pass
    return response.text.strip()[:300]


class FinamClient:
    def __init__(self, secret: str, base_url: str = BASE_URL, timeout: float = 20.0,
                 session: requests.Session | None = None):
        if not secret:
            raise FinamError("Не задан секретный токен Finam API")
        self.secret = secret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = session or make_session(moex_trust=False)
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
                response = self._session.post(
                    f"{self.base_url}/v1/sessions", json={"secret": self.secret}, timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise FinamError(f"Finam недоступен: {describe_error(exc)}") from exc

            if response.status_code in (401, 403, 404):
                raise FinamError(
                    f"Finam не принял токен (HTTP {response.status_code}). Нужен secret key "
                    "из раздела «Токены» на api.finam.ru, а не JWT или номер счёта."
                )
            if response.status_code == 429:
                raise FinamError("Finam отклонил авторизацию: превышен лимит запросов (HTTP 429).")
            if response.status_code != 200:
                extra = _error_text(response)
                raise FinamError(f"Авторизация Finam не удалась: HTTP {response.status_code}"
                                 + (f": {extra}" if extra else ""))
            try:
                payload = response.json()
            except ValueError as exc:
                raise FinamError("Finam вернул некорректный JSON при авторизации") from exc
            token = payload.get("token") if isinstance(payload, dict) else None
            if not token:
                raise FinamError("В ответе авторизации Finam нет поля token")
            self._jwt, self._jwt_at = str(token), time.monotonic()
            return self._jwt

    # ---------- HTTP ----------
    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        last_error = "неизвестная ошибка"
        for attempt in range(4):
            headers = {"Authorization": f"Bearer {self._ensure_jwt()}", "Accept": "application/json"}
            self._limiter.wait()
            try:
                response = self._session.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = describe_error(exc)
                time.sleep(1.0 * (attempt + 1))
                continue

            if response.status_code == 401:       # JWT истёк — получим новый и повторим
                self._jwt = None
                last_error = "JWT истёк"
                continue
            if response.status_code == 429:
                last_error = "слишком частые запросы (429)"
                time.sleep(2.0 + attempt * 2.0)
                continue
            if response.status_code in (500, 502, 503, 504):
                last_error = f"HTTP {response.status_code}"
                time.sleep(1.0 * (attempt + 1))
                continue
            if response.status_code != 200:
                raise FinamError(f"GET {path}: HTTP {response.status_code}: {_error_text(response)}")
            try:
                data = response.json()
            except ValueError as exc:
                raise FinamError(f"GET {path}: некорректный JSON") from exc
            if not isinstance(data, dict):
                raise FinamError(f"GET {path}: неожиданный формат ответа")
            return data
        raise FinamError(f"GET {path}: {last_error}")

    # ---------- данные ----------
    def list_bonds(self) -> list[dict]:
        """Облигации из /v1/assets: [{symbol, isin, name, ...}]."""
        data = self._get("/v1/assets")
        assets = data.get("assets", [])
        if not isinstance(assets, list):
            raise FinamError("/v1/assets: поле assets имеет неожиданный формат")
        out: list[dict] = []
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            kind = str(asset.get("type") or asset.get("asset_type") or "").upper()
            if "BOND" in kind:
                out.append(asset)
        return out
