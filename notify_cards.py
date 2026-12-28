"""کارت‌های اعلان برای ادمین و گروه گزارش: شیک، کامل و راست‌به‌چپ‌ایمن.
هر کارت: عنوان، خط جداکننده، چند سطر «ایموجی برچسب: مقدار»، مشخصات کاربر (نام قابل‌کلیک، آیدی عددی قابل‌کپی، یوزرنیم با علامت LRM) و هشتگ برای جستجو.
فروش هر محصول در تاپیک جدا می‌رود: استارز، پریمیوم، گیفت، وی‌پی‌ان، پنل نمایندگی؛ شارژ کیف پول هم تاپیک جدا دارد."""
import re
import time
from html import escape as esc

import report_csv

LINE = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄"
LRM = "\u200e"
AGENT_REFS = ("vpn:agent", "vpn:arenew", "vpn:aaddon")
# نوع فروش ← (ایموجی، نام، تاپیک گروه، هشتگ)
STYLE = {
    "stars": ("⭐", "استارز", "sales_stars", "استارز"),
    "premium": ("👑", "پریمیوم", "sales_premium", "پریمیوم"),
    "gift": ("🎁", "گیفت", "sales_gift", "گیفت"),
    "vpn": ("🛡", "وی‌پی‌ان", "sales_vpn", "وی_پی_ان"),
    "agent": ("🧑‍💼", "پنل نمایندگی", "sales_agent", "نمایندگی"),
}
DELIVERY_FA = {"marketapp": "Marketapp", "provider": "API تأمین‌کننده", "bot": "موجودی ستاره‌ی ربات", "manual": "دستی (ادمین)", "auto": "خودکار"}


def _n(x) -> str:
    return f"{int(x or 0):,}"


def sale_kind(o) -> str:
    k = o.get("kind")
    if k == "vpn" and str(o.get("ref") or "").startswith(AGENT_REFS):
        return "agent"
    return k


def sale_topic(o) -> str:
    """تاپیک گروه برای فروش این سفارش (نوع ناشناخته ← «سایر فروش‌ها»)."""
    return STYLE.get(sale_kind(o), (None, None, "sales", None))[2]


def hashtags(*parts) -> str:
    return " ".join("#" + re.sub(r"[^\w]+", "_", str(p)).strip("_") for p in parts if p)


def when(ts=None) -> str:
    d, t = report_csv.fa_dt(ts or time.time())
    return f"{d} — {t}"


def who_lines(uid, u) -> list:
    u = u or {}
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "کاربر"
    out = [f'👤 کاربر: <a href="tg://user?id={uid}">{esc(name)}</a>', f"🆔 آیدی عددی: <code>{uid}</code>"]
    if u.get("username"):
        out.append(f"✈️ یوزرنیم: {LRM}@{esc(u['username'])}{LRM}")
    return out


def card(title: str, rows: list, who: list | None = None, tags: str = "") -> str:
    out = [f"<b>{title}</b>", LINE] + [f"{e} {lab}: {val}" for e, lab, val in rows if val not in (None, "")]
    if who:
        out += [LINE] + list(who)
    if tags:
        out += ["", tags]
    return "\n".join(out)


async def pay_method(db, oid) -> str:
    r = await db.one("SELECT method FROM payments WHERE order_id=? AND status='confirmed' ORDER BY id DESC LIMIT 1", (oid,))
    if r:
        return r["method"]
    return "wallet" if await db.one("SELECT 1 x FROM wallet_tx WHERE reason=? LIMIT 1", (f"order:{oid}",)) else ""


async def sale_card(shop, o: dict, stage: str = "paid") -> tuple:
    """(متن کارت، تاپیک گروه). stage: paid = پرداخت شد و در حال تحویل | done = تحویل شد."""
    from service import METHOD_FA
    db = shop.db
    kind = sale_kind(o)
    emo, name, topic, tag = STYLE.get(kind, ("🛒", "سفارش", "sales", "سفارش"))
    u = await db.get_user(o["user_id"])
    method = await pay_method(db, o["id"])
    prev = (await db.one("SELECT COUNT(*) c FROM orders WHERE user_id=? AND status='done' AND id<?", (o["user_id"], o["id"])))["c"]
    rows = [("🧾", "سفارش", f"<b>#{o['id']}</b>"), ("📦", "محصول", esc(str(o["title"])))]
    if kind in ("stars", "premium", "gift") and (o.get("target_username") or o.get("target_id")):
        rows.append(("🎯", "گیرنده", f"{LRM}@{esc(str(o['target_username']).lstrip('@'))}{LRM}" if o.get("target_username") else f"<code>{o['target_id']}</code>"))
    rows.append(("💰", "مبلغ", f"<b>{_n(o['amount'])}</b> تومان"))
    if o.get("orig_amount") and o["orig_amount"] > o["amount"]:
        rows.append(("🏷", "تخفیف", f"{_n(o['orig_amount'] - o['amount'])} تومان" + (f" · کد <code>{esc(o['discount_code'])}</code>" if o.get("discount_code") else "")))
    if method:
        rows.append(("💳", "روش پرداخت", esc(str(METHOD_FA.get(method, method)))))
    if o.get("cost"):
        rows.append(("📈", "هزینه / سود", f"{_n(o['cost'])} / <b>{_n(o['amount'] - o['cost'])}</b> تومان"))
    rows.append(("🔁" if prev else "🆕", "مشتری", f"قبلی ({prev} خرید تحویل‌شده)" if prev else "اولین خرید"))
    if stage == "done":
        log = await db.one("SELECT method, started, finished FROM delivery_log WHERE order_id=? ORDER BY id DESC LIMIT 1", (o["id"],))
        if log:
            rows.append(("🚚", "روش تحویل", esc(DELIVERY_FA.get(log["method"], log["method"] or "—"))))
            if log.get("finished") and log.get("started") and log["finished"] >= log["started"]:
                sec = int(log["finished"] - log["started"])
                rows.append(("⏱", "مدت تحویل", f"{sec // 60} دقیقه و {sec % 60} ثانیه" if sec >= 60 else f"{sec} ثانیه"))
    if o.get("note"):
        rows.append(("📝", "یادداشت", esc(str(o["note"]))))
    rows.append(("🕒", "زمان", when()))
    title = f"{emo} خرید جدید — {name}" if stage == "paid" else f"✅ تحویل شد — {name}"
    if stage == "paid":
        rows.insert(2, ("⏳", "وضعیت", "پرداخت شد · در حال تحویل"))
    return card(title, rows, who_lines(o["user_id"], u), hashtags(tag, f"سفارش_{o['id']}", f"کاربر_{o['user_id']}")), topic


async def topup_card(shop, p: dict) -> str:
    from service import METHOD_FA
    u = await shop.db.get_user(p["user_id"])
    rows = [("💰", "مبلغ", f"<b>{_n(p['amount'])}</b> تومان"), ("💳", "روش", esc(str(METHOD_FA.get(p["method"], p["method"])))),
            ("🔖", "کد پیگیری", f"<code>{esc(str(p['ref']))}</code>" if p.get("ref") else None), ("🧾", "شماره‌ی پرداخت", f"P{p['id']}"),
            ("👛", "موجودی جدید", f"<b>{_n((u or {}).get('balance'))}</b> تومان"), ("🕒", "زمان", when())]
    return card("👛 شارژ کیف پول", rows, who_lines(p["user_id"], u), hashtags("شارژ", f"کاربر_{p['user_id']}"))


async def new_user_card(shop, uid, first_name=None, username=None, source="ربات") -> str:
    db = shop.db
    u = await db.get_user(uid) or {}
    total = (await db.one("SELECT COUNT(*) c FROM users"))["c"]
    ref = u.get("referrer_id")
    rows = [("🔢", "شماره‌ی عضو", f"<b>{_n(total)}</b>"), ("🌐", "زبان", esc(str(u.get("lang") or "—"))),
            ("🤝", "معرف", f"<code>{ref}</code>" if ref else None), ("📲", "ورود از", esc(source)), ("🕒", "زمان", when())]
    who = who_lines(uid, {"first_name": first_name or u.get("first_name"), "username": username or u.get("username")})
    return card("👤 کاربر جدید", rows, who, hashtags("کاربر_جدید", f"کاربر_{uid}"))


async def alert_card(shop, title: str, o: dict, reason: str = "", hint: str = "") -> str:
    """هشدار روی یک سفارش (خطای تحویل و …): همان سطرهای کارت فروش + دلیل و پیشنهاد اقدام."""
    text, _ = await sale_card(shop, o, "paid")
    head, _, rest = text.partition("\n")
    extra = (f"\n⚠️ دلیل: {esc(reason)}" if reason else "") + (f"\n🔧 پیشنهاد: {hint}" if hint else "")
    return f"<b>{title}</b>" + rest.replace("⏳ وضعیت: پرداخت شد · در حال تحویل", "⏳ وضعیت: نیازمند بررسی") + extra
