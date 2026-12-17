"""عناصر مشترک رابط کاربری: دکمه‌های رنگی تلگرام (Bot API 9.4+) و قالب‌بندی."""
import html
import json
import logging
import re

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from i18n import NW_
from premium_text import strip_tg_emoji

log = logging.getLogger("ui")

# مقادیر مجاز فیلد style در دکمه‌های inline تلگرام. خالی = رنگ پیش‌فرض (خاکستری)
VALID_STYLES = ("", "primary", "success", "danger")
STYLE_LABELS = {"": NW_("⚪ پیش‌فرض"), "primary": NW_("🔵 آبی"), "success": NW_("🟢 سبز"), "danger": NW_("🔴 قرمز")}
STYLE_DOTS = {"": "⚪", "primary": "🔵", "success": "🟢", "danger": "🔴"}

# نقش‌های دکمه‌های ثابت ربات که رنگشان از پنل قابل تنظیم است
ROLE_LABELS = {
    "product": NW_("دکمه‌های لیست محصولات"),
    "nav": NW_("دکمه‌های صفحه‌بندی (قبلی/بعدی)"),
    "back": NW_("دکمه‌های بازگشت"),
    "pay": NW_("دکمه‌های روش پرداخت"),
    "confirm": NW_("دکمه‌های تأیید (ادمین)"),
    "reject": NW_("دکمه‌های رد / لغو (ادمین)"),
    "action": NW_("دکمه‌های عملیاتی (شارژ، بررسی پرداخت، تلاش مجدد ...)"),
    "admin": NW_("دکمه‌های منوی پنل مدیریت"),
}
ROLE_DEFAULTS = {"product": "", "nav": "", "back": "", "pay": "primary", "confirm": "success",
                 "reject": "danger", "action": "success", "admin": ""}

STYLES = dict(ROLE_DEFAULTS)
OVR: dict[str, dict] = {}    # شخصی‌سازی تک‌تک دکمه‌ها: {کلید: {"s": style|"d", "e": emoji_id, "t": text}}
EMOJIS = {r: "" for r in ROLE_DEFAULTS}   # شناسه‌ی ایموجی پریمیوم (custom emoji) هر گروه دکمه
PREMIUM_ON = True


_STATIC_SEG = re.compile(r"^[a-z_]+$")


def bkey(data: str) -> str:
    """کلید پایدار یک دکمه از callback_data: بخش‌های ثابت (حروف کوچک/زیرخط) تا اولین بخش متغیر (عدد، کد، ...)."""
    keep = []
    for part in str(data or "").split(":"):
        if _STATIC_SEG.match(part):
            keep.append(part)
        else:
            break
        if len(keep) >= 4:
            break
    return ":".join(keep)


def ovr_lookup(key: str):
    """شخصی‌سازی دکمه: اول کلید دقیق، بعد پیشوندهای کوتاه‌تر (حداقل دو بخش) برای دکمه‌های پویا مثل adm:sg:<گروه>."""
    if not OVR or not key:
        return None
    if key in OVR:
        return OVR[key]
    parts = key.split(":")
    for n in range(len(parts) - 1, 1, -1):
        v = OVR.get(":".join(parts[:n]))
        if v:
            return v
    return None


def load_overrides(raw) -> dict:
    try:
        d = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
    except ValueError:
        return {}
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            if isinstance(v, dict):
                st = v.get("s") if v.get("s") in ("d", "primary", "success", "danger") else None
                em = str(v.get("e") or "")
                em = em if em.isdigit() else ""
                tx = str(v.get("t") or "")[:60]
                if st or em or tx:
                    out[str(k)] = {"s": st, "e": em, "t": tx}
    return out


def set_styles(settings: dict) -> None:
    """رنگ و ایموجی نقش‌ها را از تنظیمات (style_<role>, emoji_<role>) در حافظه بارگذاری می‌کند."""
    global PREMIUM_ON
    OVR.clear()
    OVR.update(load_overrides(settings.get("btn_ovr", "")))
    for role, default in ROLE_DEFAULTS.items():
        v = settings.get("style_" + role)
        STYLES[role] = v if v in VALID_STYLES else default
        e = (settings.get("emoji_" + role) or "").strip()
        EMOJIS[role] = e if e.isdigit() else ""
    PREMIUM_ON = settings.get("premium_emoji_enabled", "1") == "1"


_KEYDESC = re.compile(r"^\s*([A-Za-z0-9_.]+)\s=\s(.+)$", re.S)
RLM = "\u200f"
_HAS_FA = re.compile(r"[\u0600-\u06ff]")


def hint_items(text: str):
    """راهنمای «key = توضیح · key = توضیح» را به لیست (key|None, توضیح) می‌شکند؛ برای متن‌های دیگر None برمی‌گرداند."""
    parts = [x.strip() for x in str(text or "").split(" · ") if x.strip()]
    items = []
    for x in parts:
        m = _KEYDESC.match(x)
        items.append((m.group(1), m.group(2).strip()) if m else (None, x))
    if not any(k for k, _ in items):
        return None
    return items


def hint_tg(text: str) -> str:
    """راهنمای تنظیمات برای پیام تلگرام: هر گزینه در یک خط جدا، کلید لاتین داخل <code> و با RLM تا راست‌به‌چپ بماند
    (بدون آن، متنی که با حروف لاتین شروع شود در تلگرام چپ‌به‌راست چیده و درهم‌ریخته می‌شود)."""
    items = hint_items(text)
    if items is None:
        return rtl_fix(esc(text))
    return "\n".join(f"{RLM}▫️ " + (f"<code>{esc(k)}</code> {RLM}— {esc(d)}" if k else esc(d)) for k, d in items)


def hint_html(text: str) -> str:
    """همان تقسیم‌بندی برای پنل وب (HTML امن؛ text از قبل ترجمه شده)."""
    items = hint_items(text)
    if items is None:
        return esc(text)
    return "<br>".join("▫️ " + (f"<bdi dir='ltr'><code>{esc(k)}</code></bdi> — {esc(d)}" if k else esc(d)) for k, d in items)


def rtl_fix(text: str) -> str:
    """اگر اولین حرف متن (بیرون از تگ‌های HTML) لاتین باشد و متن فارسی هم دارد، RLM جلوی آن می‌گذارد تا جهت پیام راست‌به‌چپ بماند."""
    t = str(text or "")
    if not t or not _HAS_FA.search(t):
        return t
    bare = re.sub(r"<[^>]*>", "", t)
    first = next((c for c in bare if c.isalpha()), "")
    return RLM + t if first and first.isascii() and not t.startswith(RLM) else t


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def fmt(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return str(n)


def btn(text, data=None, url=None, role=None, style=None, emoji=None, webapp=None, ovr=True, okey=None):
    """ساخت دکمه inline. style/emoji صریح اولویت دارند؛ وگرنه از رنگ/ایموجی نقش (role) خوانده می‌شود.
    emoji = شناسه‌ی عددی ایموجی پریمیوم که قبل از متن دکمه نمایش داده می‌شود (icon_custom_emoji_id، Bot API 9.4)."""
    ov = ovr_lookup(okey or bkey(data)) if (OVR and data and ovr) else None    # okey: کلید شخصی‌سازیِ جدا وقتی چند دکمه‌ی با متن متفاوت callback مشترک دارند    # ovr=False: دکمه‌ی منوی اصلی؛ شخصی‌سازی‌اش فقط از کارت خودش است
    st = style if style is not None else (STYLES.get(role, "") if role else "")
    em = emoji if emoji is not None else (EMOJIS.get(role, "") if role else "")
    if ov:                      # شخصی‌سازی اختصاصی همین دکمه از همه‌ی موارد بالاتر است
        if ov["s"]:
            st = "" if ov["s"] == "d" else ov["s"]
        if ov["e"]:
            em = ov["e"]
        if ov["t"] and not url:
            text = ov["t"]
    text = strip_tg_emoji(text)     # متن دکمه HTML ندارد؛ ایموجی پریمیوم متن فقط با آیکون دکمه (icon_custom_emoji_id) نشان داده می‌شود
    if webapp and not url:
        url = None
    kw = {"style": st} if st in ("primary", "success", "danger") else {}
    if em and PREMIUM_ON and str(em).isdigit():
        kw["icon_custom_emoji_id"] = str(em)
    if webapp:
        return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=webapp), **kw)
    if url:
        return InlineKeyboardButton(text=text, url=url, **kw)
    return InlineKeyboardButton(text=text, callback_data=data, **kw)


def plan_btn_kw(p: dict, part: str) -> dict:
    """رنگ/ایموجی پریمیوم اختصاصی دکمه‌ی یک محصول؛ part = «s» (مشخصات) یا «p» (قیمت). خالی = همان رنگ/ایموجی نقش دکمه."""
    kw = {}
    st, em = (p.get(f"{part}_style") or ""), str(p.get(f"{part}_emoji") or "")
    if st in ("primary", "success", "danger"):
        kw["style"] = st
    if em.isdigit():
        kw["emoji"] = em
    return kw


def cat_btn_kw(c: dict) -> dict:
    """رنگ دکمه‌ی یک دسته‌بندی (primary/success/danger)؛ خالی = رنگ پیش‌فرض نقش."""
    st = c.get("style") or ""
    kw = {"style": st} if st in ("primary", "success", "danger") else {}
    if str(c.get("emoji") or "").isdigit():      # ایموجی پریمیوم دسته = آیکون جلوی دکمه
        kw["emoji"] = str(c["emoji"])
    return kw


def ikb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def strip_emoji(markup):
    """کپی از کیبورد بدون ایموجی‌های پریمیوم (برای حالتی که تلگرام آن‌ها را نپذیرد)."""
    if not isinstance(markup, InlineKeyboardMarkup):
        return markup
    rows = [[b.model_copy(update={"icon_custom_emoji_id": None}) for b in row] for row in markup.inline_keyboard]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def has_emoji(markup) -> bool:
    return isinstance(markup, InlineKeyboardMarkup) and any(getattr(b, "icon_custom_emoji_id", None) for r in markup.inline_keyboard for b in r)


async def emoji_fallback_middleware(make_request, bot, method):
    """اگر تلگرام ایموجی پریمیوم دکمه‌ها را نپذیرد (مالک ربات پریمیوم نیست)، ایموجی‌ها حذف و یک بار دوباره ارسال می‌شود
    و قابلیت تا اصلاح تنظیمات در حافظه خاموش می‌شود تا ربات از کار نیفتد."""
    global PREMIUM_ON
    try:
        return await make_request(bot, method)
    except TelegramBadRequest as e:
        mk = getattr(method, "reply_markup", None)
        if has_emoji(mk) and ("emoji" in str(e).lower() or "icon" in str(e).lower() or "BUTTON" in str(e)):
            log.warning("premium emoji rejected by Telegram, disabling: %s", e)
            PREMIUM_ON = False
            return await make_request(bot, method.model_copy(update={"reply_markup": strip_emoji(mk)}))
        raise
