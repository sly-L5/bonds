"""Проверка подключения к Finam API. Показывает сырые ответы, чтобы можно было
сверить названия полей. Сам токен не печатается.

Запуск из папки проекта:
    python tools/check_finam.py                      # проверит ОФЗ 26238
    python tools/check_finam.py SU26243RMFS4@MISX    # любая другая облигация
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

from bondboard.settings import load_secret  # noqa: E402

BASE = "https://api.finam.ru"
symbol = sys.argv[1] if len(sys.argv) > 1 else "SU26238RMFS4@MISX"


def show(title: str, resp: requests.Response, limit: int = 2500) -> None:
    print(f"\n=== {title}: HTTP {resp.status_code} ===")
    try:
        text = json.dumps(resp.json(), ensure_ascii=False, indent=2)
    except ValueError:
        text = resp.text
    print(text[:limit] + ("\n... (обрезано)" if len(text) > limit else ""))


secret = load_secret()
if not secret:
    sys.exit("Токен не найден: задайте FINAM_SECRET или один раз введите его в программе.")

r = requests.post(f"{BASE}/v1/sessions", json={"secret": secret}, timeout=15)
print(f"=== Авторизация: HTTP {r.status_code} ===")
print(f"Длина токена: {len(secret)} символов (сам токен не показываем)")
if r.status_code != 200:
    sys.exit("Токен не принят. Проверьте, что это секретный токен с api.finam.ru/tokens, "
             "скопирован целиком и не отозван. Если нужно, создайте новый.")
headers = {"Authorization": f"Bearer {r.json()['token']}"}

show(f"Котировка {symbol}", requests.get(f"{BASE}/v1/instruments/{symbol}/quotes/latest", headers=headers, timeout=15))
show(f"Данные по инструменту {symbol}", requests.get(f"{BASE}/v1/assets/{symbol}", headers=headers, timeout=15))

a = requests.get(f"{BASE}/v1/assets", headers=headers, timeout=30)
print(f"\n=== Список инструментов: HTTP {a.status_code} ===")
if a.status_code == 200:
    assets = a.json().get("assets", [])
    types = {}
    for x in assets:
        t = str(x.get("type", "?"))
        types[t] = types.get(t, 0) + 1
    print("Всего:", len(assets), "| по типам:", types)
    print("Пример записи:", json.dumps(assets[0], ensure_ascii=False) if assets else "—")
