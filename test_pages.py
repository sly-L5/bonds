import re
import requests

h = {"User-Agent": "Mozilla/5.0"}
urls = [
    ("страница 1",      "https://smart-lab.ru/q/bonds/"),
    ("order_by/page2",  "https://smart-lab.ru/q/bonds/order_by_val_to_day/desc/page2/"),
    ("?p=2",            "https://smart-lab.ru/q/bonds/?p=2"),
]

for label, u in urls:
    try:
        r = requests.get(u, headers=h, timeout=15)
        isins = re.findall(r'<a href="/q/bonds/(RU[A-Z0-9]{10})/"', r.text)
        first_5 = isins[:5] if isins else ["—"]
        unique = len(set(isins))
        print(f"{label:20s} | статус={r.status_code} | всего_ISIN={len(isins)} | уник={unique}")
        print(f"  первые 5: {first_5}")
    except Exception as e:
        print(f"{label}: ошибка {e}")
    print()