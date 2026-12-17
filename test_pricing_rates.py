"""قیمت‌گذاری وقتی نرخ دلار/تون ثبت نشده: نباید با هزینه‌ی صفر (حداقل قیمت) فروخته شود. اجرا: python tests/test_pricing_rates.py"""
import os, sys
from unittest.mock import MagicMock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for n in ("aiohttp", "aiogram"):
    sys.modules.setdefault(n, MagicMock())
import pricing


class Shop:
    def __init__(self, s):
        self._settings_cache = s


def q(s, prod):
    return pricing.Pricing(Shop(s)).quote(prod)


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


base = {"margin_percent": "10", "round_step": "1000", "min_price": "1000"}
ok(q({**base, "price_mode_stars": "usd", "star_usd_price": "0.015"}, {"kind": "stars", "qty": 100}) == (220000, 200000), "استارز حالت دلار بدون نرخ دلار ← روش دستی")
ok(q({**base, "price_mode_premium": "usd", "premium_usd_3": "12"}, {"kind": "premium", "qty": 3}) == (2200000, 2000000), "پریمیوم حالت دلار بدون نرخ ← بر پایه‌ی استارز")
ok(q({**base, "price_mode_premium": "ton_fixed", "premium_ton_3": "3"}, {"kind": "premium", "qty": 3})[1] > 0, "پریمیوم حالت تون بدون نرخ تون: هزینه‌ی صفر نیست")
ok(q({**base, "price_mode_stars": "usd", "star_usd_price": "0.015", "usdt_toman": "60000"}, {"kind": "stars", "qty": 100}) == (99000, 90000), "با نرخ دلار ثبت‌شده درست حساب می‌شود")
ok(q({**base, "price_mode_premium": "usd", "premium_usd_3": "12", "usdt_toman": "60000"}, {"kind": "premium", "qty": 3}) == (792000, 720000), "پریمیوم دلاری با نرخ")
print("PRICING RATES DONE")
