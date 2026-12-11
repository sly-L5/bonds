import tempfile
import unittest
from datetime import date
from pathlib import Path

from bondboard import net, validate
from bondboard.validate import QuoteGuard, clean_quote, clean_securities, clean_smartlab, Report


class Resp:
    def __init__(self, body=b"{}", status=200, ctype="application/json; charset=utf-8", payload=None):
        self.content, self.status_code = body, status
        self.headers = {"content-type": ctype}
        self.text = body.decode("utf-8", "replace")
        self._payload = payload

    def json(self):
        import json
        return json.loads(self.text)


class Sess:
    def __init__(self, resp):
        self.resp = resp

    def get(self, url, params=None, timeout=None, headers=None):
        return self.resp


class GetCheckedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = net.DUMP_DIR
        net.DUMP_DIR = Path(self.tmp.name)

    def tearDown(self):
        net.DUMP_DIR = self._old
        self.tmp.cleanup()

    def call(self, resp, **kw):
        return net.get_checked(Sess(resp), "http://x", what="тест", **kw)

    def test_good_json(self):
        with self.assertLogs("bondboard.net", level="INFO") as cm:
            self.assertEqual(self.call(Resp(b'{"a": 1}')), {"a": 1})
        self.assertIn("HTTP 200", cm.output[0])

    def test_html_instead_of_json_is_caught_and_dumped(self):
        with self.assertLogs("bondboard.net", level="ERROR"), self.assertRaises(net.ResponseError):
            self.call(Resp(b"<html>stub</html>", ctype="text/html"))
        dumps = list(Path(self.tmp.name).glob("*.txt"))
        self.assertEqual(len(dumps), 1)
        self.assertIn("stub", dumps[0].read_text(encoding="utf-8"))

    def test_bad_status(self):
        with self.assertLogs("bondboard.net", level="ERROR"), self.assertRaises(net.ResponseError):
            self.call(Resp(b"oops", status=503))

    def test_broken_json(self):
        with self.assertLogs("bondboard.net", level="ERROR"), self.assertRaises(net.ResponseError):
            self.call(Resp(b"{not json"))

    def test_json_not_object(self):
        with self.assertLogs("bondboard.net", level="ERROR"), self.assertRaises(net.ResponseError):
            self.call(Resp(b"[1, 2]"))

    def test_html_kind_returns_text(self):
        self.assertEqual(self.call(Resp(b"<b>ok</b>", ctype="text/html"), kind="html"), "<b>ok</b>")

    def test_dump_rotation(self):
        for i in range(net.DUMP_KEEP + 5):
            net.dump_raw(f"w{i:02d}", "x", "r")
        self.assertLessEqual(len(list(Path(self.tmp.name).glob("*.txt"))), net.DUMP_KEEP)


class CleanSecuritiesTests(unittest.TestCase):
    def test_bad_fields_are_nulled_not_passed(self):
        raw = {"A": {"isin": "bad isin", "face_value": -5, "maturity": date(1900, 1, 1),
                     "coupon_rate": 4000.0, "coupon_freq": 99, "prev_price": 5000.0},
               "B": {"isin": "RU000A1038V6", "face_value": 1000.0, "maturity": date(2030, 1, 1),
                     "coupon_rate": 7.1, "coupon_freq": 2}}
        with self.assertLogs("bondboard.validate", level="INFO"):
            clean, rep = clean_securities(raw)
        a = clean["A"]
        self.assertEqual(a["isin"], "")
        for k in ("face_value", "maturity", "coupon_rate", "coupon_freq", "prev_price"):
            self.assertIsNone(a[k], k)
        self.assertEqual(clean["B"]["coupon_rate"], 7.1)
        self.assertEqual(clean["B"]["isin"], "RU000A1038V6")
        self.assertGreaterEqual(sum(rep.fixed.values()), 6)

    def test_original_not_mutated(self):
        raw = {"A": {"isin": "xx", "face_value": 1.0}}
        with self.assertLogs("bondboard.validate", level="INFO"):
            clean_securities(raw)
        self.assertEqual(raw["A"]["isin"], "xx")


class CleanQuoteTests(unittest.TestCase):
    def test_crossed_spread_dropped(self):
        rep = Report("t")
        q = clean_quote("A", {"bid": 101.0, "ask": 99.0, "last": 100.0}, rep)
        self.assertIsNone(q["bid"]); self.assertIsNone(q["ask"]); self.assertEqual(q["last"], 100.0)

    def test_garbage_values(self):
        rep = Report("t")
        q = clean_quote("A", {"bid": -1, "ask": float("nan"), "last": 99999, "bid_volume": -5,
                              "ask_volume": 1.5, "change_pct": 500, "moex_yield": 0}, rep)
        self.assertTrue(all(v is None for v in q.values()), q)

    def test_good_quote_untouched(self):
        q = {"bid": 99.0, "ask": 99.5, "last": 99.2, "bid_volume": 10, "ask_volume": 5,
             "change_pct": -0.2, "moex_yield": 15.0}
        self.assertEqual(clean_quote("A", q, Report("t")), q)


class QuoteGuardTests(unittest.TestCase):
    def batch(self, n, last=100.0):
        return {f"S{i}": {"last": last, "bid": last - 1, "ask": last + 1} for i in range(n)}

    def test_truncated_response_rejected(self):
        g = QuoteGuard()
        with self.assertLogs("bondboard.validate", level="INFO"):
            self.assertIsNotNone(g.check(self.batch(1000)))
            self.assertIsNone(g.check(self.batch(100)))             # 10% от прежнего
            self.assertIsNotNone(g.check(self.batch(900)))

    def test_price_jump_rejected_then_confirmed(self):
        g = QuoteGuard()
        with self.assertLogs("bondboard.validate", level="INFO"):
            g.check({"X": {"last": 100.0}})
            first = g.check({"X": {"last": 300.0}})
            self.assertIsNone(first["X"]["last"])                    # скачок ×3 — не верим
            second = g.check({"X": {"last": 300.5}})
            self.assertEqual(second["X"]["last"], 300.5)             # повторился — принимаем

    def test_normal_move_passes(self):
        g = QuoteGuard()
        with self.assertLogs("bondboard.validate", level="INFO"):
            g.check({"X": {"last": 100.0}})
            self.assertEqual(g.check({"X": {"last": 101.0}})["X"]["last"], 101.0)


class SmartLabCleanTests(unittest.TestCase):
    def test_invalid_isin_dropped_and_values_checked(self):
        raw = {"RU000A10EF52": {"rating": "ruAA-", "yield": 99999.0, "coupon_rate": 12.0, "price": 99.0},
               "garbage": {"rating": "A"}}
        with self.assertLogs("bondboard.validate", level="INFO"):
            clean, rep = clean_smartlab(raw)
        self.assertEqual(list(clean), ["RU000A10EF52"])
        self.assertEqual(clean["RU000A10EF52"]["rating"], "AA-")
        self.assertIsNone(clean["RU000A10EF52"]["yield"])
        self.assertEqual(rep.rejected, 1)


if __name__ == "__main__":
    unittest.main()
