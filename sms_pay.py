"""تأیید خودکار پرداخت کارت‌به‌کارت از روی پیامک بانک.

جریان: یک اپ اندرویدی (فورواردر پیامک) روی گوشی‌ای که پیامک بانک می‌آید، هر پیامک را با POST به
«{PUBLIC_URL}/sms/hook» می‌فرستد (با کلید مخفی). این ماژول:
  ۱) متن پیامک را می‌خواند (واریز بودن + مبلغ)،
  ۲) مبلغ را با پرداخت‌های کارت‌به‌کارتِ منتظر (pending/waiting_admin) مقایسه می‌کند،
  ۳) فقط اگر **دقیقاً یک** پرداخت با آن مبلغ باشد، آن را تأیید می‌کند (shop.confirm_payment)؛
     صفر یا چندتا = تأیید نمی‌شود و به ادمین اطلاع داده می‌شود (هیچ‌چیز گم نمی‌شود).
هر پیامک فقط یک بار پردازش می‌شود (هش یکتا)، پس تکرار ارسال اپ ضرری ندارد.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
import time

log = logging.getLogger("sms_pay")

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٬٫،", "01234567890123456789,.,")
DEPOSIT_WORDS = ("واریز", "deposit", "نشست", "دریافت", "وصول", "اعتبار", "credit", "به حساب")
WITHDRAW_WORDS = ("برداشت", "خرید", "withdraw", "debit", "کسر", "پرداخت قبض", "انتقال از", "purchase")
BALANCE_WORDS = ("موجودی", "مانده", "باقی", "balance", "bal", "کارمزد", "fee")
_NUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{4,})(?![\d])")
STATUS_FA = {"matched": "✅ تأیید شد", "unmatched": "❔ مچ نشد", "ambiguous": "⚠️ چند پرداخت هم‌مبلغ",
             "capped": "🛑 بالاتر از سقف", "ignored": "⏭ نادیده"}


_FA = str.maketrans({"ي": "ی", "ك": "ک", "ى": "ی", "ۀ": "ه", "ة": "ه", "‌": " "})


def norm(text: str) -> str:
    """ارقام فارسی/عربی ← لاتین؛ «ي/ك» عربی ← «ی/ک» (پیامک بانک‌ها اغلب «واريز/ريال» با ي عربی می‌نویسد)."""
    return (text or "").translate(_DIGITS).translate(_FA)


def parse(body: str) -> dict:
    """خروجی: {'kind': 'deposit'|'withdraw'|'unknown', 'amounts': [(عدد, 'rial'|'toman'|None), ...]}.
    عددهای بعد از «موجودی/مانده»، شماره کارت و عددهای خیلی بلند حذف می‌شوند."""
    t = norm(body)
    low = t.lower()
    amounts, plus, minus, prio = [], False, False, []
    for m in _NUM.finditer(t):
        raw = m.group(1)
        if "," not in raw and len(raw) >= 11:                       # شماره کارت/حساب/تایم‌استمپ
            continue
        if "," not in raw and raw.startswith("0"):                  # 050901 / 0910 = تاریخ و ساعت، نه مبلغ
            continue
        nxt = t[m.end():m.end() + 6]
        if re.match(r"\s*[-/:]\s*\d{1,2}[:/]", nxt) or re.match(r"[/:]\d", nxt) or (m.start() > 0 and t[m.start() - 1] in "/:" and "," not in raw):
            continue                                                # بخشی از تاریخ/ساعت
        ctx = low[max(0, m.start() - 14):m.start()]
        if any(w in ctx for w in BALANCE_WORDS):
            continue
        before = t[m.start() - 1] if m.start() > 0 else ""
        after = t[m.end()] if m.end() < len(t) else ""
        after2 = t[m.end() + 1] if m.end() + 1 < len(t) else ""
        if before == "+" or after == "+":
            plus = True
        if (before == "-" and (m.start() < 2 or not t[m.start() - 2].isdigit())) or (after == "-" and not after2.isdigit()):
            minus = True
        tail = low[m.end():m.end() + 10]
        unit = "toman" if re.match(r"\s*(تومان|تومن|toman|irt)", tail) else "rial" if re.match(r"\s*(ریال|rial|irr|rls)", tail) else None
        amounts.append((int(raw.replace(",", "")), unit))
        pre = low[max(0, m.start() - 8):m.start()]
        if before == "+" or after == "+" or re.search(r"(" + "|".join(DEPOSIT_WORDS[:5]) + r")\s*[:：]?\s*$", pre):
            prio.append(amounts[-1])                                # عدد درست بعد از «واریز» یا با علامت +
    has_dep = plus or any(w in low for w in DEPOSIT_WORDS)
    has_wd = minus or any(w in low for w in WITHDRAW_WORDS)
    kind = "withdraw" if has_wd and not has_dep else "deposit" if has_dep and not has_wd else "unknown"
    return {"kind": kind, "amounts": prio or amounts}


def toman_candidates(amounts, default_unit="rial") -> set[int]:
    out = set()
    for v, unit in amounts:
        unit = unit or default_unit
        if unit == "rial":
            if v % 10 == 0:
                out.add(v // 10)
        else:
            out.add(v)
    return out


def norm_sender(s: str) -> str:
    s = norm(s).strip().lower().replace(" ", "")
    digits = re.sub(r"\D", "", s)
    if digits and len(digits) >= 10 and not re.search(r"[a-z]", s):
        return digits[-10:]                                         # +98912..., 0912..., 0098912... یکی حساب شوند
    return s


def senders_allowed(setting: str, sender: str) -> bool:
    allow = [norm_sender(x) for x in re.split(r"[,\n،;]+", setting or "") if x.strip()]
    return not allow or norm_sender(sender) in allow


class SmsPay:
    def __init__(self, shop):
        self.shop = shop
        self._lock = asyncio.Lock()

    # ---------- کلید و آدرس ----------
    async def secret(self) -> str:
        s = (await self.shop.settings()).get("sms_secret", "")
        if not s:
            s = secrets.token_hex(16)
            await self.shop.set_setting("sms_secret", s, "system")
        return s

    async def new_secret(self, actor="system") -> str:
        s = secrets.token_hex(16)
        await self.shop.set_setting("sms_secret", s, actor)
        return s

    def hook_url(self) -> str:
        base = self.shop.cfg.public_url
        return f"{base}/sms/hook" if base else ""

    async def app_config(self) -> str:
        """JSON برای «Import Remote from Clipboard» اپ فورواردر (همان قالب نمونه‌ی DDBOT)."""
        import json
        cfg = {"name": f"{(await self.shop.settings()).get('shop_name') or 'Shop'} SMS", "url": self.hook_url(), "method": "POST",
               "useFormData": True,
               "formDataParameters": [{"key": "sms", "value": "{sms_body}"}, {"key": "sender", "value": "{sms_sender}"},
                                      {"key": "timestamp", "value": "{sms_timestamp}"}, {"key": "checksum", "value": "{sms_checksum}"},
                                      {"key": "secret", "value": await self.secret()}]}
        return json.dumps(cfg, ensure_ascii=False, separators=(",", ":"))

    async def check_secret(self, given: str) -> bool:
        real = await self.secret()
        return bool(given) and hmac.compare_digest(str(given).encode(), real.encode())

    # ---------- پردازش یک پیامک ----------
    async def process(self, sender: str, body: str, ts: str = "", checksum: str = "") -> dict:
        shop, db = self.shop, self.shop.db
        s = await shop.settings()
        if s.get("sms_on") != "1":
            return {"ok": False, "status": "disabled"}
        sender, body = (sender or "")[:64], (body or "")[:1500]
        if not body.strip():
            return {"ok": False, "status": "empty"}
        h = hashlib.sha256(f"{norm_sender(sender)}|{ts}|{body}".encode()).hexdigest()
        async with self._lock:
            sid = await db.sms_add(h, sender, body, str(ts)[:40], checksum[:80])
            if sid is None:
                return {"ok": True, "status": "duplicate"}
            if not senders_allowed(s.get("sms_senders", ""), sender):
                await db.sms_set(sid, "ignored", note="فرستنده مجاز نیست")
                return {"ok": True, "status": "ignored"}
            info = parse(body)
            if info["kind"] == "withdraw":
                await db.sms_set(sid, "ignored", note="برداشت/خرید")
                return {"ok": True, "status": "ignored"}
            tomans = toman_candidates(info["amounts"], s.get("sms_unit") or "rial")
            amount = max(tomans) if tomans else 0
            if info["kind"] != "deposit" or not tomans:
                await db.sms_set(sid, "unmatched", amount=amount, note="واریز بودن/مبلغ مشخص نشد")      # بی‌سروصدا (مثلاً رمز پویا)
                return {"ok": True, "status": "unmatched"}
            window = max(int(float(s.get("sms_window_min") or 120)), 5) * 60
            cands = {}
            for a in tomans:
                for p in await db.sms_payment_candidates(a, int(time.time()) - window):
                    cands[p["id"]] = p
            if not cands:
                await db.sms_set(sid, "unmatched", amount=amount, note="پرداخت هم‌مبلغ منتظر نبود")
                await self._notify_unmatched(sid, sender, body, "پرداختی با این مبلغ منتظر نبود", s)
                return {"ok": True, "status": "unmatched"}
            if len(cands) > 1:
                ids = ", ".join(f"P{i}" for i in sorted(cands))
                await db.sms_set(sid, "ambiguous", amount=amount, note=ids)
                await shop.notify_admins(f"⚠️ <b>پیامک واریز با چند پرداخت هم‌مبلغ جور شد</b>\nمبلغ: {amount:,} تومان\n"
                                         f"پرداخت‌ها: {ids}\nخودکار تأیید نشد؛ رسید را دستی بررسی کنید.", perm="receipts", topic="receipts")
                return {"ok": True, "status": "ambiguous"}
            p = next(iter(cands.values()))
            cap = int(float(s.get("sms_max") or 0))
            if cap > 0 and p["amount"] > cap:
                await db.sms_set(sid, "capped", amount=p["amount"], payment_id=p["id"], note=f"سقف {cap:,}")
                await shop.notify_admins(f"🛑 پیامک واریز {p['amount']:,} تومان برای P{p['id']} آمد ولی بالاتر از سقف تأیید خودکار پیامکی "
                                         f"({cap:,}) است؛ دستی تأیید کنید.", perm="receipts", topic="receipts")
                return {"ok": True, "status": "capped"}
            if not await shop.confirm_payment(p["id"], ref=f"sms:{sid}"):
                await db.sms_set(sid, "unmatched", amount=p["amount"], payment_id=p["id"], note="پرداخت قبلاً بسته شده بود")
                return {"ok": True, "status": "unmatched"}
            await db.sms_set(sid, "matched", amount=p["amount"], payment_id=p["id"])
            await db.log("system", "sms_confirm", f"P{p['id']} sms#{sid}")
            await shop.notify_admins(f"📱 <b>پرداخت با پیامک بانک تأیید شد</b>\nکد: P{p['id']} | کاربر: <code>{p['user_id']}</code>\n"
                                     f"مبلغ: {p['amount']:,} تومان", perm="receipts", topic="receipts")
            return {"ok": True, "status": "matched", "payment": p["id"]}

    async def _notify_unmatched(self, sid, sender, body, why, s):
        if s.get("sms_notify_unmatched", "1") != "1":
            return
        from ui import esc
        await self.shop.notify_admins(f"❔ <b>پیامک واریز مچ نشد</b> — {why}\nفرستنده: <code>{esc(sender)}</code>\n<pre>{esc(body[:400])}</pre>",
                                      perm="receipts")
