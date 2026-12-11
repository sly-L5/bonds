"""Кредитные рейтинги: нормализация текста и числовой «ранг» для сравнения."""
from __future__ import annotations

import re

# Шкала в порядке убывания надёжности. Чем больше число, тем выше рейтинг.
RATING_ORDER: dict[str, int] = {
    "AAA": 20, "AA+": 19, "AA": 18, "AA-": 17,
    "A+": 16, "A": 15, "A-": 14,
    "BBB+": 13, "BBB": 12, "BBB-": 11,
    "BB+": 10, "BB": 9, "BB-": 8,
    "B+": 7, "B": 6, "B-": 5,
    "CCC": 4, "CC": 3, "C": 2, "D": 1,
}

# Рейтинги для выпадающего списка фильтра — от низшего к высшему.
RATING_CHOICES: list[str] = [r for r, _ in sorted(RATING_ORDER.items(), key=lambda kv: kv[1])]

_RU_SUFFIX = re.compile(r"\((?:RU|РУ)\)|\.RU$|\|RU\|$")
_RU_PREFIX = re.compile(r"^RU(?=[ABCD])")


def normalize_rating(raw: object) -> str:
    """'ruAAA' → 'AAA', 'A+(RU)' → 'A+', ' bbb- ' → 'BBB-', '-' → ''.

    Нераспознанные значения возвращаются очищенными (в верхнем регистре),
    чтобы пользователь видел, что именно пришло.
    """
    if raw is None:
        return ""
    text = str(raw).strip().upper().replace(" ", "").replace(" ", "")
    if text in ("", "-", "—", "–", "N/A", "NR", "NONE"):
        return ""
    text = _RU_SUFFIX.sub("", text)
    text = _RU_PREFIX.sub("", text)
    return text.strip("()")


def rating_rank(rating: object) -> int:
    """Ранг рейтинга; 0 — рейтинг неизвестен или не распознан."""
    return RATING_ORDER.get(normalize_rating(rating), 0)
