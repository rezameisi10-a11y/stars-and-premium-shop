"""نمایش پنل/پلن: مخفی برای همه/کاربر، «فقط برای این کاربران»، و نام کاربری سرویس. اجرا: python tests/test_visibility.py"""
import asyncio, json, os, sys
from unittest.mock import MagicMock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for n in ("aiogram", "aiogram.types", "aiogram.exceptions", "aiogram.enums", "aiogram.fsm", "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.filters",
          "aiogram.utils", "aiogram.client", "aiogram.client.default", "aiogram.methods", "aiohttp"):
    sys.modules.setdefault(n, MagicMock())
import vpn_service as V


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


def panel(**ex):
    return {"id": 1, "extra": json.dumps(ex)}


ok(not V.hidden_for(panel(), 5), "پیش‌فرض: همه می‌بینند")
ok(V.hidden_for(panel(hidden=[5, 6]), 5) and not V.hidden_for(panel(hidden=[5, 6]), 7), "مخفی برای چند کاربر")
ok(not V.hidden_for(panel(only=[5, 6]), 5) and V.hidden_for(panel(only=[5, 6]), 7), "فقط برای کاربران مشخص")
ok(V.hidden_for(panel(only=[5], hidden=[5]), 5), "مخفی بر «فقط برای» می‌چربد")
ok(not V.V.pflag(panel(show=0), "show") if hasattr(V, "V") else not V.pflag(panel(show=0), "show"), "مخفی برای همه (flag show)")
ok(V.plan_visible_to({"only_users": ""}, 9) and V.plan_visible_to({"only_users": "5, 6"}, 5) and not V.plan_visible_to({"only_users": "5,6"}, 9), "پلن فقط برای کاربران مشخص")
ok(V.plan_only({"only_users": "5 6,x,7"}) == [5, 6, 7], "خواندن فهرست آیدی")


class DB:
    def __init__(self): self.names = set()
    async def one(self, q, args=()):
        if "COUNT" in q:
            return {"c": len(self.names)}
        return {"x": 1} if args[1] in self.names else None


def mk(mode, prefix="vpn"):
    class Sh: pass
    sh = Sh(); sh.s = {"vpn_name_mode": mode, "vpn_prefix": prefix}; sh._settings_cache = sh.s
    o = V.VPN.__new__(V.VPN); o.shop = sh; o.db = DB()
    return o


async def names():
    ok((await mk("id").make_name(1, 77)) == "vpn77", "حالت id")
    ok((await mk("seq").make_name(1, 77)) == "vpn1000", "حالت seq")
    ok((await mk("ask").make_name(1, 77, "ali")) == "ali", "حالت ask")
    ok((await mk("id_ask").make_name(1, 77, "ali")) == "ali_77", "حالت id_ask")
    n = await mk("ask_random").make_name(1, 77, "ali")
    ok(n.startswith("ali_") and len(n) == 8, "حالت ask_random")
    ok((await mk("random").make_name(1, 77)).startswith("vpn_"), "حالت random")
    for bad, mode in (("ab", "ask"), ("averyveryverylongname", "id_ask"), ("Bad Name", "ask")):
        try:
            await mk(mode).make_name(1, 77, bad)
            ok(False, "باید خطا بدهد: " + bad)
        except V.VpnError:
            ok(True, f"نام نامعتبر رد می‌شود ({mode}: {bad})")

asyncio.run(names())
print("VISIBILITY DONE")
