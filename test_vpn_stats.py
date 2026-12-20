"""آمار کلی فروش VPN (vpn_stats.py) روی دیتابیس واقعی sqlite با داده‌ی نمونه. اجرا: python tests/test_vpn_stats.py"""
import asyncio, os, sqlite3, sys
from unittest.mock import MagicMock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for n in ("aiogram", "aiogram.types", "aiogram.exceptions", "aiogram.enums", "aiogram.fsm", "aiogram.fsm.context", "aiogram.fsm.state", "aiogram.filters",
          "aiogram.utils", "aiogram.client", "aiogram.client.default", "aiogram.methods", "aiohttp", "aiosqlite"):
    sys.modules.setdefault(n, MagicMock())
import db as dbmod
import db_vpn
import vpn_stats


class DB:
    def __init__(self):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        self.c.executescript(dbmod.SCHEMA)
        self.c.executescript(db_vpn.VPN_SCHEMA)
        for tbl, col, ddl in dbmod.MIGRATIONS:                      # ستون‌هایی که با migration اضافه می‌شوند (مثل users.vpn_level)
            cols = [r[1] for r in self.c.execute(f"PRAGMA table_info({tbl})")]
            if cols and col not in cols:
                self.c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {ddl}")
    async def one(self, sql, a=()):
        r = self.c.execute(sql, a).fetchone()
        return dict(r) if r else None
    async def all(self, sql, a=()):
        return [dict(r) for r in self.c.execute(sql, a).fetchall()]


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


db = DB()
c = db.c
for i, (bal, lvl) in enumerate([(1000, "f"), (2000, "n"), (0, "n2"), (500, "f")], 1):
    c.execute("INSERT INTO users(id,balance,created_at,vpn_level) VALUES(?,?,?,?)", (i, bal, 1, lvl))
c.execute("INSERT INTO vpn_panels(name,type,created_at) VALUES('p1','manual',1)")
c.execute("INSERT INTO vpn_plans(title,panel_id,days,price) VALUES('a',1,30,100000)")
now = 100
def order(uid, amount, ref, status="done"):
    c.execute("INSERT INTO orders(user_id,kind,title,qty,ref,amount,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)", (uid, "vpn", "x", 1, ref, amount, status, now, now))
    return c.execute("SELECT last_insert_rowid()").fetchone()[0]
o1 = order(1, 100000, "vpn:new:1")
o2 = order(2, 60000, "vpn:new:1")
o3 = order(1, 40000, "vpn:renew:1:1")
order(3, 90000, "vpn:new:1", status="pending_payment")          # تحویل‌نشده حساب نمی‌شود
for uid, oid, st, test in ((1, o1, "active", 0), (2, o2, "expired", 0), (4, None, "active", 1)):
    c.execute("INSERT INTO vpn_services(user_id,panel_id,plan_id,name,status,order_id,is_test,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)", (uid, 1, 1, f"n{uid}", st, oid, test, now, now))
c.execute("INSERT INTO payments(user_id,method,amount,status,created_at) VALUES(1,'card',100000,'confirmed',1),(2,'card',60000,'confirmed',1),(1,'wallet',40000,'confirmed',1),(3,'card',5,'pending',1)")
d = asyncio.run(vpn_stats.collect(db))
ok(d["users"] == 4 and d["balance"] == 3500, "کاربران و موجودی")
ok(d["buyers"] == 2 and d["test_users"] == 1, "مشتری‌ها و اکانت‌های تست")
ok(d["sales_n"] == 3 and d["sales_sum"] == 200000, "فروش (فقط تحویل‌شده‌ها)")
ok(d["renew_n"] == 1 and d["renew_sum"] == 40000, "تمدید")
ok(d["active_n"] == 1 and d["active_sum"] == 100000, "سرویس‌های فعال فروخته‌شده (تست و منقضی نه)")
ok(d["monthly"] == 100000, "درآمد پیش‌بینی‌شده‌ی ماهانه")
ok(d["panels"] == 1 and d["agent_panels"] == 0, "پنل‌ها")
ok([(g["method"], g["c"], g["s"]) for g in d["gateways"]] == [("card", 2, 160000), ("wallet", 1, 40000)], "درگاه‌ها (فقط تأییدشده)")
t = vpn_stats.render(d)
ok("آمار کلی فروش وی‌پی‌ان" in t and "نوع N" not in t and "VPN" not in t and "کارت به کارت" in t and "۵۰٫۰" not in t and "50.0" in t, "متن نهایی (نرخ تبدیل ۵۰٪)")
ok("20.0" in t, "سهم تمدید ۲۰٪")
print(t)
print("VPN STATS DONE")
