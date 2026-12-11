"""Хранение секретного токена Finam на компьютере пользователя.

Приоритет: переменная окружения FINAM_SECRET, затем файл ~/.bondboard/settings.json.
Файл создаётся с правами только для владельца (на Windows права наследуются
от папки пользователя). Токен никуда не отправляется, кроме api.finam.ru.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PATH = Path.home() / ".bondboard" / "settings.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def clean_secret(raw: str) -> str:
    """Убирает типичный мусор при копировании: пробелы, переносы, кавычки, «Bearer »."""
    s = "".join(str(raw).split())            # любые пробелы и переводы строк внутри
    s = s.strip("\"'`«»“”")
    if s.lower().startswith("bearer"):
        s = s[6:]
    return s


def load_secret(path: Path = PATH) -> str:
    env = clean_secret(os.environ.get("FINAM_SECRET", ""))
    if env:
        return env
    return clean_secret(_read(path).get("finam_secret", ""))


def save_secret(secret: str, path: Path = PATH) -> bool:
    data = _read(path)
    data["finam_secret"] = clean_secret(secret)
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


def clear_secret(path: Path = PATH) -> None:
    data = _read(path)
    data.pop("finam_secret", None)
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
