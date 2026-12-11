"""Ручные данные пользователя (количество бумаг, рейтинг) — JSON-файл.

Ключ записи — ISIN (для старых файлов поддерживается ключ-тикер).
"""
from __future__ import annotations

import json
from pathlib import Path

PATH = Path.home() / ".bondboard" / "user_data.json"


def load(path: Path = PATH) -> dict[str, dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: dict[str, dict], path: Path = PATH) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False
