import json
import os
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bondboard import moex, settings, smartlab, user_data
from bondboard.bond_math import months_left, yield_to_maturity
from bondboard.feed import build_bonds
from bondboard.finam_api import FinamClient, FinamError
from bondboard.models import Bond
from bondboard.ratings import normalize_rating, rating_rank

TODAY = date(2026, 12, 12)


class RatingTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_rating("ruAAA"), "AAA")
        self.assertEqual(normalize_rating("A+(RU)"), "A+")
        self.assertEqual(normalize_rating(" bbb- "), "BBB-")
        self.assertEqual(normalize_rating("-"), "")
        self.assertEqual(normalize_rating(None), "")

    def test_rank_order(self):
        self.assertGreater(rating_rank("AAA"), rating_rank("A+"))
        self.assertGreater(rating_rank("BB+"), rating_rank("BB"))
        self.assertEqual(rating_rank(""), 0)
        self.assertEqual(rating_rank("мусор"), 0)


class BondMathTests(unittest.TestCase):
    def test_months_left(self):
        self.assertEqual(months_left(date(2027, 10, 8), date(2026, 10, 8)), 12)
        self.assertEqual(months_left(date(2026, 10, 15), date(2026, 10, 8)), 0)
        self.assertEqual(months_left(date(2026, 10, 7), date(2026, 10, 8)), 0)
        self.assertIsNone(months_left(None))

    def test_par_bond_yield_close_to_coupon(self):
        ytm = yield_to_maturity(100.0, 10.0, 2, date(2028, 5, 10), today=date(2026, 10, 8),
                                next_coupon=date(2026, 11, 10))
        self.assertIsNotNone(ytm)
        self.assertAlmostEqual(ytm, 10.25, delta=0.6)   # эффективная при полугодовых купонах

    def test_discount_has_higher_yield(self):
        args = (10.0, 2, date(2029, 1, 1))
        cheap = yield_to_maturity(90.0, *args, today=TODAY)
        par = yield_to_maturity(100.0, *args, today=TODAY)
        self.assertGreater(cheap, par)

    def test_zero_coupon(self):
        ytm = yield_to_maturity(50.0, 0.0, 1, TODAY + timedelta(days=365 * 5), today=TODAY)
        self.assertAlmostEqual(ytm, (2 ** (1 / 5.0006) - 1) * 100, delta=0.05)

    def test_bad_input(self):
        self.assertIsNone(yield_to_maturity(None, 10, 2, date(2030, 1, 1), today=TODAY))
        self.assertIsNone(yield_to_maturity(100, 10, 2, date(2020, 1, 1), today=TODAY))
        self.assertIsNone(yield_to_maturity(0, 10, 2, date(2030, 1, 1), today=TODAY))


class SmartLabTests(unittest.TestCase):
    HTML = """
    <table>
      <tr><th>№</th><th>Имя</th><th></th><th>Изм, %</th><th>Лет до погаш.</th><th>Доходн</th>
          <th>Ставка куп.</th><th>Дох. купона</th><th>Рейтинг</th><th>G-спред</th><th>Объем</th>
          <th>Купон, руб</th><th>Частота, раз в год</th><th>НКД</th><th>Дюр</th><th>Цена</th>
          <th>Дата купона</th><th>Размещение</th><th>Погашение</th></tr>
      <tr><td>1</td><td><a href="/q/bonds/RU000A10EF52/">Сбер Sb52R</a></td><td></td><td>+0.02%</td>
          <td>1.7</td><td>15,2%</td><td>14.2%</td><td>14.0%</td><td>AAA</td><td>33</td><td>621.0</td>
          <td>11.67</td><td>12</td><td>2.3</td><td>1.53</td><td>99.89</td><td>07.01.27</td>
          <td>13.03.26</td><td>29.08.28</td></tr>
      <tr><td>2</td><td><a href="/q/bonds/RU000A10XXX9/">Без рейтинга</a></td><td></td><td>0.00%</td>
          <td>3.5</td><td>-</td><td>0.0%</td><td>-</td><td>-</td><td>1</td><td>3.0</td>
          <td>0</td><td>0</td><td>0</td><td>1</td><td>80.00</td><td>-</td><td>-</td><td>-</td></tr>
    </table>"""

    def test_parse_by_header_names(self):
        data, mapping = smartlab.parse_page(self.HTML)
        self.assertEqual(data["RU000A10EF52"]["rating"], "AAA")
        self.assertEqual(data["RU000A10EF52"]["yield"], 15.2)
        self.assertEqual(data["RU000A10EF52"]["coupon_rate"], 14.2)
        self.assertEqual(data["RU000A10EF52"]["freq"], 12)
        self.assertEqual(data["RU000A10EF52"]["maturity"], "2028-08-29")
        self.assertEqual(data["RU000A10EF52"]["next_coupon"], "2027-01-07")
        self.assertEqual(data["RU000A10XXX9"]["rating"], "")
        self.assertIsNone(data["RU000A10XXX9"]["yield"])
        self.assertIn("rating", mapping)

    def test_changed_table_is_reported(self):
        with self.assertRaises(smartlab.SmartLabError):
            smartlab.parse_page("<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>")

    def test_no_table(self):
        self.assertEqual(smartlab.parse_page("<html></html>")[0], {})

    def test_number_and_date_parsing(self):
        self.assertEqual(smartlab.parse_number("15,3%"), 15.3)
        self.assertIsNone(smartlab.parse_number("—"))
        self.assertEqual(smartlab.parse_short_date("07.01.27"), "2027-01-07")
        self.assertIsNone(smartlab.parse_short_date("-"))
        self.assertIsNone(smartlab.parse_short_date("31.02.27"))

    def test_cache_fallback_when_site_down(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.json"
            old = time.time() - 48 * 3600
            path.write_text(json.dumps({"saved_at": old, "data": {"RU1": {"rating": "A"}}}), encoding="utf-8")
            original = smartlab.fetch_smartlab_data
            smartlab.fetch_smartlab_data = lambda *a, **k: (_ for _ in ()).throw(smartlab.SmartLabError("нет сети"))
            try:
                data, note = smartlab.load_smartlab(path=path)
            finally:
                smartlab.fetch_smartlab_data = original
            self.assertEqual(data["RU1"]["rating"], "A")
            self.assertIn("кэш", note)


class MoexTests(unittest.TestCase):
    SEC = {"securities": {
        "columns": ["SECID", "BOARDID", "ISIN", "SHORTNAME", "FACEVALUE", "FACEUNIT", "MATDATE",
                    "COUPONPERCENT", "COUPONPERIOD", "COUPONVALUE", "NEXTCOUPON", "PREVPRICE"],
        "data": [
            ["SU26238RMFS4", "TQOB", "RU000A1038V6", "ОФЗ 26238", 1000, "SUR", "2041-05-15",
             7.1, 182, 35.4, "2027-05-26", 56.8],
            ["PERP", "TQCB", "RU000PERP", "Бессрочная", 1000, "SUR", "0000-00-00", None, None, None, None, None],
        ]}}
    MKT = {"marketdata_yields": {
        "columns": ["SECID", "PRICE", "YIELDDATETYPE", "TRADEMOMENT"],
        "data": [["SU26238RMFS4", 56.8, "MATDATE", "2026-10-08 18:25:00"]]},
        "marketdata": {
        "columns": ["SECID", "BID", "OFFER", "BIDDEPTH", "OFFERDEPTH", "LAST", "LCURRENTPRICE",
                    "LASTCHANGEPRCNT", "YIELD", "UPDATETIME"],
        "data": [
            ["SU26238RMFS4", 56.7, 56.9, 120, 80, 56.8, 56.8, -0.3, 14.2, "18:30:00"],
            ["PERP", None, None, None, None, 0, None, 0, None, ""],
        ]}}

    def test_securities(self):
        sec = moex.parse_securities(self.SEC)
        ofz = sec["SU26238RMFS4"]
        self.assertEqual(ofz["face_unit"], "RUB")
        self.assertEqual(ofz["coupon_freq"], 2)
        self.assertEqual(ofz["maturity"], date(2041, 5, 15))
        self.assertIsNone(sec["PERP"]["maturity"])

    def test_market_zero_prices_are_missing(self):
        mk = moex.parse_market(self.MKT)
        self.assertEqual(mk["SU26238RMFS4"]["bid_volume"], 120)
        self.assertEqual(mk["SU26238RMFS4"]["moex_yield"], 14.2)
        self.assertIsNone(mk["PERP"]["last"])

    def test_garbage_does_not_crash(self):
        self.assertEqual(moex.parse_securities({}), {})
        self.assertEqual(moex.parse_market({"marketdata": "x"}), {})


class BuildBondsTests(unittest.TestCase):
    def setUp(self):
        self.sec = moex.parse_securities(MoexTests.SEC)
        self.sec["EXP"] = dict(self.sec["SU26238RMFS4"], secid="EXP", isin="RU000EXP",
                               maturity=date(2020, 1, 1))
        self.mkt = moex.parse_market(MoexTests.MKT)
        self.sl = {"RU000A1038V6": {"rating": "AAA", "yield": 14.0}}

    def test_merge_and_filters(self):
        bonds = build_bonds(self.sec, self.mkt, self.sl, today=TODAY)
        by_isin = {b.isin: b for b in bonds}
        self.assertIn("RU000A1038V6", by_isin)
        self.assertNotIn("RU000EXP", by_isin)          # погашена
        self.assertNotIn("RU000PERP", by_isin)         # нет цены
        b = by_isin["RU000A1038V6"]
        self.assertEqual(b.rating, "AAA")
        self.assertEqual(b.symbol, "SU26238RMFS4@MISX")
        self.assertIsNotNone(b.ytm)
        self.assertGreater(b.ytm, 10)

    def test_bid_ask_reach_the_bond_when_market_is_open(self):
        bond = next(b for b in build_bonds(self.sec, self.mkt, self.sl, today=TODAY) if b.isin == "RU000A1038V6")
        self.assertEqual((bond.bid, bond.ask), (56.7, 56.9))
        self.assertEqual((bond.bid_volume, bond.ask_volume), (120, 80))

    def test_book_note_when_market_closed(self):
        from bondboard.feed import book_note
        closed = {"A": {"bid": None, "ask": None}, "B": {"bid": None, "ask": None}}
        n, note = book_note(closed)
        self.assertEqual(n, 0)
        self.assertIn("нет заявок", note)
        self.assertEqual(book_note({"A": {"bid": 99.0, "ask": None}}), (1, ""))

    def test_finam_whitelist(self):
        finam = [{"symbol": "SU26238RMFS4@MISX", "isin": "RU000A1038V6", "name": "x"}]
        self.assertEqual(len(build_bonds(self.sec, self.mkt, self.sl, finam, today=TODAY)), 1)
        self.assertEqual(len(build_bonds(self.sec, self.mkt, self.sl, [], today=TODAY)), 0)

    def test_only_tickers(self):
        self.assertEqual(len(build_bonds(self.sec, self.mkt, self.sl, only_tickers={"NOPE"}, today=TODAY)), 0)


class BondModelTests(unittest.TestCase):
    def make(self, **kw):
        base = dict(board="DEMO", symbol="X@MISX", isin="RU000X", face_value=1000.0, coupon_rate=10.0, coupon_freq=2,
                    maturity=date.today() + timedelta(days=900), last=95.0, ask=95.5)
        base.update(kw)
        return Bond(**base)

    def test_ytm_and_real_yield(self):
        b = self.make()
        self.assertGreater(b.ytm, 10.0)
        self.assertEqual(b.ytm_source, "расчёт по цене")
        self.assertAlmostEqual(b.real_yield, round(10.0 / 95.5 * 100, 2))

    def test_moex_coupon_and_yield(self):
        for rate, cash in [(8.8, 21.94), (17.95, 44.75)]:
            b = self.make(board="TQCB", coupon_rate=rate, coupon_value=cash, coupon_freq=4,
                          ytm_moex=9.9)
            self.assertEqual(b.effective_coupon_rate, rate)
            self.assertEqual((b.ytm, b.ytm_source), (9.9, "MOEX"))
            b.apply_quote({"ask": None})
            self.assertIsNone(b.ytm)
            self.assertIsNone(b.real_yield)
            b.apply_quote({"ask": 100, "last": None})
            self.assertIsNone(b.ytm)
            self.assertEqual(b.real_yield, rate)

    def test_previous_price_cannot_supply_yield(self):
        b = self.make(board="TQCB", last=None, ask=None, prev_price=85, ytm_moex=30)
        self.assertIsNone(b.ytm)
        self.assertIsNone(b.real_yield)

    def test_market_requires_matching_maturity_quote(self):
        for price, kind in [(99, "MATDATE"), (56.8, "OFFERDATE")]:
            payload = dict(MoexTests.MKT, marketdata_yields={
                "columns": ["SECID", "PRICE", "YIELDDATETYPE"],
                "data": [["SU26238RMFS4", price, kind]]})
            self.assertIsNone(moex.parse_market(payload)["SU26238RMFS4"]["moex_yield"])

    def test_apply_quote_recalculates(self):
        b = self.make()
        before = b.ytm
        self.assertTrue(b.apply_quote({"last": 80.0, "ask": 80.5}))
        self.assertGreater(b.ytm, before)
        self.assertFalse(b.apply_quote({"last": 80.0}))

    def test_absurd_ytm_is_rejected(self):
        self.assertIsNone(self.make(board="TQCB", ytm_moex=900).ytm)

    def test_manual_rating_wins(self):
        b = self.make(rating="BB")
        b.manual_rating = "A"
        self.assertEqual(b.shown_rating, "A")


class TableModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from bondboard.table_model import BondFilterProxy, BondTableModel
        self.tmp = tempfile.TemporaryDirectory()
        self.upath = Path(self.tmp.name) / "u.json"
        self.model = BondTableModel(user_path=self.upath)
        self.proxy = BondFilterProxy()
        self.proxy.setSourceModel(self.model)
        mat = date.today() + timedelta(days=1000)

        def b(sym, isin, rating, last):
            return Bond(board="DEMO", symbol=sym, name=sym, isin=isin, face_value=1000.0, coupon_rate=15.0,
                        coupon_freq=2, maturity=mat, last=last, ask=last, rating=rating)
        self.model.set_bonds([b("A@MISX", "RU1", "AAA", 90.0), b("B@MISX", "RU2", "B", 90.0),
                              b("C@MISX", "RU3", "", 90.0), b("D@MISX", "RU4", "BBB", 130.0)])

    def tearDown(self):
        self.tmp.cleanup()

    def test_rating_filter(self):
        from bondboard.table_model import KEYS
        self.proxy.set_min_rating("BBB")
        self.proxy.sort(KEYS.index("real_yield"))
        names = {self.proxy.index(r, 0).data() for r in range(self.proxy.rowCount())}
        self.assertEqual(names, {"A@MISX", "D@MISX"})
        self.proxy.set_min_rating(None)
        self.assertEqual(self.proxy.rowCount(), 4)

    def test_filters_in_window(self):
        from unittest.mock import patch
        from bondboard.window import MainWindow, settings
        bonds = [Bond(symbol=str(i), face_unit=unit, coupon_freq=freq, rating=rating)
                 for i, (unit, freq, rating) in enumerate([
                     ("RUB", 12, "AAA"), ("RUB", 4, "A"), ("USD", 4, "A"),
                     ("RUB", 2, "A"), ("RUB", 12, ""), ("RUB", None, "A"), ("", 12, "A")])]
        ui = {"min_rating": "A", "show_unrated": True, "min_ytm": 0}
        with patch.object(MainWindow, "start_feed"), patch.object(settings, "load_secret", return_value=""), \
                patch.object(settings, "load_ui", return_value=ui), patch.object(settings, "save_ui") as save:
            window = MainWindow(demo=True)
            window.model.set_bonds(bonds)
            self.assertEqual(window.proxy.rowCount(), 6)
            window.currency_filter.setCurrentIndex(window.currency_filter.findData("RUB"))
            for mode, count in [("all", 4), ("monthly", 1), ("quarterly", 1), ("both", 2)]:
                window.payout_filter.setCurrentIndex(window.payout_filter.findData(mode))
                self.assertEqual(window.proxy.rowCount(), count)
            window._save_ui()
            saved = save.call_args.args[0]
            window.close()
            ui.update(saved)
            restored = MainWindow(demo=True)
            restored.model.set_bonds(bonds)
            self.assertEqual(restored.proxy.rowCount(), 2)
            restored.close()

    def test_indicative_price(self):
        from PySide6.QtCore import Qt
        from bondboard.table_model import KEYS
        self.model.set_bonds([Bond(symbol="X", face_unit="RUB", face_value=500, bid=101, ask=103),
                              Bond(symbol="Y", prev_price=88), Bond(symbol="Z")])
        col = KEYS.index("price")
        self.assertLess(col, KEYS.index("ytm"))
        cell = self.model.index(0, col)
        self.assertEqual(cell.data(), "≈102.00")
        self.assertIn("510.00 RUB", cell.data(Qt.ItemDataRole.ToolTipRole))
        self.assertEqual(self.model.index(1, col).data(), "≈88.00")
        self.assertEqual(self.model.index(2, col).data(), "—")
        self.proxy.sort(col, Qt.SortOrder.DescendingOrder)
        self.assertEqual(self.proxy.index(0, col).data(), "≈102.00")
        self.model.update_quotes({"X": {"last": 85.0}})
        self.assertEqual(cell.data(), "85.00")
        self.assertEqual(self.proxy.index(0, col).data(), "≈88.00")

    def test_ytm_filter_and_search(self):
        self.proxy.set_min_ytm(12.0)
        self.assertEqual(self.proxy.rowCount(), 3)                   # у D цена 130 → доходность ниже
        self.proxy.set_text("ru2")
        self.assertEqual(self.proxy.rowCount(), 1)

    def test_months_filter(self):
        from datetime import date, timedelta
        bonds = self.model.bonds()
        today = date.today()
        for b, days in zip(bonds, (100, 400, 1000, 3000)):          # ≈ 3, 13, 32, 98 месяцев
            b.maturity = today + timedelta(days=days)
        self.proxy.set_months_range(12, 36)
        names = {self.proxy.index(r, 0).data() for r in range(self.proxy.rowCount())}
        self.assertEqual(names, {"B@MISX", "C@MISX"})
        self.proxy.set_months_range(60, 0)                            # только «от»
        self.assertEqual(self.proxy.rowCount(), 1)
        self.proxy.set_months_range(0, 6)                             # только «до»
        self.assertEqual(self.proxy.rowCount(), 1)
        self.proxy.set_months_range(0, 0)                             # фильтр выключен
        self.assertEqual(self.proxy.rowCount(), 4)
        bonds[0].maturity = None                                      # без даты погашения — не проходит
        self.proxy.set_months_range(1, 0)
        self.assertEqual(self.proxy.rowCount(), 3)

    def test_quote_batch_updates_and_flash(self):
        self.model.update_quotes({"A@MISX": {"last": 80.0, "ask": 80.0}, "NOPE@MISX": {"last": 1.0}})
        self.assertEqual(self.model.bonds()[0].last, 80.0)
        self.assertIn("A@MISX", self.model._flash)

    def test_edit_rating_persists(self):
        from bondboard.table_model import KEYS
        r = self.model.index(1, KEYS.index("rating"))
        self.assertTrue(self.model.setData(r, "ruA-"))
        self.assertEqual(self.model.bonds()[1].shown_rating, "A-")
        self.assertEqual(user_data.load(self.upath)["RU2"]["rating"], "A-")

        # после «перезагрузки» значение подставляется заново
        from bondboard.table_model import BondTableModel
        again = BondTableModel(user_path=self.upath)
        again.set_bonds([Bond(symbol="B@MISX", isin="RU2", rating="B")])
        self.assertEqual(again.bonds()[0].shown_rating, "A-")

        self.assertTrue(self.model.setData(r, ""))                  # пусто → вернуть исходный
        self.assertEqual(self.model.bonds()[1].shown_rating, "B")
        self.assertNotIn("RU2", user_data.load(self.upath))

    def test_quantity_column_removed(self):
        from bondboard.table_model import KEYS
        self.assertNotIn("quantity", KEYS)

    def test_sorting_with_missing_values_does_not_crash(self):
        from PySide6.QtCore import Qt
        from bondboard.table_model import KEYS
        self.model.bonds()[0].last = None
        for key in KEYS:
            self.proxy.sort(KEYS.index(key), Qt.SortOrder.AscendingOrder)
            self.proxy.sort(KEYS.index(key), Qt.SortOrder.DescendingOrder)


class FakeResponse:
    def __init__(self, payload, status=200):
        self._p, self.status_code, self.text = payload, status, ""

    def json(self):
        return self._p


class FakeSession:
    def __init__(self, assets):
        self.assets, self.posts = assets, 0

    def post(self, url, json=None, timeout=None):
        self.posts += 1
        return FakeResponse({"token": "jwt"})

    def get(self, url, params=None, headers=None, timeout=None):
        assert headers["Authorization"] == "Bearer jwt"
        return FakeResponse({"assets": self.assets})


class FinamTests(unittest.TestCase):
    def test_list_bonds_filters_by_type(self):
        sess = FakeSession([
            {"symbol": "BOND@MISX", "isin": "RU1", "type": "BOND"},
            {"symbol": "SBER@MISX", "isin": "RU2", "type": "EQUITIES"},
        ])
        bonds = FinamClient("secret", session=sess).list_bonds()
        self.assertEqual([b["symbol"] for b in bonds], ["BOND@MISX"])
        self.assertEqual(sess.posts, 1)

    def test_empty_secret_rejected(self):
        with self.assertRaises(FinamError):
            FinamClient("")

    def test_rejected_token(self):
        class Bad(FakeSession):
            def post(self, *a, **k):
                return FakeResponse({}, 401)
        with self.assertRaises(FinamError):
            FinamClient("secret", session=Bad([])).list_bonds()


class SettingsTests(unittest.TestCase):
    def test_clean_secret(self):
        self.assertEqual(settings.clean_secret('  "Bearer abc def\n" '), "abcdef")

    def test_roundtrip_and_ui(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "s.json"
            self.assertTrue(settings.save_secret("tok", p))
            self.assertTrue(settings.save_ui({"min_ytm": 12}, p))
            self.assertEqual(settings.read(p)["finam_secret"], "tok")
            self.assertEqual(settings.load_ui(p)["min_ytm"], 12)
            settings.clear_secret(p)
            self.assertNotIn("finam_secret", settings.read(p))
            self.assertEqual(settings.load_ui(p)["min_ytm"], 12)

    def test_corrupt_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text("{нет", encoding="utf-8")
            self.assertEqual(settings.read(p), {})
            self.assertEqual(user_data.load(p), {})


if __name__ == "__main__":
    unittest.main()
