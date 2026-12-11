"""Общий HTTP-слой: сессии requests с повторами, таймаутами и понятными ошибками.

Про сертификаты MOEX. iss.moex.com отдаёт сертификат, выпущенный «Russian Trusted
Root CA» (Минцифры РФ). Этого корневого центра нет в наборе certifi, поэтому обычный
requests падает с «self-signed certificate in certificate chain». Корень лежит рядом
в `certs/russian_trusted_root_ca.pem` и добавляется в доверенные ТОЛЬКО для хостов
*.moex.com — для остальных сайтов (Finam, Smart-Lab) он не используется.
"""
from __future__ import annotations

import ssl
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import log as _log

log = _log.get("net")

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


# ───────────────────────── перехват ответов сервера ─────────────────────────
class ResponseError(RuntimeError):
    """Сервер ответил, но ответ непригоден (не 200, не JSON, не тот формат)."""


DUMP_DIR = Path.home() / ".bondboard" / "logs" / "raw"
DUMP_KEEP = 10          # сколько последних «сырых» ответов хранить
DUMP_MAX_BYTES = 20_000


def _human(n: int) -> str:
    return f"{n / 1024 / 1024:.2f} МБ" if n >= 1024 * 1024 else f"{n / 1024:.1f} КБ"


def dump_raw(what: str, body: str, reason: str) -> Path | None:
    """Сохраняет начало «плохого» ответа для разбора. Хранится не больше DUMP_KEEP файлов."""
    try:
        DUMP_DIR.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() else "_" for c in what)[:40]
        path = DUMP_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe}.txt"
        path.write_text(f"# {what}\n# причина: {reason}\n\n{body[:DUMP_MAX_BYTES]}", encoding="utf-8")
        for old in sorted(DUMP_DIR.glob("*.txt"))[:-DUMP_KEEP]:
            old.unlink(missing_ok=True)
        return path
    except OSError:
        return None


def get_checked(session: requests.Session, url: str, *, what: str, params: dict | None = None,
                timeout: float = DEFAULT_TIMEOUT, kind: str = "json", headers: dict | None = None):
    """GET с перехватом ответа: логирует статус/размер/время и проверяет, что пришло
    именно то, что ждём (JSON-объект или HTML), ДО любой дальнейшей обработки.

    Возвращает dict (kind='json') или str (kind='html'). Бросает requests.RequestException
    при сетевых сбоях и ResponseError при непригодном ответе.
    """
    started = time.perf_counter()
    try:
        resp = session.get(url, params=params, timeout=timeout, headers=headers)
    except requests.RequestException as exc:
        log.warning("%s: запрос не удался за %.2f с: %s", what, time.perf_counter() - started,
                    describe_error(exc))
        raise
    elapsed = time.perf_counter() - started
    size = len(resp.content or b"")
    ctype = (resp.headers.get("content-type") or "").lower()
    log.info("%s: HTTP %s, %s, %.2f с, %s", what, resp.status_code, _human(size), elapsed,
             ctype.split(";")[0] or "тип не указан")

    if resp.status_code != 200:
        dump = dump_raw(what, resp.text, f"HTTP {resp.status_code}")
        log.error("%s: неожиданный статус %s. Начало ответа: %r (дамп: %s)",
                  what, resp.status_code, resp.text[:200], dump)
        raise ResponseError(f"{what}: HTTP {resp.status_code}")

    if kind == "html":
        return resp.text

    if "json" not in ctype:
        dump = dump_raw(what, resp.text, f"ожидался JSON, пришло {ctype or 'без типа'}")
        log.error("%s: ожидался JSON, а пришло %s. Начало: %r (дамп: %s)",
                  what, ctype or "без Content-Type", resp.text[:200], dump)
        raise ResponseError(f"{what}: сервер вернул не JSON ({ctype.split(';')[0] or 'без типа'})")
    try:
        data = resp.json()
    except ValueError as exc:
        dump = dump_raw(what, resp.text, f"битый JSON: {exc}")
        log.error("%s: битый JSON (%s). Дамп: %s", what, exc, dump)
        raise ResponseError(f"{what}: битый JSON") from exc
    if not isinstance(data, dict):
        dump = dump_raw(what, resp.text, f"JSON не объект: {type(data).__name__}")
        log.error("%s: JSON не объект, а %s. Дамп: %s", what, type(data).__name__, dump)
        raise ResponseError(f"{what}: неожиданный формат ответа")
    return data
