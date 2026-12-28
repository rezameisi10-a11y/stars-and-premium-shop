import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import notify_cards
from decimal import Decimal

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNotFound, TelegramRetryAfter
from aiohttp import ClientSession, ClientTimeout, web

import provider
import ui
from apiutil import D
from config import Config
from db import DB, DEFAULT_SETTINGS, default_title
from groupfeed import GroupFeed
from i18n import CATALOG, N_, NW_, SRC_LANG
from pricing import PREMIUM_STARS, Pricing
from settings_schema import TEXT_KEYS, validate
from ui import btn, esc, fmt, ikb  # noqa: F401  (re-export برای هندلرها)
from vpn_service import VPN
from receipt_auto import ReceiptAuto
from sms_pay import SmsPay
from ai_support import AiSupport

log = logging.getLogger("shop")

USDT_TRC20_CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"

STATUS_FA = {
    "pending_payment": N_("⏳ در انتظار پرداخت"),
    "paid": N_("💳 پرداخت شده"),
    "delivering": N_("🚚 در حال تحویل"),
    "manual_pending": N_("🕓 در صف تحویل"),
    "failed": N_("⚠️ خطا در تحویل"),
    "done": N_("✅ تحویل شد"),
    "refunded": N_("↩️ بازگشت وجه"),
    "cancelled": N_("❌ لغو شد"),
}
PAY_STATUS_FA = {"pending": N_("⏳ منتظر پرداخت"), "waiting_admin": N_("🧾 منتظر تأیید ادمین"), "confirmed": N_("✅ تأیید شد"),
                 "rejected": N_("❌ رد شد"), "cancelled": N_("🚫 لغو شد"), "expired": N_("⌛ منقضی"), "failed": N_("⚠️ ناموفق")}
METHOD_FA = {"wallet": N_("کیف پول"), "card": N_("کارت به کارت"), "zarinpal": N_("درگاه بانکی"),
             "ton": N_("تون (TON)"), "usdt": N_("تتر (USDT TRC20)"), "stars": N_("ستاره تلگرام")}
REJECT_REASONS = {"fake": N_("رسید جعلی/ساختگی بود"), "amount": N_("مبلغ واریزی کافی نبود"), "unclear": N_("رسید ناخوانا یا ناقص بود"),
                  "notfound": N_("واریزی در حساب پیدا نشد"), "dup": N_("این رسید قبلاً استفاده شده بود")}
KIND_FA = {"stars": N_("استارز"), "premium": N_("پریمیوم"), "gift": N_("گیفت"), "vpn": N_("VPN")}

DISC_MSG = {
    "invalid": N_("کد تخفیف نامعتبر است."),
    "not_started": N_("این کد تخفیف هنوز فعال نشده است."),
    "expired": N_("مهلت این کد تخفیف تمام شده است."),
    "exhausted": N_("ظرفیت استفاده از این کد تخفیف تمام شده است."),
    "not_allowed": N_("این کد تخفیف برای حساب شما فعال نیست."),
    "used": N_("شما قبلاً از این کد استفاده کرده‌اید."),
    "kind": N_("این کد برای این نوع محصول قابل استفاده نیست."),
    "min_amount": N_("مبلغ سفارش برای استفاده از این کد کمتر از حداقل مجاز است."),
    "first_only": N_("این کد فقط برای اولین خرید است."),
    "no_profit": N_("این کد برای این محصول قابل استفاده نیست."),
    "unusable": N_("این کد برای این سفارش قابل استفاده نیست."),
}

# عملیات داخلی هر دکمه منوی اصلی ← callback_data
MENU_CALLBACKS = {"stars": "cat:stars:0", "premium": "cat:premium:0", "gift": "cat:gift:0", "wallet": "wallet",
                  "orders": "orders", "referral": "referral", "rules": "rules", "support": "support", "admin": "adm:home",
                  "lang": "lang", "vpn": "vpn", "vpn_my": "vpn:my", "ai": "ai:start", "agent": "vpn:agh", "agent_my": "vpn:agl", "vpn_test": "vpn:tests"}

# ---------------------------------------------------------------- دسترسی ادمین‌ها
PERMS = {
    "stats": NW_("مشاهده‌ی داشبورد و آمار"),
    "orders": NW_("سفارش‌ها و صف تحویل"),
    "receipts": NW_("بررسی و تأیید پرداخت‌ها/رسیدها"),
    "users_view": NW_("مشاهده‌ی کاربران"),
    "users_edit": NW_("مدیریت کاربران (مسدود، موجودی، تخفیف، پیام)"),
    "wallet": NW_("تراکنش‌های کیف پول"),
    "products": NW_("محصولات"),
    "pricing": NW_("نرخ‌ها، قیمت‌گذاری، سود و تحویل خودکار"),
    "discounts": NW_("کدهای تخفیف"),
    "broadcast": NW_("پیام همگانی"),
    "buttons": NW_("چیدمان، رنگ و ایموجی دکمه‌ها"),
    "languages": NW_("زبان‌ها و ترجمه‌ها"),
    "settings": NW_("تنظیمات عمومی، درگاه‌ها و ضدتقلب"),
    "stars": NW_("موجودی ستاره ربات"),
    "vpn": NW_("فروش VPN (پنل‌ها، پلن‌ها، سرویس‌ها)"),
    "backup": NW_("بکاپ و وارد کردن بکاپ"),
    "logs": NW_("لاگ فعالیت"),
    "admins": NW_("مدیریت ادمین‌ها"),
}
PERM_PRESETS = {
    "full": (NW_("مدیر کامل"), ["*"]),
    "receipts": (NW_("بررسی‌کننده‌ی رسید"), ["receipts", "users_view"]),
    "support": (NW_("پشتیبان"), ["orders", "users_view", "users_edit", "wallet"]),
    "sales": (NW_("مدیر فروش"), ["stats", "orders", "receipts", "users_view", "users_edit", "products", "discounts", "wallet", "vpn"]),
    "content": (NW_("مدیر محتوا"), ["buttons", "languages", "broadcast", "users_view"]),
    "finance": (NW_("مدیر مالی"), ["stats", "pricing", "stars", "wallet", "receipts", "backup"]),
}


def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2${salt}${h}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex(), h)


def parse_perms(raw: str):
    raw = (raw or "").strip()
    if raw == "*":
        return "*"
    return {p for p in raw.split(",") if p in PERMS}


def normalize_url(u):
    u = (u or "").strip()
    if u.startswith(("t.me/", "telegram.me/")):
        u = "https://" + u
    elif u.startswith("@") and len(u) > 2:
        u = "https://t.me/" + u[1:]
    return u if u.startswith(("https://", "http://", "tg://")) else None


def describe_order(o: dict) -> str:
    """متن سفارش برای ادمین (فارسی)."""
    target = o.get("target_username") or o.get("target_id") or "-"
    if o.get("target_username"):
        target = "@" + str(target).lstrip("@")
    disc = f"\nکد تخفیف: {esc(o['discount_code'])}" if o.get("discount_code") else ""
    prof = ""
    if o.get("cost"):
        prof = f"\nهزینه: {fmt(o['cost'])} | سود: {fmt(o['amount'] - o['cost'])} تومان"
    return (f"سفارش #{o['id']} | {esc(o['title'])}\nکاربر: <code>{o['user_id']}</code>\nگیرنده: {esc(target)}\n"
            f"مبلغ: {fmt(o['amount'])} تومان{disc}{prof}\nوضعیت: {STATUS_FA.get(o['status'], o['status'])}"
            + (f"\nیادداشت: {esc(o['note'])}" if o.get("note") else ""))


TITLE_TEMPLATES = {"stars": N_("⭐ {n} استارز"), "premium": N_("👑 پریمیوم {n} ماهه"), "gift": N_("🎁 گیفت {n} ستاره‌ای")}
_GIFT_RE = re.compile(r"^(.+?) گیفت (\d+) ستاره‌ای$")


class Shop:
    def __init__(self, bot: Bot, db: DB, cfg: Config):
        self.bot = bot
        self.db = db
        self.cfg = cfg
        self._wallet_locks: dict[int, asyncio.Lock] = {}
        self.http: ClientSession | None = None
        self.bot_username = ""
        self._settings_cache: dict | None = None
        self.admin_ids: set[int] = set(cfg.admin_ids)
        self.admin_perms: dict[int, object] = {a: "*" for a in cfg.admin_ids}
        self.login_tokens: dict[str, tuple[int, float]] = {}
        self.broadcast_state = {"running": False, "total": 0, "sent": 0, "failed": 0}
        self._tasks: set[asyncio.Task] = set()
        self._star_alert_ts = 0.0
        self._join_cache: dict[int, tuple[dict, float]] = {}
        self._lang_cache: dict[int, str] = {}
        self.langs: list[dict] = []
        self.pricing = Pricing(self)
        self.group = GroupFeed(self)
        self.vpn = VPN(self)
        self.rc = ReceiptAuto(self)
        self.sms = SmsPay(self)
        self.ai = AiSupport(self)
        self._rate_last: dict[str, float] = {}
        self._ref_watch: set[int] = set()
        self._warned: dict[str, float] = {}
        self.provider_balance: Decimal | None = None
        self._prov_bal_ts = 0.0
        self.restart_requested = False
        self.restart_event = asyncio.Event()
        self._dl_streak = 0                     # شکست/نامشخص پشت‌سرهم در تحویل خودکار (مدارشکن)
        self._dl_pause_until = 0.0
        self._send_lock = asyncio.Lock()        # ارسال‌های خارجی استارز/پریمیوم/گیفت یکی‌یکی انجام می‌شوند

    async def start(self):
        self.http = ClientSession(timeout=ClientTimeout(total=20))
        self.bot_username = (await self.bot.me()).username or ""
        CATALOG.load()
        await self.refresh_admins()
        await self.settings()
        await self.reload_i18n()
        self._ref_watch = {r["referred_id"] for r in await self.db.all("SELECT referred_id FROM referrals WHERE status IN ('pending','left')")}
        if (await self.settings()).get("rate_auto") == "1":
            self.spawn(self.pricing.refresh_rates())
        self.spawn(self.apply_miniapp_menu())
        self.spawn(self.recover_stuck(minutes=0))      # سفارش‌های نیمه‌کارِ ریستارت قبلی

    async def stop(self):
        await self.vpn.close()
        if self.http:
            await self.http.close()

    def spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    def request_restart(self):
        self.restart_requested = True
        self.restart_event.set()

    async def reload_after_restore(self):
        """بعد از جایگزینی دیتابیس: همه‌ی کش‌ها از نو ساخته می‌شوند."""
        await self._reload_settings()
        await self.refresh_admins()
        await self.reload_i18n()
        self._lang_cache.clear()
        self._join_cache.clear()
        self.pricing.rates.clear()
        self.pricing.costs.clear()
        self.pricing._last_rates_run = 0
        self._rate_last.clear()
        self._ref_watch = {r["referred_id"] for r in await self.db.all("SELECT referred_id FROM referrals WHERE status IN ('pending','left')")}

    # ---------- تنظیمات / ادمین‌ها ----------
    async def settings(self) -> dict:
        """کش تنظیمات (فقط‌خواندنی؛ برای نوشتن از set_setting استفاده شود)."""
        if self._settings_cache is None:
            self._settings_cache = await self.db.settings()
            ui.set_styles(self._settings_cache)
        return self._settings_cache

    @property
    def s(self) -> dict:
        return self._settings_cache or {}

    async def _reload_settings(self):
        self._settings_cache = None
        await self.settings()

    async def set_setting(self, key, value, actor="system"):
        await self.db.set_setting(key, value)
        secret = key in ("zarinpal_merchant", "toncenter_key", "trongrid_key", "ai_api_key") or "headers" in key
        await self.db.log(actor, "setting", f"{key}={'***' if secret else str(value)[:80]}")
        await self._reload_settings()
        if key.startswith("miniapp_"):
            self.spawn(self.apply_miniapp_menu())
        if key.startswith(("usd_api", "ton_api", "rate_", "price_", "frag_")):
            self.pricing._last_rates_run = 0
            self.pricing._last_costs_run = 0

    async def set_setting_validated(self, key, raw, actor="system"):
        ok, res = validate(key, raw)
        if ok and key in ("default_lang", "web_default_lang"):
            lg = await self.db.get_language(res)
            if not lg:
                return False, NW_("این زبان در لیست زبان‌ها نیست؛ ابتدا از بخش «زبان‌ها» اضافه کنید.")
        if ok:
            await self.set_setting(key, res, actor)
        return ok, res

    async def set_style(self, role, style, actor="system"):
        if role not in ui.ROLE_DEFAULTS or style not in ui.VALID_STYLES:
            return False
        await self.set_setting("style_" + role, style, actor)
        return True

    async def set_role_emoji(self, role, emoji_id, actor="system"):
        if role not in ui.ROLE_DEFAULTS or (emoji_id and not emoji_id.isdigit()):
            return False
        await self.set_setting("emoji_" + role, emoji_id, actor)
        return True

    # ---------- شخصی‌سازی تک‌تک دکمه‌ها (کلید = ui.bkey(callback_data)) ----------
    @staticmethod
    def button_catalog() -> list[dict]:
        import json
        import os
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "button_catalog.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def button_overrides(self) -> dict:
        return ui.load_overrides(self.s.get("btn_ovr", ""))

    async def set_button_override(self, key, *, s=None, e=None, t=None, actor="system"):
        """فقط فیلدهای ارسالی تغییر می‌کنند؛ مقدار "" یعنی حذف همان فیلد. s: d|primary|success|danger"""
        import json
        cat = {c["key"]: c for c in self.button_catalog()}
        if key not in cat:
            return False, "دکمه‌ی نامعتبر"
        cur = self.button_overrides().get(key, {"s": None, "e": "", "t": ""})
        if s is not None:
            if s not in ("", "d", "primary", "success", "danger"):
                return False, "رنگ نامعتبر"
            cur["s"] = s or None
        if e is not None:
            if e and not (e.isdigit() and 5 <= len(e) <= 25):
                return False, "شناسه‌ی ایموجی باید عدد باشد"
            cur["e"] = e
        if t is not None:
            if t and cat[key]["dyn"]:
                return False, "متن این دکمه پویاست و قابل تغییر نیست"
            cur["t"] = t.strip()[:60]
        allv = self.button_overrides()
        if cur["s"] or cur["e"] or cur["t"]:
            allv[key] = cur
        else:
            allv.pop(key, None)
        await self.set_setting("btn_ovr", json.dumps(allv, ensure_ascii=False), actor)
        return True, ""

    async def replace_button_overrides(self, items: dict, actor="system"):
        """جایگزینی یکجای همه‌ی شخصی‌سازی‌ها (فرم وب). items: {key: {"s","e","t"}}؛ ورودی‌های نامعتبر نادیده/خطا می‌شوند."""
        import json
        cat = {c["key"]: c for c in self.button_catalog()}
        clean, errs = {}, []
        for k, v in items.items():
            if k not in cat:
                continue
            st = (v.get("s") or "")
            em = (v.get("e") or "").strip()
            tx = (v.get("t") or "").strip()[:60]
            if st not in ("", "d", "primary", "success", "danger"):
                errs.append(k)
                continue
            if em and not (em.isdigit() and 5 <= len(em) <= 25):
                errs.append(k)
                continue
            if tx and cat[k]["dyn"]:
                tx = ""
            if st or em or tx:
                clean[k] = {"s": st or None, "e": em, "t": tx}
        await self.set_setting("btn_ovr", json.dumps(clean, ensure_ascii=False) if clean else "", actor)
        return errs

    async def reset_button_overrides(self, actor="system"):
        await self.set_setting("btn_ovr", "", actor)

    async def refresh_admins(self):
        self.admin_perms = {a: "*" for a in self.cfg.admin_ids}
        for a in await self.db.list_admins():
            if a["user_id"] not in self.admin_perms:
                self.admin_perms[a["user_id"]] = parse_perms(a["perms"])
        self.admin_ids = set(self.admin_perms)

    def is_admin(self, uid: int) -> bool:
        return uid in self.admin_ids

    def can(self, uid: int, perm: str | None) -> bool:
        p = self.admin_perms.get(uid)
        if p is None:
            return False
        return perm is None or p == "*" or perm in p

    def admins_with(self, perm: str | None):
        return [a for a in self.admin_ids if self.can(a, perm)]

    def gw(self, key: str) -> str:
        """مقدار تنظیمات درگاه: اول از پنل (دیتابیس)، در غیر این‌صورت از .env قدیمی."""
        v = (self.s.get(key) or "").strip()
        if v:
            return v
        c = self.cfg
        return {"zarinpal_merchant": c.zarinpal_merchant, "ton_wallet": c.ton_wallet, "toncenter_key": c.toncenter_key,
                "usdt_wallet": c.usdt_trc20_wallet, "trongrid_key": c.trongrid_key}.get(key, "")

    # ---------- زبان‌ها ----------
    async def reload_i18n(self):
        CATALOG.set_overrides(await self.db.all_translations())
        self.langs = await self.db.list_languages()

    def bot_langs(self):
        return [l for l in self.langs if l["bot_enabled"]]

    def default_lang(self) -> str:
        d = self.s.get("default_lang") or SRC_LANG
        return d if any(l["code"] == d for l in self.langs) else SRC_LANG

    def resolve_bot_lang(self, code) -> str | None:
        if not code:
            return None
        code = code.lower()
        for cand in (code, code.split("-")[0]):
            if any(l["code"] == cand and l["bot_enabled"] for l in self.langs):
                return cand
        return None

    async def user_lang(self, uid: int) -> str:
        if uid in self._lang_cache:
            return self._lang_cache[uid]
        u = await self.db.get_user(uid)
        lang = self.resolve_bot_lang(u["lang"]) if u and u.get("lang") else None
        lang = lang or self.default_lang()
        self._lang_cache[uid] = lang
        return lang

    async def set_user_lang(self, uid: int, lang: str):
        await self.db.set_user_lang(uid, lang)
        self._lang_cache[uid] = lang

    def tr_lang(self, lang):
        return CATALOG.translator("bot", lang or SRC_LANG)

    async def tr_for(self, uid: int):
        return self.tr_lang(await self.user_lang(uid))

    async def say(self, uid, src, markup=None, **kw):
        """ارسال پیام به کاربر به زبان خودش؛ src متن فارسی منبع است (با {متغیر})."""
        tr = await self.tr_for(uid)
        return await self.safe_send(uid, tr(src, **kw), reply_markup=markup)

    def text(self, key: str, lang: str) -> str:
        """متن‌های قابل‌ویرایش ربات (خوش‌آمد، قوانین ...) به زبان کاربر."""
        base = self.s.get(key, "")
        if lang == SRC_LANG:
            return CATALOG.over.get(("bot", lang), {}).get("@" + key) or base
        ov = CATALOG.over.get(("bot", lang), {}).get("@" + key)
        if ov:
            return ov
        if base and base == DEFAULT_SETTINGS.get(key):
            return CATALOG.get("bot", lang, base)
        return base

    def menu_label(self, it: dict, lang: str) -> str:
        from db import DEFAULT_MENU
        ov = CATALOG.over.get(("bot", lang), {}).get(f"@btn:{it['id']}")
        if ov:
            return ov
        if lang == SRC_LANG:
            return it["label"]
        if any(it["label"] == lab for a, lab, *_ in DEFAULT_MENU if a == it["action"]):
            return CATALOG.get("bot", lang, it["label"])
        return it["label"]

    def button_text(self, it: dict, lang: str) -> str:
        """متن پیام دکمه‌ی «متن سفارشی» به زبان کاربر (در صورت وجود ترجمه‌ی اختصاصی)."""
        return CATALOG.over.get(("bot", lang), {}).get(f"@btntext:{it['id']}") or it["extra"]

    def product_title(self, p: dict, lang: str) -> str:
        ov = CATALOG.over.get(("bot", lang), {}).get(f"@prod:{p['id']}")
        if ov:
            return ov
        if lang == SRC_LANG or p["kind"] == "vpn":
            return p["title"]
        tr = self.tr_lang(lang)
        if p["title"] == default_title(p["kind"], p["qty"]):
            return tr(TITLE_TEMPLATES[p["kind"]], n=p["qty"])
        m = _GIFT_RE.match(p["title"])
        if m and p["kind"] == "gift":
            return tr("{e} گیفت {n} ستاره‌ای", e=m.group(1), n=m.group(2))
        return p["title"]

    # ---------- محتوای سفارشی (قابل‌ترجمه توسط ادمین) ----------
    CONTENT_TEXTS = [("welcome_text", NW_("متن خوش‌آمدگویی")), ("rules_text", NW_("متن قوانین")),
                     ("support_text", NW_("متن پشتیبانی")), ("maintenance_text", NW_("متن حالت تعمیر")),
                     ("join_text", NW_("متن عضویت اجباری")), ("success_text", NW_("متن پس از خرید"))]

    async def dynamic_items(self):
        """فهرست (کلید ترجمه، برچسب بخش، متن فارسی منبع) برای متن‌هایی که ادمین خودش نوشته و باید
        برای هر زبان جداگانه ترجمه شود؛ کلیدها با @ شروع می‌شوند و در جدول translations (scope=bot) ذخیره می‌شوند."""
        s = await self.settings()
        out = []
        for key, label in self.CONTENT_TEXTS:
            base = s.get(key, "")
            if base:
                out.append((f"@{key}", label, base))
        for it in await self.db.list_menu():
            out.append((f"@btn:{it['id']}", NW_("دکمه‌ی منو"), it["label"]))
            if it["action"] == "text" and it.get("extra"):
                out.append((f"@btntext:{it['id']}", NW_("پیام دکمه‌ی متنی"), it["extra"]))
        for kind in ("stars", "premium", "gift"):
            for p in await self.db.list_products(kind, only_active=False):
                out.append((f"@prod:{p['id']}", NW_("عنوان محصول"), p["title"]))
        return out

    def effective_content(self, key: str, base: str, lang: str) -> str:
        """متنی که همین الان به کاربرِ آن زبان نشان داده می‌شود (برای نمایش در پنل)."""
        kind, _sep, ident = key[1:].partition(":")
        try:
            if kind == "btn":
                from db import DEFAULT_MENU
                ov = CATALOG.over.get(("bot", lang), {}).get(key)
                if ov or lang == SRC_LANG:
                    return ov or base
                return CATALOG.get("bot", lang, base) if any(base == lab for _a, lab, *_r in DEFAULT_MENU) else base
            if kind == "btntext":
                return self.button_text({"id": int(ident), "extra": base}, lang)
            if kind == "prod":
                return CATALOG.over.get(("bot", lang), {}).get(key) or base
        except ValueError:
            return base
        return self.text(kind, lang)

    # ---------- قیمت ----------
    def price(self, product, s=None) -> int:
        return self.pricing.quote(product)[0]

    def price_u(self, product, user: dict | None) -> int:
        """قیمت نمایشی برای کاربر (با احتساب تخفیف شخصی)."""
        p = self.pricing.quote(product)[0]
        return self._personal(p, user)

    # ---------- نمایش قیمت: تومان/ریال + معادل تتر و تون ----------
    def equivalents(self, amount) -> dict:
        """معادل یک مبلغ تومانی: ریال (×۱۰)، تتر و تون با نرخ‌های فعلی (None اگر نرخ در دسترس نباشد)."""
        amount = int(amount or 0)
        usd, ton = self.pricing.usd_toman(), self.pricing.ton_toman()
        return {"toman": amount, "rial": amount * 10,
                "usdt": (Decimal(amount) / usd) if usd > 0 else None, "ton": (Decimal(amount) / ton) if ton > 0 else None}

    def money(self, amount, tr, short=False) -> str:
        """مبلغ به واحد انتخابی ادمین (تومان | ریال | هر دو)."""
        unit = (self.s or {}).get("price_unit", "toman")
        out = []
        if unit in ("toman", "both") or (short and unit == "both"):
            out.append(f"{fmt(amount)} {tr('ت') if short else tr('تومان')}")
        if unit == "rial" or (unit == "both" and not short):
            out.append(f"{fmt(int(amount) * 10)} {tr('ریال')}")
        return " | ".join(out)

    def crypto_line(self, amount) -> str:
        """«≈ 12.34 USDT | 4.512 TON» طبق تنظیمات؛ خالی اگر خاموش یا نرخ موجود نباشد."""
        s = self.s or {}
        eq = self.equivalents(amount)
        parts = []
        if s.get("show_usdt_price", "1") == "1" and eq["usdt"] is not None:
            parts.append(f"{eq['usdt']:,.2f} USDT")
        if s.get("show_ton_price", "1") == "1" and eq["ton"] is not None:
            parts.append(f"{eq['ton']:,.3f} TON")
        return ("≈ " + " | ".join(parts)) if parts else ""

    def _personal(self, price: int, user: dict | None) -> int:
        pd = (user or {}).get("personal_discount") or 0
        if pd:
            price = max(price * (100 - pd) // 100, int(D(self.s.get("min_price"), 1000)) if price >= 1000 else 0)
        return int(price)

    async def quote_order(self, product, user: dict | None):
        """(قیمت نهایی کاربر, هزینه‌ی تمام‌شده) هنگام ساخت سفارش، با قیمت تازه‌ی API."""
        price, cost = await self.pricing.quote_fresh(product)
        return self._personal(price, user), cost

    # ---------- ارسال ----------
    async def safe_send(self, chat_id, text, **kw):
        try:
            return await self.bot.send_message(chat_id, text, **kw)
        except Exception as e:  # کاربر ربات را بلاک کرده یا ...
            log.warning("send to %s failed: %s", chat_id, e)

    async def notify_admins(self, text, markup=None, perm=None, topic=None):
        for aid in self.admins_with(perm):
            await self.safe_send(aid, text, reply_markup=markup)
        if topic:                       # کپی در تاپیک مربوط گروه (اگر متصل و روشن باشد)
            await self.group.post(topic, text, markup=markup)

    async def audit(self, actor, text):
        """اعلان عملیات ادمین به بقیه‌ی ادمین‌ها (خود انجام‌دهنده دریافت نمی‌کند). actor مثل tg:123 یا web:نام."""
        try:
            if (await self.settings()).get("audit_notify", "1") != "1":
                return
            actor = str(actor or "")
            aid = int(actor[3:]) if actor.startswith("tg:") and actor[3:].isdigit() else None
            if aid:
                u = await self.db.get_user(aid)
                nm = (u or {}).get("first_name") or str(aid)
                who = f"{esc(nm)}" + (f" (@{esc(u['username'])})" if u and u.get("username") else "") + f" <code>{aid}</code>"
            else:
                who = esc(actor or "پنل وب")
            for a in self.admins_with(None):
                if a != aid:
                    await self.safe_send(a, f"🔔 <b>اقدام ادمین</b>\n👮 {who}\n{text}")
        except Exception:
            log.exception("audit failed")

    def warn_once(self, key: str, hours: float = 6) -> bool:
        """True اگر در ساعت‌های اخیر برای این کلید هشدار نداده‌ایم (برای جلوگیری از اسپم هشدار)."""
        if time.time() - self._warned.get(key, 0) > hours * 3600:
            self._warned[key] = time.time()
            return True
        return False

    async def star_balance(self):
        """موجودی ستاره ربات؛ اگر خطا بدهد None."""
        try:
            return int((await self.bot.get_my_star_balance()).amount)
        except Exception as e:
            log.warning("star balance failed: %s", e)
            return None

    async def sync_gifts(self) -> int:
        res = await self.bot.get_available_gifts()
        items = []
        for g in res.gifts:
            emoji = getattr(getattr(g, "sticker", None), "emoji", "") or "🎁"
            remaining = getattr(g, "remaining_count", None)
            items.append((g.id, g.star_count, f"{emoji} گیفت {g.star_count} ستاره‌ای", remaining is None or remaining > 0))
        await self.db.sync_gifts(items)
        return len(items)

    # ---------- منوی اصلی ----------
    def _menu_button(self, it, lang):
        a = it["action"]
        label = self.menu_label(it, lang)
        emoji = it.get("emoji_id") or None
        if a == "url":
            u = normalize_url(it["extra"])
            return btn(label, url=u, style=it["style"], emoji=emoji, ovr=False) if u else None
        if a == "text":
            return btn(label, f"txt:{it['id']}", style=it["style"], emoji=emoji, ovr=False)
        if a in MENU_CALLBACKS:
            return btn(label, MENU_CALLBACKS[a], style=it["style"], emoji=emoji, ovr=False)
        return None

    async def main_menu_kb(self, uid):
        lang = await self.user_lang(uid)
        rows: dict[int, list] = {}
        multi = len(self.bot_langs()) > 1
        for it in await self.db.list_menu(only_enabled=True):
            if it["action"] == "admin" and not self.is_admin(uid):
                continue
            if it["action"] == "lang" and not multi:
                continue
            if it["action"] in ("vpn", "vpn_my") and not self.vpn.enabled():
                continue
            if it["action"] == "ai" and not self.ai.enabled():
                continue
            if it["action"] == "vpn_test" and not (self.vpn.enabled() and await self.vpn.test_visible(uid)):
                continue
            if it["action"] == "agent" and not (self.vpn.enabled() and await self.vpn.agents.available()):
                continue
            if it["action"] == "agent_my" and not self.vpn.enabled():     # حتی بدون پنل خریده‌شده دیده می‌شود
                continue
            b = self._menu_button(it, lang)
            if b:
                rows.setdefault(it["row_no"], []).append(b)
        kb_rows = [rows[k] for k in sorted(rows)]
        url = self.miniapp_url()
        if url:
            kb_rows.insert(0, [btn(self.miniapp_title(lang), "app", webapp=url, role="action")])
        return ikb(kb_rows)

    # ---------- مینی‌اپ ----------
    def miniapp_url(self) -> str:
        """آدرس مینی‌اپ (فقط HTTPS؛ تلگرام http را نمی‌پذیرد)."""
        base = self.cfg.public_url
        if not base.startswith("https://") or (self.s or {}).get("miniapp_enabled", "1") != "1":
            return ""
        return base + "/app"

    MINIAPP_TITLE = N_("🛍 فروشگاه")

    def miniapp_title(self, lang: str) -> str:
        t = (self.s or {}).get("miniapp_title") or DEFAULT_SETTINGS.get("miniapp_title", "🛍")
        if t == DEFAULT_SETTINGS.get("miniapp_title"):
            return CATALOG.get("bot", lang, t)
        return t

    async def apply_miniapp_menu(self):
        """دکمه‌ی Menu Button کنار کادر پیام را (برای همه‌ی کاربران) روی مینی‌اپ یا پیش‌فرض تنظیم می‌کند."""
        from aiogram.types import MenuButtonDefault, MenuButtonWebApp, WebAppInfo
        url = self.miniapp_url()
        try:
            if url and (self.s or {}).get("miniapp_menu_button", "1") == "1":
                await self.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text=self.miniapp_title(self.default_lang())[:16],
                                                                                 web_app=WebAppInfo(url=url)))
            else:
                await self.bot.set_chat_menu_button(menu_button=MenuButtonDefault())
        except Exception as e:  # noqa: BLE001
            log.warning("set_chat_menu_button failed: %s", e)

    # ---------- عضویت اجباری (چند کانال) ----------
    FORCE_MAX = 10

    def force_list(self) -> list[dict]:
        """کانال‌های عضویت اجباری: [{c: @کانال یا شناسه, t: متن دکمه, s: رنگ دکمه, l: لینک دعوت, e: ایموجی پریمیوم}].
        اگر فهرست جدید خالی باشد، تنظیم قدیمی force_channel (یک کانال) خوانده می‌شود."""
        s = self.s or {}
        try:
            data = json.loads(s.get("force_channels") or "[]")
        except ValueError:
            data = []
        out = []
        for it in data if isinstance(data, list) else []:
            if isinstance(it, dict) and it.get("c"):
                em = str(it.get("e") or "")
                out.append({"c": str(it["c"]), "t": str(it.get("t") or "")[:40],
                            "s": it.get("s") if it.get("s") in ("primary", "success", "danger") else "",
                            "l": str(it.get("l") or "")[:200], "e": em if em.isdigit() else ""})
        if not out and s.get("force_channel"):
            out.append({"c": s["force_channel"], "t": "", "s": "", "l": "", "e": ""})
        return out

    @staticmethod
    def norm_channel(text: str):
        """(ok, @username | -100… | پیام خطا). لینک t.me و نام بدون @ هم پذیرفته می‌شود."""
        v = (text or "").strip()
        m = re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})/?$", v)
        if m:
            return True, "@" + m.group(1)
        v = v.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if re.match(r"^-100\d{5,}$", v):
            return True, v
        v = v.lstrip("@")
        if re.match(r"^[A-Za-z][A-Za-z0-9_]{3,31}$", v):
            return True, "@" + v
        return False, NW_("کانال نامعتبر است. مثال: @mychannel یا لینک t.me/mychannel (برای کانال خصوصی: شناسه‌ی -100… و لینک دعوت)")

    def force_url(self, ch: dict) -> str:
        if ch.get("l"):
            return ch["l"]
        c = ch["c"]
        return "https://t.me/" + c.lstrip("@") if c.startswith("@") else ""

    async def set_force_list(self, items: list[dict], actor="system"):
        """ذخیره‌ی فهرست کانال‌ها پس از اعتبارسنجی. خروجی: (ok, پیام خطا)."""
        clean, seen = [], set()
        if len(items) > self.FORCE_MAX:
            return False, NW_("حداکثر {n} کانال.").replace("{n}", str(self.FORCE_MAX))
        for it in items:
            ok, c = self.norm_channel(it.get("c", ""))
            if not ok:
                return False, c
            if c.lower() in seen:
                return False, NW_("این کانال قبلاً اضافه شده است.")
            seen.add(c.lower())
            link = str(it.get("l") or "").strip()
            if link and not re.match(r"^https://t\.me/\S+$", link):
                return False, NW_("لینک دعوت باید به شکل https://t.me/... باشد.")
            if c.startswith("-100") and not link:
                return False, NW_("برای کانال خصوصی لینک دعوت (https://t.me/+...) هم لازم است.")
            style = it.get("s") if it.get("s") in ("primary", "success", "danger") else ""
            em = str(it.get("e") or "")
            clean.append({"c": c, "t": str(it.get("t") or "").strip()[:40], "s": style, "l": link, "e": em if em.isdigit() else ""})
        await self.set_setting("force_channels", json.dumps(clean, ensure_ascii=False), actor)
        if (self.s or {}).get("force_channel"):
            await self.set_setting("force_channel", "", actor)     # به فهرست جدید منتقل شد
        self._join_cache.clear()
        return True, ""

    async def member_detail(self, uid, live=False) -> dict:
        """{کانال: True عضو | False غیرعضو | None نامشخص}؛ خالی اگر عضویت اجباری خاموش است."""
        s = await self.settings()
        chans = self.force_list()
        if s.get("force_join") != "1" or not chans:
            return {}
        if not live:
            cached = self._join_cache.get(uid)
            if cached and cached[1] > time.time():
                return cached[0]
        det = {}
        for ch in chans:
            try:
                m = await self.bot.get_chat_member(ch["c"], uid)
                st = getattr(m.status, "value", m.status)
                det[ch["c"]] = st in ("member", "administrator", "creator") or (st == "restricted" and getattr(m, "is_member", False))
            except Exception as e:
                log.warning("membership check failed for %s: %s", ch["c"], e)
                if self.warn_once("member_check:" + ch["c"]):
                    await self.notify_admins(f"⚠️ بررسی عضویت کانال {ch['c']} ممکن نیست؛ ربات را ادمین این کانال کنید. تا آن موقع جایزه‌های زیرمجموعه‌گیری نگه داشته می‌شود.",
                                             perm="settings")
                det[ch["c"]] = None
        self._join_cache[uid] = (det, time.time() + (300 if all(v is True for v in det.values()) else 5))
        return det

    async def member_status(self, uid, live=False):
        """True عضو همه‌ی کانال‌ها · False در دست‌کم یکی عضو نیست · None نامشخص (ربات ادمین کانال نیست/خطا)."""
        det = await self.member_detail(uid, live)
        if not det:
            return True
        if any(v is False for v in det.values()):
            return False
        if any(v is None for v in det.values()):
            return None
        return True

    async def join_buttons(self, uid, tr) -> list[dict]:
        """دکمه‌های کانال‌هایی که کاربر باید عضو شود: [{t, url, s, e}] (فقط کانال‌های ناعضو؛ اگر نامشخص بود همه)."""
        det = await self.member_detail(uid)
        chans = self.force_list()
        todo = [c for c in chans if det.get(c["c"]) is not True] or chans
        out = []
        for i, ch in enumerate(todo, 1):
            url = self.force_url(ch)
            if not url:
                continue
            label = ch["t"] or (tr("📢 عضویت در کانال") + (f" {i}" if len(todo) > 1 else ""))
            out.append({"t": label, "url": url, "s": ch["s"], "e": ch["e"]})
        return out

    async def join_kb(self, uid, tr):
        rows = [[btn(b["t"], url=b["url"], style=b["s"] or "primary", emoji=b["e"] or None)] for b in await self.join_buttons(uid, tr)]
        rows.append([btn(tr("✅ بررسی عضویت"), "jchk", role="confirm")])
        return ikb(rows)

    async def is_member(self, uid) -> bool:
        if self.is_admin(uid):
            return True
        return (await self.member_status(uid)) is not False   # اگر بررسی ممکن نباشد، کاربران قفل نشوند

    # ---------- زیرمجموعه‌گیری و ضدتقلب ----------
    def _need_join(self) -> bool:
        s = self.s
        return s.get("referral_require_join") == "1" and s.get("force_join") == "1" and bool(self.force_list())

    async def register_referral(self, uid: int, payload: str | None, is_new: bool):
        """ثبت معرف از لینک /start ref_<id>. فقط برای کاربر کاملاً جدید؛ جایزه تا تأیید عضویت کانال «در انتظار» می‌ماند."""
        if not is_new or not payload or not payload.startswith("ref_"):
            return
        try:
            ref = int(payload[4:])
        except ValueError:
            return
        if ref == uid or self.is_admin(uid):
            return
        r = await self.db.get_user(ref)
        if not r or r["banned"]:
            return
        up = await self.db.get_referral(ref)           # چرخه‌ی معرف: A→B و B→A
        if up and up["referrer_id"] == uid:
            return
        mx = int(D(self.s.get("referral_max_per_day"), 0))
        if mx and await self.db.count_referrals_today(ref) >= mx:
            await self.db.log("system", "referral_limit", f"referrer {ref} blocked new {uid}")
            return
        status = "pending" if self._need_join() else "active"
        if not await self.db.create_referral(uid, ref, status):
            return
        if status == "pending":
            self._ref_watch.add(uid)
        else:
            await self._activate_referral(uid, ref)

    async def on_gate_pass(self, uid: int):
        """وقتی کاربری از گیت عضویت رد شد (عضو است): زیرمجموعه‌ی در انتظار/ترک‌کرده فعال می‌شود."""
        if uid not in self._ref_watch:
            return
        ref = await self.db.get_referral(uid)
        if not ref or ref["status"] not in ("pending", "left"):
            self._ref_watch.discard(uid)
            return
        if self._need_join() and await self.member_status(uid, live=True) is not True:
            return
        was_pending = ref["status"] == "pending"
        await self.db.set_referral_status(uid, "active", "joined channel")
        self._ref_watch.discard(uid)
        if was_pending:
            await self._activate_referral(uid, ref["referrer_id"])

    async def _activate_referral(self, uid, referrer):
        await self.say(referrer, "🎉 یک کاربر جدید با لینک دعوت شما وارد ربات شد و عضویتش تأیید شد.")
        bonus = int(D(self.s.get("referral_join_bonus"), 0))
        if bonus > 0:
            await self._create_reward(referrer, uid, 0, "bonus", bonus)
        await self._config_reward(referrer, uid)

    async def _config_reward(self, referrer, uid):
        """جایزه‌ی کانفیگ: به ازای هر N زیرمجموعه‌ی تأییدشده یک سرویس با حجم/زمان تعیین‌شده برای معرف ساخته می‌شود (هر مرحله فقط یک‌بار)."""
        s = self.s or {}
        if s.get("ref_cfg_on", "0") != "1":
            return
        every = int(D(s.get("ref_cfg_every"), 0))
        plan_id = int(D(s.get("ref_cfg_plan"), 0))
        if s.get("ref_cfg_on", "0") != "1" or every <= 0 or plan_id <= 0:
            return
        active = (await self.db.referral_stats(referrer))["active"]
        if active <= 0 or active % every:
            return
        milestone = active // every
        if not await self.db.add_reward(referrer, uid, milestone, "config", 0, "paid", 0, f"config x{milestone}"):
            return                                                    # این مرحله قبلاً داده شده
        gb, days = float(D(s.get("ref_cfg_gb"), 0)), int(D(s.get("ref_cfg_days"), 0))
        try:
            ok, msg, sid = await self.vpn.admin_create(referrer, plan_id, None, actor="referral", days=days, gb=gb)
        except Exception:  # noqa: BLE001
            log.exception("referral config reward failed")
            ok, msg = False, "error"
        if ok:
            await self.say(referrer, "🎁 به ازای {n} دعوت موفق، یک سرویس هدیه برایتان ساخته شد!", n=every * milestone)
        else:
            await self.db.run("UPDATE referral_rewards SET status='void', note=? WHERE kind='config' AND referred_id=? AND order_id=?", (str(msg)[:200], uid, milestone))
            await self.notify_admins(f"⚠️ ساخت جایزه‌ی کانفیگ برای معرف <code>{referrer}</code> ناموفق بود: {esc(str(msg))}", perm="settings", topic="alerts")

    def _hold_until(self) -> int:
        h = D(self.s.get("referral_hold_hours"), 0)
        return int(time.time() + float(h) * 3600) if h > 0 else 0

    async def _create_reward(self, referrer, referred, order_id, kind, amount):
        release = self._hold_until()
        rid = await self.db.add_reward(referrer, referred, order_id, kind, amount, "held", release)
        if rid and not release:
            await self._pay_reward((await self.db.one("SELECT * FROM referral_rewards WHERE id=?", (rid,))))

    async def _pay_reward(self, rw: dict):
        """واریز جایزه با بررسی‌های ضدتقلب: فعال بودن زیرمجموعه، عدم مسدودی معرف و عضویت زنده در کانال."""
        ref = await self.db.get_referral(rw["referred_id"])
        referrer = await self.db.get_user(rw["referrer_id"])
        if not ref or ref["status"] != "active" or not referrer or referrer["banned"]:
            await self.db.set_reward_status(rw["id"], "void", "referral inactive/banned")
            return
        if self._need_join() and self.s.get("referral_recheck_join") == "1":
            m = await self.member_status(rw["referred_id"], live=True)
            if m is False:
                await self.db.set_reward_status(rw["id"], "void", "referred user left the channel")
                await self.db.set_referral_status(rw["referred_id"], "left", "left channel")
                self._ref_watch.add(rw["referred_id"])
                await self.db.log("system", "referral_void", f"reward {rw['id']} user {rw['referred_id']} left channel")
                return
            if m is None:     # قابل بررسی نیست: نگه دار و بعداً دوباره
                await self.db.run("UPDATE referral_rewards SET release_at=? WHERE id=?", (int(time.time()) + 3600, rw["id"]))
                return
        if not await self.db.set_reward_status(rw["id"], "paid", ""):
            return
        label = "bonus" if rw["kind"] == "bonus" else f"order {rw['order_id']}"
        if await self.db.add_balance(rw["referrer_id"], rw["amount"], f"referral: {label}", ref_key=f"rw:{rw['id']}"):
            await self.say(rw["referrer_id"], "🎉 پورسانت زیرمجموعه‌گیری: <b>{amount}</b> تومان به کیف پول شما اضافه شد.", amount=fmt(rw["amount"]))

    async def release_rewards(self):
        for rw in await self.db.due_rewards(int(time.time())):
            await self._pay_reward(rw)

    async def _referral_commission(self, o):
        s = await self.settings()
        pct = D(s.get("referral_percent"), 0)
        ref = await self.db.get_referral(o["user_id"])
        if pct <= 0 or not ref or ref["status"] != "active":
            return
        if o["amount"] < int(D(s.get("referral_min_order"), 0)):
            return
        commission = int(o["amount"] * pct / 100)
        if commission > 0:
            await self._create_reward(ref["referrer_id"], o["user_id"], o["id"], "commission", commission)

    # ---------- کیبورد روش‌های پرداخت ----------
    async def stars_ok(self, ctx) -> bool:
        """پرداخت با استارز برای همه‌ی سفارش‌ها و شارژ کیف پول، وقتی نرخ ستاره در دسترس است."""
        s = await self.settings()
        if s.get("pm_stars", "0") != "1":
            return False
        ctx = str(ctx)
        if ctx.startswith("t") and ctx[1:].isdigit():          # شارژ کیف پول
            return self.pricing.toman_to_stars(int(ctx[1:])) > 0
        if not ctx.isdigit():
            return False
        o = await self.db.get_order(int(ctx))
        return bool(o and self.pricing.toman_to_stars(o["amount"]) > 0)

    async def pay_methods_kb(self, ctx: str, user_id: int, allow_wallet: bool, tr=None, step=None):
        """step: None → خلاصه‌ی سفارش (کیف پول، کد تخفیف، «پرداخت») برای سفارش‌ها؛ "methods" → فهرست روش‌های پرداخت.
        شارژ کیف پول (ctx با t) و حالت خاموش بودن pay_step مستقیم روش‌ها را نشان می‌دهد."""
        tr = tr or await self.tr_for(user_id)
        s = await self.settings()
        two_step = allow_wallet and not ctx.startswith("t") and s.get("pay_step", "1") == "1"
        if two_step and step != "methods":
            rows = []
            if s["pm_wallet"] == "1":
                u = await self.db.get_user(user_id)
                rows.append([btn(tr("👛 کیف پول (موجودی {b} ت)", b=fmt(u["balance"])), f"pay:wallet:{ctx}", role="pay")])
            rows.append([btn(tr("🏷 کد تخفیف دارم"), f"disc:{ctx}", role="action")])
            rows.append([btn(tr("💳 پرداخت"), f"pm:{ctx}", role="pay")])
            rows.append([btn(tr("❌ انصراف"), f"xo:{ctx}", role="back")])
            return ikb(rows)
        rows = []
        if allow_wallet and s["pm_wallet"] == "1" and not two_step:
            u = await self.db.get_user(user_id)
            rows.append([btn(tr("👛 کیف پول (موجودی {b} ت)", b=fmt(u["balance"])), f"pay:wallet:{ctx}", role="pay")])
        if s["pm_card"] == "1" and s["card_number"]:
            rows.append([btn(tr("💳 کارت به کارت"), f"pay:card:{ctx}", role="pay")])
        if s["pm_zarinpal"] == "1" and self.gw("zarinpal_merchant") and self.cfg.public_url:
            rows.append([btn(tr("🏦 درگاه بانکی"), f"pay:zarinpal:{ctx}", role="pay")])
        if s["pm_ton"] == "1" and self.gw("ton_wallet"):
            rows.append([btn(tr("💎 تون (TON)"), f"pay:ton:{ctx}", role="pay")])
        if s["pm_usdt"] == "1" and self.gw("usdt_wallet"):
            rows.append([btn(tr("💵 تتر (USDT TRC20)"), f"pay:usdt:{ctx}", role="pay")])
        if await self.stars_ok(ctx):
            rows.append([btn(tr("⭐ استارز تلگرام"), f"pay:stars:{ctx}", role="pay")])
        if two_step:
            if s["pm_wallet"] == "1":
                u = await self.db.get_user(user_id)
                rows.append([btn(tr("👛 کیف پول (موجودی {b} ت)", b=fmt(u["balance"])), f"pay:wallet:{ctx}", role="pay")])
            rows.append([btn(tr("🔙 بازگشت به سفارش"), f"ord:{ctx}", role="back"), btn(tr("❌ انصراف"), f"xo:{ctx}", role="back")])
            return ikb(rows)
        if allow_wallet and not ctx.startswith("t"):
            rows.append([btn(tr("🏷 کد تخفیف دارم"), f"disc:{ctx}", role="action")])
        rows.append([btn(tr("❌ انصراف"), f"xo:{ctx}", role="back")])
        return ikb(rows)

    async def cancel_payment(self, pid, uid) -> bool:
        """انصراف از یک پرداخت در انتظار (سفارش سر جایش می‌ماند تا روش دیگری انتخاب شود)."""
        return await self.db.cancel_payment(int(pid), uid)

    async def cancel_order(self, oid, uid):
        """انصراف از سفارشِ پرداخت‌نشده؛ پرداخت‌های منتظرِ آن هم لغو می‌شوند. خروجی True/False."""
        o = await self.db.get_order(int(oid))
        if not o or o["user_id"] != uid or o["status"] != "pending_payment":
            return False
        for p in await self.db.all("SELECT id FROM payments WHERE order_id=? AND user_id=? AND status='pending'", (o["id"], uid)):
            await self.db.cancel_payment(p["id"], uid)
        return await self.db.transition(o["id"], ["pending_payment"], "cancelled", "انصراف کاربر")

    # ---------- کد تخفیف ----------
    async def apply_discount(self, oid, user_id, code, tr=None):
        tr = tr or await self.tr_for(user_id)
        o = await self.db.get_order(oid)
        if not o or o["user_id"] != user_id or o["status"] != "pending_payment":
            return False, tr("این سفارش دیگر قابل ویرایش نیست."), None
        base = o["orig_amount"] or o["amount"]
        ok, reason, disc = await self.db.check_discount(code, user_id, base, o["kind"], cost=o.get("cost") or 0)
        if not ok:
            return False, tr(DISC_MSG.get(reason, DISC_MSG["invalid"])), None
        new_amount = base - disc
        await self.db.set_order_discount(oid, code.strip().upper(), new_amount)
        return True, tr("✅ کد تخفیف اعمال شد: {d} تومان کسر شد.", d=fmt(disc)), new_amount

    async def discount_still_valid(self, oid) -> bool:
        """کد تخفیف فقط هنگام «پرداخت» مصرف می‌شود؛ پس چند سفارش باز می‌توانند یک کد محدود را نگه دارند.
        قبل از پرداخت دوباره بررسی می‌کنیم و اگر دیگر معتبر نبود، قیمت اصلی برمی‌گردد (False)."""
        o = await self.db.get_order(oid)
        if not o or not o.get("discount_code") or o["status"] != "pending_payment":
            return True
        base = o["orig_amount"] or o["amount"]
        ok, _r, disc = await self.db.check_discount(o["discount_code"], o["user_id"], base, o["kind"], cost=o.get("cost") or 0)
        if ok and base - disc == o["amount"]:
            return True
        await self.db.set_order_discount(oid, None, base)
        return False

    # ---------- ساخت پرداخت ----------
    async def _unique_card_amount(self, amount, s) -> int:
        """مبلغ واریزی یکتا: مبلغ اصلی + عدد تصادفی (۱..حداکثر) که با هیچ پرداخت کارتیِ منتظر دیگری برابر نباشد."""
        import random
        try:
            mx = min(max(int(float(s.get("sms_unique_max") or 999)), 10), 9999)
        except ValueError:
            mx = 999
        used = await self.db.card_pay_amounts_active()
        for _ in range(60):
            cand = amount + random.randint(1, mx)
            if cand not in used:
                return cand
        for k in range(1, mx + 1):
            if amount + k not in used:
                return amount + k
        return amount

    async def create_payment(self, method, user_id, amount, order_id=None, tr=None):
        """خروجی: (payment_id, متن راهنما، کیبورد). در صورت مشکل ValueError با پیام (به زبان کاربر)."""
        tr = tr or await self.tr_for(user_id)
        if order_id and not await self.discount_still_valid(order_id):
            raise ValueError(tr("کد تخفیف دیگر معتبر نیست؛ قیمت اصلی اعمال شد. دوباره روش پرداخت را انتخاب کنید."))
        s = await self.settings()
        if method == "card":
            if not s["card_number"]:
                raise ValueError(tr("شماره کارت هنوز تنظیم نشده است."))
            pid = await self.db.create_payment(user_id, order_id, "card", amount)
            pay = amount
            kb = None
            sms = s.get("sms_on") == "1"
            if sms and s.get("sms_unique", "1") == "1":
                pay = await self._unique_card_amount(amount, s)
                if pay != amount:
                    await self.db.set_pay_amount(pid, pay)
            note = f"\n{esc(s['card_note'])}\n" if s.get("card_note") else ""
            if sms and pay != amount:
                head = tr("💳 مبلغ <b>{amount}</b> تومان را <b>دقیقاً با همین رقم</b> به کارت زیر واریز کنید:", amount=f"<code>{pay}</code>") + "\n\n"   # مبلغ بدون ویرگول؛ با لمس کپی می‌شود
                from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text=tr("📋 کپی مبلغ"), copy_text=CopyTextButton(text=str(pay))),
                    InlineKeyboardButton(text=tr("📋 کپی شماره کارت"), copy_text=CopyTextButton(text=str(s["card_number"]).replace(" ", "").replace("-", "")))]])
            else:
                head = tr("💳 مبلغ <b>{amount}</b> تومان را به کارت زیر واریز کنید:", amount=fmt(amount)) + "\n\n"
            text = (head +
                    f"<code>{esc(s['card_number'])}</code>\n" + tr("به نام: {owner}", owner=esc(s['card_owner'] or '-')) + f"\n{note}\n"
                    + (tr("سپس <b>عکس رسید</b> را همین‌جا ارسال کنید.") if not sms else
                       tr("مبلغ را <b>دقیقاً</b> همین عدد واریز کنید؛ پرداخت چند لحظه بعد خودکار تأیید می‌شود. اگر تأیید نشد، <b>عکس رسید</b> را همین‌جا ارسال کنید."))
                    + "\n" + tr("کد پیگیری: {code}", code=f"<code>P{pid}</code>"))
            return pid, text, kb

        if method == "zarinpal":
            pid = await self.db.create_payment(user_id, order_id, "zarinpal", amount)
            authority = await self._zarinpal_request(amount, f"سفارش/شارژ P{pid}", pid)
            if not authority:
                await self.db.update_payment(pid, status="failed")
                raise ValueError(tr("اتصال به درگاه برقرار نشد، لطفا دوباره تلاش کنید یا روش دیگری انتخاب کنید."))
            await self.db.update_payment(pid, ref=authority)
            url = f"https://payment.zarinpal.com/pg/StartPay/{authority}"
            return pid, tr("🏦 برای پرداخت <b>{amount}</b> تومان روی دکمه زیر بزنید. بعد از پرداخت، نتیجه خودکار اعلام می‌شود.", amount=fmt(amount)), \
                ikb([[btn(tr("پرداخت آنلاین"), url=url, role="pay")]])

        if method == "stars":
            if not await self.stars_ok(order_id if order_id else f"t{int(amount)}"):
                raise ValueError(tr("پرداخت با استارز برای این سفارش فعال نیست."))
            n = self.pricing.toman_to_stars(amount)
            pid = await self.db.create_payment(user_id, order_id, "stars", amount, n)
            from aiogram.types import LabeledPrice
            await self.bot.send_invoice(user_id, title=(tr("پرداخت سفارش #{oid}", oid=order_id) if order_id else tr("شارژ کیف پول"))[:32],
                                        description=tr("پرداخت {n} ستاره تلگرام", n=n)[:255], payload=f"pay:{pid}",
                                        currency="XTR", prices=[LabeledPrice(label="Stars", amount=n)])
            return pid, tr("⭐ فاکتور {n} ستاره بالا ارسال شد؛ دکمه‌ی پرداخت زیر آن را بزنید.", n=n), None

        if method == "ton":
            rate = self.pricing.ton_toman()
            if not (self.gw("ton_wallet") and rate > 0):
                raise ValueError(tr("پرداخت با تون فعال نیست."))
            base = max(round(amount / float(rate), 3), 0.01)
            used = {round(p["crypto_amount"], 5) for p in await self.db.pending_payments("ton")}
            ton = None
            for k in range(1, 100):  # مبلغ یکتا (اعشار صدهزارم) تا بدون Comment هم تراکنش شناسایی شود
                cand = round(base + k * 0.00001, 5)
                if cand not in used:
                    ton = cand
                    break
            if ton is None:
                raise ValueError(tr("ترافیک زیاد است، چند دقیقه بعد دوباره تلاش کنید."))
            pid = await self.db.create_payment(user_id, order_id, "ton", amount, ton)
            text = (tr("💎 دقیقاً مقدار <b>{ton}</b> TON را به آدرس زیر ارسال کنید:", ton=f"<code>{ton:.5f}</code>") + f"\n<code>{esc(self.gw('ton_wallet'))}</code>\n\n"
                    + tr("⚠️ مقدار باید با همین اعشار ارسال شود تا پرداخت شما خودکار شناسایی شود (تغییر ندهید).") + "\n"
                    + tr("اگر کیف‌پولتان فیلد Comment/Memo دارد، می‌توانید این متن را هم بنویسید (اختیاری):") + f" <code>P{pid}</code>\n\n"
                    + tr("پس از تأیید شبکه، خودکار ثبت می‌شود."))
            return pid, text, self._copy_kb(tr, self.gw("ton_wallet"), f"{ton:.5f}", pid)

        if method == "usdt":
            rate = self.pricing.usd_toman()
            if not (self.gw("usdt_wallet") and rate > 0):
                raise ValueError(tr("پرداخت با تتر فعال نیست."))
            base = round(amount / float(rate), 2)
            used = {round(p["crypto_amount"], 3) for p in await self.db.pending_payments("usdt")}
            usdt = None
            for k in range(1, 100):  # مبلغ یکتا برای شناسایی پرداخت (اعشار هزارم)
                cand = round(base + k * 0.001, 3)
                if cand not in used:
                    usdt = cand
                    break
            if usdt is None:
                raise ValueError(tr("ترافیک زیاد است، چند دقیقه بعد دوباره تلاش کنید."))
            pid = await self.db.create_payment(user_id, order_id, "usdt", amount, usdt)
            text = (tr("💵 دقیقاً مقدار <b>{usdt}</b> USDT را روی شبکه <b>TRC20</b> به آدرس زیر بفرستید:", usdt=f"<code>{usdt:.3f}</code>") + "\n"
                    f"<code>{esc(self.gw('usdt_wallet'))}</code>\n\n"
                    + tr("⚠️ مقدار باید با همین اعشار ارسال شود تا پرداخت شما شناسایی شود."))
            return pid, text, self._copy_kb(tr, self.gw("usdt_wallet"), f"{usdt:.3f}", pid)

        raise ValueError(tr("روش پرداخت نامعتبر است."))

    @staticmethod
    def _copy_kb(tr, address: str, amount: str, pid: int):
        """کپی با یک لمس: آدرس کیف پول و مبلغ یکتا (دقیقاً با همان اعشار) + بررسی پرداخت."""
        from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=tr("📋 کپی آدرس کیف پول"), copy_text=CopyTextButton(text=address)),
             InlineKeyboardButton(text=tr("📋 کپی مبلغ یکتا"), copy_text=CopyTextButton(text=amount))],
            [btn(tr("🔄 بررسی پرداخت"), f"chk:{pid}", role="action")]])

    async def _receipt_order_lines(self, o) -> list:
        """بخش «چی خریده» در پیام رسید برای ادمین؛ سرویس، محصول، حجم، زمان."""
        if not o:
            return ["شارژ کیف پول"]
        ref = (o.get("ref") or "").split(":")
        db = self.db

        def gbs(x):
            return "نامحدود" if not x else f"{x:g} گیگ"

        def days(x):
            return "نامحدود" if not x else f"{x} روز"
        try:
            if ref[0] == "vpn" and len(ref) > 1:
                kind = ref[1]
                if kind == "new" and len(ref) > 2:
                    pl = await db.get_vpn_plan(int(ref[2]))
                    nm = ref[3] if len(ref) > 3 else "پس از تأیید ساخته می‌شود"
                    L = ["خرید سرویس جدید", f"نام کاربری سرویس : <code>{esc(nm)}</code>", f"نام محصول : {esc(o['title'])}"]
                    return L + ([f"حجم محصول : {gbs(pl['gb'])}", f"زمان محصول : {days(pl['days'])}"] if pl else [])
                if kind == "renew" and len(ref) > 3:
                    sv, pl = await db.get_vpn_service(int(ref[2])), await db.get_vpn_plan(int(ref[3]))
                    L = ["تمدید سرویس", f"نام کاربری سرویس : <code>{esc(sv['name']) if sv else '-'}</code>", f"نام محصول : {esc(o['title'])}"]
                    return L + ([f"حجم محصول : {gbs(pl['gb'])}", f"زمان محصول : {days(pl['days'])}"] if pl else [])
                if kind == "addon" and len(ref) > 3:
                    sv, ad = await db.get_vpn_service(int(ref[2])), await db.get_vpn_addon(int(ref[3]))
                    L = ["خرید حجم/زمان اضافه", f"نام کاربری سرویس : <code>{esc(sv['name']) if sv else '-'}</code>", f"نام محصول : {esc(o['title'])}"]
                    if ad:
                        L += ([f"حجم اضافه : {gbs(ad['gb'])}"] if ad["gb"] else []) + ([f"زمان اضافه : {days(ad['days'])}"] if ad["days"] else [])
                    return L
                if kind == "agent" and len(ref) > 2:
                    cvx = ref[2] == "c" and len(ref) > 6
                    ap = {"traffic_gb": float(ref[3]), "days": int(ref[4]), "max_users": int(ref[5])} if cvx else await db.get_agent_plan(int(ref[2]))
                    L = ["خرید پنل نمایندگی", f"نام محصول : {esc(o['title'])}"]
                    return L + ([f"حجم پنل : {gbs(ap['traffic_gb'])}", f"زمان پنل : {days(ap['days'])}", f"حداکثر کاربر : {ap['max_users'] or 'نامحدود'}"] if ap else [])
                if kind == "arenew" and len(ref) > 2:
                    ag = await db.get_agent(int(ref[2]))
                    return ["تمدید پنل نمایندگی", f"نام کاربری نماینده : <code>{esc(ag['username']) if ag else '-'}</code>", f"نام محصول : {esc(o['title'])}"]
        except Exception:  # noqa: BLE001
            log.exception("receipt order lines")
        L = [{"stars": "خرید استارز", "premium": "خرید پریمیوم", "gift": "خرید گیفت"}.get(o["kind"], "خرید"), f"نام محصول : {esc(o['title'])}"]
        if o.get("qty") and o["qty"] > 1:
            L.append(f"تعداد : {o['qty']}")
        if o.get("target_username"):
            L.append(f"گیرنده : @{esc(str(o['target_username']).lstrip('@'))}")
        return L

    async def receipt_caption(self, p) -> str:
        """پیام رسید برای ادمین (زیر عکس رسید): نوع خرید، مشخصات محصول، مشخصات کاربر و مبلغ."""
        u = await self.db.get_user(p["user_id"]) or {}
        o = await self.db.get_order(p["order_id"]) if p["order_id"] else None
        st = await self.db.user_receipt_stats(p["user_id"])
        L = ["🔴 <b>یک پرداخت جدید انجام شده است.</b>", "", "🔴🔴🔴🔴🔴"]
        L += await self._receipt_order_lines(o)
        L += [f"👤 نام اکانت کاربر : {esc(u.get('first_name') or '-')}",
              f"👤 شناسه کاربر : <code>{p['user_id']}</code>",
              f"💸 موجودی فعلی کاربر : {fmt(u.get('balance') or 0)} تومان",
              f"🛒 کد پیگیری پرداخت : <code>P{p['id']}</code>" + (f" (سفارش #{o['id']})" if o else ""),
              f"⚜️ نام کاربری : " + (f"@{esc(u['username'])}" if u.get("username") else "—"),
              f"💸 مبلغ پرداختی : <b>{fmt(p['amount'])}</b> تومان",
              f"📊 خرید موفق: {st['orders']} (جمع {fmt(st['spent'])}) | رسید تأییدشده: {st['approved']} | ردشده: {st['rejected']}"
              + ("\n⛔ این کاربر مسدود است." if u.get("banned") else ""),
              "", "✍️ در صورت درست بودن رسید پرداخت را تایید نمایید."]
        return "\n".join(L)[:1020]

    @staticmethod
    def receipt_kb(p):
        pid, uid = p["id"], p["user_id"]
        return ikb([[btn("✅ تایید پرداخت", f"padm:ok:{pid}", role="confirm"), btn("❌ رد پرداخت", f"padm:no:{pid}", role="reject")],
                    [btn("💰 اضافه کردن دستی موجودی", f"adm:ub:{uid}:a", role="action"), btn("⛔ بلاک کردن کاربر", f"padm:bn:{pid}", role="reject")]])

    async def submit_receipt(self, pid, file_id, uid_str=None):
        await self.db.update_payment(pid, receipt_file_id=file_id, status="waiting_admin", receipt_uid=uid_str)
        p = await self.db.get_payment(pid)
        if await self.rc.try_auto(p):
            return
        for aid in self.admins_with("receipts"):
            await self.send_receipt_to(aid, p)
        await self.group_receipt(p)

    async def group_receipt(self, p):
        if not self.group.allowed("receipts"):
            return
        caption = await self.receipt_caption(p)
        kb = self.receipt_kb(p)
        await self.group.post_photo("receipts", p["receipt_file_id"], caption, kb)

    async def send_receipt_to(self, chat_id, p):
        caption = await self.receipt_caption(p)
        kb = self.receipt_kb(p)
        try:
            await self.bot.send_photo(chat_id, p["receipt_file_id"], caption=caption, reply_markup=kb)
        except Exception as e:
            log.warning("receipt to admin failed: %s", e)

    # ---------- تأیید پرداخت و سفارش ----------
    async def confirm_payment(self, pid, ref=None) -> bool:
        if not await self.db.claim_payment(pid, ref):
            return False
        p = await self.db.get_payment(pid)
        if p["order_id"] is None:
            await self.db.add_balance(p["user_id"], p["amount"], f"topup:P{pid}", ref_key=f"pay:{pid}")
            await self.say(p["user_id"], "✅ پرداخت تأیید شد و <b>{amount}</b> تومان به کیف پول شما اضافه شد.", amount=fmt(p["amount"]))
            await self.group.post("topups", await notify_cards.topup_card(self, p))
            return True
        oid = p["order_id"]
        if await self.db.transition(oid, ["pending_payment"], "paid"):
            await self.say(p["user_id"], "✅ پرداخت سفارش #{oid} تأیید شد؛ در حال تحویل...", oid=oid)
            await self._after_paid(oid)
            await self.fulfil(oid)
        else:  # سفارش قبلاً پرداخت/لغو شده؛ مبلغ به کیف پول برمی‌گردد
            await self.db.add_balance(p["user_id"], p["amount"], f"fallback:P{pid} order {oid}", ref_key=f"payfb:{pid}")
            await self.say(p["user_id"], "ℹ️ سفارش #{oid} قبلاً پردازش شده بود؛ مبلغ پرداختی ({amount} تومان) به کیف پول شما اضافه شد.",
                           oid=oid, amount=fmt(p["amount"]))
        return True

    async def pay_with_wallet(self, oid, user_id) -> bool:
        lk = self._wallet_locks.setdefault(user_id, asyncio.Lock())     # دو پرداخت همزمان یک کاربر پشت‌سرهم اجرا شوند (ضد دور زدن سقف کد تخفیف)
        async with lk:
            return await self._pay_with_wallet(oid, user_id)

    async def _pay_with_wallet(self, oid, user_id) -> bool:
        o = await self.db.get_order(oid)
        if not o or o["user_id"] != user_id or o["status"] != "pending_payment":
            return False
        if not await self.discount_still_valid(oid):
            return False
        if not await self.db.deduct_balance(user_id, o["amount"], f"order:{oid}"):
            return False
        if not await self.db.transition(oid, ["pending_payment"], "paid"):
            await self.db.add_balance(user_id, o["amount"], f"rollback:order {oid}", ref_key=f"rb:{oid}")
            return False
        await self._after_paid(oid)
        await self.fulfil(oid)
        return True

    async def _after_paid(self, oid):
        o = await self.db.get_order(oid)
        if o.get("discount_code"):
            saved = max((o["orig_amount"] or o["amount"]) - o["amount"], 0)
            await self.db.use_discount(o["discount_code"], o["user_id"], oid, saved)
        s = await self.settings()
        text, topic = await notify_cards.sale_card(self, o, "paid")           # هر محصول تاپیک جدا دارد (استارز، پریمیوم، گیفت، وی‌پی‌ان، نمایندگی)
        if s.get("admin_notify_orders") == "1":
            await self.notify_admins(text, perm="orders")
        await self.group.post(topic, text)

    # ---------- تحویل ----------
    def order_admin_kb(self, o):
        rows = []
        if o["kind"] == "vpn":
            rows.append([btn("🔁 تلاش مجدد ساخت سرویس", f"oadm:retry:{o['id']}", role="action")])
            rows.append([btn("✅ تحویل شد", f"oadm:done:{o['id']}", role="confirm"),
                         btn("↩️ بازگشت وجه به کیف پول", f"oadm:refund:{o['id']}", role="reject")])
            return ikb(rows)
        if o["kind"] in ("gift", "premium"):
            rows.append([btn("🎁 ارسال خودکار با ستاره ربات", f"oadm:auto:{o['id']}", role="action")])
        if o["kind"] != "stars" or provider.provider_enabled(self.s, "stars"):
            if (o.get("note") or "").startswith("UNKNOWN:"):
                rows.append([btn("⚠️ تلاش مجدد (مطمئنم ارسال نشده)", f"oadm:retryfc:{o['id']}", role="reject")])
            else:
                rows.append([btn("🔁 تلاش مجدد", f"oadm:retry:{o['id']}", role="action")])
        rows.append([btn("✅ تحویل شد", f"oadm:done:{o['id']}", role="confirm"),
                     btn("↩️ بازگشت وجه به کیف پول", f"oadm:refund:{o['id']}", role="reject")])
        return ikb(rows)

    async def _to_manual(self, oid, note, admin_text):
        await self.db.transition(oid, ["delivering"], "manual_pending", note)
        o = await self.db.get_order(oid)
        await self.say(o["user_id"], "🕓 سفارش #{oid} پرداخت شد و در صف تحویل است. به‌محض ارسال، خبر می‌دهیم.", oid=oid)
        await self.notify_admins(await notify_cards.alert_card(self, "🕓 سفارش در صف تحویل دستی", o, hint=admin_text), self.order_admin_kb(o), perm="orders", topic="alerts")

    # ---------- امنیت تحویل استارز/پریمیوم/گیفت ----------
    # اصول: ۱) قبل از هر ارسال خارجی یک ردیف «sending» ثبت می‌شود (ایندکس یکتا: برای هر سفارش حداکثر یک ارسال فعال/موفق)
    #       ۲) نتیجه‌ی نامشخص (تایم‌اوت/قطع/ریستارت وسط ارسال) هرگز خودکار دوباره ارسال نمی‌شود
    #       ۳) سقف تلاش، سقف سرعت هر کاربر، ضد سفارش تکراری، سقف مبلغ و مدارشکن (توقف خودکار پس از شکست‌های پشت‌سرهم)
    #       ۴) خطا بعد از ارسال موفق (مثلاً پیام به کاربر) هرگز سفارش را «ناموفق» نمی‌کند
    async def _hold(self, oid, reason, unknown=False):
        note = ("UNKNOWN: " if unknown else "HOLD: ") + reason
        if unknown:
            adm = ("⚠️ نتیجه‌ی ارسال نامشخص است؛ ممکن است ارسال شده باشد. اول در سرویس‌دهنده/کیف پول بررسی کنید. "
                   "فقط اگر مطمئنید ارسال نشده «تلاش مجدد (مطمئنم)» را بزنید.\nعلت: " + reason)
        else:
            adm = "🛑 محافظ امنیتی تحویل خودکار این سفارش را نگه داشت (ارسالی انجام نشد).\nعلت: " + reason + "\nبعد از بررسی، «تلاش مجدد» را بزنید."
        await self._to_manual(oid, note[:300], adm)

    def _breaker(self, res):
        """True اگر همین الان مدارشکن قطع شد."""
        if res == "ok":
            self._dl_streak = 0
            return False
        self._dl_streak += 1
        n = int(D(self.s.get("deliver_breaker_n"), 0))
        if n > 0 and self._dl_streak >= n:
            self._dl_pause_until = time.time() + max(int(D(self.s.get("deliver_pause_min"), 30)), 1) * 60
            self._dl_streak = 0
            return True
        return False

    async def resume_delivery(self):
        self._dl_pause_until = 0.0
        self._dl_streak = 0

    async def _pre_send(self, o, kind, method, admin=False):
        """قبل از ارسال: خروجی (log_id, None) یا (None, ("hold"|"unknown"|"done", دلیل))."""
        s = await self.settings()
        oid = o["id"]
        now = time.time()
        if not admin:
            if self._dl_pause_until > now:
                return None, ("hold", f"تحویل خودکار موقتاً متوقف است (چند شکست پشت‌سرهم) تا {int((self._dl_pause_until - now) / 60) + 1} دقیقه‌ی دیگر")
            cap = int(D(s.get("deliver_max_stars"), 0))
            if kind == "stars" and cap and o["qty"] > cap:
                return None, ("hold", f"تعداد ستاره ({o['qty']}) از سقف تحویل خودکار ({cap}) بیشتر است")
            mx = int(D(s.get("deliver_user_day_max"), 0))
            if mx and await self.db.dl_user_count(o["user_id"], int(now) - 86400) >= mx:
                return None, ("hold", f"این کاربر در ۲۴ ساعت گذشته بیش از {mx} تحویل خودکار داشته")
            dcap = int(D(s.get("deliver_day_max_stars"), 0))
            if kind == "stars" and dcap and await self.db.dl_sum_stars(int(now) - 86400) + o["qty"] > dcap:
                return None, ("hold", f"سقف کل استارز خودکار ۲۴ ساعته ({dcap}) پر می‌شود")
            dm = int(D(s.get("deliver_dup_min"), 0))
            if dm:
                dup = await self.db.dl_dup(o, int(now) - dm * 60)
                if dup:
                    return None, ("hold", f"احتمال سفارش تکراری: سفارش #{dup} با همین گیرنده/نوع/تعداد اخیراً ارسال شده")
        lid, why = await self.db.dl_claim(oid, kind, method, 0 if admin else int(D(s.get("deliver_max_attempts"), 2)))
        if lid:
            return lid, None
        if why == "sent":
            return None, ("done", "delivery log says already sent")
        if why == "unknown":
            return None, ("unknown", "ارسال قبلی همین سفارش نتیجه‌ی نامشخص داشته")
        if why == "busy":
            await self.db.dl_mark_unknown(oid)  # ردیف sending بازمانده (ریستارت/قطع) = نتیجه‌ی نامشخص، نه «ارسال نشده»
            return None, ("unknown", "ارسال قبلی نیمه‌کاره مانده (ریستارت/قطع شدن حین ارسال)")
        return None, ("hold", "تعداد تلاش‌های ناموفق خودکار این سفارش به سقف رسیده")

    async def _settle(self, o, kind, res, info, ref, lid):
        """ثبت نتیجه‌ی ارسال و تعیین وضعیت سفارش. هیچ استثنایی بعد از «ok» سفارش را ناموفق نمی‌کند."""
        oid = o["id"]
        await self.db.dl_finish(lid, res, info, ref)
        if ref:
            await self.db.set_order_provider_ref(oid, ref)
        await self.db.log("delivery", f"{kind}_{res}", f"order {oid} {str(info)[:120]}")
        tripped = self._breaker(res)
        if res == "ok":
            try:
                await self.finish_order(oid, f"{kind} {ref}".strip())
            except Exception:  # noqa: BLE001
                log.exception("finish_order failed AFTER successful send (order %s)", oid)
                await self.db.transition(oid, ["delivering", "manual_pending", "failed", "paid"], "done", "sent OK (finish step error)")
            self.spawn(self._check_provider_balance(force=True))
        elif res == "fail":
            await self.db.transition(oid, ["delivering"], "failed", f"{kind}: {info}"[:300])
            o2 = await self.db.get_order(oid)
            await self.say(o["user_id"], "⚠️ در تحویل سفارش #{oid} مشکلی پیش آمد. پشتیبانی بررسی می‌کند و نتیجه اعلام می‌شود.", oid=oid)
            await self.notify_admins(await notify_cards.alert_card(self, "❌ خطا در تحویل خودکار (ارسال انجام نشده)", o2, reason=str(o2.get("note") or ""),
                                                                   hint="از صف سفارش‌ها دوباره تلاش کنید یا دستی تحویل دهید."),
                                     self.order_admin_kb(o2), perm="orders", topic="alerts")
        else:
            await self._hold(oid, str(info)[:200] or "unknown result", unknown=True)
        if tripped:
            mins = int(D(self.s.get("deliver_pause_min"), 30))
            await self.notify_admins(f"🛑 <b>تحویل خودکار استارز/پریمیوم/گیفت موقتاً متوقف شد</b>\nچند شکست/نتیجه‌ی نامشخص پشت‌سرهم رخ داد. سفارش‌های جدید {mins} دقیقه به صف دستی می‌روند. "
                                     "ابتدا سرویس‌دهنده/کیف پول را بررسی کنید.", ikb([[btn("▶️ از سرگیری تحویل خودکار", "adm:dlresume", role="confirm")]]), perm="orders", topic="alerts")

    async def _deliver_via_provider(self, o, kind, admin=False):
        oid = o["id"]
        method = "marketapp" if self.s.get(f"deliver_{kind}_mode") == "marketapp" else "api"
        lid, stop = await self._pre_send(o, kind, method, admin)
        if stop:
            await self._pre_stop(oid, stop)
            return
        try:
            async with self._send_lock:
                res, info, ref = await provider.deliver(self, kind, o)
        except Exception as e:  # noqa: BLE001  هر خطای غیرمنتظره = نامشخص (ممکن است ارسال شده باشد)
            log.exception("provider deliver crashed")
            res, info, ref = "unknown", f"{type(e).__name__}: {str(e)[:120]}", ""
        await self._settle(o, kind, res, info, ref, lid)

    async def _pre_stop(self, oid, stop):
        what, why = stop
        if what == "done":
            await self.finish_order(oid, "recovered: " + why)
        else:
            await self._hold(oid, why, unknown=(what == "unknown"))

    async def _deliver_via_bot(self, o, kind, need, admin=False):
        """ارسال با موجودی ستاره‌ی خود ربات (گیفت/پریمیوم)."""
        lid, stop = await self._pre_send(o, kind, "bot", admin)
        if stop:
            await self._pre_stop(o["id"], stop)
            return
        try:
            async with self._send_lock:
                if kind == "premium":
                    await self.bot.gift_premium_subscription(user_id=o["target_id"], month_count=o["qty"], star_count=need)
                else:
                    await self.bot.send_gift(user_id=o["target_id"], gift_id=o["ref"])
            res, info = "ok", ""
        except (TelegramBadRequest, TelegramForbiddenError, TelegramNotFound) as e:
            res, info = "fail", f"{type(e).__name__}: {str(e)[:160]}"      # تلگرام صریحاً رد کرد
        except Exception as e:  # noqa: BLE001  شبکه/تایم‌اوت: ممکن است ارسال شده باشد
            log.exception("bot send error")
            res, info = "unknown", f"{type(e).__name__}: {str(e)[:160]}"
        await self._settle(o, kind, res, info, "", lid)
        if res == "ok":
            await self._star_alert()

    async def recover_stuck(self, minutes=10):
        """سفارش‌های مانده در «در حال تحویل» (ریستارت/قطع شدن). اگر ارسالی شروع شده بود = نامشخص و فقط ادمین تصمیم می‌گیرد."""
        try:
            rows = await self.db.stuck_delivering(int(time.time()) - minutes * 60)
        except Exception:  # noqa: BLE001
            log.exception("recover_stuck query")
            return 0
        for o in rows:
            last = await self.db.dl_last(o["id"])
            if last and last["status"] == "ok":
                await self.finish_order(o["id"], "recovered after restart (log ok)")
                continue
            if last and last["status"] in ("sending", "unknown"):
                await self.db.dl_finish(last["id"], "unknown", "interrupted while sending")
                await self._hold(o["id"], "ارسال حین ریستارت/قطع شدن نیمه‌کاره ماند", unknown=True)
            else:
                await self._hold(o["id"], "تحویل قبل از شروع ارسال قطع شد")
        return len(rows)

    async def fulfil(self, oid, force_auto=False, admin=False):
        if not await self.db.transition(oid, ["paid", "failed", "manual_pending"], "delivering"):
            return
        o = await self.db.get_order(oid)
        uid = o["user_id"]
        s = await self.settings()
        try:
            if o["kind"] == "vpn":
                await self.vpn.fulfil(o)
                return
            if o["kind"] == "stars":
                if provider.provider_enabled(s, "stars"):
                    await self._deliver_via_provider(o, "stars", admin)
                    return
                # ارسال استارز به کاربران دیگر از طریق Bot API ممکن نیست؛ تحویل دستی یا API سرویس‌دهنده
                await self._to_manual(oid, "تحویل دستی استارز لازم است", "⭐ سفارش استارز برای تحویل دستی:")
                return
            if o["kind"] == "premium":
                if provider.provider_enabled(s, "premium"):
                    await self._deliver_via_provider(o, "premium", admin)
                    return
                if s.get("deliver_premium_mode") == "manual":
                    await self._to_manual(oid, "تحویل دستی پریمیوم", "👑 سفارش پریمیوم برای تحویل دستی:")
                    return

            if o["kind"] == "gift" and not force_auto and s.get("deliver_gift_mode") == "manual":
                await self._to_manual(oid, "تحویل دستی گیفت", "🎁 سفارش گیفت برای ارسال دستی (یا «ارسال خودکار با ستاره ربات»):")
                return

            need = PREMIUM_STARS[o["qty"]] if o["kind"] == "premium" else o["qty"]
            bal = await self.star_balance()
            if bal is not None and bal < need:
                await self._to_manual(oid, f"موجودی ستاره ربات کافی نیست ({bal} < {need})",
                                      f"⚠️ موجودی ستاره ربات کافی نیست ({bal} از {need}).\nاز پنل مدیریت ← «موجودی ستاره ربات» شارژ کنید؛ سفارش‌های صف خودکار تلاش مجدد می‌شوند.")
                return

            await self._deliver_via_bot(o, o["kind"], need, admin)
            return
        except Exception as e:
            log.exception("fulfil failed for order %s", oid)
            last = await self.db.dl_last(oid)
            if last and last["status"] in ("sending", "ok"):          # خطا حین/بعد از ارسال: هرگز «ناموفق» نکن
                if last["status"] == "sending":
                    await self.db.dl_finish(last["id"], "unknown", f"{type(e).__name__}: {str(e)[:120]}")
                    await self._hold(oid, f"خطای غیرمنتظره حین ارسال: {type(e).__name__}", unknown=True)
                else:
                    await self.finish_order(oid, "sent OK (post-send error)")
                return
            await self.db.transition(oid, ["delivering"], "failed", str(e)[:300])
            o = await self.db.get_order(oid)
            await self.say(uid, "⚠️ در تحویل سفارش #{oid} مشکلی پیش آمد. پشتیبانی بررسی می‌کند و نتیجه اعلام می‌شود.", oid=oid)
            await self.notify_admins(await notify_cards.alert_card(self, "❌ خطا در تحویل خودکار", o, reason=str(o.get("note") or e)[:300],
                                                                   hint="وضعیت سرویس‌دهنده/موجودی را بررسی و از صف سفارش‌ها دوباره تلاش کنید."),
                                     self.order_admin_kb(o), perm="orders", topic="alerts")

    async def finish_order(self, oid, note=None) -> bool:
        if not await self.db.transition(oid, ["delivering", "manual_pending", "failed", "paid"], "done", note):
            return False
        o = await self.db.get_order(oid)
        tr = await self.tr_for(o["user_id"])
        lang = await self.user_lang(o["user_id"])
        p = await self.db.get_product(o["product_id"]) if o.get("product_id") else None
        title = self.product_title(p, lang) if p and p["title"] == o["title"] else o["title"]
        await self.safe_send(o["user_id"], tr("✅ سفارش #{oid} ({title}) با موفقیت تحویل داده شد.", oid=oid, title=esc(title)) + " "
                             + esc(self.text("success_text", lang)))
        await self._referral_commission(o)
        text, topic = await notify_cards.sale_card(self, await self.db.get_order(oid) or o, "done")
        await self.group.post(topic, text)
        return True

    async def _star_alert(self):
        s = await self.settings()
        th = int(D(s.get("star_alert_threshold"), 0))
        if th <= 0 or time.time() - self._star_alert_ts < 3600:
            return
        bal = await self.star_balance()
        if bal is not None and bal < th:
            self._star_alert_ts = time.time()
            await self.notify_admins(notify_cards.card("⚠️ موجودی ستاره‌ی ربات کم است", [("⭐", "موجودی فعلی", f"<b>{bal}</b>"), ("🚨", "آستانه‌ی هشدار", str(th)),
                                                           ("🔧", "اقدام", "ستاره‌ی ربات را شارژ کنید تا تحویل خودکار متوقف نشود"), ("🕒", "زمان", notify_cards.when())],
                                                          tags=notify_cards.hashtags("هشدار", "موجودی_ستاره")), perm="stars", topic="alerts")

    async def _check_provider_balance(self, force=False):
        s = await self.settings()
        if not s.get("prov_balance_url"):
            return
        if not force and time.time() - self._prov_bal_ts < 300:
            return
        self._prov_bal_ts = time.time()
        self.provider_balance = await provider.get_balance(self)
        low = D(s.get("prov_balance_low"), 0)
        if self.provider_balance is not None and low > 0 and self.provider_balance < low and self.warn_once("prov_low", 3):
            await self.notify_admins(notify_cards.card("⚠️ موجودی حساب سرویس‌دهنده‌ی تحویل کم است", [("💳", "موجودی فعلی", f"<b>{provider.fmt_balance(self.provider_balance)}</b>"),
                                                           ("🚨", "آستانه‌ی هشدار", str(low)), ("🕒", "زمان", notify_cards.when())],
                                                          tags=notify_cards.hashtags("هشدار", "موجودی_تأمین_کننده")), perm="pricing", topic="alerts")

    async def retry_queue(self, include_failed=False) -> int:
        """تلاش مجدد سفارش‌های صف. به‌صورت پیش‌فرض فقط سفارش‌های منتظر موجودی ستاره ربات؛
        با include_failed سفارش‌های خطادار هم (به‌جز «نتیجه نامشخص» سرویس‌دهنده که باید دستی بررسی شوند)."""
        n = 0
        s = await self.settings()
        for o in await self.db.queue_orders(50):
            note = o.get("note") or ""
            if note.startswith(("UNKNOWN:", "HOLD:")):      # نامشخص/نگه‌داشته‌شده با محافظ: فقط تصمیم دستی ادمین
                continue
            last = await self.db.dl_last(o["id"])
            if last and (last["status"] in ("unknown", "sending", "ok") or time.time() - (last["finished"] or last["started"]) < 60):
                continue                                    # ارسال قبلی نامشخص/موفق، یا کمتر از ۱ دقیقه از شکست قبلی
            if o["kind"] == "stars" and not provider.provider_enabled(s, "stars"):
                continue
            if o["kind"] == "premium" and provider.provider_enabled(s, "premium") and not include_failed:
                continue
            if o["status"] == "failed" and not include_failed:
                continue
            if o["status"] == "manual_pending" and not include_failed and "موجودی ستاره" not in note:
                continue
            await self.fulfil(o["id"])
            n += 1
        return n

    async def admin_order_action(self, act, oid, actor="admin") -> str:
        o = await self.db.get_order(oid)
        if not o:
            return NW_("سفارش پیدا نشد.")
        await self.db.log(actor, f"order_{act}", f"#{oid}")
        if act in ("retry", "retryf"):
            if o["kind"] == "stars" and not provider.provider_enabled(await self.settings(), "stars"):
                return NW_("سفارش استارز دستی است (API تحویل فعال نیست).")
            if o["status"] not in ("manual_pending", "failed", "paid"):
                return NW_("وضعیت سفارش اجازه‌ی تلاش مجدد نمی‌دهد.")
            last = await self.db.dl_last(oid)
            risky = (o.get("note") or "").startswith("UNKNOWN:") or bool(last and last["status"] in ("unknown", "sending", "ok"))
            if risky and act == "retry":
                return NW_("⚠️ نتیجه‌ی ارسال قبلی نامشخص/موفق بوده؛ ممکن است دوباره‌ارسال شود. ابتدا در سرویس‌دهنده بررسی کنید و فقط اگر مطمئنید ارسال نشده «تلاش مجدد (مطمئنم)» را بزنید.")
            if risky and act == "retryf":
                if last and last["status"] == "ok":
                    return NW_("ارسال این سفارش قبلاً موفق ثبت شده؛ «تحویل شد» را بزنید.")
                await self.db.dl_void(oid)
                await self.audit(actor, f"⚠️ تلاش مجدد اجباری سفارش <b>#{oid}</b> بعد از نتیجه‌ی نامشخص (ادمین تأیید کرد ارسال نشده)")
            await self.fulfil(oid, admin=True)
            return NW_("تلاش مجدد انجام شد.")
        if act == "auto":
            if o["kind"] not in ("gift", "premium"):
                return NW_("ارسال خودکار با ستاره ربات فقط برای گیفت و پریمیوم است.")
            if o["status"] not in ("manual_pending", "failed", "paid"):
                return NW_("وضعیت سفارش اجازه‌ی ارسال نمی‌دهد.")
            if (o.get("note") or "").startswith("UNKNOWN:"):
                return NW_("نتیجه‌ی ارسال قبلی نامشخص است؛ ابتدا بررسی و سپس «تلاش مجدد (مطمئنم)».")
            await self.fulfil(oid, force_auto=True, admin=True)
            o2 = await self.db.get_order(oid)
            return NW_("✅ با ستاره ربات ارسال شد.") if o2 and o2["status"] == "done" else NW_("ارسال انجام نشد؛ موجودی ستاره ربات یا خطا را بررسی کنید.")
        if act == "done":
            return NW_("ثبت شد.") if await self.finish_order(oid, "تحویل دستی") else NW_("وضعیت سفارش اجازه‌ی این کار را نمی‌دهد.")
        if act == "refund":
            if await self.db.transition(oid, ["manual_pending", "failed", "paid"], "refunded", "بازگشت وجه توسط ادمین"):
                await self.db.add_balance(o["user_id"], o["amount"], f"refund: order {oid}", ref_key=f"refund:{oid}")
                await self.say(o["user_id"], "↩️ مبلغ سفارش #{oid} ({amount} تومان) به کیف پول شما برگشت.", oid=oid, amount=fmt(o["amount"]))
                return NW_("مبلغ به کیف پول کاربر برگشت.")
            return NW_("وضعیت سفارش اجازه بازگشت وجه نمی‌دهد.")
        return NW_("عملیات نامعتبر.")

    @staticmethod
    def reject_text(reason: str) -> str:
        return REJECT_REASONS.get(reason, reason)

    async def admin_payment_action(self, act, pid, actor="admin", reason: str = "") -> str:
        """reason (فقط برای رد): کلید یکی از REJECT_REASONS یا متن آزاد؛ برای کاربر ارسال می‌شود."""
        p = await self.db.get_payment(pid)
        if not p:
            return NW_("پرداخت پیدا نشد.")
        await self.db.log(actor, f"payment_{act}", f"P{pid}")
        what = f"{fmt(p['amount'])} تومان — {METHOD_FA.get(p['method'], p['method'])} — کاربر <code>{p['user_id']}</code>"
        if act == "ok":
            if await self.confirm_payment(pid, ref=f"admin:{pid}"):
                await self.audit(actor, f"✅ رسید/پرداخت <b>P{pid}</b> را <b>تأیید</b> کرد\n{what}")
                return NW_("✅ تأیید و پردازش شد.")
            return NW_("این پرداخت قبلاً بررسی شده است.")
        reason = (reason or "").strip()
        if await self.db.reject_payment(pid, REJECT_REASONS.get(reason, reason)):
            tr = await self.tr_for(p["user_id"])
            why = tr(REJECT_REASONS[reason]) if reason in REJECT_REASONS else reason[:300]
            if why:
                await self.say(p["user_id"], "❌ پرداخت شما (کد P{pid}) تأیید نشد.\n📝 دلیل: {why}\nدر صورت اشتباه با پشتیبانی تماس بگیرید.", pid=pid, why=esc(why))
            else:
                await self.say(p["user_id"], "❌ پرداخت شما (کد P{pid}) تأیید نشد. در صورت اشتباه با پشتیبانی تماس بگیرید.", pid=pid)
            await self.audit(actor, f"❌ رسید/پرداخت <b>P{pid}</b> را <b>رد</b> کرد\n{what}" + (f"\n📝 دلیل: {esc(why)}" if why else ""))
            return NW_("❌ رد شد.")
        return NW_("این پرداخت قبلاً بررسی شده است.")

    # ---------- عملیات مدیریتی روی کاربر (مشترک بین ربات و وب) ----------
    async def admin_adjust_balance(self, uid, op, amount, reason, actor):
        """op: add | sub | set. خروجی: (ok, پیام فارسی)"""
        u = await self.db.get_user(uid)
        if not u:
            return False, NW_("کاربر پیدا نشد.")
        why = f"admin:{actor}" + (f" {reason}" if reason else "")
        if op == "add":
            await self.db.add_balance(uid, amount, why)
            if reason:
                await self.say(uid, "➕ مبلغ <b>{amount}</b> تومان توسط مدیریت به کیف پول شما اضافه شد.\n📝 دلیل: {r}", amount=fmt(amount), r=esc(reason))
            else:
                await self.say(uid, "➕ مبلغ <b>{amount}</b> تومان توسط مدیریت به کیف پول شما اضافه شد.", amount=fmt(amount))
        elif op == "sub":
            if not await self.db.deduct_balance(uid, amount, why):
                return False, NW_("موجودی کاربر کافی نیست.")
            if reason:
                await self.say(uid, "➖ مبلغ <b>{amount}</b> تومان توسط مدیریت از کیف پول شما کسر شد.\n📝 دلیل: {r}", amount=fmt(amount), r=esc(reason))
            else:
                await self.say(uid, "➖ مبلغ <b>{amount}</b> تومان توسط مدیریت از کیف پول شما کسر شد.", amount=fmt(amount))
        elif op == "set":
            delta = await self.db.set_balance_exact(uid, amount, why)
            if delta:
                if reason:
                    await self.say(uid, "👛 موجودی کیف پول شما توسط مدیریت به <b>{amount}</b> تومان تغییر کرد.\n📝 دلیل: {r}", amount=fmt(amount), r=esc(reason))
                else:
                    await self.say(uid, "👛 موجودی کیف پول شما توسط مدیریت به <b>{amount}</b> تومان تغییر کرد.", amount=fmt(amount))
        else:
            return False, NW_("عملیات نامعتبر.")
        await self.db.log(actor, "balance", f"{uid} {op} {amount} {reason}"[:200])
        nm = {"add": "➕ افزایش", "sub": "➖ کاهش", "set": "🟰 تنظیم"}.get(op, op)
        await self.audit(actor, f"{nm} موجودی کاربر <code>{uid}</code> ({esc(u.get('first_name') or '')}): <b>{fmt(amount)}</b> تومان"
                         + (f"\n📝 دلیل: {esc(reason)}" if reason else ""))
        return True, NW_("موجودی بروزرسانی شد.")

    async def admin_set_ban(self, uid, banned: bool, reason, actor):
        u = await self.db.get_user(uid)
        if not u:
            return False, NW_("کاربر پیدا نشد.")
        if banned and self.is_admin(uid):
            return False, NW_("ادمین را نمی‌توان مسدود کرد.")
        await self.db.set_banned(uid, banned, reason)
        await self.db.log(actor, "ban" if banned else "unban", f"{uid} {reason}"[:200])
        await self.audit(actor, ("⛔ کاربر مسدود شد" if banned else "✅ مسدودی کاربر برداشته شد") + f": <code>{uid}</code>" + (f"\n📝 {esc(reason)}" if reason else ""))
        if banned:
            await self.say(uid, "⛔ حساب شما مسدود شد.") if not reason else \
                await self.say(uid, "⛔ حساب شما مسدود شد.\nدلیل: {r}", r=esc(reason))
        else:
            await self.say(uid, "✅ مسدودی حساب شما برداشته شد.")
        return True, NW_("انجام شد.")

    async def admin_set_personal_discount(self, uid, pct, actor):
        if not await self.db.get_user(uid):
            return False, NW_("کاربر پیدا نشد.")
        await self.db.set_personal_discount(uid, pct)
        await self.db.log(actor, "personal_discount", f"{uid}={pct}")
        if pct:
            await self.say(uid, "🎁 یک تخفیف اختصاصی <b>{p}٪</b> برای همه‌ی خریدهای شما فعال شد.", p=pct)
        return True, NW_("ذخیره شد.")

    async def _say_code(self, uid, code, percent, fixed):
        """اعلام کد تخفیف اختصاصی به کاربر (به زبان خودش)."""
        if percent:
            await self.say(uid, "🏷 یک کد تخفیف اختصاصی برای شما فعال شد:\n<code>{code}</code>\nمقدار: {v}٪\nهنگام پرداخت «کد تخفیف دارم» را بزنید.",
                           code=code, v=percent)
        else:
            await self.say(uid, "🏷 یک کد تخفیف اختصاصی برای شما فعال شد:\n<code>{code}</code>\nمقدار: {v} تومان\nهنگام پرداخت «کد تخفیف دارم» را بزنید.",
                           code=code, v=fmt(fixed))

    async def admin_grant_code(self, uid, code, actor):
        d = await self.db.get_discount(code)
        if not d:
            return False, NW_("این کد تخفیف وجود ندارد.")
        if not await self.db.get_user(uid):
            return False, NW_("کاربر پیدا نشد.")
        await self.db.add_discount_user(d["code"], uid)
        await self.db.log(actor, "discount_grant", f"{d['code']} -> {uid}")
        await self._say_code(uid, d["code"], d["percent"], d["fixed"])
        return True, NW_("کد برای کاربر فعال شد.")

    async def admin_personal_code(self, uid, percent, fixed, hours, actor, max_discount=0):
        """ساخت کد یک‌بارمصرف اختصاصی برای یک کاربر و اعلام آن به او."""
        if not await self.db.get_user(uid):
            return False, NW_("کاربر پیدا نشد."), ""
        code = None
        for _ in range(8):
            c = "U" + secrets.token_hex(3).upper()
            exp = int(time.time() + hours * 3600) if hours else 0
            if await self.db.create_discount(c, percent, fixed, 1, exp, per_user=1, max_discount=max_discount, users=[uid],
                                             note=f"personal {uid}"):
                code = c
                break
        if not code:
            return False, NW_("ساخت کد ناموفق بود."), ""
        await self.db.log(actor, "discount_personal", f"{code} -> {uid}")
        await self._say_code(uid, code, percent, fixed)
        return True, NW_("کد ساخته و برای کاربر ارسال شد."), code

    async def audience_ids(self, aud: str) -> list[int]:
        """مخاطبان پیام همگانی: all | یکی از فیلترهای کاربران | l-<کد زبان>. کاربران مسدود هرگز شامل نمی‌شوند."""
        if aud.startswith("l-"):
            code = aud[2:]
            if code == self.default_lang():
                rows = await self.db.all("SELECT id FROM users WHERE banned=0 AND (lang IS NULL OR lang='' OR lang=?)", (code,))
            else:
                rows = await self.db.all("SELECT id FROM users WHERE banned=0 AND lang=?", (code,))
            return [r["id"] for r in rows]
        if aud == "all":
            return await self.db.all_user_ids()
        if aud.startswith("v-"):
            ids = await self._vpn_audience(aud[2:])
            banned = {r["id"] for r in await self.db.all("SELECT id FROM users WHERE banned=1")}
            return [i for i in ids if i not in banned]
        ids = await self.db.user_ids_where("", aud)
        banned = {r["id"] for r in await self.db.all("SELECT id FROM users WHERE banned=1")}
        return [i for i in ids if i not in banned]

    async def _vpn_audience(self, kind: str) -> list[int]:
        """مخاطبان VPN: active | soon | low | expired | agents | none | p<شناسه‌ی پنل>"""
        now = int(time.time())
        live = "s.status NOT IN ('deleted','pending_manual')"
        if kind == "active":
            q, a = f"SELECT DISTINCT s.user_id i FROM vpn_services s WHERE s.status='active' AND (s.expires_at=0 OR s.expires_at>?)", (now,)
        elif kind == "soon":
            days = int(float(self.s.get("vpn_remind_days", "3") or 3)) or 3
            q, a = "SELECT DISTINCT s.user_id i FROM vpn_services s WHERE s.status='active' AND s.expires_at>? AND s.expires_at<=?", (now, now + days * 86400)
        elif kind == "low":
            q, a = "SELECT DISTINCT s.user_id i FROM vpn_services s WHERE s.status='active' AND s.total_bytes>0 AND (s.total_bytes-s.used_bytes)*100<=10*s.total_bytes", ()
        elif kind == "expired":
            q, a = (f"SELECT DISTINCT s.user_id i FROM vpn_services s WHERE {live} AND (s.status='expired' OR (s.expires_at>0 AND s.expires_at<=?)) "
                    "AND s.user_id NOT IN (SELECT user_id FROM vpn_services WHERE status='active' AND (expires_at=0 OR expires_at>?))"), (now, now)
        elif kind == "agents":
            q, a = "SELECT DISTINCT user_id i FROM vpn_agents WHERE status!='deleted'", ()
        elif kind == "none":
            q, a = "SELECT id i FROM users WHERE id NOT IN (SELECT user_id FROM vpn_services WHERE status!='deleted')", ()
        elif kind.startswith("p") and kind[1:].isdigit():
            q, a = f"SELECT DISTINCT s.user_id i FROM vpn_services s WHERE {live} AND s.panel_id=?", (int(kind[1:]),)
        else:
            return []
        return [r["i"] for r in await self.db.all(q, a)]

    # ---------- پیام همگانی ----------
    async def start_broadcast(self, sender, ids=None, lang=None) -> bool:
        """sender: تابع async که chat_id می‌گیرد و پیام را می‌فرستد. فقط یک ارسال همزمان مجاز است.
        ids: فهرست مقصدها (پیش‌فرض همه‌ی کاربران غیرمسدود)؛ lang: فقط کاربران یک زبان."""
        if self.broadcast_state["running"]:
            return False
        ids = ids if ids is not None else await self.db.all_user_ids(lang)
        self.broadcast_state = {"running": True, "total": len(ids), "sent": 0, "failed": 0}
        self.spawn(self._broadcast(ids, sender))
        return True

    async def _broadcast(self, ids, sender):
        st = self.broadcast_state
        for cid in ids:
            for attempt in range(2):
                try:
                    await sender(cid)
                    st["sent"] += 1
                    break
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after + 1)
                except TelegramForbiddenError:
                    st["failed"] += 1
                    break
                except Exception:
                    st["failed"] += 1
                    break
            await asyncio.sleep(0.05)
        st["running"] = False
        await self.notify_admins(f"📢 ارسال همگانی پایان یافت.\nموفق: {st['sent']} | ناموفق: {st['failed']} | کل: {st['total']}", perm="broadcast")

    # ---------- ورود به پنل وب از داخل ربات ----------
    def make_login_link(self, uid):
        now = time.time()
        self.login_tokens = {t: v for t, v in self.login_tokens.items() if v[1] > now}
        token = secrets.token_urlsafe(24)
        self.login_tokens[token] = (uid, now + 300)
        base = self.cfg.public_url
        return f"{base}/auth?token={token}" if base else None

    def make_login_otp(self, uid) -> str:
        """رمز یک‌بارمصرف ورود به پنل وب (نام کاربری = آیدی عددی ادمین)؛ هر بار ساخت، رمز قبلی باطل می‌شود. ۱۰ دقیقه اعتبار."""
        now = time.time()
        self.login_otps = {u: v for u, v in getattr(self, "login_otps", {}).items() if v[1] > now}
        pw = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(10))
        self.login_otps[int(uid)] = (pw, now + 600)
        return pw

    def consume_login_otp(self, user: str, pw: str):
        """اگر (آیدی عددی، رمز) درست و منقضی‌نشده باشد، رمز مصرف می‌شود و uid برمی‌گردد."""
        otps = getattr(self, "login_otps", {})
        if not str(user).isdigit():
            return None
        v = otps.get(int(user))
        if v and v[1] > time.time() and hmac.compare_digest(v[0].encode(), str(pw).encode()) and self.is_admin(int(user)):
            otps.pop(int(user), None)
            return int(user)
        return None

    def consume_login_token(self, token):
        v = self.login_tokens.pop(token, None)
        if v and v[1] > time.time() and self.is_admin(v[0]):
            return v[0]
        return None

    # ---------- زرین‌پال ----------
    async def _zarinpal_request(self, amount_toman, desc, pid):
        try:
            async with self.http.post(
                "https://payment.zarinpal.com/pg/v4/payment/request.json",
                json={"merchant_id": self.gw("zarinpal_merchant"), "amount": amount_toman * 10,
                      "callback_url": f"{self.cfg.public_url}/zarinpal/callback?pid={pid}", "description": desc},
                headers={"accept": "application/json"},
            ) as r:
                j = await r.json()
            data = j.get("data") or {}
            return data.get("authority") if data.get("code") == 100 else None
        except Exception as e:
            log.warning("zarinpal request failed: %s", e)
            return None

    async def zarinpal_verify(self, amount_toman, authority) -> bool:
        try:
            async with self.http.post(
                "https://payment.zarinpal.com/pg/v4/payment/verify.json",
                json={"merchant_id": self.gw("zarinpal_merchant"), "amount": amount_toman * 10, "authority": authority},
                headers={"accept": "application/json"},
            ) as r:
                j = await r.json()
            return (j.get("data") or {}).get("code") in (100, 101)
        except Exception as e:
            log.warning("zarinpal verify failed: %s", e)
            return False

    async def zarinpal_callback(self, request: web.Request) -> web.Response:
        try:
            pid = int(request.query.get("pid", "0"))
        except ValueError:
            pid = 0
        authority = request.query.get("Authority", "")
        ok = False
        p = await self.db.get_payment(pid) if pid else None
        if p and p["method"] == "zarinpal" and p["ref"] == authority and p["status"] == "pending" \
                and request.query.get("Status") == "OK":
            if await self.zarinpal_verify(p["amount"], authority):
                ok = await self.confirm_payment(pid)
        tr = await self.tr_for(p["user_id"]) if p else self.tr_lang(self.default_lang())
        lg = next((l for l in self.langs if l["code"] == tr.lang), None)
        rtl = bool(lg and lg["rtl"])
        msg = tr("پرداخت با موفقیت انجام شد ✅") if ok else tr("پرداخت ناموفق بود یا لغو شد ❌")
        link = f"https://t.me/{self.bot_username}"
        page = (f"<html dir='{'rtl' if rtl else 'ltr'}'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'></head>"
                f"<body style='font-family:sans-serif;text-align:center;padding:40px'><h2>{msg}</h2>"
                f"<p><a href='{esc(link)}'>{esc(tr('بازگشت به ربات'))}</a></p></body></html>")
        return web.Response(text=page, content_type="text/html")

    # ---------- پایش پرداخت‌های کریپتو ----------
    async def check_crypto(self):
        await self._check_ton()
        await self._check_usdt()

    async def _check_ton(self):
        if not self.gw("ton_wallet"):
            return
        pend = await self.db.pending_payments("ton")
        if not pend:
            return
        try:
            key = self.gw("toncenter_key")
            headers = {"X-API-Key": key} if key else {}
            async with self.http.get("https://toncenter.com/api/v2/getTransactions",
                                     params={"address": self.gw("ton_wallet"), "limit": 50}, headers=headers) as r:
                j = await r.json()
            for tx in j.get("result", []):
                msg = tx.get("in_msg") or {}
                comment = (msg.get("message") or "").strip()
                value = int(msg.get("value") or 0)
                txhash = (tx.get("transaction_id") or {}).get("hash")
                ts = int(tx.get("utime") or 0)
                if not txhash or value <= 0 or not msg.get("source"):
                    continue
                hit = None
                for p in pend:                       # ۱) با Comment (مبلغ حداقل ۹۹٪)
                    if comment == f"P{p['id']}" and ts >= p["created_at"] - 60 and value >= int(p["crypto_amount"] * 1e9 * 0.99):
                        hit = p
                        break
                if hit is None:                      # ۲) بدون Comment: فقط مبلغ یکتای دقیق
                    for p in pend:
                        if ts >= p["created_at"] - 60 and abs(value - p["crypto_amount"] * 1e9) <= 3000:
                            hit = p
                            break
                if hit is not None:
                    await self.confirm_payment(hit["id"], ref=txhash)
                    pend = [p for p in pend if p["id"] != hit["id"]]
        except Exception as e:
            log.warning("ton check failed: %s", e)

    async def _check_usdt(self):
        if not self.gw("usdt_wallet"):
            return
        pend = await self.db.pending_payments("usdt")
        if not pend:
            return
        try:
            key = self.gw("trongrid_key")
            headers = {"TRON-PRO-API-KEY": key} if key else {}
            async with self.http.get(
                f"https://api.trongrid.io/v1/accounts/{self.gw('usdt_wallet')}/transactions/trc20",
                params={"only_to": "true", "limit": 50, "contract_address": USDT_TRC20_CONTRACT}, headers=headers) as r:
                j = await r.json()
            for t in j.get("data", []):
                value = int(t["value"]) / (10 ** int(t["token_info"]["decimals"]))
                ts = t.get("block_timestamp", 0) / 1000
                for p in pend:
                    if abs(p["crypto_amount"] - value) < 0.0004 and ts >= p["created_at"] - 60:
                        await self.confirm_payment(p["id"], ref=t["transaction_id"])
        except Exception as e:
            log.warning("usdt check failed: %s", e)

    async def expire_old(self):
        s = await self.settings()
        minutes = max(int(D(s.get("pay_timeout_min"), 30)), 5)
        now = int(time.time())
        await self.db.expire_payments(now - minutes * 60)
        await self.db.expire_orders(now - 86400)

    async def _recover_tick(self):
        await self.recover_stuck(minutes=10)

    async def background_loop(self):
        while True:
            for step in (self.check_crypto, self.expire_old, self.pricing.tick, self.release_rewards, self._check_provider_balance, self.group.tick, self.vpn.tick, self._recover_tick):
                try:
                    await step()
                except Exception:
                    log.exception("background step %s failed", getattr(step, "__name__", step))
            await asyncio.sleep(30)
