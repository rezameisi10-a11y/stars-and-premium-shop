"""پنل مدیریت داخل ربات (بخش اصلی): خانه، آمار، سفارش‌ها، پرداخت‌ها، کاربران، محصولات، ستاره، بکاپ و وارد کردن بکاپ.
بخش‌های دیگر در admin_settings.py و admin_manage.py هستند. دسترسی هر بخش با مجوز ادمین کنترل می‌شود."""
import asyncio
import io
import os
import tempfile
import time
from datetime import datetime

from aiogram import F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message, PreCheckoutQuery

import backup as bk
import provider
from admin_common import TXT, Adm, back_row, make_router, num, short, view, with_data
from apiutil import D
from db import USER_FILTERS
from service import KIND_FA, METHOD_FA, PAY_STATUS_FA, STATUS_FA, Shop, describe_order
from ui import btn, esc, fmt, ikb

router = make_router()

FILTER_LABELS = {"all": "همه", "active": "فعال", "banned": "⛔ مسدود", "balance": "👛 دارای موجودی", "buyers": "🛒 خریدار",
                 "nobuy": "بدون خرید", "referrers": "🤝 معرف", "vip": "🎁 تخفیف شخصی", "new7": "🆕 ۷ روز اخیر", "inactive30": "😴 غیرفعال ۳۰ روز"}
# رتبه‌بندی‌ها: نام → (فیلتر، مرتب‌سازی)
RANKS = {"top_ref": ("referrers", "refs"), "top_spent": ("buyers", "spent"), "top_orders": ("buyers", "orders"),
         "richest": ("balance", "balance"), "newest": ("all", "new"), "oldest": ("all", "old"), "recent": ("all", "seen")}
RANK_LABELS = {"top_ref": "🏆 بیشترین زیرمجموعه", "top_spent": "💰 بیشترین خرید (مبلغ)", "top_orders": "🛒 بیشترین تعداد خرید",
               "richest": "👛 بیشترین موجودی", "newest": "🆕 تازه‌ترین عضو‌ها", "oldest": "📅 قدیمی‌ترین عضو‌ها", "recent": "🕒 آخرین بازدید"}
UPER = 8


def jdate(ts) -> str:
    """تاریخ شمسی (به وقت تهران)."""
    if not ts:
        return "-"
    from datetime import timedelta, timezone
    from webkit import g2j
    d = datetime.fromtimestamp(ts, timezone(timedelta(hours=3, minutes=30)))
    jy, jm, jd = g2j(d.year, d.month, d.day)
    return f"{jy}/{jm:02d}/{jd:02d}"


# ============================================================ خانه
def home_kb(shop: Shop, uid: int):
    c = lambda p: shop.can(uid, p)  # noqa: E731
    rows = []

    def add(*items):
        r = [btn(t, d, role="admin") for t, d, ok in items if ok]
        if r:
            rows.append(r)

    add(("📊 آمار", "adm:stats", c("stats")), ("🧾 صف تحویل", "adm:queue", c("orders")))
    add(("💳 رسیدهای منتظر تأیید", "adm:pays", c("receipts")), ("👥 کاربران", "adm:users", c("users_view")))
    add(("📱 تأیید خودکار پیامکی", "adm:sms", c("receipts")))
    add(("🎫 تیکت‌ها", "adm:tk", c("users_view") and shop.s.get("tickets_on", "1") == "1"))
    add(("📦 محصولات و قیمت", "adm:prod", c("products")), ("💹 نرخ‌ها و قیمت‌گذاری", "adm:rates", c("pricing")))
    add(("⚙️ تنظیمات", "adm:set", c("settings") or c("pricing")), ("🎨 دکمه‌ها و رنگ‌ها", "adm:btn", c("buttons")))
    add(("🏷 کدهای تخفیف", "adm:disc", c("discounts")), ("📢 پیام همگانی", "adm:bcast", c("broadcast")))
    add(("🌐 زبان‌ها", "adm:langs", c("languages")), ("👮 ادمین‌ها", "adm:admins", c("admins")))
    add(("⭐ موجودی ستاره ربات", "adm:stars", c("stars")), ("💾 بکاپ / وارد کردن", "adm:backup", c("backup")))
    add(("🛡 فروش VPN", "adm:vpn", c("vpn")), ("🖥 پنل وب", "adm:web", True))
    rows.append([btn("🔙 منوی کاربر", "menu", role="back", okey="menu:umenu")])
    return ikb(rows)


async def home_text(shop: Shop) -> str:
    st = await shop.db.stats()
    tk = (await shop.db.tk_counts())["open"] if shop.s.get("tickets_on", "1") == "1" else 0
    rv = await shop.db.rc_review_count()
    return (f"⚙️ <b>پنل مدیریت</b>\n\n👥 کاربران: {fmt(st['users'])} | 🧾 در صف تحویل: {st['todo']} | "
            f"💳 رسید منتظر تأیید: {st['waiting']}" + (f" | 🎫 تیکت باز: {tk}" if tk else "") + (f" | 🕵️ بازبینی خودکار: {rv}" if rv else "") + f"\n💰 فروش امروز: {fmt(st['today_revenue'])} تومان")


@router.message(Command("admin"))
async def cmd_admin(m: Message, shop: Shop, state: FSMContext):
    await state.clear()
    await m.answer(await home_text(shop), reply_markup=home_kb(shop, m.from_user.id))


@router.callback_query(F.data == "adm:home")
async def cb_home(cb: CallbackQuery, shop: Shop, state: FSMContext):
    await state.clear()
    await view(cb, await home_text(shop), home_kb(shop, cb.from_user.id))
    await cb.answer()


@router.message(Command("panel"))
async def cmd_panel(m: Message, shop: Shop):
    await send_web_link(m, shop)


async def send_web_link(t, shop: Shop):
    uid = t.from_user.id
    link = shop.make_login_link(uid)
    if not link:
        txt = "🌐 برای فعال‌سازی پنل وب، مقدار <code>PUBLIC_URL</code> را در فایل .env تنظیم کنید (مثلاً https://panel.example.com) و ربات را ریستارت کنید."
    else:
        pw = shop.make_login_otp(uid)
        base = shop.cfg.public_url.rstrip("/")
        txt = (f"🌐 <b>ورود به پنل وب</b>\n\n• لینک ورود سریع (۵ دقیقه، یک‌بارمصرف):\n{esc(link)}\n\n"
               f"یا با نام کاربری و رمز:\n• آدرس: <code>{esc(base)}/login</code>\n• نام کاربری: <code>{uid}</code>\n• رمز یک‌بارمصرف: <code>{esc(pw)}</code>\n\n"
               "⚠️ رمز ۱۰ دقیقه اعتبار دارد و بعد از یک بار ورود باطل می‌شود؛ با هر بار زدن «پنل وب» رمز جدید ساخته می‌شود. این اطلاعات را به کسی ندهید."
               + ("" if shop.cfg.public_url.startswith("https") else "\n⚠️ آدرس شما HTTPS نیست؛ برای امنیت بیشتر پشت SSL قرار دهید."))
        otp_rows = [[InlineKeyboardButton(text="🌐 باز کردن پنل", url=link)] if link.startswith(("http://", "https://")) else [],
                    [InlineKeyboardButton(text="📋 کپی نام کاربری", copy_text=CopyTextButton(text=str(uid))), InlineKeyboardButton(text="📋 کپی رمز", copy_text=CopyTextButton(text=pw))],
                    back_row()]
    msg = t.message if isinstance(t, CallbackQuery) else t
    kb = InlineKeyboardMarkup(inline_keyboard=[r for r in otp_rows if r]) if link else ikb([back_row()])
    await msg.answer(txt, reply_markup=kb, disable_web_page_preview=True)
    if isinstance(t, CallbackQuery):
        await t.answer()


@router.callback_query(F.data == "adm:web")
async def cb_web(cb: CallbackQuery, shop: Shop):
    await send_web_link(cb, shop)


@router.callback_query(F.data == "adm:noop")
async def cb_noop(cb: CallbackQuery):
    await cb.answer()


# ============================================================ آمار
@router.callback_query(F.data == "adm:stats")
async def cb_stats(cb: CallbackQuery, shop: Shop):
    st = await shop.db.stats()
    bal = await shop.star_balance()
    text = (f"📊 <b>آمار</b>\n\n👥 کل کاربران: <b>{fmt(st['users'])}</b> (امروز +{st['new_today']})\n"
            f"✅ سفارش‌های تحویل‌شده: <b>{fmt(st['done'])}</b>\n💰 کل فروش: <b>{fmt(st['revenue'])}</b> تومان\n"
            f"📈 سود ثبت‌شده: <b>{fmt(st['profit'])}</b> تومان (امروز {fmt(st['today_profit'])})\n"
            f"📅 امروز: {st['today_orders']} سفارش | {fmt(st['today_revenue'])} تومان\n"
            f"🧾 در صف تحویل/خطا: <b>{st['todo']}</b>\n💳 رسید منتظر تأیید: <b>{st['waiting']}</b>\n"
            f"⏳ پرداخت در انتظار: {st['pending_pay']}\n👛 مجموع کیف پول کاربران: {fmt(st['wallets'])} تومان\n"
            f"⭐ موجودی ستاره ربات: <b>{bal if bal is not None else 'نامشخص'}</b>")
    await view(cb, text, ikb([[btn("📈 گزارش مالی و خروجی CSV", "adm:rep:7", role="admin")], [btn("🔄 بروزرسانی", "adm:stats", role="action")], back_row()]))
    await cb.answer()


# ---- گزارش مالی (داخل «آمار»)
REP_PERIODS = (("today", "امروز"), ("7", "۷ روز"), ("30", "۳۰ روز"), ("90", "۹۰ روز"), ("all", "همه"))
REP_KIND = {"stars": "⭐ استارز", "premium": "💎 پریمیوم", "gift": "🎁 گیفت", "vpn": "🛡 VPN", "agent": "🧑‍💼 نمایندگی", "config": "🔧 کانفیگ"}


def _rep_since(p: str) -> int:
    from db import TEHRAN
    day = int(datetime.now(TEHRAN).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return 0 if p == "all" else day if p == "today" else day - (int(p) - 1) * 86400


@router.callback_query(F.data.regexp(r"^adm:rep:(today|7|30|90|all)$"))
async def cb_report(cb: CallbackQuery, shop: Shop):
    p = cb.data.split(":")[2]
    r = await shop.db.report(_rep_since(p))
    title = dict(REP_PERIODS)[p]
    L = [f"📈 <b>گزارش مالی — {title}</b>", f"🆕 کاربر جدید: {fmt(r['new_users'])}", "", "<b>فروش سفارش‌های تحویل‌شده</b>"]
    tot_n = tot_rev = tot_profit = 0
    for k in r["kinds"]:
        tot_n += k["n"]; tot_rev += k["rev"]; tot_profit += k["profit"]
        L.append(f"{REP_KIND.get(k['k'], k['k'])}: {fmt(k['n'])} سفارش | {fmt(k['rev'])} تومان | سود {fmt(k['profit'])}")
    if not r["kinds"]:
        L.append("— سفارشی نبوده —")
    else:
        L.append(f"<b>جمع: {fmt(tot_n)} سفارش | {fmt(tot_rev)} تومان | سود {fmt(tot_profit)}</b>")
    L += ["", "<b>پرداخت‌های تأییدشده</b>"]
    for m in r["pays"]:
        L.append(f"{METHOD_FA.get(m['method'], m['method'])}: {fmt(m['n'])} بار | {fmt(m['s'])} تومان")
    if not r["pays"]:
        L.append("— پرداختی نبوده —")
    L.append(f"👛 شارژ کیف پول: {fmt(r['topup']['n'])} بار | {fmt(r['topup']['s'])} تومان")
    L.append("\nسود فقط برای سفارش‌هایی حساب می‌شود که قیمت تمام‌شده‌شان ثبت شده است.")
    rows = [[btn(("• " if k == p else "") + t, f"adm:rep:{k}", role="admin") for k, t in REP_PERIODS],
            [btn("📥 CSV سفارش‌ها", f"adm:repx:{p}:o", role="action"), btn("📥 CSV پرداخت‌ها", f"adm:repx:{p}:p", role="action")],
            back_row("adm:stats")]
    await view(cb, "\n".join(L), ikb(rows))
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:repx:(today|7|30|90|all):[op]$"))
async def cb_report_csv(cb: CallbackQuery, shop: Shop):
    import csv
    _, _, p, what = cb.data.split(":")
    since = _rep_since(p)
    rows = await (shop.db.export_orders(since) if what == "o" else shop.db.export_payments(since))
    if not rows:
        await cb.answer("داده‌ای در این بازه نیست.", show_alert=True)
        return
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = list(rows[0].keys())
    w.writerow(cols + ["jdate"])
    for r in rows:
        w.writerow([("" if r[c] is None else str(r[c]).replace("\n", " ")[:200]) for c in cols] + [jdate(r["created_at"])])
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")                       # BOM تا اکسل فارسی را درست باز کند
    name = f"{'orders' if what == 'o' else 'payments'}_{p}_{datetime.now().strftime('%Y%m%d')}.csv"
    await cb.message.answer_document(BufferedInputFile(data, name), caption=f"📥 {len(rows)} ردیف")
    await cb.answer()


# ============================================================ صف تحویل
@router.callback_query(F.data == "adm:queue")
async def cb_queue(cb: CallbackQuery, shop: Shop):
    rows = await shop.db.queue_orders(20)
    if not rows:
        await view(cb, "🧾 سفارشی در صف تحویل نیست ✅", ikb([back_row()]))
        await cb.answer()
        return
    kb = [[btn(f"#{o['id']} {o['title']} | {STATUS_FA.get(o['status'], '')[:2]}", f"adm:ord:{o['id']}", role="admin")] for o in rows]
    kb.append([btn("🔁 تلاش مجدد همه", "adm:retryall", role="action")])
    kb.append(back_row())
    await view(cb, f"🧾 <b>صف تحویل</b> ({len(rows)} مورد)", ikb(kb))
    await cb.answer()


@router.callback_query(F.data == "adm:retryall")
async def cb_retryall(cb: CallbackQuery, shop: Shop):
    n = await shop.retry_queue(include_failed=True)
    await cb.answer(f"{n} سفارش دوباره تلاش شد.", show_alert=True)


@router.callback_query(F.data.startswith("adm:ord:"))
async def cb_order(cb: CallbackQuery, shop: Shop):
    o = await shop.db.get_order(int(cb.data.split(":")[2]))
    if not o:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    kb = shop.order_admin_kb(o) if o["status"] in ("manual_pending", "failed", "paid") else ikb([back_row("adm:queue")])
    await view(cb, describe_order(o), kb)
    await cb.answer()


@router.callback_query(F.data == "adm:dlresume")
async def cb_dl_resume(cb: CallbackQuery, shop: Shop):
    await shop.resume_delivery()
    await cb.answer("▶️ تحویل خودکار از سر گرفته شد.", show_alert=True)


@router.callback_query(F.data.startswith("oadm:"))
async def cb_order_action(cb: CallbackQuery, shop: Shop):
    _, act, oid = cb.data.split(":")
    if act == "retryfc":      # تأیید دومرحله‌ای برای تلاش مجدد بعد از نتیجه‌ی نامشخص
        await cb.message.answer("⚠️ <b>هشدار</b>: نتیجه‌ی ارسال قبلی نامشخص بود و ممکن است محصول <b>قبلاً ارسال شده</b> باشد. "
                                "اگر دوباره ارسال شود ممکن است دوبار برای کاربر ارسال شود. آیا در سرویس‌دهنده/کیف پول مطمئن شدید که ارسال نشده؟",
                                reply_markup=ikb([[btn("✅ مطمئنم، ارسال کن", f"oadm:retryf:{oid}", role="reject"), btn("❌ انصراف", f"adm:ord:{oid}", role="back")]]))
        await cb.answer()
        return
    res = await shop.admin_order_action(act, int(oid), actor=f"tg:{cb.from_user.id}")
    await cb.answer(res, show_alert=True)
    o = await shop.db.get_order(int(oid))
    if o:
        try:
            await cb.message.edit_text(describe_order(o), reply_markup=shop.order_admin_kb(o) if o["status"] in ("manual_pending", "failed", "paid") else None)
        except TelegramBadRequest:
            pass


# ============================================================ پرداخت‌ها
@router.callback_query(F.data == "adm:pays")
async def cb_pays(cb: CallbackQuery, shop: Shop):
    rows = await shop.db.pending_payments(status="waiting_admin")
    nrv = await shop.db.rc_review_count()
    rv_btn = [btn(f"🕵️ بازبینی رسیدهای خودکار ({nrv})", "adm:rv", role="admin")] if (nrv or (await shop.settings()).get("rc_auto_on") == "1") else None
    if not rows:
        await view(cb, "💳 رسیدی منتظر تأیید نیست ✅", ikb(([rv_btn] if rv_btn else []) + [back_row()]))
        await cb.answer()
        return
    await cb.answer()
    await cb.message.answer(f"💳 {len(rows)} رسید منتظر تأیید (۱۰ مورد آخر در ادامه):")
    for p in rows[-10:]:
        await shop.send_receipt_to(cb.from_user.id, p)
    await cb.message.answer("—", reply_markup=ikb(([rv_btn] if rv_btn else []) + [back_row()]))


@router.callback_query(F.data == "adm:rv")
async def cb_review_list(cb: CallbackQuery, shop: Shop):
    rows = await shop.db.rc_review_list(10)
    total = await shop.db.rc_review_count()
    if not rows:
        await view(cb, "🕵️ رسید تأییدشده‌ی خودکار که منتظر بازبینی باشد نیست ✅\n(تنظیمات: ⚙️ تنظیمات ← درگاه‌ها و روش‌های پرداخت)", ikb([[btn("💳 رسیدها", "adm:pays", role="back")], back_row()]))
        await cb.answer()
        return
    await cb.answer()
    await cb.message.answer(f"🕵️ {total} رسید خودکار منتظر بازبینی (قدیمی‌ترین ۱۰ مورد در ادامه). «واقعی» = نگه‌داشتن سرویس، «جعلی» = قطع سرویس از ربات و پنل:")
    for p in rows:
        await shop.rc.send_review(cb.from_user.id, p)
    await cb.message.answer("—", reply_markup=ikb([[btn("🔄 ادامه / بروزرسانی", "adm:rv", role="action")], back_row()]))


async def _finish_pay(shop: Shop, bot, chat_id, msg_id, base_caption, act, pid, who, reason=""):
    res = await shop.admin_payment_action(act, pid, actor=f"tg:{who.id}", reason=reason)
    try:
        await bot.edit_message_caption(chat_id=chat_id, message_id=msg_id, caption=(base_caption or "")[:900] + f"\n\n{res}" + (f"\n📝 {esc(shop.reject_text(reason))}" if reason and act == "no" else "") + f" — توسط {esc(who.full_name)}", reply_markup=None)
    except TelegramBadRequest:
        pass
    return res


@router.callback_query(F.data.startswith("padm:"))
async def cb_pay_action(cb: CallbackQuery, shop: Shop, state: FSMContext):
    parts = cb.data.split(":")
    act, pid = parts[1], int(parts[2])
    if act == "rv":                                   # بازبینی رسیدِ خودکار-تأییدشده
        from receipt_auto import fake_kb
        res = await shop.rc.review(pid, parts[3], actor=f"tg:{cb.from_user.id}")
        fake = parts[3] == "no" and "جعلی" in res
        try:
            await cb.bot.edit_message_caption(chat_id=cb.message.chat.id, message_id=cb.message.message_id,
                                              caption=((cb.message.caption or "")[:800] + f"\n\n{res} — توسط {esc(cb.from_user.full_name)}")[:1020],
                                              reply_markup=fake_kb(pid) if fake else None)
        except TelegramBadRequest:
            pass
        await cb.answer(res, show_alert=True)
        return
    if act in ("ru", "rw", "rb"):                     # بعد از «جعلی»: مشخصات کاربر / هشدار / مسدودسازی
        p = await shop.db.get_payment(pid)
        if not p or p.get("rc_state") != "fake":
            await cb.answer("این رسید جعلی ثبت نشده است.", show_alert=True)
            return
        uid = p["user_id"]
        if act == "ru":
            card = await user_card(shop, uid)
            if card:
                await cb.message.answer(card[0], reply_markup=card[1])
            await cb.answer()
        elif act == "rw":
            await shop.db.log(f"tg:{cb.from_user.id}", "receipt_warn", f"user {uid} P{pid}")
            await cb.answer(await shop.rc.warn_user(uid), show_alert=True)
        else:
            await shop.db.set_banned(uid, True, f"رسید جعلی P{pid}")
            await shop.audit(f"tg:{cb.from_user.id}", f"⛔ کاربر <code>{uid}</code> را بعد از رسید جعلی P{pid} <b>مسدود</b> کرد")
            await cb.answer("⛔ کاربر مسدود شد.", show_alert=True)
        return
    if act in ("bn", "bny"):                          # بلاک کردن کاربرِ این رسید (با تأیید)
        pp = await shop.db.get_payment(pid)
        if not pp:
            await cb.answer("پرداخت پیدا نشد.", show_alert=True)
            return
        if act == "bn":
            try:
                await cb.message.edit_reply_markup(reply_markup=ikb([[btn("⛔ بله، مسدود کن", f"padm:bny:{pid}", role="reject"), btn("🔙 انصراف", f"padm:nx:{pid}", role="back")]]))
            except TelegramBadRequest:
                pass
            await cb.answer(f"کاربر {pp['user_id']} مسدود شود؟")
            return
        await shop.db.set_banned(pp["user_id"], True, f"مسدود از رسید P{pid}")
        await shop.audit(f"tg:{cb.from_user.id}", f"⛔ کاربر <code>{pp['user_id']}</code> را از روی رسید P{pid} <b>مسدود</b> کرد")
        try:
            await cb.message.edit_reply_markup(reply_markup=shop.receipt_kb(pp))
        except TelegramBadRequest:
            pass
        await cb.answer("⛔ کاربر مسدود شد (از کارت کاربر می‌توانید آزاد کنید).", show_alert=True)
        return
    if act == "no":                                   # دلیل رد را بپرس (دکمه‌ها در همان پیام)
        from service import REJECT_REASONS
        icon = {"fake": "🚫", "amount": "💰", "unclear": "🔍", "notfound": "🏦", "dup": "♻️"}
        rows = [[btn(f"{icon.get(k, '•')} {v}", f"padm:nr:{pid}:{k}", role="reject")] for k, v in REJECT_REASONS.items()]
        rows.append([btn("✍️ دلیل دلخواه (تایپ می‌کنم)", f"padm:nc:{pid}", role="action"), btn("بدون ذکر دلیل", f"padm:nr:{pid}:-", role="reject")])
        rows.append([btn("🔙 انصراف", f"padm:nx:{pid}", role="back")])
        try:
            await cb.message.edit_reply_markup(reply_markup=ikb(rows))
        except TelegramBadRequest:
            pass
        await cb.answer("دلیل رد را انتخاب کنید (برای کاربر ارسال می‌شود).")
        return
    if act == "nx":
        try:
            pp = await shop.db.get_payment(pid)
            await cb.message.edit_reply_markup(reply_markup=shop.receipt_kb(pp))
        except TelegramBadRequest:
            pass
        await cb.answer()
        return
    if act == "nc":
        await state.set_state(Adm.reject_reason)
        await state.update_data(pid=pid, chat_id=cb.message.chat.id, msg_id=cb.message.message_id, caption=cb.message.caption or "")
        await cb.message.answer(f"✍️ دلیل رد پرداخت P{pid} را بنویسید (برای کاربر ارسال می‌شود). برای لغو /admin:")
        await cb.answer()
        return
    reason = ""
    if act == "nr":
        reason = "" if parts[3] == "-" else parts[3]
        act = "no"
    res = await _finish_pay(shop, cb.bot, cb.message.chat.id, cb.message.message_id, cb.message.caption, act, pid, cb.from_user, reason)
    await cb.answer(res, show_alert=True)


@router.message(Adm.reject_reason, TXT)
async def got_reject_reason(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    if not shop.can(m.from_user.id, "receipts"):
        return
    res = await _finish_pay(shop, m.bot, d["chat_id"], d["msg_id"], d.get("caption"), "no", d["pid"], m.from_user, m.text.strip()[:300])
    await m.answer(res)


# ============================================================ کاربران
def users_menu_kb():
    rows = [[btn("🔎 جستجوی کاربر (آیدی/یوزرنیم/نام)", "adm:users:q", role="action")]]
    items = list(FILTER_LABELS.items())
    for i in range(0, len(items), 2):
        rows.append([btn(lab, f"adm:ul:{k}:0", role="admin") for k, lab in items[i:i + 2]])
    for k, lab in RANK_LABELS.items():
        rows.append([btn(lab, f"adm:ul:{k}:0", role="admin")])
    rows.append(back_row())
    return ikb(rows)


@router.callback_query(F.data == "adm:users")
async def cb_users(cb: CallbackQuery, state: FSMContext, shop: Shop):
    await state.clear()
    n = await shop.db.count_users()
    await view(cb, f"👥 <b>کاربران</b> ({fmt(n)} نفر)\nیک فیلتر انتخاب کنید یا جستجو کنید:", users_menu_kb())
    await cb.answer()


@router.callback_query(F.data == "adm:users:q")
async def cb_users_q(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.user_q)
    await cb.message.answer("🔎 آیدی عددی، یوزرنیم، نام کاربر، نام سرویس VPN، نام نماینده یا لینک اشتراک را بفرستید (برای لغو /admin):")
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ul:"))
async def cb_user_list(cb: CallbackQuery, shop: Shop):
    _, _, flt, page = cb.data.split(":")
    page = int(page)
    rank = flt if flt in RANKS else None
    sort = "new"
    if rank:
        flt, sort = RANKS[rank]
    elif flt not in USER_FILTERS:
        flt = "all"
    total = await shop.db.count_users("", flt)
    users = await shop.db.search_users("", UPER, page * UPER, flt, sort)

    def metric(u):
        if rank == "top_ref": return f"🤝{u['refs_n']}"
        if rank == "top_spent": return f"💰{fmt(u['spent'])}ت"
        if rank == "top_orders": return f"🛒{u['orders_n']}"
        if rank in ("newest", "oldest"): return f"📅{jdate(u['created_at'])}"
        if rank == "recent": return f"🕒{jdate(u.get('last_seen'))}"
        return f"{fmt(u['balance'])}ت"
    kb = [[btn(f"{'⛔' if u['banned'] else '👤'} {u['first_name'] or ''} @{u['username'] or '-'} · {metric(u)}", f"adm:u:{u['id']}:l", role="admin")] for u in users]
    flt = rank or flt
    nav = []
    if page > 0:
        nav.append(btn("◀️", f"adm:ul:{flt}:{page - 1}", role="nav"))
    if (page + 1) * UPER < total:
        nav.append(btn("▶️", f"adm:ul:{flt}:{page + 1}", role="nav"))
    if nav:
        kb.append(nav)
    kb.append(back_row("adm:users"))
    await view(cb, f"👥 {RANK_LABELS.get(flt) or FILTER_LABELS.get(flt, flt)} — {fmt(total)} کاربر (صفحه {page + 1})", ikb(kb))
    await cb.answer()


@router.message(Adm.user_q, TXT)
async def got_user_q(m: Message, shop: Shop, state: FSMContext):
    q = m.text.strip()
    users = await shop.db.search_users(q, limit=10)
    svcs = await shop.db.list_vpn_services(q=q, limit=8)           # سرویس‌های VPN مطابق (نام، لینک ساب، یادداشت، کاربر)
    ags = await shop.db.list_agents(q=q, limit=8) if hasattr(shop.db, "list_agents") else []
    if not (users or svcs or ags):
        await m.answer("چیزی پیدا نشد. دوباره بفرستید یا /admin.")
        return
    await state.clear()
    if len(users) == 1 and not svcs and not ags:
        await show_user(m, shop, users[0]["id"])
        return
    kb = [[btn(f"📡 {s['name']} · {s.get('panel_name') or ''} · {s['user_id']}", f"adm:vpn:s:{s['id']}", role="admin")] for s in svcs]
    kb += [[btn(f"🧑‍💼 {a['username']} · {a.get('panel_name') or ''} · {a['user_id']}", f"adm:vpn:ag:{a['id']}", role="admin")] for a in ags]
    kb += [[btn(f"👤 {u['first_name'] or ''} @{u['username'] or '-'} ({u['id']})", f"adm:u:{u['id']}:l", role="admin")] for u in users]
    kb.append(back_row("adm:users"))
    await m.answer(f"نتایج «{esc(q[:40])}»: " + f"{len(svcs)} سرویس VPN، {len(ags)} نماینده، {len(users)} کاربر\n(سرویس‌ها و نماینده‌ها اول آمده‌اند)", reply_markup=ikb(kb))


async def user_card(shop: Shop, uid, back="adm:users") -> tuple[str, object] | None:
    u = await shop.db.get_user(uid)
    if not u:
        return None
    st = await shop.db.user_stats(uid)
    ref = await shop.db.referral_stats(uid)
    me = await shop.db.get_referral(uid)
    codes = await shop.db.user_discounts(uid)
    lines = [f"👤 <b>{esc(u['first_name'])}</b> @{esc(u['username'] or '-')}",
             f"آیدی: <code>{uid}</code> · زبان: {esc(u.get('lang') or '-')}",
             f"📅 تاریخ عضویت: {jdate(u.get('created_at'))}",
             f"👛 موجودی: <b>{fmt(u['balance'])}</b> تومان",
             f"🧾 سفارش‌ها: {st['orders']} (تحویل‌شده {st['done']}) · مجموع خرید: {fmt(st['spent'])} ت · سود از او: {fmt(st['profit'])} ت",
             f"💳 پرداخت‌های موفق: {st['pays_ok']} مورد · {fmt(st['pays_sum'])} ت",
             f"🤝 زیرمجموعه: {ref['count']} (تأییدشده {ref['active']}، در انتظار {ref['pending']})",
             f"وضعیت: {'⛔ مسدود' + (' — ' + esc(u['ban_reason']) if u.get('ban_reason') else '') if u['banned'] else '✅ فعال'}"]
    if me:
        lines.append(f"معرف: <code>{me['referrer_id']}</code> ({me['status']})")
    if u.get("personal_discount"):
        lines.append(f"🎁 تخفیف شخصی: {u['personal_discount']}٪")
    if codes:
        lines.append("🏷 کدهای اختصاصی: " + ", ".join(f"<code>{c['code']}</code>" for c in codes[:6]))
    if u.get("note"):
        lines.append(f"📝 {esc(u['note'])}")
    kb = ikb([
        [btn("➕ افزایش موجودی", f"adm:ub:{uid}:a", role="confirm"), btn("➖ کاهش موجودی", f"adm:ub:{uid}:s", role="reject")],
        [btn("✅ رفع مسدودی" if u["banned"] else "⛔ مسدود کردن", f"adm:ubn:{uid}", role="confirm" if u["banned"] else "reject"),
         btn("✉️ پیام", f"adm:um:{uid}", role="action")],
        [btn("🎁 تخفیف شخصی ٪", f"adm:upd:{uid}", role="action")] + ([btn("🚫 لغو تخفیف شخصی", f"adm:upx:{uid}", role="reject")] if u.get("personal_discount") else []),
        [btn("🎟 ساخت کد اختصاصی", f"adm:upc:{uid}", role="action"), btn("📝 یادداشت", f"adm:unote:{uid}", role="action")],
        [btn("🌐 زبان", f"adm:ulg:{uid}", role="admin"), btn("🤝 زیرمجموعه‌ها", f"adm:ur:{uid}", role="admin")],
        [btn("🧾 سفارش‌ها", f"adm:uo:{uid}", role="admin"), btn("💳 پرداخت‌ها", f"adm:up:{uid}", role="admin"),
         btn("👛 کیف پول", f"adm:uw:{uid}", role="admin")],
        back_row(back),
    ])
    return "\n".join(lines), kb


async def show_user(t, shop: Shop, uid):
    msg = t.message if isinstance(t, CallbackQuery) else t
    card = await user_card(shop, uid, _USER_BACK.get((msg.chat.id, uid), "adm:users"))
    if not card:
        await msg.answer("کاربر پیدا نشد.")
        return
    await msg.answer(card[0], reply_markup=card[1])


_USER_BACK: dict = {}      # (ادمین، کاربر) → مقصد دکمه‌ی بازگشت کارت؛ مثلاً همان تیکتی که از آن آمده


@router.callback_query(F.data.startswith("adm:u:"))
async def cb_user(cb: CallbackQuery, shop: Shop):
    parts = cb.data.split(":")
    uid, key = int(parts[2]), (cb.from_user.id, int(parts[2]))
    extra = parts[3] if len(parts) > 3 else ""
    if extra.startswith("t") and extra[1:].isdigit():
        _USER_BACK[key] = f"adm:tkv:{extra[1:]}"
    elif extra == "l":                                    # از فهرست کاربران آمده
        _USER_BACK.pop(key, None)
    if len(_USER_BACK) > 500:
        _USER_BACK.clear()
    card = await user_card(shop, uid, _USER_BACK.get(key, "adm:users"))
    if not card:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    await view(cb, card[0], card[1])
    await cb.answer()


@router.callback_query(F.data.startswith("adm:uo:"))
async def cb_user_orders(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    rows = await shop.db.user_orders(uid, 15)
    kb = [[btn(f"#{o['id']} {short(o['title'], 22)} | {fmt(o['amount'])} ت | {STATUS_FA.get(o['status'], o['status'])[:2]}", f"adm:uov:{o['id']}", role="admin")] for o in rows]
    kb.append(back_row(f"adm:u:{uid}"))
    await cb.message.answer(f"🧾 سفارش‌های کاربر {uid}" + (" — روی هر سفارش بزنید تا جزئیاتش و (برای سرویس/پنل) دکمه‌ی ارسال کانفیگ بیاید:" if rows else ":\n\nسفارشی ندارد."),
                            reply_markup=ikb(kb))
    await cb.answer()


async def _order_target(shop: Shop, o):
    """سرویس یا پنل نمایندگی مربوط به سفارش: ('svc'|'agent', ردیف) یا None (سفارش‌های استارز/پریمیوم/گیفت چنین چیزی ندارند)."""
    if o["kind"] != "vpn":
        return None
    oid = o["id"]
    svc = await shop.db.vpn_service_by_order(oid)
    if svc:
        return "svc", svc
    ag = await shop.db.agent_by_order(oid)
    if ag:
        return "agent", ag
    parts = (o.get("ref") or "").split(":")          # تمدید/افزودنی: سرویس یا پنلِ همان سفارش
    if len(parts) >= 3 and parts[2].isdigit():
        if parts[1] in ("renew", "addon"):
            svc = await shop.db.get_vpn_service(int(parts[2]))
            return ("svc", svc) if svc else None
        if parts[1] == "arenew":
            ag = await shop.db.get_agent(int(parts[2]))
            return ("agent", ag) if ag else None
    return None


@router.callback_query(F.data.startswith("adm:uov:"))
async def cb_user_order_view(cb: CallbackQuery, shop: Shop):
    o = await shop.db.get_order(int(cb.data.split(":")[2]))
    if not o:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    text = describe_order(o)
    kb = []
    tgt = await _order_target(shop, o)
    if tgt:
        kind, row = tgt
        if kind == "svc":
            text += f"\n\n🛡 سرویس: <code>{esc(row['name'])}</code> · وضعیت: {esc(row['status'])}" + (f" · پنل: {esc(row.get('panel_name') or '-')}" if row.get("panel_name") else "")
        else:
            text += f"\n\n🧑‍💼 پنل نمایندگی: <b>{esc(row.get('title') or '-')}</b> · وضعیت: {esc(row.get('status') or '-')}"
        kb.append([btn("📤 ارسال کانفیگ سرویس برای من" if kind == "svc" else "📤 ارسال اطلاعات پنل نمایندگی برای من", f"adm:uos:{o['id']}", role="confirm")])
    if o["status"] in ("manual_pending", "failed", "paid"):
        kb += list(shop.order_admin_kb(o).inline_keyboard)
    kb.append(back_row(f"adm:uo:{o['user_id']}"))
    await view(cb, text, ikb(kb))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:uos:"))
async def cb_user_order_send(cb: CallbackQuery, shop: Shop):
    o = await shop.db.get_order(int(cb.data.split(":")[2]))
    tgt = await _order_target(shop, o) if o else None
    if not tgt:
        await cb.answer("برای این سفارش سرویس یا پنلی ثبت نشده.", show_alert=True)
        return
    await cb.answer("در حال ارسال…")
    try:
        if tgt[0] == "svc":
            await shop.vpn.send_service(cb.from_user.id, tgt[1])
        else:
            await shop.vpn.agents.send_agent(cb.from_user.id, tgt[1])
    except Exception as e:  # noqa: BLE001
        await cb.message.answer(f"❌ ارسال نشد: {esc(str(e))[:200]}")


@router.callback_query(F.data.startswith("adm:upx:"))
async def cb_pdisc_cancel(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    ok, msg = await shop.admin_set_personal_discount(uid, 0, f"tg:{cb.from_user.id}")
    await cb.answer(("✅ تخفیف شخصی لغو شد." if ok else "❌ " + msg), show_alert=True)
    card = await user_card(shop, uid, _USER_BACK.get((cb.message.chat.id, uid), "adm:users"))
    if card:
        await view(cb, card[0], card[1])


@router.callback_query(F.data.startswith("adm:up:"))
async def cb_user_pays(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    rows = await shop.db.user_payments(uid, 15)
    text = "\n".join(f"P{p['id']} | {METHOD_FA.get(p['method'], p['method'])} | {fmt(p['amount'])} ت | {PAY_STATUS_FA.get(p['status'], p['status'])}" for p in rows) or "پرداختی ندارد."
    await cb.message.answer(f"💳 پرداخت‌های کاربر {uid}:\n\n{text}", reply_markup=ikb([back_row(f"adm:u:{uid}")]))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:uw:"))
async def cb_user_wallet(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    rows = await shop.db.wallet_history(uid, 15)
    text = "\n".join(f"{'+' if t['amount'] > 0 else ''}{fmt(t['amount'])} | {esc(t['reason'][:40])}" for t in rows) or "تراکنشی ندارد."
    await cb.message.answer(f"👛 تراکنش‌های کیف پول {uid}:\n\n{text}", reply_markup=ikb([back_row(f"adm:u:{uid}")]))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ur:"))
async def cb_user_refs(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    rows = await shop.db.list_referrals(uid, 30)
    st = await shop.db.referral_stats(uid)
    label = {"pending": "⏳ منتظر عضویت", "active": "✅ فعال", "left": "🚪 کانال را ترک کرد", "rejected": "❌ رد"}
    text = "\n".join(f"{r['referred_id']} @{r['username'] or '-'} — {label.get(r['status'], r['status'])}" for r in rows) or "ندارد."
    await cb.message.answer(f"🤝 زیرمجموعه‌های {uid}\nپورسانت پرداخت‌شده: {fmt(st['earned'])} ت | در انتظار واریز: {fmt(st['held'])} ت\n\n{text}",
                            reply_markup=ikb([back_row(f"adm:u:{uid}")]))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ubn:"))
async def cb_ban(cb: CallbackQuery, shop: Shop, state: FSMContext):
    uid = int(cb.data.split(":")[2])
    u = await shop.db.get_user(uid)
    if not u:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    if shop.is_admin(uid):
        await cb.answer("ادمین را نمی‌توان مسدود کرد.", show_alert=True)
        return
    if u["banned"]:
        ok, msg = await shop.admin_set_ban(uid, False, "", f"tg:{cb.from_user.id}")
        await cb.answer(msg)
        card = await user_card(shop, uid)
        await view(cb, card[0], card[1])
        return
    await state.set_state(Adm.ban_reason)
    await state.update_data(uid=uid)
    await cb.message.answer("دلیل مسدودی را بفرستید (برای بدون دلیل «-» بفرستید؛ برای لغو /admin):")
    await cb.answer()


@router.message(Adm.ban_reason, TXT)
async def got_ban_reason(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    reason = "" if m.text.strip() == "-" else m.text.strip()
    ok, msg = await shop.admin_set_ban(d["uid"], True, reason, f"tg:{m.from_user.id}")
    await m.answer(("✅ " if ok else "❌ ") + msg)
    await show_user(m, shop, d["uid"])


BAL_REASONS = {"a": [("جبران خسارت", "compensation"), ("هدیه / جایزه", "gift"), ("اصلاح خطای حساب", "fix"), ("بازگشت وجه", "refund")],
               "s": [("اصلاح خطای حساب", "fix"), ("استفاده‌ی نادرست / تخلف", "abuse"), ("برداشت درخواستی کاربر", "withdraw"), ("واریز اشتباهی", "mistake")]}


@router.callback_query(F.data.startswith("adm:ub:"))
async def cb_bal(cb: CallbackQuery, state: FSMContext):
    _, _, uid, op = cb.data.split(":")
    if op not in ("a", "s"):
        await cb.answer()
        return
    await state.set_state(Adm.bal)
    await state.update_data(uid=int(uid), op=op)
    what = "مبلغی که اضافه شود" if op == "a" else "مبلغی که کم شود"
    await cb.message.answer(f"{what} را به تومان بفرستید (فقط عدد). برای لغو /admin")
    await cb.answer()


@router.message(Adm.bal, TXT)
async def got_bal(m: Message, shop: Shop, state: FSMContext):
    parts = m.text.strip().split(maxsplit=1)
    amt = num(parts[0]) if parts else None
    if amt is None or amt <= 0 or amt > 10_000_000_000:
        await m.answer("فقط یک عدد معتبر و بیشتر از صفر بفرستید.")
        return
    d = await state.get_data()
    if len(parts) > 1:                      # میان‌بر: «عدد + دلیل» در یک پیام
        await state.clear()
        await _apply_bal(m, shop, d["uid"], d["op"], amt, parts[1][:100])
        return
    await state.update_data(amt=amt)
    rows = [[btn(lab, f"adm:ubr:{k}", role="action")] for lab, k in BAL_REASONS[d["op"]]]
    rows.append([btn("✍️ دلیل دلخواه", "adm:ubr:custom", role="action"), btn("➖ بدون دلیل", "adm:ubr:none", role="action")])
    await m.answer(f"مبلغ: <b>{fmt(amt)}</b> تومان — {'افزایش' if d['op'] == 'a' else 'کاهش'}\nدلیل را انتخاب کنید:", reply_markup=ikb(rows))


async def _apply_bal(m, shop, uid, op, amt, reason):
    who = getattr(m, "chat", None) and m.chat.id
    actor = f"tg:{who}"
    ok, msg = await shop.admin_adjust_balance(uid, "add" if op == "a" else "sub", amt, reason, actor)
    await m.answer(("✅ " if ok else "❌ ") + msg)
    await show_user(m, shop, uid)


@router.callback_query(F.data.startswith("adm:ubr:"), Adm.bal)
async def cb_bal_reason(cb: CallbackQuery, shop: Shop, state: FSMContext):
    k = cb.data.split(":")[2]
    d = await state.get_data()
    if not d.get("amt"):
        await cb.answer("اول مبلغ را بفرستید.", show_alert=True)
        return
    if k == "custom":
        await state.set_state(Adm.bal_reason)
        await cb.message.answer("دلیل را بنویسید (برای لغو /admin):")
        await cb.answer()
        return
    reason = "" if k == "none" else next((lab for lab, kk in BAL_REASONS[d["op"]] + BAL_REASONS["a" if d["op"] == "s" else "s"] if kk == k), "")
    await state.clear()
    await cb.answer()
    await _apply_bal(cb.message, shop, d["uid"], d["op"], d["amt"], reason)


@router.message(Adm.bal_reason, TXT)
async def got_bal_reason(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    await _apply_bal(m, shop, d["uid"], d["op"], d["amt"], m.text.strip()[:100])


@router.callback_query(F.data.startswith("adm:um:"))
async def cb_msg_user(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.msg_user)
    await state.update_data(uid=int(cb.data.split(":")[2]))
    await cb.message.answer("متن پیام را بفرستید (برای لغو /admin):")
    await cb.answer()


@router.message(Adm.msg_user, TXT)
async def got_msg_user(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    r = await shop.safe_send(d["uid"], f"📩 {esc(m.text)}")
    await m.answer("✅ ارسال شد." if r else "❌ ارسال نشد (کاربر ربات را بلاک کرده).")


@router.callback_query(F.data.startswith("adm:upd:"))
async def cb_pdisc(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.user_pdisc)
    await state.update_data(uid=int(cb.data.split(":")[2]))
    await cb.message.answer("درصد تخفیف شخصی را بفرستید (۰ تا ۹۰؛ ۰ = حذف). این تخفیف روی همه‌ی خریدهای این کاربر خودکار اعمال می‌شود:")
    await cb.answer()


@router.message(Adm.user_pdisc, TXT)
async def got_pdisc(m: Message, shop: Shop, state: FSMContext):
    v = num(m.text)
    if v is None or v > 90:
        await m.answer("عددی بین ۰ تا ۹۰ بفرستید.")
        return
    d = await state.get_data()
    await state.clear()
    ok, msg = await shop.admin_set_personal_discount(d["uid"], v, f"tg:{m.from_user.id}")
    await m.answer(("✅ " if ok else "❌ ") + msg)
    await show_user(m, shop, d["uid"])


@router.callback_query(F.data.startswith("adm:upc:"))
async def cb_upcode(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.user_pcode)
    await state.update_data(uid=int(cb.data.split(":")[2]))
    await cb.message.answer("کد اختصاصی یک‌بارمصرف بساز. فرمت: <code>درصد ساعت-اعتبار</code> مثلاً <code>20 48</code> (۲۰٪ با ۴۸ ساعت اعتبار)\n"
                            "یا مبلغ ثابت: <code>f50000 24</code>. ساعت ۰ = بدون انقضا.")
    await cb.answer()


@router.message(Adm.user_pcode, TXT)
async def got_upcode(m: Message, shop: Shop, state: FSMContext):
    parts = m.text.strip().split()
    try:
        fixed = parts[0].lower().startswith("f")
        val = num(parts[0][1:] if fixed else parts[0])
        hours = num(parts[1]) if len(parts) > 1 else 0
    except IndexError:
        val = hours = None
    if not val or hours is None or (not fixed and val > 100):
        await m.answer("فرمت نامعتبر است. مثال: 20 48")
        return
    d = await state.get_data()
    await state.clear()
    ok, msg, code = await shop.admin_personal_code(d["uid"], 0 if fixed else val, val if fixed else 0, hours, f"tg:{m.from_user.id}")
    await m.answer(("✅ " if ok else "❌ ") + msg + (f"\n<code>{code}</code>" if code else ""))
    await show_user(m, shop, d["uid"])


@router.callback_query(F.data.startswith("adm:unote:"))
async def cb_unote(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.user_note)
    await state.update_data(uid=int(cb.data.split(":")[2]))
    await cb.message.answer("یادداشت مدیریتی را بفرستید («-» برای حذف). کاربر آن را نمی‌بیند:")
    await cb.answer()


@router.message(Adm.user_note, TXT)
async def got_unote(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    await shop.db.set_user_note(d["uid"], "" if m.text.strip() == "-" else m.text.strip())
    await shop.db.log(f"tg:{m.from_user.id}", "user_note", str(d["uid"]))
    await m.answer("✅ ذخیره شد.")
    await show_user(m, shop, d["uid"])


@router.callback_query(F.data.startswith("adm:ulg:"))
async def cb_ulang(cb: CallbackQuery, shop: Shop):
    uid = int(cb.data.split(":")[2])
    rows = [[btn(f"{l['flag']} {l['name']}", f"adm:ulang:{uid}:{l['code']}", role="admin")] for l in shop.bot_langs()]
    rows.append(back_row(f"adm:u:{uid}"))
    await view(cb, f"🌐 زبان کاربر {uid} را انتخاب کنید:", ikb(rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:ulang:"))
async def cb_ulang_set(cb: CallbackQuery, shop: Shop):
    _, _, uid, code = cb.data.split(":")
    if shop.resolve_bot_lang(code):
        await shop.set_user_lang(int(uid), code)
        await shop.db.log(f"tg:{cb.from_user.id}", "user_lang", f"{uid}={code}")
    await cb.answer("انجام شد")
    await cb_user(with_data(cb, f"adm:u:{uid}"), shop)


# ============================================================ محصولات
@router.callback_query(F.data == "adm:prod")
async def cb_prod(cb: CallbackQuery, shop: Shop):
    kb = [[btn(t, f"adm:pk:{k}", role="admin")] for k, t in (("stars", "⭐ استارز"), ("premium", "👑 پریمیوم"), ("gift", "🎁 گیفت‌ها"))]
    kb.append(back_row())
    await view(cb, "📦 <b>محصولات و قیمت</b>", ikb(kb))
    await cb.answer()


@router.callback_query(F.data.startswith("adm:pk:"))
async def cb_prod_kind(cb: CallbackQuery, shop: Shop):
    kind = cb.data.split(":")[2]
    prods = await shop.db.list_products(kind, only_active=False)
    kb = [[btn(f"{'✅' if p['active'] else '🚫'} {p['title']} — {fmt(shop.price(p))} ت{' ✏️' if p['price_override'] else ''}",
               f"adm:p:{p['id']}", role="product")] for p in prods[:40]]
    if kind == "stars":
        kb.append([btn("➕ پکیج جدید", "adm:pnew", role="action")])
    if kind == "gift":
        kb.append([btn("🔄 همگام‌سازی از تلگرام", "adm:gsync", role="action")])
    kb.append(back_row("adm:prod"))
    await view(cb, f"📦 {KIND_FA[kind]} ({len(prods)} مورد)\n✏️ = قیمت دستی", ikb(kb))
    await cb.answer()


@router.callback_query(F.data == "adm:gsync")
async def cb_gsync(cb: CallbackQuery, shop: Shop):
    try:
        n = await shop.sync_gifts()
        await cb.answer(f"{n} گیفت همگام شد.", show_alert=True)
    except Exception as e:
        await cb.answer(f"خطا: {str(e)[:150]}", show_alert=True)


async def product_card(shop: Shop, pid):
    p = await shop.db.get_product(pid)
    if not p:
        return None
    price, cost = shop.pricing.quote(p)
    margin = shop.pricing.margin_for(p)
    text = (f"📦 <b>{esc(p['title'])}</b>\nنوع: {KIND_FA[p['kind']]} | تعداد/ماه/ستاره: {p['qty']}\n"
            f"قیمت فروش: <b>{fmt(price)}</b> تومان {'(دستی)' if p['price_override'] else '(محاسبه‌ی خودکار)'}\n"
            f"🔒 هزینه‌ی تمام‌شده: {fmt(cost)} | سود: {fmt(price - cost)} ({margin}٪{' مخصوص این محصول' if p['margin_override'] is not None else ''})\n"
            f"وضعیت: {'✅ فعال' if p['active'] else '🚫 غیرفعال'}")
    kb = ikb([
        [btn("🚫 غیرفعال کردن" if p["active"] else "✅ فعال کردن", f"adm:pt:{pid}", role="reject" if p["active"] else "confirm")],
        [btn("💰 قیمت دستی", f"adm:pp:{pid}", role="action"), btn("🧮 قیمت خودکار", f"adm:pc:{pid}", role="action")],
        [btn("📈 سود مخصوص", f"adm:pm:{pid}", role="action"), btn("↩️ سود پایه", f"adm:pmc:{pid}", role="action")],
        [btn("✏️ تغییر عنوان", f"adm:ptt:{pid}", role="action")],
        back_row(f"adm:pk:{p['kind']}"),
    ])
    return text, kb


@router.callback_query(F.data.startswith("adm:p:"))
async def cb_product(cb: CallbackQuery, shop: Shop):
    card = await product_card(shop, int(cb.data.split(":")[2]))
    if not card:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    await view(cb, *card)
    await cb.answer()


@router.callback_query(F.data.startswith("adm:pt:"))
async def cb_ptoggle(cb: CallbackQuery, shop: Shop):
    pid = int(cb.data.split(":")[2])
    await shop.db.toggle_product(pid)
    await shop.db.log(f"tg:{cb.from_user.id}", "product_toggle", str(pid))
    await cb_product(with_data(cb, f"adm:p:{pid}"), shop)


@router.callback_query(F.data.startswith("adm:pc:"))
async def cb_pclear(cb: CallbackQuery, shop: Shop):
    pid = int(cb.data.split(":")[2])
    await shop.db.set_price_override(pid, None)
    await cb_product(with_data(cb, f"adm:p:{pid}"), shop)


@router.callback_query(F.data.startswith("adm:pmc:"))
async def cb_pmclear(cb: CallbackQuery, shop: Shop):
    pid = int(cb.data.split(":")[2])
    await shop.db.set_margin_override(pid, None)
    await cb_product(with_data(cb, f"adm:p:{pid}"), shop)


@router.callback_query(F.data.startswith("adm:pp:"))
async def cb_pprice(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.price)
    await state.update_data(pid=int(cb.data.split(":")[2]))
    await cb.message.answer("قیمت جدید را به تومان بفرستید (برای لغو /admin):")
    await cb.answer()


@router.message(Adm.price, TXT)
async def got_price(m: Message, shop: Shop, state: FSMContext):
    v = num(m.text)
    if not v or v < 1000:
        await m.answer("عدد معتبر (حداقل ۱٬۰۰۰ تومان) بفرستید.")
        return
    d = await state.get_data()
    await shop.db.set_price_override(d["pid"], v)
    await shop.db.log(f"tg:{m.from_user.id}", "product_price", f"{d['pid']}={v}")
    await state.clear()
    await m.answer(f"✅ قیمت دستی روی {fmt(v)} تومان تنظیم شد.", reply_markup=ikb([back_row(f"adm:p:{d['pid']}")]))


@router.callback_query(F.data.startswith("adm:pm:"))
async def cb_pmargin(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.margin)
    await state.update_data(pid=int(cb.data.split(":")[2]))
    await cb.message.answer("درصد سود مخصوص این محصول را بفرستید (مثلاً 12.5). کاربر آن را نمی‌بیند:")
    await cb.answer()


@router.message(Adm.margin, TXT)
async def got_margin(m: Message, shop: Shop, state: FSMContext):
    v = D(m.text, -1)
    if v < 0 or v > 1000:
        await m.answer("عدد معتبر بفرستید.")
        return
    d = await state.get_data()
    await shop.db.set_margin_override(d["pid"], float(v))
    await shop.db.log(f"tg:{m.from_user.id}", "product_margin", f"{d['pid']}={v}")
    await state.clear()
    await m.answer(f"✅ سود این محصول {v}٪ شد.", reply_markup=ikb([back_row(f"adm:p:{d['pid']}")]))


@router.callback_query(F.data.startswith("adm:ptt:"))
async def cb_ptitle(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.title)
    await state.update_data(pid=int(cb.data.split(":")[2]))
    await cb.message.answer("عنوان جدید محصول را بفرستید (برای لغو /admin):")
    await cb.answer()


@router.message(Adm.title, TXT)
async def got_title(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    await shop.db.set_product_title(d["pid"], m.text.strip()[:60])
    await state.clear()
    await m.answer("✅ عنوان تغییر کرد.", reply_markup=ikb([back_row(f"adm:p:{d['pid']}")]))


@router.callback_query(F.data == "adm:pnew")
async def cb_pnew(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.new_pack)
    await cb.message.answer("تعداد ستاره پکیج جدید را بفرستید (مثلاً 750):")
    await cb.answer()


@router.message(Adm.new_pack, TXT)
async def got_new_pack(m: Message, shop: Shop, state: FSMContext):
    q = num(m.text)
    if not q or q < 1 or q > 1_000_000:
        await m.answer("عدد معتبر بفرستید.")
        return
    await state.clear()
    ok = await shop.db.add_stars_pack(q)
    await m.answer("✅ پکیج اضافه شد." if ok else "این پکیج از قبل وجود دارد.", reply_markup=ikb([back_row("adm:pk:stars")]))


# ============================================================ ستاره‌های ربات
@router.callback_query(F.data == "adm:stars")
async def cb_stars(cb: CallbackQuery, shop: Shop):
    bal = await shop.star_balance()
    extra = ""
    s = await shop.settings()
    if s.get("prov_balance_url"):
        await shop._check_provider_balance(force=True)
        extra = f"\n🔌 موجودی حساب سرویس‌دهنده: <b>{provider.fmt_balance(shop.provider_balance)}</b>"
    await view(cb, f"⭐ <b>موجودی ستاره ربات:</b> {bal if bal is not None else 'نامشخص'}{extra}\n\n"
                   "پریمیوم و گیفت‌ها (در حالت «bot») از همین موجودی تحویل داده می‌شوند. می‌توانید با ستاره‌های خودتان ربات را شارژ کنید.",
               ikb([[btn("➕ شارژ با ستاره", "adm:stopup", role="confirm"), btn("🔁 تلاش مجدد صف", "adm:retryall", role="action")],
                    [btn("🔄 بروزرسانی", "adm:stars", role="action")], back_row()]))
    await cb.answer()


@router.callback_query(F.data == "adm:stopup")
async def cb_stopup(cb: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.topup)
    await cb.message.answer("تعداد ستاره برای شارژ ربات را بفرستید (برای لغو /admin):")
    await cb.answer()


@router.message(Adm.topup, TXT)
async def got_topup(m: Message, shop: Shop, state: FSMContext):
    n = num(m.text)
    if not n or not 1 <= n <= 100_000:
        await m.answer("عدد معتبر (۱ تا ۱۰۰٬۰۰۰) بفرستید.")
        return
    await state.clear()
    await shop.bot.send_invoice(m.chat.id, title="شارژ موجودی ستاره ربات", description=f"{n} ستاره به موجودی ربات اضافه می‌شود",
                                payload="botstars", currency="XTR", prices=[LabeledPrice(label="Stars", amount=n)])


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery, shop: Shop):
    pl = q.invoice_payload or ""
    if pl.startswith("pay:") and pl[4:].isdigit():
        p = await shop.db.get_payment(int(pl[4:]))
        ok = bool(p and p["method"] == "stars" and p["status"] == "pending" and p["user_id"] == q.from_user.id
                  and int(p["crypto_amount"] or 0) == q.total_amount)
        await q.answer(ok=ok, error_message="این پرداخت دیگر معتبر نیست")
        return
    await q.answer(ok=(pl == "botstars" and shop.can(q.from_user.id, "stars")), error_message="درخواست نامعتبر")


@router.message(F.successful_payment)
async def paid_stars(m: Message, shop: Shop):
    sp = m.successful_payment
    pl = sp.invoice_payload or ""
    if pl.startswith("pay:") and pl[4:].isdigit():
        pid = int(pl[4:])
        p = await shop.db.get_payment(pid)
        if p and p["method"] == "stars" and p["user_id"] == m.from_user.id:
            await shop.confirm_payment(pid, ref=f"xtr:{sp.telegram_payment_charge_id}")
        return
    if pl != "botstars":
        return
    await shop.db.log(f"tg:{m.from_user.id}", "bot_stars_topup", str(sp.total_amount))
    n = await shop.retry_queue()
    await m.answer(f"✅ {sp.total_amount} ستاره به ربات اضافه شد." + (f"\n🔁 {n} سفارش صف دوباره تلاش شد." if n else ""))


# ============================================================ تأیید خودکار پیامکی
async def _sms_menu(shop: Shop):
    s = await shop.settings()
    on = s.get("sms_on") == "1"
    cnt = await shop.db.sms_counts()
    un = cnt.get("unmatched", 0) + cnt.get("ambiguous", 0) + cnt.get("capped", 0)
    text = ("📱 <b>تأیید خودکار پیامکی</b> " + ("✅ روشن" if on else "⛔ خاموش") + "\n\n"
            "اپ فورواردر پیامک روی گوشی‌ای که پیامک بانک می‌آید، هر پیامک را به ربات می‌فرستد؛ اگر دقیقاً یک پرداخت کارت‌به‌کارت منتظر با همان مبلغ باشد، خودکار تأیید می‌شود.\n"
            f"✅ تأییدشده: {cnt.get('matched', 0)} | ❔ مچ‌نشده/نیازمند بررسی: {un}\n"
            "تنظیمات بیشتر: ⚙️ تنظیمات ← تأیید خودکار پیامکی")
    kb = ikb([[btn("⛔ خاموش کردن" if on else "✅ روشن کردن", "adm:sms:t", role="reject" if on else "confirm")],
              [btn("🔗 لینک و QR تنظیم اپ", "adm:sms:qr", role="action")],
              [btn(f"⏳ پیامک‌های مچ‌نشده ({un})", "adm:sms:un", role="admin"), btn("🗑 حذف همه پیامک‌ها", "adm:sms:clr", role="reject")],
              back_row()])
    return text, kb


@router.callback_query(F.data == "adm:sms")
async def cb_sms(cb: CallbackQuery, shop: Shop):
    text, kb = await _sms_menu(shop)
    await view(cb, text, kb)
    await cb.answer()


@router.callback_query(F.data == "adm:sms:t")
async def cb_sms_toggle(cb: CallbackQuery, shop: Shop):
    cur = (await shop.settings()).get("sms_on") == "1"
    await shop.sms.secret()
    await shop.set_setting("sms_on", "0" if cur else "1", f"tg:{cb.from_user.id}")
    text, kb = await _sms_menu(shop)
    await view(cb, text, kb)
    await cb.answer("روشن شد" if not cur else "خاموش شد")


async def _sms_send_cfg(cb: CallbackQuery, shop: Shop, intro: bool):
    from aiogram.types import BufferedInputFile
    from vpn_qr import plain_qr
    url = shop.sms.hook_url()
    if not url:
        await cb.answer("PUBLIC_URL در .env تنظیم نشده؛ بدون آدرس عمومی HTTPS گوشی نمی‌تواند پیامک بفرستد.", show_alert=True)
        return
    await cb.answer()
    cfg = await shop.sms.app_config()
    if intro:
        await cb.message.answer("📲 <b>لینک دانلود نرم‌افزار اندروید:</b>\nhttps://github.com/automagen-ab/sms-relay/releases/latest\n\n"
                                f"🔗 آدرس دریافت پیامک: <code>{esc(url)}</code>")
    png = plain_qr(cfg)
    if png:
        await cb.message.answer_photo(BufferedInputFile(png, "sms.png"), caption="📱 با اسکن QR یا کپی کد زیر و «Import Remote from Clipboard» در تنظیمات اپ، تنظیمات خودکار وارد می‌شود.")
    await cb.message.answer(f"<code>{esc(cfg)}</code>\n\n⚠️ این متن شامل کلید مخفی است؛ برای کسی نفرستید.",
                            reply_markup=ikb([[btn("♻️ ساخت کلید جدید", "adm:sms:rk", role="reject")]]))


@router.callback_query(F.data == "adm:sms:qr")
async def cb_sms_qr(cb: CallbackQuery, shop: Shop):
    await _sms_send_cfg(cb, shop, True)


@router.callback_query(F.data == "adm:sms:rk")
async def cb_sms_rekey(cb: CallbackQuery, shop: Shop):
    await shop.sms.new_secret(f"tg:{cb.from_user.id}")
    await cb.message.answer("♻️ کلید جدید ساخته شد؛ کلید قبلی دیگر کار نمی‌کند. تنظیم جدید را در اپ گوشی دوباره وارد کنید:")
    await _sms_send_cfg(cb, shop, False)


@router.callback_query(F.data == "adm:sms:un")
async def cb_sms_unmatched(cb: CallbackQuery, shop: Shop):
    from sms_pay import STATUS_FA
    rows = await shop.db.sms_list(["unmatched", "ambiguous", "capped"], 10)
    if not rows:
        await view(cb, "⏳ پیامک مچ‌نشده‌ای نیست ✅", ikb([[btn("🔙 بازگشت", "adm:sms", role="back")]]))
        await cb.answer()
        return
    t = "⏳ <b>۱۰ پیامک آخرِ مچ‌نشده</b>\n\n" + "\n\n".join(
        f"#{r['id']} {STATUS_FA.get(r['status'], r['status'])} · {fmt(r['amount'])} تومان\n<code>{esc(r['sender'])}</code>\n{esc(r['body'][:200])}"
        + (f"\n📝 {esc(r['note'])}" if r["note"] else "") for r in rows)
    await view(cb, t[:3900], ikb([[btn("🔙 بازگشت", "adm:sms", role="back")]]))
    await cb.answer()


@router.callback_query(F.data == "adm:sms:clr")
async def cb_sms_clear_ask(cb: CallbackQuery):
    await view(cb, "🗑 همه‌ی پیامک‌های ذخیره‌شده حذف شود؟ (پرداخت‌های تأییدشده تغییری نمی‌کنند)",
               ikb([[btn("✅ بله، حذف کن", "adm:sms:clr2", role="reject"), btn("❌ انصراف", "adm:sms", role="back")]]))
    await cb.answer()


@router.callback_query(F.data == "adm:sms:clr2")
async def cb_sms_clear(cb: CallbackQuery, shop: Shop):
    n = await shop.db.sms_clear()
    await shop.db.log(f"tg:{cb.from_user.id}", "sms_clear", str(n))
    text, kb = await _sms_menu(shop)
    await view(cb, text, kb)
    await cb.answer(f"{n} پیامک حذف شد")


# ============================================================ بکاپ و وارد کردن بکاپ
@router.callback_query(F.data == "adm:backup")
async def cb_backup_menu(cb: CallbackQuery):
    await view(cb, "💾 <b>بکاپ و وارد کردن بکاپ</b>\n\n• «بکاپ کامل» فایل zip شامل دیتابیس (کاربران، سفارش‌ها، تنظیمات، ترجمه‌ها، دکمه‌ها ...) است.\n"
                   "• «با .env» توکن ربات و رمزها هم داخل فایل می‌رود؛ نگهداری امن!\n"
                   "• «وارد کردن بکاپ»: فایل .zip / .db / .tar.gz را بفرستید تا ربات از روی آن بالا بیاید (تا ۲۰ مگابایت؛ برای فایل بزرگ‌تر از پنل وب استفاده کنید).\n"
                   "• «مهاجرت از میرزا»: فایل .sql بکاپ ربات میرزا را بفرستید؛ کاربران، موجودی‌ها، پنل‌ها، پلن‌ها و سرویس‌ها اضافه می‌شوند (چیزی جایگزین نمی‌شود).",
         ikb([[btn("📦 بکاپ کامل (zip)", "adm:backup:zip", role="confirm"), btn("🔐 با .env", "adm:backup:env", role="action")],
              [btn("📥 وارد کردن بکاپ", "adm:restore", role="reject")],
              [btn("🚚 مهاجرت از میرزا", "adm:mirza", role="action")], back_row()]))
    await cb.answer()


@router.callback_query(F.data.in_({"adm:backup:zip", "adm:backup:env"}))
async def cb_backup(cb: CallbackQuery, shop: Shop):
    inc = cb.data.endswith("env")
    if inc and shop.admin_perms.get(cb.from_user.id) != "*":
        await cb.answer("فقط مدیر کامل می‌تواند بکاپ شامل .env و توکن بگیرد.", show_alert=True)
        return
    data = await bk.make_bundle(shop, include_env=inc)
    await cb.message.answer_document(BufferedInputFile(data, filename=f"starshop-backup-{datetime.now():%Y%m%d-%H%M}.zip"),
                                     caption="💾 بکاپ کامل" + (" (شامل .env و توکن)" if inc else "") + " — شامل اطلاعات حساس؛ نگهداری امن")
    await shop.db.log(f"tg:{cb.from_user.id}", "backup", "env" if inc else "db")
    await cb.answer()


@router.callback_query(F.data == "adm:restore")
async def cb_restore(cb: CallbackQuery, state: FSMContext, shop: Shop):
    if shop.admin_perms.get(cb.from_user.id) != "*":     # دیتابیس شامل جدول ادمین‌هاست
        await cb.answer("فقط مدیر کامل می‌تواند بکاپ را بازگردانی کند.", show_alert=True)
        return
    await state.set_state(Adm.restore)
    await cb.message.answer("📥 فایل بکاپ (.zip یا .db یا .tar.gz) را همین‌جا به‌صورت «فایل» بفرستید. (برای لغو /admin)\n"
                            "⚠️ قبل از جایگزینی، از وضعیت فعلی یک بکاپ ایمنی کنار دیتابیس گرفته می‌شود.")
    await cb.answer()


@router.message(Adm.restore, F.document)
async def got_restore_file(m: Message, shop: Shop, state: FSMContext):
    if shop.admin_perms.get(m.from_user.id) != "*":
        await state.clear()
        return
    if (m.document.file_size or 0) > 20 * 1024 * 1024:
        await m.answer("❌ حجم فایل بیش از ۲۰ مگابایت است؛ از «پنل وب ← وارد کردن بکاپ» استفاده کنید.")
        return
    buf = io.BytesIO()
    try:
        await shop.bot.download(m.document, destination=buf)
        db_bytes, env, meta = bk.extract_upload(buf.getvalue())
        path, info = bk.stage_db(db_bytes)
    except ValueError as e:
        await m.answer(f"❌ {esc(str(e))}")
        return
    except Exception as e:  # noqa: BLE001
        await m.answer(f"❌ دریافت فایل ممکن نشد: {esc(str(e)[:120])}")
        return
    await state.update_data(path=path, env=env)
    kb = [[btn("✅ جایگزین کن", "adm:restore:ok", role="reject")]]
    if env:
        kb = [[btn("✅ جایگزین کن (فقط دیتابیس)", "adm:restore:ok", role="reject")],
              [btn("✅ دیتابیس + .env", "adm:restore:env", role="reject")]]
    kb.append([btn("❌ انصراف", "adm:home", role="back")])
    await m.answer(f"📥 فایل معتبر است:\nنام فروشگاه: {esc(info['shop_name'] or '-')}\nکاربران: {fmt(info['users'])} | سفارش‌ها: {fmt(info['orders'])} | "
                   f"محصولات: {info['products']}\nحجم: {info['size'] // 1024} KB\n\n⚠️ دیتابیس فعلی با این فایل جایگزین می‌شود. ادامه می‌دهید؟",
                   reply_markup=ikb(kb))


@router.message(Adm.restore)
async def restore_wrong(m: Message):
    await m.answer("لطفاً فایل بکاپ را به‌صورت «سند/فایل» بفرستید یا /admin بزنید.")


@router.callback_query(F.data.in_({"adm:restore:ok", "adm:restore:env"}))
async def cb_restore_go(cb: CallbackQuery, shop: Shop, state: FSMContext):
    if shop.admin_perms.get(cb.from_user.id) != "*":
        await cb.answer("فقط مدیر کامل.", show_alert=True)
        return
    d = await state.get_data()
    await state.clear()
    if not d.get("path") or not os.path.exists(d["path"]):
        await cb.answer("فایلی در انتظار نیست؛ دوباره شروع کنید.", show_alert=True)
        return
    env = d.get("env") if cb.data.endswith("env") else None
    try:
        res = await bk.apply_restore(shop, d["path"], env)
    except Exception as e:  # noqa: BLE001
        await cb.message.answer(f"❌ بازگردانی ناموفق: {esc(str(e)[:200])}")
        await cb.answer()
        return
    await shop.db.log(f"tg:{cb.from_user.id}", "restore", f"users={res['info']['users']}")
    await cb.message.answer("✅ بکاپ بازگردانی شد." + ("\n🔄 ربات برای اعمال .env دوباره راه‌اندازی می‌شود (اگر سرویس خودکار نیست دستی اجرا کنید)." if res["restart"] else "")
                            + f"\nبکاپ ایمنی: <code>{esc(os.path.basename(res['safety']))}</code>")
    await cb.answer()
    if res["restart"]:
        shop.request_restart()


# ============================================================ مهاجرت از بکاپ میرزا
MIRZA_PENDING: dict[int, dict] = {}


@router.callback_query(F.data == "adm:mirza")
async def cb_mirza(cb: CallbackQuery, state: FSMContext, shop: Shop):
    if shop.admin_perms.get(cb.from_user.id) != "*":
        await cb.answer("فقط مدیر کامل می‌تواند از میرزا وارد کند.", show_alert=True)
        return
    await state.set_state(Adm.mirza)
    await cb.message.answer("🚚 <b>مهاجرت از ربات میرزا</b>\n\nفایل بکاپ میرزا (دامپ MySQL با پسوند <code>.sql</code>، یا zip/gz) را همین‌جا به‌صورت «فایل» بفرستید (تا ۲۰ مگابایت؛ بزرگ‌تر از «پنل وب ← بکاپ»).\n"
                            "ابتدا پیش‌نمایش نشان داده می‌شود و چیزی نوشته نمی‌شود تا تأیید کنید. کاربران/سرویس‌های موجود دست نمی‌خورند. برای لغو /admin")
    await cb.answer()


@router.message(Adm.mirza, F.document)
async def got_mirza_file(m: Message, shop: Shop, state: FSMContext):
    import import_mirza as im
    if shop.admin_perms.get(m.from_user.id) != "*":
        await state.clear()
        return
    if (m.document.file_size or 0) > 20 * 1024 * 1024:
        await m.answer("❌ حجم فایل بیش از ۲۰ مگابایت است؛ از «پنل وب ← بکاپ ← مهاجرت از میرزا» استفاده کنید.")
        return
    buf = io.BytesIO()
    try:
        await shop.bot.download(m.document, destination=buf)
        tabs = await asyncio.get_running_loop().run_in_executor(None, lambda: im.parse_sql(im.read_upload(buf.getvalue())))
        plan = im.build_plan(tabs)
    except (im.MirzaError, ValueError, IndexError) as e:
        await m.answer(f"❌ {esc(str(e)[:200])}")
        return
    except Exception as e:  # noqa: BLE001
        await m.answer(f"❌ دریافت فایل ممکن نشد: {esc(str(e)[:120])}")
        return
    MIRZA_PENDING[m.from_user.id] = {"plan": plan, "exp": time.time() + 900}
    await state.clear()
    s = im.summary(plan)
    warns = "".join(f"\n⚠️ {esc(w)}" for w in plan["warnings"][:6])
    await m.answer("🚚 <b>پیش‌نمایش مهاجرت از میرزا</b>\n\n"
                   f"👥 کاربران: <b>{fmt(s['users'])}</b> (مسدود: {fmt(s['banned'])}، دارای دعوت‌کننده: {fmt(s['referrals'])})\n"
                   f"👛 مجموع موجودی: <b>{fmt(s['balance_total'])}</b> تومان\n"
                   f"🖥 پنل‌ها: <b>{fmt(s['panels'])}</b> | 📦 پلن‌ها: <b>{fmt(s['plans'])}</b>\n"
                   f"📡 سرویس‌ها: <b>{fmt(s['services'])}</b> (ردشده: {fmt(s['skipped_services'])})\n"
                   f"🏷 کدهای تخفیف: <b>{fmt(s['discounts'])}</b>{warns}\n\n"
                   "قبل از نوشتن بکاپ ایمنی گرفته می‌شود. ادامه می‌دهید؟",
                   reply_markup=ikb([[btn("✅ وارد کن + همگام‌سازی با پنل‌ها", "adm:mirza:go:1", role="confirm")],
                                     [btn("✅ وارد کن (بدون همگام‌سازی)", "adm:mirza:go:0", role="action")],
                                     [btn("❌ انصراف", "adm:home", role="back")]]))


@router.message(Adm.mirza)
async def mirza_wrong(m: Message):
    await m.answer("لطفاً فایل بکاپ میرزا را به‌صورت «سند/فایل» بفرستید یا /admin بزنید.")


@router.callback_query(F.data.startswith("adm:mirza:go:"))
async def cb_mirza_go(cb: CallbackQuery, shop: Shop):
    import import_mirza as im
    if shop.admin_perms.get(cb.from_user.id) != "*":
        await cb.answer("فقط مدیر کامل.", show_alert=True)
        return
    item = MIRZA_PENDING.pop(cb.from_user.id, None)
    if not item or item["exp"] < time.time():
        await cb.answer("مهلت تمام شده؛ فایل را دوباره بفرستید.", show_alert=True)
        return
    await cb.answer()
    await cb.message.answer("⏳ در حال وارد کردن؛ برای فایل‌های بزرگ چند دقیقه طول می‌کشد…")
    try:
        res = await im.apply(shop, item["plan"])
    except Exception as e:  # noqa: BLE001
        await cb.message.answer(f"❌ ورود ناموفق: {esc(str(e)[:200])}")
        return
    sync = {}
    if cb.data.endswith(":1") and res["new_service_ids"]:
        sync = await im.sync_new(shop, res["new_service_ids"])
    await shop.db.log(f"tg:{cb.from_user.id}", "mirza_apply", f"users={res['users_new']} services={res['services_new']}")
    t = ("✅ <b>مهاجرت انجام شد</b>\n\n"
         f"👥 کاربران جدید/موجود: {fmt(res['users_new'])} / {fmt(res['users_existing'])}\n👛 موجودی اضافه‌شده: {fmt(res['balances'])} تومان\n"
         f"🖥 پنل‌ها: {fmt(res['panels_new'])} / {fmt(res['panels_existing'])}\n📦 پلن‌ها: {fmt(res['plans_new'])} / {fmt(res['plans_existing'])}\n"
         f"📡 سرویس‌ها: {fmt(res['services_new'])} / {fmt(res['services_existing'])}\n🏷 کدهای تخفیف جدید: {fmt(res['discounts_new'])}")
    if sync:
        t += f"\n🔄 همگام‌سازی: {fmt(sync['synced'])} موفق، {fmt(sync['failed'])} ناموفق"
    t += "".join(f"\n⚠️ {esc(x)}" for x in res["errors"])
    if res.get("safety"):
        t += f"\n\n🛟 بکاپ ایمنی: <code>{esc(os.path.basename(res['safety']))}</code>"
    t += "\n\nپنل‌های واردشده را در «VPN ← پنل‌ها» بررسی و «تست اتصال» بزنید."
    await cb.message.answer(t)
