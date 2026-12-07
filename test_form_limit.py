"""فرم‌های بزرگ پنل وب (سقف ۱۰۰۰ فیلد aiohttp). اجرا: python tests/test_form_limit.py"""
import asyncio, os, sys, types
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest.mock import MagicMock

try:
    import multidict  # noqa
except ImportError:                                   # محیط بدون aiohttp: یک multidict ساده برای تست منطق
    m = types.ModuleType("multidict")
    class MultiDict(list):
        def getall(self, k, d=None): return [v for kk, v in self if kk == k] or (d if d is not None else [])
        def get(self, k, d=None): return next((v for kk, v in self if kk == k), d)
    m.MultiDict, m.MultiDictProxy = MultiDict, lambda x: x
    sys.modules["multidict"] = m
for n in ["aiohttp", "aiohttp.web", "webkit", "i18n", "service", "ui"]:
    sys.modules.setdefault(n, MagicMock())
import importlib.util
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web.py"), encoding="utf-8").read()
a = src.index("async def unlimited_form"); b = src.index("@web.middleware")
ns = {"parse_qsl": __import__("urllib.parse", fromlist=["parse_qsl"]).parse_qsl, "web": MagicMock()}
exec(src[a:b], ns)
unlimited_form = ns["unlimited_form"]


class Req:
    def __init__(self, body, ctype="application/x-www-form-urlencoded", charset=None):
        self._b, self.content_type, self.charset, self._post = body, ctype, charset, None
    async def read(self): return self._b


def run(c): return asyncio.get_event_loop().run_until_complete(c) if False else asyncio.run(c)


from urllib.parse import urlencode
body = urlencode([("_csrf", "tok")] + [(f"be_{i}", str(5368324170671202286 + i)) for i in range(1600)] + [("t", "کارت")]).encode()
r = Req(body); run(unlimited_form(r))
assert r._post is not None and r._post.get("_csrf") == "tok" and len(r._post) == 1602, "فرم ۱۶۰۰ فیلدی"
assert r._post.get("be_1599") == str(5368324170671202286 + 1599) and r._post.get("t") == "کارت"
print("  ✓ فرم با بیش از ۱۰۰۰ فیلد خوانده می‌شود")
r = Req(b"a=1&a=2&b=&"); run(unlimited_form(r))
assert r._post.getall("a") == ["1", "2"] and r._post.get("b") == "", "فیلد تکراری/خالی"
print("  ✓ فیلد تکراری و خالی")
r = Req(b"x=1", ctype="multipart/form-data"); run(unlimited_form(r))
assert r._post is None
print("  ✓ multipart دست‌نخورده")
print("FORM LIMIT DONE")
