"""Локальные настройки приложения в ~/.bondboard/settings.json.

- токен Finam (необязательный): переменная окружения FINAM_SECRET важнее файла;
- настройки интерфейса (фильтры, размер окна).
Токен никуда не отправляется, кроме api.finam.ru.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PATH = Path.home() / ".bondboard" / "settings.json"


def read(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write(data: dict, path: Path = PATH) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)
        return True
    except OSError:
        return False


def clean_secret(raw: str) -> str:
    """Убирает типичный мусор при копировании: пробелы, переносы, кавычки, «Bearer »."""
    s = "".join(str(raw).split())
    s = s.strip("\"'`«»“”")
    if s.lower().startswith("bearer"):
        s = s[6:]
    return s


def load_secret(path: Path = PATH) -> str:
    env = clean_secret(os.environ.get("FINAM_SECRET", ""))
    if env:
        return env
    return clean_secret(str(read(path).get("finam_secret", "")))


def save_secret(secret: str, path: Path = PATH) -> bool:
    data = read(path)
    data["finam_secret"] = clean_secret(secret)
    return write(data, path)


def clear_secret(path: Path = PATH) -> bool:
    data = read(path)
    data.pop("finam_secret", None)
    return write(data, path)


def load_ui(path: Path = PATH) -> dict:
    ui = read(path).get("ui", {})
    return ui if isinstance(ui, dict) else {}


def save_ui(ui: dict, path: Path = PATH) -> bool:
    data = read(path)
    data["ui"] = ui
    return write(data, path)
