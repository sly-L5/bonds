"""Логирование: файл с ротацией (~/.bondboard/logs/bondboard.log) и вывод в консоль.

Уровень: INFO по умолчанию; DEBUG — флаг `--debug` или переменная BONDBOARD_LOG=DEBUG.
На INFO пишется всё главное: каждый ответ сервера (статус, размер, время), итоги проверки
данных, отброшенные записи. На DEBUG — ещё и примеры принятых/отклонённых строк.
"""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path.home() / ".bondboard" / "logs"
LOG_FILE = LOG_DIR / "bondboard.log"
FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

_configured = False


def setup(debug: bool = False, console: bool = True, log_dir: Path | None = None) -> Path:
    """Настраивает корневой логгер `bondboard`. Безопасно вызывать повторно."""
    global _configured
    root = logging.getLogger("bondboard")
    level_name = "DEBUG" if debug else os.environ.get("BONDBOARD_LOG", "INFO").upper()
    root.setLevel(getattr(logging, level_name, logging.INFO))
    root.propagate = False

    directory = log_dir or LOG_DIR
    log_file = directory / "bondboard.log"
    if not _configured:
        formatter = logging.Formatter(FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
        try:
            directory.mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(formatter)
            root.addHandler(fh)
        except OSError:
            pass  # нет доступа к диску — остаётся консоль
        if console and sys.stderr is not None:   # у windowed-exe stderr может быть None
            ch = logging.StreamHandler(sys.stderr)
            ch.setFormatter(formatter)
            root.addHandler(ch)
        _configured = True
        root.info("=== BondBoard запущен, уровень лога %s, файл %s ===", level_name, log_file)
    return log_file


def get(name: str) -> logging.Logger:
    return logging.getLogger(f"bondboard.{name}")
