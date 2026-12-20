"""CSV گزارش مالی ربات (report_csv.py). اجرا: python tests/test_report_csv.py"""
import csv, io, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import report_csv as rc


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


ok(rc.g2j(2026, 12, 19) == (1405, 9, 28), "تبدیل تاریخ ۱۹ دسامبر ۲۰۲۶ ← ۱۴۰۵/۰۹/۲۸")
ok(rc.g2j(2026, 3, 21) == (1405, 1, 1), "نوروز ۱۴۰۵")
ok(rc.g2j(2025, 3, 20) == (1403, 12, 30), "آخر اسفند ۱۴۰۳ (سال کبیسه)")
d, t = rc.fa_dt(1766127000)            # 2025-12-19 06:50 UTC ← 10:20 تهران
ok(d == "1404/09/28" and t == "10:20", "تاریخ و ساعت تهران")
ok(rc.plain("✅ تحویل شد") == "تحویل شد" and rc.plain("کارت به کارت") == "کارت به کارت", "حذف ایموجی")

KIND = {"vpn": "VPN", "stars": "استارز"}
ST = {"done": "✅ تحویل شد", "pending_payment": "⏳ در انتظار پرداخت"}
rows = [{"id": 5, "created_at": 1766127000, "user_id": 11, "username": "ali", "first_name": "علی", "kind": "vpn", "title": "10 گیگ\nویژه", "qty": 1, "amount": 70000,
         "cost": 50000, "profit": 20000, "status": "done", "discount_code": None},
        {"id": 6, "created_at": 1766127000, "user_id": 12, "username": None, "first_name": "سارا", "kind": "stars", "title": "=cmd", "qty": 100, "amount": 30000,
         "cost": 0, "profit": 0, "status": "pending_payment", "discount_code": "OFF"}]
raw = rc.orders_csv(rows, KIND, ST)
ok(raw.startswith(b"\xef\xbb\xbf"), "BOM برای اکسل")
r = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
ok(r[0][:3] == ["شماره سفارش", "تاریخ", "ساعت"], "سرستون فارسی")
ok(r[1][4] == "ali" and r[1][5] == "علی" and r[1][6] == "VPN" and r[1][7] == "10 گیگ ویژه" and r[1][12] == "تحویل شد", "ردیف ۱: کاربر، نوع، عنوان تک‌خطی، وضعیت بدون ایموجی")
ok(r[2][4] == "" and r[2][5] == "سارا" and r[2][7] == "'=cmd" and r[2][13] == "OFF", "ردیف ۲: نام وقتی یوزرنیم نیست؛ جلوگیری از تزریق فرمول")
ok(r[-1][0] == "جمع سفارش‌های تحویل‌شده" and r[-1][9:12] == ["70000", "50000", "20000"], "ردیف جمع فقط تحویل‌شده‌ها")
pay = [{"id": 1, "created_at": 1766127000, "user_id": 11, "username": "ali", "first_name": "علی", "order_id": 5, "method": "card", "amount": 70000, "status": "confirmed", "ref": "P5"},
       {"id": 2, "created_at": 1766127000, "user_id": 11, "username": "ali", "first_name": "علی", "order_id": None, "method": "wallet", "amount": 5000, "status": "pending", "ref": None}]
rp = list(csv.reader(io.StringIO(rc.payments_csv(pay, {"card": "کارت به کارت", "wallet": "کیف پول"}, {"confirmed": "✅ تأیید شد", "pending": "⏳ منتظر پرداخت"}).decode("utf-8-sig"))))
ok(rp[1][6] == "5" and rp[2][6] == "شارژ کیف پول" and rp[1][7] == "کارت به کارت" and rp[1][9] == "تأیید شد", "پرداخت‌ها: روش و وضعیت فارسی؛ بدون سفارش = شارژ کیف پول")
ok(rp[-1][0] == "جمع پرداخت‌های تأییدشده" and rp[-1][8] == "70000", "جمع پرداخت‌های تأییدشده")
print("REPORT CSV DONE")
