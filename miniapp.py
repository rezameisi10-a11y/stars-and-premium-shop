"""مینی‌اپ تلگرام (Telegram Mini App) برای مشتریان و ادمین‌ها.

- صفحه‌ی برنامه: GET /app  (فایل miniapp.html؛ متن‌ها با t("متن فارسی") و ترجمه‌ی سمت سرور)
- API: POST /app/api/<action>  با هدر X-Init-Data (initData تلگرام؛ اعتبارسنجی HMAC با توکن ربات)
- ادمین: POST /app/api/admin_login  ← کوکی نشست پنل وب را می‌گذارد و کاربر وارد پنل کامل مدیریت می‌شود.
همه‌ی منطق (قیمت، تخفیف، پرداخت، تحویل) همان توابع Shop است که ربات هم استفاده می‌کند."""
import plancats
import base64
import hashlib
import io
import hmac
import json
import logging
import os
import re
import time
from urllib.parse import parse_qsl

from aiogram.types import BufferedInputFile
from aiohttp import web

import miniapp_ui
from i18n import CATALOG, SRC_LANG
from service import KIND_FA, METHOD_FA, PAY_STATUS_FA, STATUS_FA, Shop, normalize_url
from premium_text import plain_note
from ui import fmt
from vpn_service import STATUS_FA as VPN_STATUS_FA
from vpn_agent import AGENT_STATUS_FA
from vpn_service import VpnError, bar, days_left, fmt_gb, pflag, plimit
from webkit import set_session

log = logging.getLogger("miniapp")

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "miniapp.html")
INITDATA_TTL = 24 * 3600
USERNAME_RE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{4,31})$")
MAX_RECEIPT = 6 * 1024 * 1024
_UI_RE = re.compile(r'\bt\("((?:[^"\\]|\\.)*)"\s*[,)]')
_hits: dict[int, list[float]] = {}


def ui_strings() -> list[str]:
    """همه‌ی متن‌های t("…") فایل miniapp.html (کلید ترجمه = متن فارسی)."""
    try:
        with open(HTML_PATH, encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return []
    return sorted({json.loads('"' + m + '"') for m in _UI_RE.findall(src)})


def verify_init_data(init_data: str, bot_token: str, now: float | None = None):
    """اعتبارسنجی initData طبق مستندات تلگرام. خروجی: dict پارامترها (user به‌صورت dict) یا None."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    got = pairs.pop("hash", "")
    if not got:
        return None
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    want = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(got, want):
        return None
    try:
        if (now or time.time()) - int(pairs.get("auth_date", "0")) > INITDATA_TTL:
            return None
        pairs["user"] = json.loads(pairs.get("user", "null"))
    except ValueError:
        return None
    return pairs if isinstance(pairs["user"], dict) and pairs["user"].get("id") else None


class ApiError(Exception):
    def __init__(self, msg, status=400, code="", extra=None):
        super().__init__(msg)
        self.msg, self.status, self.code, self.extra = msg, status, code, extra or {}


def _rate_limited(uid: int) -> bool:
    now = time.time()
    if len(_hits) > 5000:
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 10]:
            _hits.pop(k, None)
    h = [t for t in _hits.get(uid, []) if now - t < 10]
    h.append(now)
    _hits[uid] = h
    return len(h) > 40


class Ctx:
    """اطلاعات کاربر در یک درخواست: شناسه، زبان، مترجم."""

    def __init__(self, shop: Shop, user: dict, lang: str, start_param: str = ""):
        self.shop, self.uid, self.tg, self.lang, self.start_param = shop, user["id"], user, lang, start_param
        self.tr = shop.tr_lang(lang)


async def _gate(shop: Shop, tg: dict, start_param: str) -> Ctx:
    """ثبت کاربر + زبان اولیه + معرف + مسدودی/تعمیر/عضویت اجباری (مثل GateMiddleware ربات)."""
    uid = tg["id"]
    is_new = await shop.db.upsert_user(uid, tg.get("username"), tg.get("first_name"))
    if is_new:
        guess = shop.resolve_bot_lang(tg.get("language_code"))
        if guess:
            await shop.set_user_lang(uid, guess)
        if start_param:
            await shop.register_referral(uid, start_param, True)
        from ui import esc
        uname = f"@{esc(tg['username'])}" if tg.get("username") else "—"
        await shop.group.post("users", f"👤 <b>کاربر جدید</b>\n{esc(tg.get('first_name') or '')} | {uname} | <code>{uid}</code>")
    lang = await shop.user_lang(uid)
    ctx = Ctx(shop, tg, lang, start_param)
    if shop.is_admin(uid):
        return ctx
    u = await shop.db.get_user(uid)
    if u and u["banned"]:
        raise ApiError(ctx.tr("⛔ حساب شما مسدود شده است.") + (f"\n{(u.get('ban_reason') or '').strip()}" if u.get("ban_reason") else ""), 403, "banned")
    s = await shop.settings()
    if s.get("maintenance") == "1":
        raise ApiError(shop.text("maintenance_text", lang) or ctx.tr("ربات موقتاً در دسترس نیست."), 503, "maintenance")
    if not await shop.is_member(uid):
        chans = await shop.join_buttons(uid, ctx.tr)
        raise ApiError(shop.text("join_text", lang) or ctx.tr("ابتدا در کانال عضو شوید."), 403, "join:", {"channels": chans})
    await shop.on_gate_pass(uid)
    return ctx


def _tr_text(ctx: Ctx, s: str) -> str:
    return ctx.tr(s)


def _otitle(ctx: Ctx, o: dict) -> str:
    return ctx.shop.product_title({"id": o.get("product_id"), "kind": o["kind"], "qty": o["qty"], "title": o["title"]}, ctx.lang)


def _money(ctx: Ctx, amount) -> dict:
    shop = ctx.shop
    return {"amount": int(amount), "text": shop.money(amount, ctx.tr), "short": shop.money(amount, ctx.tr, short=True),
            "crypto": shop.crypto_line(amount)}


def _order_dict(ctx: Ctx, o: dict) -> dict:
    who = "" if o["kind"] == "vpn" else ("@" + o["target_username"]) if o["target_username"] else (str(o["target_id"]) if o["target_id"] else "")
    disc = bool(o.get("discount_code") and o.get("orig_amount") and o["orig_amount"] != o["amount"])
    return {"id": o["id"], "kind": o["kind"], "title": _otitle(ctx, o), "target": who, "status": o["status"],
            "status_text": ctx.tr(STATUS_FA.get(o["status"], o["status"])), "created_at": o["created_at"],
            "price": _money(ctx, o["amount"]),
            "orig": _money(ctx, o["orig_amount"]) if disc else None, "code": o.get("discount_code") if disc else None}


async def _pay_methods(ctx: Ctx, order_id=None, allow_wallet=True, topup=None) -> list[dict]:
    """روش‌های پرداخت فعال (همان شرط‌های pay_methods_kb ربات)."""
    shop = ctx.shop
    s = await shop.settings()
    out = []
    if allow_wallet and s["pm_wallet"] == "1":
        u = await shop.db.get_user(ctx.uid)
        out.append({"id": "wallet", "label": ctx.tr(METHOD_FA["wallet"]), "balance": u["balance"]})
    if s["pm_card"] == "1" and s["card_number"]:
        out.append({"id": "card", "label": ctx.tr(METHOD_FA["card"])})
    if s["pm_zarinpal"] == "1" and shop.gw("zarinpal_merchant") and shop.cfg.public_url:
        out.append({"id": "zarinpal", "label": ctx.tr(METHOD_FA["zarinpal"])})
    if s["pm_ton"] == "1" and shop.gw("ton_wallet"):
        out.append({"id": "ton", "label": ctx.tr(METHOD_FA["ton"])})
    if s["pm_usdt"] == "1" and shop.gw("usdt_wallet"):
        out.append({"id": "usdt", "label": ctx.tr(METHOD_FA["usdt"])})
    if await shop.stars_ok(order_id if order_id else (f"t{int(topup)}" if topup else "")):
        out.append({"id": "stars", "label": ctx.tr(METHOD_FA["stars"])})
    return out


async def _own_pending(ctx: Ctx, oid) -> dict:
    o = await ctx.shop.db.get_order(int(oid or 0))
    if not o or o["user_id"] != ctx.uid or o["status"] != "pending_payment":
        raise ApiError(ctx.tr("این سفارش دیگر قابل پرداخت نیست."), 409)
    return o


# ======================================================================= اکشن‌ها
async def a_init(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    s = await shop.settings()
    u = await shop.db.get_user(ctx.uid)
    lang_row = next((l for l in shop.langs if l["code"] == ctx.lang), None)
    langs = [{"code": l["code"], "name": l["name"], "flag": l["flag"], "rtl": bool(l["rtl"])} for l in shop.bot_langs()]
    items = []
    for it in await shop.db.list_menu(only_enabled=True):
        if it["action"] in ("url", "text"):
            items.append({"id": it["id"], "action": it["action"], "label": shop.menu_label(it, ctx.lang),
                          "url": normalize_url(it["extra"]) if it["action"] == "url" else "",
                          "text": shop.button_text(it, ctx.lang) if it["action"] == "text" else ""})
    kinds = []
    for k in ("stars", "premium", "gift"):
        if await shop.db.list_products(k):
            kinds.append(k)
    vpn_on = shop.vpn.enabled() and bool(await shop.db.list_vpn_plans(active_only=True))
    vpn_n = await shop.db.count_vpn_services(user_id=ctx.uid) if shop.vpn.enabled() else 0
    ag_on = await shop.vpn.agents.available()
    ag_n = await shop.db.count_agents(user_id=ctx.uid)
    order, hidden = miniapp_ui.load_layout(s)
    avail = {"stars": "stars" in kinds, "premium": "premium" in kinds, "gift": "gift" in kinds, "vpn": vpn_on, "agent": ag_on,
             "vpn_my": bool(vpn_on or vpn_n), "vpn_test": bool(vpn_on and await shop.vpn.test_visible(ctx.uid)), "agent_my": bool(ag_on or ag_n)}
    tiles = [k for k in order if k not in hidden and avail.get(k) and k in ("stars", "premium", "gift", "vpn", "agent")]
    rows = [k for k in order if k not in hidden and avail.get(k) and k in ("vpn_test", "vpn_my", "agent_my")]
    support = s["support_username"].lstrip("@")
    ui = {k: ctx.tr(k) for k in ui_strings()}
    mui = miniapp_ui.load(s)
    st = await shop.db.one("SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN status='done' THEN 1 ELSE 0 END),0) done, "
                           "COALESCE(SUM(CASE WHEN status='done' THEN amount ELSE 0 END),0) spent FROM orders WHERE user_id=?", (ctx.uid,))
    inv = (await shop.db.one("SELECT COUNT(*) c FROM referrals WHERE referrer_id=?", (ctx.uid,)))["c"]
    photo = str(ctx.tg.get("photo_url") or "")
    return {
        "mui": mui, "photo": photo if photo.startswith("https://") else "",
        "stats": {"orders": st["n"], "done": st["done"], "spent": _money(ctx, st["spent"]), "invited": inv},
        "user": {"id": ctx.uid, "name": tg_name(ctx.tg), "username": ctx.tg.get("username") or "", "balance": u["balance"],
                 "discount": u.get("personal_discount") or 0, "is_admin": shop.is_admin(ctx.uid)},
        "lang": ctx.lang, "rtl": bool(lang_row["rtl"]) if lang_row else True, "langs": langs if len(langs) > 1 else [],
        "ui": ui, "shop_name": s.get("shop_name") or "", "kinds": kinds, "tiles": tiles, "rows": rows,
        "skin": (s.get("miniapp_skin") or "a") if (s.get("miniapp_skin") or "a") in tuple("abcdefghijklmnopqrst") else "a", "skin_pick": s.get("miniapp_skin_pick", "0") == "1",
        "mode": (s.get("miniapp_mode") or "auto") if (s.get("miniapp_mode") or "auto") in ("auto", "dark", "light") else "auto",
        "kind_titles": {k: ctx.tr(KIND_TITLE[k]) for k in KIND_TITLE},
        "texts": {"welcome": (mui.get("welcome") or {}).get("t") or shop.text("welcome_text", ctx.lang), "rules": shop.text("rules_text", ctx.lang),
                  "support": shop.text("support_text", ctx.lang)},
        "support": support, "items": items, "bot": shop.bot_username, "tickets": s.get("tickets_on", "1") == "1",
        "ai": s.get("miniapp_ai_on", "1") == "1" and shop.ai.enabled(), "ai_vision": shop.ai.vision_on(),
        "vpn": {"on": vpn_on, "mine": vpn_n, "test": await shop.vpn.can_test(ctx.uid)},
        "agent": {"on": ag_on, "mine": ag_n},
        "limits": {"min_topup": int(float(s["min_topup"])), "max_topup": int(float(s["max_topup"]))},
        "pay_step": s.get("pay_step", "1") == "1",
        "methods": [m["id"] for m in await _pay_methods(ctx)],
    }


KIND_TITLE = {"stars": "⭐ خرید استارز", "premium": "👑 اشتراک پریمیوم", "gift": "🎁 گیفت تلگرام"}


def tg_name(tg: dict) -> str:
    return " ".join(x for x in (tg.get("first_name"), tg.get("last_name")) if x) or (tg.get("username") or str(tg["id"]))


async def a_catalog(ctx: Ctx, d: dict) -> dict:
    kind = d.get("kind")
    if kind not in ("stars", "premium", "gift"):
        raise ApiError("bad kind")
    shop = ctx.shop
    u = await shop.db.get_user(ctx.uid)
    prods = await shop.db.list_products(kind)
    return {"kind": kind, "discount": (u or {}).get("personal_discount") or 0,
            "products": [{"id": p["id"], "title": shop.product_title(p, ctx.lang), "price": _money(ctx, shop.price_u(p, u))} for p in prods]}


async def a_order_create(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    p = await shop.db.get_product(int(d.get("product_id") or 0))
    if not p or not p["active"]:
        raise ApiError(ctx.tr("این محصول در دسترس نیست."), 404)
    who = d.get("who")
    uname = None
    target_id = None
    if who == "me":
        if p["kind"] == "stars":
            if not ctx.tg.get("username"):
                raise ApiError(ctx.tr("شما یوزرنیم ندارید؛ یوزرنیم گیرنده را تایپ کنید."))
            uname = ctx.tg["username"]
        else:
            target_id = ctx.uid
    else:
        m = USERNAME_RE.match(str(d.get("username") or "").strip())
        if not m:
            raise ApiError(ctx.tr("یوزرنیم نامعتبر است. مثال: @username"))
        uname = m.group(1)
        if p["kind"] != "stars":
            # ارسال پریمیوم/گیفت با Bot API به شناسه‌ی عددی نیاز دارد؛ فقط کاربرانی که ربات را استارت کرده‌اند
            tu = await shop.db.get_user_by_username(uname)
            if not tu:
                raise ApiError(ctx.tr("این کاربر هنوز ربات را استارت نکرده است. از او بخواهید ربات را باز کند."))
            target_id = tu["id"]
    u = await shop.db.get_user(ctx.uid)
    price, cost = await shop.quote_order(p, u)
    oid = await shop.db.create_order(ctx.uid, p, target_id, uname, price, cost)
    return await a_order_get(ctx, {"order_id": oid})


async def a_order_get(ctx: Ctx, d: dict) -> dict:
    o = await ctx.shop.db.get_order(int(d.get("order_id") or 0))
    if not o or o["user_id"] != ctx.uid:
        raise ApiError(ctx.tr("سفارش پیدا نشد."), 404)
    out = _order_dict(ctx, o)
    out["methods"] = await _pay_methods(ctx, o["id"]) if o["status"] == "pending_payment" else []
    ref = str(o.get("ref") or "")
    if o["status"] == "done" and ref.startswith("vpn:"):
        ag = await ctx.shop.db.agent_by_order(o["id"])
        if ag:
            out["agent_id"] = ag["id"]
    return out


async def a_discount(ctx: Ctx, d: dict) -> dict:
    o = await _own_pending(ctx, d.get("order_id"))
    ok, msg, _new = await ctx.shop.apply_discount(o["id"], ctx.uid, str(d.get("code") or ""), ctx.tr)
    if not ok:
        raise ApiError(msg)
    out = await a_order_get(ctx, {"order_id": o["id"]})
    out["message"] = msg
    return out


async def a_pay(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    method = d.get("method")
    if method not in METHOD_FA:
        raise ApiError(ctx.tr("روش پرداخت نامعتبر است."))
    s = await shop.settings()
    order = None
    if d.get("topup"):
        try:
            amount = int(d["topup"])
        except (TypeError, ValueError):
            raise ApiError(ctx.tr("مبلغ نامعتبر است."))
        lo, hi = int(float(s["min_topup"])), int(float(s["max_topup"]))
        if amount < lo or amount > hi:
            raise ApiError(ctx.tr("مبلغ نامعتبر است. بین {lo} تا {hi} تومان، فقط عدد.", lo=fmt(lo), hi=fmt(hi)))
        if method == "wallet":
            raise ApiError(ctx.tr("برای شارژ نمی‌توان از کیف پول استفاده کرد."))
    else:
        order = await _own_pending(ctx, d.get("order_id"))
        amount = order["amount"]
    if method not in [m["id"] for m in await _pay_methods(ctx, order["id"] if order else None, allow_wallet=order is not None, topup=None if order else amount)]:
        raise ApiError(ctx.tr("روش پرداخت نامعتبر است."))
    if method == "wallet":
        if not await shop.pay_with_wallet(order["id"], ctx.uid):
            raise ApiError(ctx.tr("موجودی کیف پول کافی نیست."))
        return {"done": True, "order_id": order["id"], "kind": order["kind"], "agent": (order.get("ref") or "").startswith(("vpn:agent", "vpn:arenew", "vpn:aaddon")), "message": ctx.tr("✅ پرداخت از کیف پول انجام شد؛ سفارش #{oid} در حال تحویل است.", oid=order["id"])}
    try:
        pid, _text, kb = await shop.create_payment(method, ctx.uid, amount, order["id"] if order else None, ctx.tr)
    except ValueError as e:
        raise ApiError(str(e))
    p = await shop.db.get_payment(pid)
    out = {"payment_id": pid, "method": method, "amount": _money(ctx, amount), "code": f"P{pid}", "order_id": order["id"] if order else None}
    if method == "card":
        out.update(card=s["card_number"], owner=s["card_owner"] or "", note=s.get("card_note") or "")
        if p.get("pay_amount"):                                  # مبلغ یکتا (پیامکی): همین رقم باید واریز شود
            out.update(amount=_money(ctx, p["pay_amount"]), pay_exact=int(p["pay_amount"]))
    elif method == "zarinpal":
        out["url"] = f"https://payment.zarinpal.com/pg/StartPay/{p['ref']}"
    elif method == "ton":
        out.update(address=shop.gw("ton_wallet"), crypto=round(p["crypto_amount"], 5))
    elif method == "usdt":
        out.update(address=shop.gw("usdt_wallet"), crypto=round(p["crypto_amount"], 3))
    elif method == "stars":
        out.update(stars=int(p["crypto_amount"]), message=ctx.tr("⭐ فاکتور در چت ربات ارسال شد؛ آنجا پرداخت کنید."))
    return out


async def a_pay_cancel(ctx: Ctx, d: dict) -> dict:
    if not await ctx.shop.cancel_payment(int(d.get("payment_id") or 0), ctx.uid):
        raise ApiError(ctx.tr("این پرداخت دیگر قابل انصراف نیست (رسید ارسال شده یا پرداخت بسته شده است)."), 409)
    return {"ok": True, "message": ctx.tr("🚫 پرداخت لغو شد. اگر مبلغی واریز کرده‌اید با پشتیبانی تماس بگیرید.")}


async def a_order_cancel(ctx: Ctx, d: dict) -> dict:
    if not await ctx.shop.cancel_order(int(d.get("order_id") or 0), ctx.uid):
        raise ApiError(ctx.tr("این سفارش دیگر قابل پرداخت نیست."), 409)
    return {"ok": True, "message": ctx.tr("🚫 لغو شد.")}


async def a_receipt(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    p = await shop.db.get_payment(int(d.get("payment_id") or 0))
    if not p or p["user_id"] != ctx.uid or p["status"] != "pending" or p["method"] != "card":
        raise ApiError(ctx.tr("این پرداخت دیگر فعال نیست. دوباره از منو اقدام کنید."), 409)
    raw = str(d.get("image") or "")
    if "," in raw[:80]:
        raw = raw.split(",", 1)[1]
    try:
        blob = base64.b64decode(raw, validate=False)
    except ValueError:
        raise ApiError(ctx.tr("لطفاً فقط عکس رسید را ارسال کنید. برای خروج /start را بزنید."))
    if not blob or len(blob) > MAX_RECEIPT or not (blob[:3] == b"\xff\xd8\xff" or blob[:8] == b"\x89PNG\r\n\x1a\n" or blob[:4] == b"RIFF"):
        raise ApiError(ctx.tr("لطفاً فقط عکس رسید را ارسال کنید. برای خروج /start را بزنید."))
    # عکس را برای خود کاربر می‌فرستیم تا file_id معتبر بگیریم (همان رسیدی که در ربات می‌فرستاد)
    try:
        msg = await shop.bot.send_photo(ctx.uid, BufferedInputFile(blob, "receipt.jpg"), caption=ctx.tr("🧾 رسید دریافت شد. پس از بررسی ادمین، نتیجه همین‌جا اعلام می‌شود."))
    except Exception as e:  # noqa: BLE001
        log.warning("receipt upload failed: %s", e)
        raise ApiError(ctx.tr("لطفاً فقط عکس رسید را ارسال کنید. برای خروج /start را بزنید."))
    import hashlib
    await shop.submit_receipt(p["id"], msg.photo[-1].file_id, "h:" + hashlib.sha256(blob).hexdigest())
    return {"ok": True, "message": ctx.tr("🧾 رسید دریافت شد. پس از بررسی ادمین، نتیجه همین‌جا اعلام می‌شود.")}


async def a_check(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    p = await shop.db.get_payment(int(d.get("payment_id") or 0))
    if not p or p["user_id"] != ctx.uid:
        raise ApiError(ctx.tr("پرداخت پیدا نشد."), 404)
    if p["status"] == "pending":
        await shop.check_crypto()
        p = await shop.db.get_payment(p["id"])
    texts = {"confirmed": ctx.tr("✅ پرداخت شما تأیید شده است."), "pending": ctx.tr("⏳ هنوز پرداختی دریافت نشده است."),
             "expired": ctx.tr("⌛ مهلت این پرداخت تمام شده است."), "rejected": ctx.tr("❌ پرداخت رد شده است.")}
    return {"status": p["status"], "order_id": p.get("order_id"), "message": texts.get(p["status"], ctx.tr(PAY_STATUS_FA.get(p["status"], p["status"])))}


async def a_wallet(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    u = await shop.db.get_user(ctx.uid)
    hist = await shop.db.wallet_history(ctx.uid, limit=20)
    st = await shop.db.user_profile_stats(ctx.uid)
    lang_name = next((l["name"] for l in shop.langs if l["code"] == ctx.lang), ctx.lang) if getattr(shop, "langs", None) else ctx.lang
    return {"balance": u["balance"], "methods": [m["id"] for m in await _pay_methods(ctx, allow_wallet=False, topup=int(float((await shop.settings())["min_topup"])))],
            "limits": {"min": int(float((await shop.settings())["min_topup"])), "max": int(float((await shop.settings())["max_topup"]))},
            "profile": {"id": ctx.uid, "username": u.get("username") or "", "name": tg_name(ctx.tg), "joined": u["created_at"], "last_seen": u.get("last_seen") or 0,
                        "lang": lang_name, "discount": u.get("personal_discount") or 0,
                        "orders": st["orders"], "done": st["done"], "pending": st["pending"], "issue": st["issue"], "spent": _money(ctx, st["spent"]),
                        "topped": _money(ctx, st["topped"]), "invited": st["invited"], "earned": _money(ctx, st["earned"])},
            "history": [{"amount": t["amount"], "reason": t["reason"].split(" ")[0].split(":")[0], "ts": t["created_at"]} for t in hist]}


async def a_orders(ctx: Ctx, d: dict) -> dict:
    rows = await ctx.shop.db.user_orders(ctx.uid, 30)
    return {"orders": [_order_dict(ctx, o) for o in rows]}


async def a_referral(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    s = await shop.settings()
    st = await shop.db.referral_stats(ctx.uid)
    return {"link": f"https://t.me/{shop.bot_username}?start=ref_{ctx.uid}", "percent": s.get("referral_percent", "0"),
            "bonus": int(float(s.get("referral_join_bonus") or 0)), "need_join": bool(shop._need_join()), "stats": st}


async def a_set_lang(ctx: Ctx, d: dict) -> dict:
    code = ctx.shop.resolve_bot_lang(str(d.get("lang") or ""))
    if not code:
        raise ApiError("bad lang")
    await ctx.shop.set_user_lang(ctx.uid, code)
    return {"ok": True}


# ======================================================================= VPN
def _vpn_err(ctx: Ctx, e: VpnError) -> ApiError:
    return ApiError(ctx.tr(str(e)))


def _cats_out(cats) -> list:
    return [{"id": c["id"], "title": c["title"], "style": c["style"] if c["style"] in ("primary", "success", "danger") else "", "count": c["count"]} for c in cats]


def _plan_dict(ctx: Ctx, p: dict) -> dict:
    return {"id": p["id"], "title": p["title"], "days": p["days"], "gb": p["gb"], "panel": p.get("panel_name", ""), "panel_id": p["panel_id"],
            "price": _money(ctx, p["user_price"]), "note": plain_note(p.get("note")), "cat_id": p.get("cat_id") or 0}


def _svc_dict(ctx: Ctx, sv: dict, full=False) -> dict:
    left = days_left(sv["expires_at"])
    out = {"id": sv["id"], "name": sv["name"], "title": sv["title"] or "", "status": sv["status"], "status_text": ctx.tr(VPN_STATUS_FA.get(sv["status"], sv["status"])),
           "used": sv["used_bytes"], "total": sv["total_bytes"], "used_text": fmt_gb(sv["used_bytes"]), "total_text": fmt_gb(sv["total_bytes"]) if sv["total_bytes"] else "",
           "percent": min(100, int(sv["used_bytes"] * 100 / sv["total_bytes"])) if sv["total_bytes"] else 0, "days_left": left,
           "expires_at": sv["expires_at"], "is_test": bool(sv["is_test"]), "panel_id": sv["panel_id"], "pending": sv["status"] == "pending_manual"}
    if full:
        out.update(sub_url=sv["sub_url"], links=json.loads(sv["links"] or "[]")[:6], help=(ctx.shop.s.get("vpn_help_text") or "").strip(),
                   can_addon=ctx.shop.s.get("vpn_allow_addon", "1") == "1" and not sv["is_test"], can_revoke=ctx.shop.s.get("vpn_allow_revoke", "1") == "1" and bool(sv["sub_url"]) and pflag(sv, "revoke"),
                   can_renew=not sv["is_test"] and sv["status"] != "pending_manual",
                   can_toggle=pflag(sv, "toggle") and sv["status"] in ("active", "disabled"), on=sv["status"] != "disabled",
                   can_note=pflag(sv, "unote"), note=(json.loads(sv["meta"] or "{}").get("unote") or ""),
                   can_delete=pflag(sv, "udelete") and (sv["status"] == "expired" or bool(sv["expires_at"] and sv["expires_at"] < time.time() and sv["status"] != "pending_manual")),
                   can_report=pflag(sv, "report"), can_move=bool(ctx.shop.vpn.ops.show_button(sv)))
    return out


async def _own_svc(ctx: Ctx, sid) -> dict:
    sv = await ctx.shop.db.get_vpn_service(int(sid or 0))
    if not sv or sv["user_id"] != ctx.uid or sv["status"] == "deleted":
        raise ApiError(ctx.tr("سرویس پیدا نشد."), 404)
    return sv


async def a_vpn_plans(ctx: Ctx, d: dict) -> dict:
    shop = ctx.shop
    if not shop.vpn.enabled():
        raise ApiError(ctx.tr("فروش VPN فعال نیست."), 403)
    u = await shop.db.get_user(ctx.uid)
    plans = await shop.vpn.plans_for(u)
    cats, other = plancats.split(await shop.db.list_cats("vpn", active_only=True), plans)
    ids = {c["id"] for c in cats}
    for p in plans:                                         # پلن در دسته‌ی غیرفعال/خالی = «سایر»
        p["cat_id"] = p.get("cat_id") if p.get("cat_id") in ids else 0
    return {"plans": [_plan_dict(ctx, p) for p in plans], "cats": _cats_out(cats), "other": other, "test": False, "ask_name": (shop.s.get("vpn_name_mode") or "random") == "ask",
            "discount": (u or {}).get("personal_discount") or 0}


async def a_vpn_order(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.create_order(ctx.uid, int(d.get("plan_id") or 0), str(d.get("name") or "").strip().lower() or None)
    except VpnError as e:
        raise _vpn_err(ctx, e)
    return await a_order_get(ctx, {"order_id": oid})


async def a_vpn_test_options(ctx: Ctx, d: dict) -> dict:
    ps = await ctx.shop.vpn.test_panels(ctx.uid)
    return {"panels": [{"id": p["id"], "name": p["name"], "used": used} for p, used in ps]}


async def a_vpn_test(ctx: Ctx, d: dict) -> dict:
    try:
        sid = await ctx.shop.vpn.create_test(ctx.uid, int(d.get("panel_id") or 0) or None)
    except VpnError as e:
        raise _vpn_err(ctx, e)
    sv = await ctx.shop.db.get_vpn_service(sid)
    try:
        await ctx.shop.vpn.send_service(ctx.uid, sv, new=True)
    except Exception:  # noqa: BLE001
        pass
    return {"id": sid}


async def a_vpn_services(ctx: Ctx, d: dict) -> dict:
    rows = await ctx.shop.db.list_vpn_services(user_id=ctx.uid, limit=50)
    return {"services": [_svc_dict(ctx, r) for r in rows], "test": False}


async def a_vpn_service(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    fresh = time.time() - (sv["last_sync"] or 0)
    if (d.get("refresh") and fresh > 10) or fresh > 60:                   # «تازه‌سازی» پشت‌سرهم به پنل فشار نیاورد
        try:
            sv = await ctx.shop.vpn.sync(sv, force=bool(d.get("refresh")))
        except Exception:  # noqa: BLE001
            if d.get("refresh"):
                raise ApiError(ctx.tr("ارتباط با سرور برقرار نشد؛ کمی بعد دوباره تلاش کنید."))
    out = _svc_dict(ctx, sv, full=True)
    data = sv["sub_url"] or (out["links"][0] if out["links"] else "")
    png = await ctx.shop.vpn.qr_png(data) if data else None
    out["qr"] = "data:image/png;base64," + base64.b64encode(png).decode() if png else ""
    out["addons"] = []
    if out.get("can_addon"):
        u = await ctx.shop.db.get_user(ctx.uid)
        out["addons"] = [{"id": a["id"], "title": a["title"], "price": _money(ctx, ctx.shop._personal(a["price"], u))}
                         for a in await ctx.shop.db.list_vpn_addons(active_only=True)]
    return out


async def a_vpn_renew_plans(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    u = await ctx.shop.db.get_user(ctx.uid)
    plans = [p for p in await ctx.shop.vpn.plans_for(u) if p["panel_id"] == sv["panel_id"]]
    return {"service": _svc_dict(ctx, sv), "plans": [_plan_dict(ctx, p) for p in plans]}


async def a_vpn_renew(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.renew_order(ctx.uid, int(d.get("id") or 0), int(d.get("plan_id") or 0))
    except VpnError as e:
        raise _vpn_err(ctx, e)
    return await a_order_get(ctx, {"order_id": oid})


async def a_vpn_addons(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    shop = ctx.shop
    if shop.s.get("vpn_allow_addon", "1") != "1":
        raise ApiError(ctx.tr("خرید بسته‌ی اضافه فعال نیست."))
    u = await shop.db.get_user(ctx.uid)
    custom = {k: {"price": _money(ctx, shop._personal(c["price"], u)), "min": c["min"], "max": c["max"]} for k, c in shop.vpn.custom_cfg(sv).items()}
    return {"service": _svc_dict(ctx, sv), "custom": custom, "addons": [{"id": a["id"], "title": a["title"], "gb": a["gb"], "days": a["days"], "price": _money(ctx, shop._personal(a["price"], u))}
                                                     for a in await shop.db.list_vpn_addons(active_only=True)]}


async def a_vpn_addon(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.addon_order(ctx.uid, int(d.get("id") or 0), int(d.get("addon_id") or 0))
    except VpnError as e:
        raise _vpn_err(ctx, e)
    return await a_order_get(ctx, {"order_id": oid})


async def a_vpn_custom(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.custom_order(ctx.uid, int(d.get("id") or 0), str(d.get("kind") or ""), float(d.get("amount") or 0))
    except (VpnError, ValueError) as e:
        raise _vpn_err(ctx, e) if isinstance(e, VpnError) else ApiError(ctx.tr("فقط یک عدد معتبر بفرستید."))
    return await a_order_get(ctx, {"order_id": oid})


async def a_vpn_move_opts(ctx: Ctx, d: dict) -> dict:
    from vpn_ops import MoveError
    sv = await _own_svc(ctx, d.get("id"))
    ops = ctx.shop.vpn.ops
    sv = await ctx.shop.vpn.sync_safe(sv)
    sv = await ctx.shop.db.get_vpn_service(sv["id"]) or sv
    if not await ops.can_user_move(sv):
        raise ApiError(ctx.tr("تغییر لوکیشن برای این سرویس فعال نیست."), 403)
    try:
        gb, days = ops.preview(sv)
    except MoveError as e:
        raise ApiError(ctx.tr(str(e)), 400)
    return {"service": _svc_dict(ctx, sv, True), "gb": gb, "days": days, "targets": [{"id": p["id"], "name": p["name"]} for p in await ops.targets(sv)]}


async def a_vpn_move(ctx: Ctx, d: dict) -> dict:
    from vpn_ops import MoveError
    try:
        row = await ctx.shop.vpn.ops.user_move(ctx.uid, int(d.get("id") or 0), int(d.get("panel_id") or 0))
    except MoveError as e:
        raise ApiError(ctx.tr(str(e)), 400)
    await ctx.shop.vpn.send_service(ctx.uid, row)                  # لینک جدید داخل چت ربات هم می‌آید
    return {"id": row["id"], "message": ctx.tr("✅ سرویس شما به لوکیشن «{p}» منتقل شد؛ حجم و زمان باقی‌مانده حفظ شد.", p=row.get("panel_name") or "")}


# ---------------------------------------------------------------- تیکت پشتیبانی
def _tk_on(ctx: Ctx):
    if ctx.shop.s.get("tickets_on", "1") != "1":
        raise ApiError(ctx.tr("تیکت فعلاً فعال نیست."), 403)


async def a_tk_list(ctx: Ctx, d: dict) -> dict:
    _tk_on(ctx)
    return {"tickets": [{"id": t["id"], "subject": t["subject"], "status": t["status"]} for t in await ctx.shop.db.tk_user_list(ctx.uid)]}


async def a_tk_get(ctx: Ctx, d: dict) -> dict:
    _tk_on(ctx)
    t = await ctx.shop.db.tk_get(int(d.get("id") or 0))
    if not t or t["user_id"] != ctx.uid:
        raise ApiError(ctx.tr("پیدا نشد."), 404)
    return {"id": t["id"], "subject": t["subject"], "status": t["status"],
            "msgs": [{"me": x["sender"] == "user", "text": x["text"] or "📎"} for x in await ctx.shop.db.tk_msgs(t["id"])]}


async def a_tk_new(ctx: Ctx, d: dict) -> dict:
    from handlers_tickets import _gate, _notify_admins
    _tk_on(ctx)
    txt = str(d.get("text") or "").strip()[:3000]
    if not txt:
        raise ApiError(ctx.tr("فقط متن، عکس یا فایل بفرستید."))
    err = await _gate(ctx.shop, ctx.uid, ctx.tr, True)
    if err:
        raise ApiError(err, 429)
    tid = await ctx.shop.db.tk_create(ctx.uid, txt.splitlines()[0][:60], txt, False)
    await _notify_admins(ctx.shop, tid, f"{ctx.tg.get('first_name') or ''} @{ctx.tg.get('username') or '-'} ({ctx.uid})", txt, None, True)
    return {"id": tid}


async def a_tk_reply(ctx: Ctx, d: dict) -> dict:
    from handlers_tickets import _gate, _notify_admins
    _tk_on(ctx)
    t = await ctx.shop.db.tk_get(int(d.get("id") or 0))
    txt = str(d.get("text") or "").strip()[:3000]
    if not t or t["user_id"] != ctx.uid or t["status"] == "closed" or not txt:
        raise ApiError(ctx.tr("این تیکت بسته است."), 400)
    err = await _gate(ctx.shop, ctx.uid, ctx.tr, False)
    if err:
        raise ApiError(err, 429)
    await ctx.shop.db.tk_add(t["id"], "user", txt, has_file=False)
    await _notify_admins(ctx.shop, t["id"], f"{ctx.tg.get('first_name') or ''} @{ctx.tg.get('username') or '-'} ({ctx.uid})", txt, None, False)
    return {"id": t["id"]}


async def a_tk_close(ctx: Ctx, d: dict) -> dict:
    t = await ctx.shop.db.tk_get(int(d.get("id") or 0))
    if not t or t["user_id"] != ctx.uid:
        raise ApiError(ctx.tr("پیدا نشد."), 404)
    await ctx.shop.db.tk_set_status(t["id"], "closed")
    return {"id": t["id"]}


async def a_vpn_revoke(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    if ctx.shop.s.get("vpn_allow_revoke", "1") != "1":
        raise ApiError(ctx.tr("این قابلیت غیرفعال است."), 403)
    if not pflag(sv, "revoke"):
        raise ApiError(ctx.tr("این قابلیت غیرفعال است."), 403)
    if err := ctx.shop.vpn.limit_error(sv, "revoke"):
        raise ApiError(ctx.tr(err), 403)
    wait = ctx.shop.vpn.revoke_wait(sv["id"], (plimit(sv, "revoke_gap") or 2) * 60)
    if wait:
        raise ApiError(ctx.tr("لطفاً {s} ثانیه‌ی دیگر دوباره تلاش کنید.", s=wait), 429)
    ok, _m = await ctx.shop.vpn.admin_action(sv["id"], "revoke", actor=f"user:{ctx.uid}")
    if not ok:
        raise ApiError(ctx.tr("انجام نشد؛ بعداً دوباره تلاش کنید."))
    await ctx.shop.vpn.count_use(sv["id"], "revoke")
    return await a_vpn_service(ctx, {"id": sv["id"]})


async def a_vpn_toggle(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    ok, msg = await ctx.shop.vpn.user_toggle(ctx.uid, sv["id"])
    if not ok:
        raise ApiError(ctx.tr(msg))
    return await a_vpn_service(ctx, {"id": sv["id"]})


async def a_vpn_note(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    if not await ctx.shop.vpn.user_set_note(ctx.uid, sv["id"], str(d.get("text") or "")):
        raise ApiError(ctx.tr("تغییر یادداشت برای این سرویس فعال نیست."), 403)
    return await a_vpn_service(ctx, {"id": sv["id"]})


async def a_vpn_delete(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    ok, msg = await ctx.shop.vpn.user_delete_expired(ctx.uid, sv["id"])
    if not ok:
        raise ApiError(ctx.tr(msg))
    return {"ok": True, "message": ctx.tr("سرویس حذف شد.")}


async def a_vpn_report(ctx: Ctx, d: dict) -> dict:
    sv = await _own_svc(ctx, d.get("id"))
    ok, msg = await ctx.shop.vpn.user_report(ctx.uid, sv["id"], str(d.get("text") or ""))
    if not ok:
        raise ApiError(ctx.tr(msg), 429 if "به‌تازگی" in msg else 400)
    return {"ok": True, "message": ctx.tr(msg)}


async def a_vpn_send(ctx: Ctx, d: dict) -> dict:
    """ارسال سرویس (لینک و QR) به چت ربات کاربر."""
    sv = await _own_svc(ctx, d.get("id"))
    if sv["status"] == "pending_manual":
        raise ApiError(ctx.tr("سرویس شما پس از آماده‌سازی توسط پشتیبانی ارسال می‌شود."))
    await ctx.shop.vpn.send_service(ctx.uid, sv, new=False)
    return {"ok": True, "message": ctx.tr("در چت ربات ارسال شد.")}


# ------------------------------------------------------------------ پنل نمایندگی
def _agent_plan_dict(ctx: Ctx, p: dict) -> dict:
    return {"id": p["id"], "title": p["title"], "days": p["days"], "gb": p["traffic_gb"], "max_users": p["max_users"], "panel_id": p["panel_id"],
            "price": _money(ctx, p["user_price"]), "note": plain_note(p.get("note")), "cat_id": p.get("cat_id") or 0}


def _agent_dict(ctx: Ctx, ag: dict, full=False) -> dict:
    left = days_left(ag["expires_at"])
    out = {"id": ag["id"], "username": ag["username"], "title": ag["title"] or "", "status": ag["status"],
           "status_text": ctx.tr(AGENT_STATUS_FA.get(ag["status"], ag["status"])), "used_text": fmt_gb(ag["used_bytes"]),
           "total_text": fmt_gb(ag["total_bytes"]) if ag["total_bytes"] else "", "percent": min(100, int(ag["used_bytes"] * 100 / ag["total_bytes"])) if ag["total_bytes"] else 0,
           "days_left": left, "users": ag["users_count"], "max_users": ag["max_users"]}
    if full:
        out.update(panel_url=ctx.shop.vpn.agents.panel_link(ag), password=ag["password"],
                   help=(ctx.shop.s.get("vpn_agent_help_text") or "").strip(), can_pw=ag["status"] not in ("expired", "disabled"))
    return out


async def _own_agent(ctx: Ctx, aid) -> dict:
    ag = await ctx.shop.db.get_agent(int(aid or 0))
    if not ag or ag["user_id"] != ctx.uid or ag["status"] == "deleted":
        raise ApiError(ctx.tr("نماینده پیدا نشد."), 404)
    return ag


async def a_agent_plans(ctx: Ctx, d: dict) -> dict:
    ag = ctx.shop.vpn.agents
    if not ag.enabled():
        raise ApiError(ctx.tr("فروش پنل نمایندگی فعال نیست."), 403)
    u = await ctx.shop.db.get_user(ctx.uid)
    cv = await ag.cv_cfg()
    aplans = await ag.plans_for(u)
    cats, other = plancats.split(await ctx.shop.db.list_cats("agent", active_only=True), aplans)
    ids = {c["id"] for c in cats}
    for p in aplans:
        p["cat_id"] = p.get("cat_id") if p.get("cat_id") in ids else 0
    return {"plans": [_agent_plan_dict(ctx, p) for p in aplans], "cats": _cats_out(cats), "other": other, "ask_name": bool(ctx.shop.vpn.agents.ask_kind()), "ask_kind": ctx.shop.vpn.agents.ask_kind(),
            "discount": (u or {}).get("personal_discount") or 0,
            "cv": ({"unit": ctx.shop._personal(cv["price"], u), "unit_text": _money(ctx, ctx.shop._personal(cv["price"], u)), "min": cv["min"], "max": cv["max"],
                    "days": cv["days"], "max_users": cv["users"]} if cv else None)}


async def a_agent_order(ctx: Ctx, d: dict) -> dict:
    try:
        gb = d.get("gb")
        oid = await ctx.shop.vpn.agents.create_order(ctx.uid, int(d.get("plan_id") or 0), str(d.get("name") or "").strip().lower() or None,
                                                     gb=float(gb) if gb not in (None, "") else None)
    except (VpnError, ValueError) as e:
        raise _vpn_err(ctx, e) if isinstance(e, VpnError) else ApiError(ctx.tr("مقدار خارج از بازه‌ی مجاز است."))
    return await a_order_get(ctx, {"order_id": oid})


async def a_agent_list(ctx: Ctx, d: dict) -> dict:
    rows = await ctx.shop.db.list_agents(user_id=ctx.uid, limit=50)
    return {"agents": [_agent_dict(ctx, r) for r in rows]}


async def a_agent_get(ctx: Ctx, d: dict) -> dict:
    ag = await _own_agent(ctx, d.get("id"))
    fresh = time.time() - (ag["last_sync"] or 0)
    if (d.get("refresh") and fresh > 10) or fresh > 60:
        try:
            ag = await ctx.shop.vpn.agents.sync(ag, force=bool(d.get("refresh")))
        except Exception:  # noqa: BLE001
            if d.get("refresh"):
                raise ApiError(ctx.tr("ارتباط با سرور برقرار نشد؛ کمی بعد دوباره تلاش کنید."))
    out = _agent_dict(ctx, ag, full=True)
    u = await ctx.shop.db.get_user(ctx.uid)
    out["addons"] = [{"id": a["id"], "title": ctx.shop.vpn.agents.addon_title(a, ctx.tr), "kind": a["kind"], "price": _money(ctx, ctx.shop._personal(a["price"], u))}
                     for a in await ctx.shop.vpn.agents.addons_for(ag)
                     if not (a["kind"] == "gb" and not ag["total_bytes"])]
    out["custom"] = {k: {"price": _money(ctx, ctx.shop._personal(c["price"], u)), "unit": c["price"], "min": c["min"], "max": c["max"]}
                     for k, c in (await ctx.shop.vpn.agents.custom_for(ag)).items()}
    return out


async def a_agent_custom(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.agents.custom_order(ctx.uid, int(d.get("id") or 0), str(d.get("kind") or ""), float(d.get("amount") or 0))
    except (VpnError, ValueError) as e:
        raise _vpn_err(ctx, e) if isinstance(e, VpnError) else ApiError(ctx.tr("فقط یک عدد معتبر بفرستید."))
    return await a_order_get(ctx, {"order_id": oid})


async def a_agent_addon(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.agents.addon_order(ctx.uid, int(d.get("id") or 0), int(d.get("addon_id") or 0))
    except VpnError as e:
        raise _vpn_err(ctx, e)
    return await a_order_get(ctx, {"order_id": oid})


async def a_agent_renew_plans(ctx: Ctx, d: dict) -> dict:
    """تمدید پنل نمایندگی: یک کارت تأیید (همان حجم پایه با مدت و قیمت فعلی)."""
    ag = await _own_agent(ctx, d.get("id"))
    u = await ctx.shop.db.get_user(ctx.uid)
    same = await ctx.shop.vpn.agents.renew_same(ag, u)
    return {"agent": _agent_dict(ctx, ag), "plans": [],
            "same": ({"gb": same["gb"], "days": same["days"], "price": _money(ctx, same["price"]), "stack": bool(same.get("stack") and same["gb"])} if same else None)}


async def a_agent_renew(ctx: Ctx, d: dict) -> dict:
    try:
        oid = await ctx.shop.vpn.agents.renew_order(ctx.uid, int(d.get("id") or 0), int(d.get("plan_id") or 0))
    except VpnError as e:
        raise _vpn_err(ctx, e)
    return await a_order_get(ctx, {"order_id": oid})


async def a_agent_pw(ctx: Ctx, d: dict) -> dict:
    ag = await _own_agent(ctx, d.get("id"))
    if ag["status"] in ("expired", "disabled"):
        raise ApiError(ctx.tr("انجام نشد؛ بعداً دوباره تلاش کنید."))
    ok, _m = await ctx.shop.vpn.agents.admin_action(ag["id"], "password", actor=f"user:{ctx.uid}")
    if not ok:
        raise ApiError(ctx.tr("انجام نشد؛ بعداً دوباره تلاش کنید."))
    return await a_agent_get(ctx, {"id": ag["id"]})


async def a_agent_send(ctx: Ctx, d: dict) -> dict:
    ag = await _own_agent(ctx, d.get("id"))
    await ctx.shop.vpn.agents.send_agent(ctx.uid, ag)
    return {"ok": True, "message": ctx.tr("در چت ربات ارسال شد.")}


def _ai_on(ctx: Ctx) -> bool:
    return ctx.shop.s.get("miniapp_ai_on", "1") == "1" and ctx.shop.ai.enabled()


async def a_ai_ask(ctx: Ctx, d: dict) -> dict:
    """چت پشتیبان هوشمند داخل مینی‌اپ (متن و در صورت روشن‌بودن، عکس)."""
    import base64
    from ai_support import AiError, MAX_IMG
    from handlers_ai import LANG_NAMES
    if not _ai_on(ctx):
        raise ApiError(ctx.tr("پشتیبان هوشمند فعال نیست."), 403)
    img = None
    raw = str(d.get("image") or "")
    if raw.startswith("data:image/") and ";base64," in raw:
        try:
            head, b64 = raw.split(";base64,", 1)
            data = base64.b64decode(b64, validate=False)
            if len(data) <= MAX_IMG:
                img = (data, head[5:] if head[5:] in ("image/jpeg", "image/png", "image/webp") else "image/jpeg")
        except Exception:  # noqa: BLE001
            img = None
        if not img:
            raise ApiError(ctx.tr("عکس پذیرفته نشد؛ مشکل را به‌صورت متن بنویسید."))
    try:
        text, human = await ctx.shop.ai.ask(ctx.uid, str(d.get("text") or ""), LANG_NAMES.get(ctx.lang, "Persian"), image=img)
    except AiError as e:
        raise ApiError(ctx.tr(str(e)), 400, extra={"human": True})
    except Exception:  # noqa: BLE001
        log.exception("miniapp ai ask failed")
        raise ApiError(ctx.tr("پشتیبان هوشمند موقتاً در دسترس نیست؛ کمی بعد دوباره تلاش کنید."), 503, extra={"human": True})
    return {"text": text, "human": bool(human), "tickets": ctx.shop.s.get("tickets_on", "1") == "1"}


async def a_ai_human(ctx: Ctx, d: dict) -> dict:
    """ارجاع گفتگو به پشتیبان انسانی: همان گفتگو به‌صورت تیکت ثبت می‌شود."""
    from handlers_tickets import _notify_admins
    _tk_on(ctx)
    if not _ai_on(ctx):
        raise ApiError(ctx.tr("پشتیبان هوشمند فعال نیست."), 403)
    txt = ("🤖 ارجاع از پشتیبان هوشمند (مینی‌اپ)\n\n" + (ctx.shop.ai.transcript(ctx.uid) or str(d.get("last") or "-")))[:3000]
    if not ctx.shop.warn_once(f"ai_human_tk:{ctx.uid}", 0.1):
        raise ApiError(ctx.tr("درخواست قبلی شما ثبت شده است؛ کمی صبر کنید."), 429)
    tid = await ctx.shop.db.tk_create(ctx.uid, "پشتیبان هوشمند (مینی‌اپ)", txt, False)
    await _notify_admins(ctx.shop, tid, f"{ctx.tg.get('first_name') or ''} @{ctx.tg.get('username') or '-'} ({ctx.uid})", txt, None, True)
    ctx.shop.ai.reset(ctx.uid)
    return {"id": tid}


async def a_ai_reset(ctx: Ctx, d: dict) -> dict:
    ctx.shop.ai.reset(ctx.uid)
    return {}


ACTIONS = {"pay_cancel": a_pay_cancel, "order_cancel": a_order_cancel, "ai_ask": a_ai_ask, "ai_human": a_ai_human, "ai_reset": a_ai_reset, "vpn_plans": a_vpn_plans, "vpn_order": a_vpn_order, "vpn_test": a_vpn_test, "vpn_test_options": a_vpn_test_options, "vpn_services": a_vpn_services, "vpn_service": a_vpn_service,
           "vpn_renew_plans": a_vpn_renew_plans, "vpn_renew": a_vpn_renew, "vpn_addons": a_vpn_addons, "vpn_addon": a_vpn_addon,
           "vpn_revoke": a_vpn_revoke, "vpn_send": a_vpn_send, "vpn_toggle": a_vpn_toggle, "vpn_note": a_vpn_note, "vpn_delete": a_vpn_delete, "vpn_report": a_vpn_report,
           "agent_plans": a_agent_plans, "agent_order": a_agent_order, "agent_list": a_agent_list, "agent_get": a_agent_get,
           "agent_addon": a_agent_addon, "agent_custom": a_agent_custom, "vpn_custom": a_vpn_custom, "vpn_move_opts": a_vpn_move_opts, "vpn_move": a_vpn_move, "tk_list": a_tk_list, "tk_get": a_tk_get, "tk_new": a_tk_new, "tk_reply": a_tk_reply, "tk_close": a_tk_close, "agent_renew_plans": a_agent_renew_plans, "agent_renew": a_agent_renew, "agent_pw": a_agent_pw, "agent_send": a_agent_send,
           "init": a_init, "catalog": a_catalog, "order_create": a_order_create, "order_get": a_order_get, "discount": a_discount,
           "pay": a_pay, "receipt": a_receipt, "check": a_check, "wallet": a_wallet, "orders": a_orders,
           "referral": a_referral, "set_lang": a_set_lang}


# ======================================================================= HTTP
def _json(data, status=200):
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


def _auth(shop: Shop, request: web.Request):
    ip = verify_init_data(request.headers.get("X-Init-Data", ""), shop.bot.token)
    if not ip:
        raise ApiError("auth", 401, "auth")
    return ip


async def api(request: web.Request):
    shop: Shop = request.app["shop"]
    action = request.match_info["action"]
    try:
        if shop.s.get("miniapp_enabled", "1") != "1":
            raise ApiError("disabled", 403, "disabled")
        ip = _auth(shop, request)
        uid = ip["user"]["id"]
        if _rate_limited(uid):
            raise ApiError("rate", 429)
        try:
            body = await request.json() if request.can_read_body else {}
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if action == "admin_login":
            if not shop.is_admin(uid):
                raise ApiError("forbidden", 403)
            resp = _json({"ok": True, "url": "/"})
            set_session(resp, shop, uid)
            await shop.db.log(f"web:{uid}", "login_miniapp")
            return resp
        fn = ACTIONS.get(action)
        if fn is None:
            raise ApiError("unknown action", 404)
        ctx = await _gate(shop, ip["user"], ip.get("start_param", "") if action == "init" else "")
        return _json(await fn(ctx, body))
    except ApiError as e:
        return _json({"error": e.msg, "code": e.code, **e.extra}, e.status)
    except web.HTTPException:
        raise
    except Exception:  # noqa: BLE001
        log.exception("miniapp action %s failed", action)
        return _json({"error": "server error", "code": "server"}, 500)


async def page(request: web.Request):
    shop: Shop = request.app["shop"]
    if shop.s.get("miniapp_enabled", "1") != "1":
        raise web.HTTPNotFound()
    try:
        with open(HTML_PATH, encoding="utf-8") as f:
            html = f.read()
    except OSError:
        raise web.HTTPNotFound()
    return web.Response(text=html, content_type="text/html")


_EMOJI: dict[str, tuple[str, bytes]] = {}


async def emoji(request: web.Request):
    """تصویر ایموجی پریمیوم برای نمایش در مینی‌اپ (فقط شناسه‌هایی که ادمین در تنظیمات مینی‌اپ گذاشته)."""
    shop: Shop = request.app["shop"]
    eid = request.match_info["eid"]
    if not eid.isdigit() or eid not in miniapp_ui.emoji_ids(shop.s):
        raise web.HTTPNotFound()
    hit = _EMOJI.get(eid)
    if hit is None:
        try:
            st = (await shop.bot.get_custom_emoji_stickers([eid]))[0]
            if st.is_animated:               # tgs را مرورگر نشان نمی‌دهد → پیش‌نمایش ثابت
                if not st.thumbnail:
                    raise ValueError("no thumbnail")
                fid, ctype = st.thumbnail.file_id, "image/webp"
            else:
                fid, ctype = st.file_id, ("video/webm" if st.is_video else "image/webp")
            f = await shop.bot.get_file(fid)
            buf = io.BytesIO()
            await shop.bot.download_file(f.file_path, buf)
            hit = (ctype, buf.getvalue())
        except Exception as e:  # noqa: BLE001
            log.warning("emoji %s failed: %s", eid, e)
            raise web.HTTPNotFound()
        if len(_EMOJI) > 120:
            _EMOJI.clear()
        _EMOJI[eid] = hit
    return web.Response(body=hit[1], content_type=hit[0], headers={"Cache-Control": "public, max-age=86400"})


_AVATAR: dict[int, tuple[float, bytes]] = {}


async def avatar(request: web.Request):
    """عکس پروفایل کاربر (از خودِ ربات؛ photo_url در initData برای همه نمی‌آید). فقط برای خود کاربر، با کش ۶ ساعته."""
    shop: Shop = request.app["shop"]
    try:
        uid = _auth(shop, request)["user"]["id"]
    except ApiError:
        raise web.HTTPUnauthorized()
    hit = _AVATAR.get(uid)
    if hit is None or time.time() - hit[0] > 6 * 3600:
        data = b""
        try:
            ph = await shop.bot.get_user_profile_photos(uid, limit=1)
            if ph.total_count and ph.photos:
                size = min(ph.photos[0], key=lambda x: abs((x.width or 0) - 160))      # نزدیک‌ترین به ۱۶۰px
                f = await shop.bot.get_file(size.file_id)
                buf = io.BytesIO()
                await shop.bot.download_file(f.file_path, buf)
                data = buf.getvalue()
        except Exception as e:  # noqa: BLE001
            log.warning("avatar %s failed: %s", uid, e)
        if len(_AVATAR) > 2000:
            _AVATAR.clear()
        hit = _AVATAR[uid] = (time.time(), data)
    if not hit[1]:
        raise web.HTTPNotFound()
    return web.Response(body=hit[1], content_type="image/jpeg", headers={"Cache-Control": "private, max-age=21600"})


def register(app: web.Application):
    app.router.add_get("/app/avatar", avatar)
    app.router.add_get("/app", page)
    app.router.add_get("/app/emoji/{eid}", emoji)
    app.router.add_post("/app/api/{action}", api)
