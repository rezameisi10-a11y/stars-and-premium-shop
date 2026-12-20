"""خروجی CSV مرتب برای «گزارش مالی» ربات: ستون‌های فارسی و فقط اطلاعات لازم، تاریخ شمسی و ساعت جدا، نام‌های خوانا (نوع، وضعیت، روش پرداخت)،
مبلغ‌ها عدد خام (برای جمع‌زدن در اکسل)، و ردیف جمع در انتها. UTF-8 با BOM تا اکسل فارسی را درست باز کند."""
import csv
import io
import re
from datetime import datetime, timedelta, timezone

TEHRAN = timezone(timedelta(hours=3, minutes=30))


def g2j(gy: int, gm: int, gd: int):
    """میلادی ← شمسی."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = 355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400 + gd + g_d_m[gm - 1]
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def fa_dt(ts):
    """(تاریخ شمسی «۱۴۰۵/۰۹/۲۸»، ساعت «۱۴:۰۵») به وقت تهران؛ برای زمان خالی ('', '')."""
    if not ts:
        return "", ""
    d = datetime.fromtimestamp(ts, TEHRAN)
    jy, jm, jd = g2j(d.year, d.month, d.day)
    return f"{jy}/{jm:02d}/{jd:02d}", d.strftime("%H:%M")


def plain(label: str) -> str:
    """متن بدون ایموجی ابتدایی (✅ تحویل شد ← تحویل شد)."""
    return re.sub(r"^[^\w]+", "", str(label or "")).strip()


def _csv(header: list, rows: list, total: list | None = None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([(("'" + c) if isinstance(c, str) and c[:1] in ("=", "+", "-", "@") else c) for c in r])
    if total:
        w.writerow([])
        w.writerow(total)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def orders_csv(rows: list, kind_fa: dict, status_fa: dict, tr=lambda x: x) -> bytes:
    header = ["شماره سفارش", "تاریخ", "ساعت", "آیدی کاربر", "یوزرنیم", "نام", "نوع", "محصول", "تعداد", "مبلغ (تومان)", "قیمت تمام‌شده", "سود", "وضعیت", "کد تخفیف"]
    out, n, amount, cost, profit = [], 0, 0, 0, 0
    for r in rows:
        d, t = fa_dt(r["created_at"])
        out.append([r["id"], d, t, r["user_id"], r.get("username") or "", r.get("first_name") or "", plain(tr(kind_fa.get(r["kind"], r["kind"]))), str(r["title"] or "").replace("\n", " ")[:120],
                    r["qty"], r["amount"], r["cost"] or 0, r["profit"] or 0, plain(tr(status_fa.get(r["status"], r["status"]))), r.get("discount_code") or ""])
        if r["status"] == "done":
            n += 1
            amount += r["amount"] or 0
            cost += r["cost"] or 0
            profit += r["profit"] or 0
    total = ["جمع سفارش‌های تحویل‌شده", "", "", "", "", "", "", f"{n} سفارش", "", amount, cost, profit, "", ""]
    return _csv(header, out, total)


def payments_csv(rows: list, method_fa: dict, status_fa: dict, tr=lambda x: x) -> bytes:
    header = ["شماره پرداخت", "تاریخ", "ساعت", "آیدی کاربر", "یوزرنیم", "نام", "شماره سفارش", "روش پرداخت", "مبلغ (تومان)", "وضعیت", "کد پیگیری"]
    out, n, amount = [], 0, 0
    for r in rows:
        d, t = fa_dt(r["created_at"])
        out.append([r["id"], d, t, r["user_id"], r.get("username") or "", r.get("first_name") or "", r["order_id"] or "شارژ کیف پول", plain(tr(method_fa.get(r["method"], r["method"]))), r["amount"],
                    plain(tr(status_fa.get(r["status"], r["status"]))), r.get("ref") or ""])
        if r["status"] == "confirmed":
            n += 1
            amount += r["amount"] or 0
    total = ["جمع پرداخت‌های تأییدشده", "", "", "", "", "", f"{n} پرداخت", "", amount, "", ""]
    return _csv(header, out, total)
