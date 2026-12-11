"""Ручные данные пользователя (количество бумаг, рейтинг) — хранятся в JSON-файле."""
from __future__ import annotations

import json
from pathlib import Path

PATH = Path.home() / ".bondboard" / "user_data.json"


def load(path: Path = PATH) -> dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict[str, dict], path: Path = PATH) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # не смогли сохранить — приложение продолжает работать
