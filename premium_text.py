"""ایموجی پریمیوم داخل متن پیام‌ها (بدون وابستگی به aiogram، قابل تست مستقل).

تلگرام ایموجی پریمیوم را در پیام‌های HTML با تگ <tg-emoji emoji-id="ID">😀</tg-emoji> نشان می‌دهد.
وقتی ادمین متنی با ایموجی پریمیوم برای ربات می‌فرستد، تلگرام آن را به‌صورت entity می‌فرستد؛ این ماژول
entityها را به همین تگ‌ها تبدیل می‌کند. متن معمولی (حتی اگر خودِ ادمین <b> تایپ کرده باشد) دست‌نخورده می‌ماند.
"""
import re
from collections import defaultdict
from html import escape

_SIMPLE = {
    "bold": ("<b>", "</b>"), "italic": ("<i>", "</i>"), "underline": ("<u>", "</u>"),
    "strikethrough": ("<s>", "</s>"), "spoiler": ("<tg-spoiler>", "</tg-spoiler>"),
    "code": ("<code>", "</code>"), "pre": ("<pre>", "</pre>"),
    "blockquote": ("<blockquote>", "</blockquote>"),
    "expandable_blockquote": ("<blockquote expandable>", "</blockquote>"),
}

TGE_RE = re.compile(r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>", re.S)
TGE_TAG_RE = re.compile(r"</?tg-emoji\b[^>]*>")
PH_RE = re.compile(r"\{\w+\}")
_TAG = re.compile(r"<(/?)([A-Za-z][\w-]*)([^<>]*)>")
_ALLOWED = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a", "code", "pre",
            "tg-spoiler", "tg-emoji", "blockquote", "span"}


def has_premium(text: str) -> bool:
    return "<tg-emoji" in (text or "")


def strip_tg_emoji(text: str) -> str:
    """تگ‌های ایموجی پریمیوم را برمی‌دارد و فقط ایموجی معمولی داخلشان را نگه می‌دارد
    (برای جاهایی که HTML ندارند: متن دکمه، هشدار callback و ...)."""
    if not text or "<tg-emoji" not in text:
        return text
    return TGE_RE.sub(lambda m: m.group(1), text)


def _u16(s: str) -> bytes:
    return s.encode("utf-16-le")


def _sub(u: bytes, a: int, b: int) -> str:
    return u[a * 2:b * 2].decode("utf-16-le")


def to_html(text: str, entities) -> str:
    """متن پیام + entityها ← HTML تلگرام. فقط متنِ داخل entityها تگ می‌گیرد؛ بقیه‌ی متن همان‌طور که تایپ شده می‌ماند.
    offset/length تلگرام بر حسب UTF-16 است."""
    text = text or ""
    u = _u16(text)
    n = len(u) // 2
    ents = []
    for e in entities or []:
        t = getattr(e, "type", "")
        a = int(getattr(e, "offset", 0))
        b = a + int(getattr(e, "length", 0))
        if not (0 <= a < b <= n):
            continue
        if t == "custom_emoji" and getattr(e, "custom_emoji_id", None):
            eid = str(e.custom_emoji_id)
            if not eid.isdigit():
                continue
            ents.append((a, b, f'<tg-emoji emoji-id="{eid}">', "</tg-emoji>"))
        elif t == "text_link" and getattr(e, "url", None):
            ents.append((a, b, f'<a href="{escape(str(e.url), quote=True)}">', "</a>"))
        elif t in _SIMPLE:
            ents.append((a, b, *_SIMPLE[t]))
    if not ents:
        return text
    order = sorted(range(len(ents)), key=lambda i: (ents[i][0], -ents[i][1], i))
    opens, closes = defaultdict(list), defaultdict(list)
    for i in order:
        opens[ents[i][0]].append(i)
    for i in reversed(order):
        closes[ents[i][1]].append(i)
    points = sorted({0, n} | {x[0] for x in ents} | {x[1] for x in ents})
    out = []
    for k, p in enumerate(points):
        out += [ents[i][3] for i in closes[p]]
        out += [ents[i][2] for i in opens[p]]
        if k + 1 < len(points):
            out.append(_sub(u, p, points[k + 1]))
    return "".join(out)


def check_html(text: str) -> str:
    """'' اگر HTML برای تلگرام معتبر است؛ وگرنه پیام خطا (تگ بسته‌نشده/ناشناخته، علامت < تنها)."""
    if re.search(r"<(?!/?[A-Za-z])", text):
        return "علامت < بدون تگ معتبر در متن هست."
    stack = []
    for m in _TAG.finditer(text):
        close, name = m.group(1) == "/", m.group(2).lower()
        if name not in _ALLOWED:
            return f"تگ ناشناخته: {name}"
        if close:
            if not stack or stack[-1] != name:
                return f"تگ </{name}> بسته نشده یا جایش درست نیست."
            stack.pop()
        else:
            stack.append(name)
    if stack:
        return f"تگ <{stack[-1]}> بسته نشده است."
    if re.search(r"<(?![^<>]*>)", text):
        return "تگ ناقص در متن هست."
    return ""


def safe_html(s: str) -> str:
    """متن ادمین برای پیام HTML: اگر تگ‌هایش معتبر است همان (ایموجی پریمیوم کار می‌کند)، وگرنه escape."""
    s = s or ""
    return s if not check_html(s) else escape(s)


def placeholders_missing(src: str, text: str) -> set:
    return set(PH_RE.findall(src)) - set(PH_RE.findall(text))


def looks_like_label(src: str) -> bool:
    """متن کوتاهِ تک‌خطی و بدون تگ HTML معمولاً متن دکمه/برچسب/هشدار است، نه پیام HTML؛ ایموجی پریمیوم آنجا خراب نشان داده می‌شود."""
    s = (src or "").strip()
    return "\n" not in s and "<" not in s and len(s) <= 40


_NORM_DROP = re.compile(r"[\s\u200c\u200d\u200e\u200f\u0640\u064b-\u065f]+")


def norm(s: str) -> str:
    """نرمال‌سازی برای جستجو: بدون فاصله/نیم‌فاصله/اعراب/تگ HTML، ی و ک عربی ← فارسی، حروف کوچک.
    «زیر مجموعه» با «زیرمجموعه‌گیری» و «زبان ها» با «زبان‌ها» یکی می‌شود."""
    s = re.sub(r"<[^>]*>", "", str(s or ""))
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ۀ", "ه").replace("ة", "ه")
    return _NORM_DROP.sub("", s).lower()


# ---------- بخش و نوع هر متن ربات (locales/_sections.json؛ ساخته‌ی tools/extract_sections.py)
import json as _json
import os as _os

_SEC = None


def _sections(path=None):
    global _SEC
    if _SEC is None or path:
        here = _os.path.dirname(_os.path.abspath(__file__))
        _SEC = {}
        for p in ([path] if path else [_os.path.join(here, "locales", "_sections.json"), _os.path.join(here, "_sections.json")]):
            try:                                 # مسیر دوم: آپلود تخت‌شده (بدون پوشه‌ی locales)
                with open(p, encoding="utf-8") as f:
                    _SEC = _json.load(f)
                break
            except (OSError, ValueError):
                continue
        if not _SEC and not path:               # پوشه‌ی locales نیست: نسخه‌ی داخل کد (text_index.py)
            try:
                from text_index import SECTIONS
                _SEC = SECTIONS
            except ImportError:
                pass
    return _SEC


def kind_of(src: str) -> str:
    """msg: متن پیام (ایموجی پریمیوم کار می‌کند) | btn: متن دکمه | alert: هشدار کوچک callback.
    اگر متن در نقشه نبود، حدس ساده (looks_like_label) به‌کار می‌رود."""
    d = _sections().get(src)
    if d:
        return d[1]
    return "btn" if looks_like_label(src) else "msg"


def section_of(src: str) -> str:
    d = _sections().get(src)
    return d[0] if d and not d[0].endswith(":<module>") else ""      # ثابت‌های ماژول بخش واقعی ندارند


def line_of(src: str) -> int:
    d = _sections().get(src)
    return d[2] if d and len(d) > 2 else 0


def bare(s: str) -> str:
    """فقط حرف و عدد (بدون ایموجی/فاصله/تگ) برای تطبیق متن دکمه با عنوان صفحه‌اش."""
    return re.sub(r"[\W_]+", "", norm(s))


def split_title(text: str, entities):
    """عنوان دکمه (نام پلن) که ادمین با ایموجی پریمیوم فرستاده: اولین ایموجی پریمیوم از متن برداشته می‌شود
    و شناسه‌اش برگردانده می‌شود تا آیکون دکمه شود (تلگرام داخل متن دکمه ایموجی پریمیوم نمی‌پذیرد، فقط آیکون جلوی آن).
    (متن بدون آن ایموجی، شناسه یا '')"""
    text = text or ""
    ents = sorted((e for e in entities or [] if getattr(e, "type", "") == "custom_emoji" and str(getattr(e, "custom_emoji_id", "")).isdigit()),
                  key=lambda e: e.offset)
    if not ents:
        return text.strip(), ""
    e = ents[0]
    u = _u16(text)
    a, b = int(e.offset), int(e.offset) + int(e.length)
    clean = _sub(u, 0, a) + _sub(u, b, len(u) // 2)
    return re.sub(r"[ \t]{2,}", " ", clean).strip(), str(e.custom_emoji_id)


def plain_note(s: str) -> str:
    """یادداشت ادمین برای مینی‌اپ (متن ساده، بدون HTML): ایموجی پریمیوم ← ایموجی معمولی، بقیه‌ی تگ‌ها حذف."""
    return re.sub(r"<[^>]*>", "", strip_tg_emoji(s or ""))
