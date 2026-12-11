import unittest
import time
from datetime import date
from decimal import Decimal

from bondboard.bond_math import months_left, yield_to_maturity
from bondboard.finam_api import FinamClient, parse_asset_details, parse_bond_events, parse_date, parse_quote


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {}
        self.text = ""

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self):
        self.get_calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.get_calls.append((url, params))
        if url.endswith("/v1/assets"):
            return FakeResponse({"assets": [
                {"symbol": "BOND@MISX", "name": "Тест", "isin": "RU000TEST", "type": "BOND"},
                {"symbol": "SBER@MISX", "name": "Sber", "isin": "RU000SBER", "type": "STOCK"},
            ]})
        raise AssertionError(f"unexpected URL: {url}")

    def post(self, *args, **kwargs):
        raise AssertionError("auth should not be called in this test")


class CoreTests(unittest.TestCase):
    def test_months_left(self):
        self.assertEqual(months_left(date(2027, 10, 8), date(2026, 10, 8)), 12)
        self.assertEqual(months_left(date(2026, 10, 15), date(2026, 10, 8)), 0)
        self.assertEqual(months_left(date(2026, 10, 7), date(2026, 10, 8)), 0)

    def test_parse_date(self):
        self.assertEqual(parse_date({"year": 2028, "month": 5, "day": 10}), date(2028, 5, 10))
        self.assertEqual(parse_date("2028-05-10T00:00:00Z"), date(2028, 5, 10))
        self.assertIsNone(parse_date("bad"))


    def test_list_bonds_uses_current_asset_shape(self):
        client = FinamClient("secret")
        client._jwt = "jwt"
        client._jwt_at = time.monotonic()
        client._session = FakeSession()
        bonds = client.list_bonds()
        self.assertEqual(len(bonds), 1)
        self.assertEqual(bonds[0]["symbol"], "BOND@MISX")

    def test_parse_asset_details_current_shape(self):
        data = {
            "name": "ОФЗ 26238",
            "isin": "RU000A1038V6",
            "type": "BOND",
            "bond_details": {
                "bond_face_value": {"value": "1000"},
                "currency": "RUB",
            },
        }
        parsed = parse_asset_details(data)
        self.assertEqual(parsed["name"], "ОФЗ 26238")
        self.assertEqual(parsed["isin"], "RU000A1038V6")
        self.assertEqual(parsed["face_value"], Decimal("1000"))

    def test_parse_quote_current_shape(self):
        data = {
            "symbol": "SU26238RMFS4@MISX",
            "timestamp": "2026-10-08T15:00:00Z",
            "ask": {"value": "56.90"},
            "bid": {"value": "56.85"},
            "last": {"value": "56.88"},
            "close": {"value": "56.80"},
            "volume": {"value": "1000"},
        }
        parsed = parse_quote(data)
        self.assertEqual(parsed["last"], Decimal("56.88"))
        self.assertEqual(parsed["close"], Decimal("56.80"))

    def test_parse_bond_events(self):
        events = [
            {"date": {"year": 2026, "month": 11, "day": 10}, "type": "COUPON",
             "coupon_details": {"value_percent": {"value": "10.0"}}},
            {"date": {"year": 2027, "month": 5, "day": 10}, "type": "COUPON",
             "coupon_details": {"value_percent": {"value": "10.0"}}},
            {"date": {"year": 2027, "month": 11, "day": 10}, "type": "COUPON",
             "coupon_details": {"value_percent": {"value": "10.0"}}},
            {"date": {"year": 2028, "month": 5, "day": 10}, "type": "AMORTIZATION",
             "amortization_details": {
                 "amortization_percent": {"value": "100"},
                 "new_face_value": {"value": "0"},
             }},
        ]
        parsed = parse_bond_events(events)
        self.assertEqual(parsed["coupon"], Decimal("10.0"))
        self.assertEqual(parsed["coupon_freq"], 2)
        self.assertEqual(parsed["next_coupon"], date(2026, 11, 10))
        self.assertEqual(parsed["maturity"], date(2028, 5, 10))

    def test_ytm_is_reasonable(self):
        ytm = yield_to_maturity(
            100.0,
            10.0,
            2,
            date(2028, 5, 10),
            today=date(2026, 10, 8),
            next_coupon=date(2026, 11, 10),
        )
        self.assertIsNotNone(ytm)
        self.assertGreater(ytm, 5.0)
        self.assertLess(ytm, 15.0)


if __name__ == "__main__":
    unittest.main()
