"""لیست «دریافت کانفیگ» (نام هر کانفیگ، صفحه‌بندی، ساختار دکمه‌ها). اجرا: python test_cfg_list.py"""
import base64, json, os, sys
from unittest.mock import MagicMock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for n in ("aiogram", "aiogram.types", "aiogram.exceptions", "aiogram.enums", "aiogram.fsm", "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.filters",
          "aiogram.utils", "aiogram.client", "aiogram.client.default", "aiogram.methods", "aiohttp", "aiosqlite"):
    sys.modules.setdefault(n, MagicMock())
import types
_st = types.ModuleType("aiogram.fsm.state")                       # StatesGroup/State واقعی (کلاس‌های ساده) تا handlers_vpn بدون aiogram وارد شود
_st.State = type("State", (), {"__init__": lambda self, *a, **k: None})
_st.StatesGroup = type("StatesGroup", (), {})
sys.modules["aiogram.fsm.state"] = _st
import vpn_service as V


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


vm = "vmess://" + base64.b64encode(json.dumps({"v": "2", "ps": "tunnel Germany 1 🇩🇪", "add": "x.com", "port": "443", "id": "u"}).encode()).decode()
ok(V.config_name("vless://u@h:443?type=tcp#tunnel%20Finland%201%20%F0%9F%87%AB%F0%9F%87%AE", 0) == "tunnel Finland 1 🇫🇮", "نام از #fragment (اینکد شده)")
ok(V.config_name(vm, 1) == "tunnel Germany 1 🇩🇪", "نام vmess از فیلد ps")
ok(V.config_name("trojan://p@h:443", 2) == "TROJAN #3", "بدون نام: شماره‌ی ترتیبی")
ok(V.config_name("ss://abc#  a   b  ", 0) == "a b", "فاصله‌های اضافه")
ok(V.cfg_page(list(range(16)), 0) == (0, 15, 0, 2) and V.cfg_page(list(range(16)), 5) == (15, 16, 1, 2) and V.cfg_page([], 0) == (0, 0, 0, 1), "صفحه‌بندی ۱۵تایی و اصلاح صفحه")

import handlers_vpn as H
H.btn = lambda text, data=None, **kw: (text, data, kw.get("okey"))
H.ikb = lambda rows: rows
tr = lambda x, **k: x
links = [f"vless://u@h:443#cfg {i}" for i in range(16)]
text, rows = H._cfg_list_view(7, links, 0, tr)
ok("از لیست زیر یک کانفیگ" in text, "متن راهنما")
ok([b[0] for b in rows[0]] == ["⚙️ کانفیگ", "✏️ نام کانفیگ"], "ردیف سرستون")
ok(rows[1][0][0] == "دریافت کانفیگ" and rows[1][0][1] == "vpn:cg:7:0" and rows[1][1][0] == "cfg 0" and rows[1][1][1] == "vpn:cg:7:0", "هر ردیف: [دریافت کانفیگ | نام] با همان callback")
ok(sum(1 for r in rows if r[0][0] == "دریافت کانفیگ") == 15, "۱۵ ردیف در صفحه‌ی اول")
ok(rows[-3][-1][1] == "vpn:cf:7:1" and rows[-2][0][1] == "vpn:cga:7" and rows[-1][0][1] == "vpn:s:7", "ناوبری صفحه ۲، دریافت همه، بازگشت به سرویس")
_, rows2 = H._cfg_list_view(7, links, 1, tr)
ok(sum(1 for r in rows2 if r[0][0] == "دریافت کانفیگ") == 1 and rows2[-3][0][1] == "vpn:cf:7:0", "صفحه‌ی دوم: یک ردیف و دکمه‌ی صفحه‌ی قبل")
_, rows3 = H._cfg_list_view(7, links[:3], 0, tr)
ok(not any(b[1] and b[1].startswith("vpn:cf:7:") for r in rows3 for b in r), "کمتر از یک صفحه: بدون دکمه‌ی صفحه")
print("CFG LIST DONE")
