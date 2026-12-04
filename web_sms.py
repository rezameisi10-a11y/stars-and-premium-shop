"""تأیید خودکار پرداخت با پیامک بانک: وب‌هوک عمومی (/sms/hook) و صفحه‌ی مدیریت (/sms)."""
import base64
import json

from aiohttp import web

from i18n import _
from service import Shop
from ui import esc as e
from webkit import T, actor, badge, fdate, get, layout, pform, post, redirect, tbl
from sms_pay import STATUS_FA
from vpn_qr import plain_qr

KIND = {"matched": "ok", "unmatched": "warn", "ambiguous": "warn", "capped": "err", "ignored": ""}


async def _fields(request) -> dict:
    """فیلدها از JSON یا فرم یا کوئری؛ نام‌های رایج هر اپ فورواردر پذیرفته می‌شود."""
    d = {}
    d.update(request.query)
    ctype = (request.content_type or "").lower()
    try:
        if "json" in ctype:
            j = await request.json()
            if isinstance(j, dict):
                d.update({str(k): v for k, v in j.items()})
        else:
            d.update({k: v for k, v in (await request.post()).items() if isinstance(v, str)})
    except Exception:  # noqa: BLE001
        pass

    def pick(*names):
        for n in names:
            v = d.get(n)
            if v not in (None, ""):
                return str(v)
        return ""
    auth = request.headers.get("Authorization", "")
    secret = pick("secret", "key", "token") or request.headers.get("X-Secret", "") or (auth[7:] if auth.lower().startswith("bearer ") else "")
    return {"secret": secret, "sms": pick("sms", "body", "message", "text", "content", "sms_body"),
            "sender": pick("sender", "from", "address", "number", "sms_sender"),
            "ts": pick("timestamp", "time", "date", "sms_timestamp"), "checksum": pick("checksum", "sms_checksum")}


async def hook(request: web.Request):
    shop: Shop = request.app["shop"]
    f = await _fields(request)
    if not await shop.sms.check_secret(f["secret"]):
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    try:
        res = await shop.sms.process(f["sender"], f["sms"], f["ts"], f["checksum"])
    except Exception as ex:  # noqa: BLE001  ← خطای داخلی نباید پیامک را بی‌صدا گم کند؛ اپ دوباره می‌فرستد
        import logging
        logging.getLogger("sms_pay").exception("sms hook failed: %s", ex)
        return web.json_response({"ok": False, "error": "internal"}, status=500)
    return web.json_response(res)


def _qr_img(data: str) -> str:
    png = plain_qr(data)
    if not png:
        return ""
    return f"<img alt='QR' src='data:image/png;base64,{base64.b64encode(png).decode()}' style='max-width:260px;background:#fff;padding:8px;border-radius:12px'>"


@get("/sms", "receipts")
async def sms_page(request):
    shop: Shop = request.app["shop"]
    s = await shop.settings()
    on = s.get("sms_on") == "1"
    url = shop.sms.hook_url()
    secret = await shop.sms.secret()
    cfg = await shop.sms.app_config() if url else ""
    status = badge(_("فعال"), "ok") if on else badge(_("غیرفعال"), "warn")
    cnt = await shop.db.sms_counts()
    toggle = pform(request, "/sms/toggle", f"<button class='b {'err' if on else 'pri'}'>{T('خاموش کردن') if on else T('روشن کردن')}</button>")
    if url:
        link = (f"<h3>{T('آدرس دریافت پیامک')}</h3><p><code>{e(url)}</code></p>"
                f"<h3>{T('تنظیم اپ گوشی')}</h3><p class='hint'>{T('اپ فورواردر پیامک را روی گوشی‌ای که پیامک بانک به آن می‌آید نصب کنید. با اسکن QR یا کپی کردن متن زیر و «Import Remote from Clipboard» تنظیمات خودکار وارد می‌شود.')}</p>"
                f"<div>{_qr_img(cfg)}</div><pre class='pv'>{e(cfg)}</pre>"
                f"<p class='hint'>{T('کلید مخفی')}: <code>{e(secret)}</code> — {T('آن را به کسی نگویید؛ هرکس آن را داشته باشد می‌تواند پیامک جعلی بفرستد.')}</p>"
                + pform(request, "/sms/regen", f"<button class='b sm err'>♻️ {T('ساخت کلید جدید')}</button>", confirm=_("کلید عوض می‌شود و باید تنظیم اپ گوشی را دوباره وارد کنید. ادامه؟")))
    else:
        link = f"<div class='flash err'>{T('PUBLIC_URL در فایل .env تنظیم نشده؛ بدون آدرس عمومی HTTPS گوشی نمی‌تواند پیامک بفرستد.')}</div>"
    rows = []
    for r in await shop.db.sms_list(None, 50):
        rows.append([fdate(r["created_at"]), e(r["sender"]), f"<small>{e(r['body'][:160])}</small>",
                     f"{r['amount']:,}" if r["amount"] else "—", badge(T(STATUS_FA.get(r["status"], r["status"])), KIND.get(r["status"], "")),
                     (f"P{r['payment_id']}" if r["payment_id"] else "") + (f" <small>{e(r['note'])}</small>" if r["note"] else "")])
    table = tbl([_("زمان"), _("فرستنده"), _("متن"), _("مبلغ (تومان)"), _("وضعیت"), _("پرداخت/توضیح")], rows, _("هنوز پیامکی نرسیده است."))
    clr = pform(request, "/sms/clear", f"<button class='b sm err'>🗑 {T('حذف همه پیامک‌ها')}</button>", confirm=_("همه‌ی پیامک‌های ذخیره‌شده حذف شوند؟"))
    summary = " · ".join(f"{T(STATUS_FA.get(k, k))}: {v}" for k, v in cnt.items()) or "—"
    body = (f"<div class='card'><h2>📱 {T('تأیید خودکار پیامکی')} {status}</h2>"
            f"<p class='hint'>{T('وقتی مشتری کارت‌به‌کارت می‌زند و مبلغ دقیق را واریز می‌کند، پیامک بانک به این‌جا می‌رسد و اگر دقیقاً یک پرداخت منتظر با همان مبلغ باشد، خودکار تأیید می‌شود. اگر چند پرداخت هم‌مبلغ باشد یا پیامک نخواند، تأیید نمی‌شود و به ادمین اطلاع داده می‌شود.')}</p>"
            f"{toggle} <a class='b sm' href='/settings?g=sms'>⚙️ {T('تنظیمات')}</a>{link}</div>"
            f"<div class='card'><h2>{T('پیامک‌های دریافتی')}</h2><p class='hint'>{summary}</p>{table}{clr}</div>")
    return await layout(request, _("تأیید خودکار پیامکی"), body, "/sms")


@post("/sms/toggle", "receipts")
async def sms_toggle(request):
    shop: Shop = request.app["shop"]
    cur = (await shop.settings()).get("sms_on") == "1"
    await shop.sms.secret()
    await shop.set_setting("sms_on", "0" if cur else "1", actor(request))
    raise redirect("/sms", ok=_("روشن شد.") if not cur else _("خاموش شد."))


@post("/sms/regen", "receipts")
async def sms_regen(request):
    shop: Shop = request.app["shop"]
    await shop.sms.new_secret(actor(request))
    raise redirect("/sms", ok=_("کلید جدید ساخته شد؛ اپ گوشی را دوباره تنظیم کنید."))


@post("/sms/clear", "receipts")
async def sms_clear(request):
    shop: Shop = request.app["shop"]
    n = await shop.db.sms_clear()
    await shop.db.log(actor(request), "sms_clear", str(n))
    raise redirect("/sms", ok=_("پیامک‌ها حذف شد."))
