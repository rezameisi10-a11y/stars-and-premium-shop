"""«📈 آمار کلی» بخش فروش VPN در پنل ادمین (و گزارش همان در تاپیک «گزارش» گروه).
تعریف‌ها: فروش = سفارش VPN با وضعیت done؛ تمدید = ref از نوع vpn:renew؛ مشتری = کاربری که حداقل یک سفارش VPN تحویل‌شده دارد؛
درآمد پیش‌بینی‌شده‌ی ماهانه = برای سرویس‌های فعال غیرتست: مبلغ سفارشِ خرید × ۳۰ ÷ روزِ پلن (تقریبی)."""
from service import METHOD_FA
from ui import esc, fmt

LINE = "━━━━━━━━━━━━━━━━━━"


async def collect(db) -> dict:
    one = lambda sql, a=(): db.one(sql, a)          # noqa: E731
    d = {}
    d["users"] = (await one("SELECT COUNT(*) c FROM users"))["c"]
    d["balance"] = (await one("SELECT COALESCE(SUM(balance),0) s FROM users"))["s"]
    d["buyers"] = (await one("SELECT COUNT(DISTINCT user_id) c FROM orders WHERE kind='vpn' AND status='done'"))["c"]
    d["test_users"] = (await one("SELECT COUNT(DISTINCT user_id) c FROM vpn_services WHERE is_test=1"))["c"]
    r = await one("SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM orders WHERE kind='vpn' AND status='done'")
    d["sales_n"], d["sales_sum"] = r["c"], r["s"]
    r = await one("SELECT COUNT(*) c, COALESCE(SUM(amount),0) s FROM orders WHERE kind='vpn' AND status='done' AND ref LIKE 'vpn:renew:%'")
    d["renew_n"], d["renew_sum"] = r["c"], r["s"]
    r = await one("SELECT COUNT(*) c, COALESCE(SUM(o.amount),0) s FROM vpn_services s JOIN orders o ON o.id=s.order_id "
                  "WHERE s.is_test=0 AND s.status='active' AND o.status='done'")
    d["active_n"], d["active_sum"] = r["c"], r["s"]
    d["monthly"] = int((await one("SELECT COALESCE(SUM(o.amount*30.0/p.days),0) s FROM vpn_services s JOIN orders o ON o.id=s.order_id "
                                  "JOIN vpn_plans p ON p.id=s.plan_id WHERE s.is_test=0 AND s.status='active' AND o.status='done' AND p.days>0"))["s"])
    d["lvl_n"] = (await one("SELECT COUNT(*) c FROM users WHERE vpn_level='n'"))["c"]
    d["lvl_n2"] = (await one("SELECT COUNT(*) c FROM users WHERE vpn_level='n2'"))["c"]
    d["agent_panels"] = (await one("SELECT COUNT(*) c FROM vpn_agents WHERE status!='deleted'"))["c"]
    d["panels"] = (await one("SELECT COUNT(*) c FROM vpn_panels"))["c"]
    d["gateways"] = await db.all("SELECT method, COUNT(*) c, COALESCE(SUM(amount),0) s FROM payments WHERE status='confirmed' GROUP BY method ORDER BY s DESC")
    return d


def render(d: dict, tr=lambda x: x) -> str:
    def pct(a, b):
        return f"{(a * 100 / b):.1f}" if b else "0"
    buyers = d["buyers"]
    rows = [
        "📊 <b>آمار کلی فروش VPN</b>", LINE,
        "👥 <b>کاربران</b>",
        f"▫️ کل کاربران: <b>{fmt(d['users'])}</b> نفر",
        f"▫️ کاربران دارای خرید: <b>{fmt(buyers)}</b> نفر",
        f"▫️ دریافت‌کنندگان اکانت تست: <b>{fmt(d['test_users'])}</b> نفر",
        f"▫️ موجودی کل کیف پول‌ها: <b>{fmt(d['balance'])}</b> تومان", "",
        "🧾 <b>فروش</b>",
        f"▫️ تعداد کل فروش: <b>{fmt(d['sales_n'])}</b> عدد",
        f"▫️ جمع کل فروش: <b>{fmt(d['sales_sum'])}</b> تومان",
        f"▫️ سرویس‌های فعال فروخته‌شده: <b>{fmt(d['active_n'])}</b> عدد",
        f"▫️ جمع فروش سرویس‌های فعال: <b>{fmt(d['active_sum'])}</b> تومان",
        f"▫️ جمع کل تمدید: <b>{fmt(d['renew_sum'])}</b> تومان ({fmt(d['renew_n'])} بار)", "",
        "📈 <b>شاخص‌ها</b>",
        f"▫️ نرخ تبدیل به مشتری: <b>{pct(buyers, d['users'])}</b>٪",
        f"▫️ میانگین خرید هر مشتری: <b>{fmt(int(d['sales_sum'] / buyers) if buyers else 0)}</b> تومان",
        f"▫️ درآمد پیش‌بینی‌شده‌ی ماهانه (تقریبی): <b>{fmt(d['monthly'])}</b> تومان",
        f"▫️ سهم تمدید از فروش: <b>{pct(d['renew_sum'], d['sales_sum'])}</b>٪", "",
        "👨‍💼 <b>نمایندگان و پنل‌ها</b>",
        f"▫️ کل نمایندگان: <b>{fmt(d['lvl_n'] + d['lvl_n2'])}</b> نفر (نوع N: {fmt(d['lvl_n'])} | نوع N2: {fmt(d['lvl_n2'])})",
        f"▫️ پنل‌های نمایندگیِ ساخته‌شده: <b>{fmt(d['agent_panels'])}</b> عدد",
        f"▫️ تعداد پنل‌های VPN: <b>{fmt(d['panels'])}</b> عدد", "",
        "💳 <b>درگاه‌های پرداخت</b> (پرداخت‌های موفق)",
    ]
    if not d["gateways"]:
        rows.append("▫️ هنوز پرداخت موفقی ثبت نشده.")
    for g in d["gateways"]:
        rows.append(f"▫️ {esc(tr(METHOD_FA.get(g['method'], g['method'])))}: <b>{fmt(g['c'])}</b> پرداخت · جمع <b>{fmt(g['s'])}</b> تومان")
    return "\n".join(rows)


async def stats_text(shop) -> str:
    return render(await collect(shop.db))
