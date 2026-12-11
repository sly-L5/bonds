"""Общий HTTP-слой: сессии requests с повторами, таймаутами и понятными ошибками.

Про сертификаты MOEX. iss.moex.com отдаёт сертификат, выпущенный «Russian Trusted
Root CA» (Минцифры РФ). Этого корневого центра нет в наборе certifi, поэтому обычный
requests падает с «self-signed certificate in certificate chain». Корень лежит рядом
в `certs/russian_trusted_root_ca.pem` и добавляется в доверенные ТОЛЬКО для хостов
*.moex.com — для остальных сайтов (Finam, Smart-Lab) он не используется.
"""
from __future__ import annotations

import ssl
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BondBoard/1.0"
DEFAULT_TIMEOUT = 20.0

_CERT_DIR = Path(__file__).resolve().parent / "certs"
RUSSIAN_ROOT_CA = _CERT_DIR / "russian_trusted_root_ca.pem"


class _ContextAdapter(HTTPAdapter):
    """HTTPAdapter, который использует заданный SSLContext."""

    def __init__(self, ssl_context: ssl.SSLContext | None = None, **kwargs):
        self._ssl_context = ssl_context
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):  # noqa: D401
        if self._ssl_context is not None:
            kwargs["ssl_context"] = self._ssl_context
        super().init_poolmanager(*args, **kwargs)


def _moex_ssl_context() -> ssl.SSLContext | None:
    """certifi + корень Минцифры. None — если файл корня не найден."""
    if not RUSSIAN_ROOT_CA.is_file():
        return None
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        ctx = ssl.create_default_context()
    try:
        ctx.load_verify_locations(cafile=str(RUSSIAN_ROOT_CA))
    except (ssl.SSLError, OSError):
        return None
    return ctx


def make_session(*, moex_trust: bool = True, retries: int = 2) -> requests.Session:
    """Новая сессия. Не потокобезопасна «по идее», но requests.Session на практике
    безопасна для параллельных GET; для надёжности каждый поток может взять свою."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"})
    retry = Retry(
        total=retries,
        connect=retries,
        read=retries,
        backoff_factor=0.6,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    if moex_trust:
        ctx = _moex_ssl_context()
        if ctx is not None:
            session.mount("https://iss.moex.com", _ContextAdapter(ctx, max_retries=retry, pool_maxsize=16))
    return session


def describe_error(exc: BaseException) -> str:
    """Короткое объяснение сетевой ошибки для строки состояния."""
    if isinstance(exc, requests.exceptions.SSLError):
        return "ошибка SSL-сертификата (проверьте антивирус/прокси, перехватывающие HTTPS)"
    if isinstance(exc, requests.exceptions.ConnectTimeout | requests.exceptions.ReadTimeout):
        return "превышено время ожидания ответа"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "нет соединения с сервером"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    return f"{type(exc).__name__}: {exc}"
