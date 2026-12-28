"""کارت‌های اعلان و تاپیک هر محصول (notify_cards.py). اجرا: python test_notify_cards.py"""
import asyncio, os, sqlite3, sys
from unittest.mock import MagicMock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for n in ("aiogram", "aiogram.types", "aiogram.exceptions", "aiogram.enums", "aiogram.fsm", "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.filters",
          "aiogram.utils", "aiogram.client", "aiogram.client.default", "aiogram.methods", "aiohttp", "aiosqlite"):
    sys.modules.setdefault(n, MagicMock())
import db as dbmod
import db_vpn
import groupfeed
import notify_cards as nc


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.executescript(dbmod.SCHEMA)
        self.c.executescript(db_vpn.VPN_SCHEMA)
        for tbl, col, ddl in dbmod.MIGRATIONS:
            cols = [r[1] for r in self.c.execute(f"PRAGMA table_info({tbl})")]
            if cols and col not in cols:
                self.c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")
    async def one(self, sql, a=()):
        r = self.c.execute(sql, a).fetchone()
        return dict(r) if r else None
    async def all(self, sql, a=()):
        return [dict(r) for r in self.c.execute(sql, a).fetchall()]
    async def get_user(self, uid):
        return await self.one("SELECT * FROM users WHERE id=?", (uid,))


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


class Shop: pass


shop = Shop()
shop.db = DB()
c = shop.db.c
c.execute("INSERT INTO users(id,username,first_name,balance,created_at,lang,referrer_id) VALUES(11,'ali','علی',105978,1,'fa',777)")
c.execute("INSERT INTO users(id,first_name,balance,created_at) VALUES(12,'سارا',0,1)")
def order(oid, uid, kind, ref="", title="x", amount=100000, status="paid", **kw):
    c.execute("INSERT INTO orders(id,user_id,kind,title,qty,ref,amount,status,created_at,updated_at,cost,discount_code,orig_amount,target_username) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (oid, uid, kind, title, 1, ref, amount, status, 1766127000, 1766127000, kw.get("cost", 0), kw.get("code"), kw.get("orig", amount), kw.get("target")))
order(1, 11, "stars", title="⭐ ۱۰۰ استارز", amount=230000, cost=200000, code="OFF10", orig=250000, target="@reza")
order(2, 11, "premium", title="👑 ۳ ماه")
order(3, 11, "gift", title="🎁 گیفت")
order(4, 12, "vpn", "vpn:new:1:vpn_a", "10 گیگ")
order(5, 12, "vpn", "vpn:agent:3", "پنل نمایندگی")
order(6, 12, "vpn", "vpn:arenew:2:3", "تمدید نمایندگی")
order(7, 12, "vpn", "vpn:renew:9:1", "تمدید")
order(8, 12, "other", title="؟")
c.execute("INSERT INTO payments(id,user_id,order_id,method,amount,status,created_at,ref) VALUES(1,11,1,'card',230000,'confirmed',1,'P1'),(2,11,NULL,'card',50000,'confirmed',1,'TRK9')")
c.execute("INSERT INTO delivery_log(order_id,kind,method,status,started,finished) VALUES(1,'stars','marketapp','ok',1000,1075)")

get = lambda oid: asyncio.run(shop.db.one("SELECT * FROM orders WHERE id=?", (oid,)))
ok([nc.sale_topic(get(i)) for i in range(1, 9)] == ["sales_stars", "sales_premium", "sales_gift", "sales_vpn", "sales_agent", "sales_agent", "sales_vpn", "sales"], "هر محصول تاپیک خودش (نمایندگی از ref تشخیص داده می‌شود؛ ناشناخته = سایر فروش‌ها)")
ok(all(t in groupfeed.TOPICS for t in {nc.STYLE[k][2] for k in nc.STYLE} | {"sales", "topups"}), "همه‌ی تاپیک‌ها در groupfeed.TOPICS هستند")
ok(all(groupfeed.EVENT_SETTING.get(t) == "grp_ev_sales" for t in {nc.STYLE[k][2] for k in nc.STYLE} | {"sales", "topups"}), "همه با گزینه‌ی «فروش» روشن/خاموش می‌شوند")
text, topic = asyncio.run(nc.sale_card(shop, get(1), "paid"))
ok(topic == "sales_stars" and "خرید جدید — استارز" in text and "#1" in text, "عنوان و شماره‌ی سفارش")
ok("@reza" in text and "230,000" in text and "20,000" in text and "OFF10" in text, "گیرنده، مبلغ، سود، تخفیف و کد")
ok("پرداخت شد · در حال تحویل" in text and "اولین خرید" in text, "وضعیت و نوع مشتری")
ok("کارت به کارت" in text or "card" in text, "روش پرداخت")
ok("tg://user?id=11" in text and "<code>11</code>" in text and "\u200e@ali\u200e" in text, "مشخصات کاربر: نام قابل‌کلیک، آیدی، یوزرنیم با LRM")
ok("#استارز" in text and "#سفارش_1" in text and "#کاربر_11" in text, "هشتگ‌های جستجو")
dtext, _ = asyncio.run(nc.sale_card(shop, get(1), "done"))
ok("تحویل شد — استارز" in dtext and "Marketapp" in dtext and "1 دقیقه و 15 ثانیه" in dtext, "کارت تحویل: روش و مدت تحویل")
t2, tp2 = asyncio.run(nc.sale_card(shop, get(5), "paid"))
ok(tp2 == "sales_agent" and "پنل نمایندگی" in t2 and "گیرنده" not in t2, "کارت نمایندگی")
tu = asyncio.run(nc.topup_card(shop, {"id": 2, "user_id": 11, "amount": 50000, "method": "card", "ref": "TRK9"}))
ok("شارژ کیف پول" in tu and "TRK9" in tu and "105,978" in tu, "کارت شارژ کیف پول (موجودی جدید)")
nu = asyncio.run(nc.new_user_card(shop, 11, "علی", "ali", "مینی‌اپ"))
ok("کاربر جدید" in nu and "مینی‌اپ" in nu and "<code>777</code>" in nu and "#کاربر_جدید" in nu, "کارت کاربر جدید (معرف، منبع ورود)")
al = asyncio.run(nc.alert_card(shop, "❌ خطا در تحویل خودکار", get(1), reason="timeout <x>", hint="دوباره تلاش کنید"))
ok(al.startswith("<b>❌ خطا در تحویل خودکار</b>") and "نیازمند بررسی" in al and "timeout &lt;x&gt;" in al and "دوباره تلاش کنید" in al, "کارت هشدار (دلیل escape می‌شود)")
print(text)
print("NOTIFY CARDS DONE")
