"""تأیید خودکار پیامکی.  اجرا: (timeout 120 python3 tests/test_sms_pay.py > /tmp/t.txt 2>&1; true); tail /tmp/t.txt"""
import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aiohttp.test_utils import TestClient, TestServer
from test_vpn import make
from test_all import new_user, cbq, feed, ok as _ok
import handlers_admin
import sms_pay
import web as webmod


def ok(c, n):
    assert c, "FAIL: " + n
    _ok(n)


def unit():
    p = sms_pay.parse("واریز 5,000,000+ مانده: 5,000,000 ریال 1404/09/12 10:30")
    ok(p["kind"] == "deposit" and p["amounts"] == [(5000000, None)] or p["amounts"][0][0] == 5000000, "پارس واریز، مانده نادیده")
    ok(all(v != 12 for v, _ in p["amounts"]), "تاریخ عدد مبلغ نیست")
    p = sms_pay.parse("برداشت: 1,200,000- موجودی: 3,000,000")
    ok(p["kind"] == "withdraw", "برداشت")
    p = sms_pay.parse("۲۵۰۰۰۰۰ ریال به حساب شما نشست")
    ok(p["kind"] == "deposit" and sms_pay.toman_candidates(p["amounts"]) == {250000}, "ارقام فارسی + ریال→تومان")
    p = sms_pay.parse("واریز 100,000 تومان")
    ok(sms_pay.toman_candidates(p["amounts"]) == {100000}, "تومان صریح")
    ok(sms_pay.parse("رمز پویا 123456")["kind"] == "unknown", "رمز پویا واریز نیست")
    ok(sms_pay.senders_allowed("", "x") and sms_pay.senders_allowed("+989121234567, Saman", "09121234567") and sms_pay.senders_allowed("Saman", "SAMAN")
       and not sms_pay.senders_allowed("Saman", "Melli"), "فرستنده مجاز")
    ok(sms_pay.parse("کارت 6037997012345678 واریز 500,000+")["amounts"] == [(500000, None)], "شماره کارت نادیده")


async def run(tmp):
    unit()
    db, bot, sess, shop, dp = await make(tmp)
    await new_user(db, 31); await new_user(db, 32)
    sms = shop.sms
    r = await sms.process("Saman", "واریز 1,000,000+", "1")
    ok(r["status"] == "disabled", "خاموش: پردازش نمی‌شود")
    await shop.set_setting("sms_on", "1")
    p1 = await db.create_payment(31, None, "card", 100000)
    r = await sms.process("Saman", "واریز 1,000,000+ مانده 9,999,999", "100", "c1")
    ok(r["status"] == "matched" and r["payment"] == p1, "مبلغ ریالی با پرداخت ۱۰۰هزار تومان مچ و تأیید شد")
    ok((await db.get_payment(p1))["status"] == "confirmed", "پرداخت confirmed")
    ok((await db.get_user(31))["balance"] == 100000, "کیف پول شارژ شد")
    r = await sms.process("Saman", "واریز 1,000,000+ مانده 9,999,999", "100", "c1")
    ok(r["status"] == "duplicate", "ارسال تکراری اپ: یک‌بار")
    r = await sms.process("Saman", "واریز 1,000,000+", "101")
    ok(r["status"] == "unmatched", "پرداخت منتظر نیست: مچ نشد")
    ok((await db.get_user(31))["balance"] == 100000, "موجودی دوباره اضافه نشد")
    a = await db.create_payment(31, None, "card", 200000); b = await db.create_payment(32, None, "card", 200000)
    r = await sms.process("Saman", "واریز 2,000,000+", "102")
    ok(r["status"] == "ambiguous" and (await db.get_payment(a))["status"] == "pending", "دو پرداخت هم‌مبلغ: تأیید نمی‌شود")
    await db.update_payment(b, status="expired")
    r = await sms.process("Saman", "واریز 2,000,000+", "103")
    ok(r["status"] == "matched", "بعد از حذف یکی، مچ شد")
    c = await db.create_payment(32, None, "card", 300000)
    r = await sms.process("Saman", "برداشت 3,000,000-", "104")
    ok(r["status"] == "ignored" and (await db.get_payment(c))["status"] == "pending", "برداشت نادیده")
    await shop.set_setting("sms_senders", "Saman")
    r = await sms.process("Evil", "واریز 3,000,000+", "105")
    ok(r["status"] == "ignored" and (await db.get_payment(c))["status"] == "pending", "فرستنده غیرمجاز")
    await shop.set_setting("sms_max", "250000")
    r = await sms.process("Saman", "واریز 3,000,000+", "106")
    ok(r["status"] == "capped" and (await db.get_payment(c))["status"] == "pending", "بالاتر از سقف: دستی")
    await shop.set_setting("sms_max", "0")
    old = await db.create_payment(32, None, "card", 400000)
    await db.run("UPDATE payments SET created_at=created_at-86400 WHERE id=?", (old,))
    r = await sms.process("Saman", "واریز 4,000,000+", "107")
    ok(r["status"] == "unmatched", "پرداخت خیلی قدیمی مچ نمی‌شود")
    cnt = await db.sms_counts()
    ok(cnt.get("matched") == 2, "شمارنده matched")

    # پیامک‌های واقعی سه بانک (ي/ك عربی، تاریخ/ساعت، بدون واحد)
    from sms_pay import parse, toman_candidates
    real = [("بانک سپه\nواريز:103,094,247ريال\nحساب:\nمانده:113,094,247\n9/11-12:08\n بستن سپرده", "deposit", set()),
            ("بانک کشاورزی \nواريز2,000,000\nمانده3,808,551\n050901-12:05\nکارت\nbki.ir", "deposit", {200000}),
            ("بانك ملي ايران\nانتقال:1,000,000+\nحساب:\nمانده:1,607,057\n0910-20:48", "deposit", {100000}),
            ("واریز 502,340 ریال مانده 5,000,000 1405/09/11 12:08", "deposit", {50234})]
    for body, kind, want in real:
        i = parse(body)
        ok(i["kind"] == kind and toman_candidates(i["amounts"], "rial") == want, "پیامک واقعی: " + body.split("\n")[0][:20] + str(want))
    # وب‌هوک
    app = webmod.create_web_app(shop)
    cl = TestClient(TestServer(app)); await cl.start_server()
    sec = await sms.secret()
    d = await db.create_payment(31, None, "card", 500000)
    r = await cl.post("/sms/hook", data={"sms": "واریز 5,000,000+", "sender": "Saman", "timestamp": "200", "secret": "wrong"})
    ok(r.status == 403, "کلید غلط ۴۰۳")
    r = await cl.post("/sms/hook", data={"sms": "واریز 5,000,000+", "sender": "Saman", "timestamp": "200"})
    ok(r.status == 403, "بدون کلید ۴۰۳")
    r = await cl.post("/sms/hook", data={"sms": "واریز 5,000,000+", "sender": "Saman", "timestamp": "200", "checksum": "x", "secret": sec})
    j = await r.json()
    ok(r.status == 200 and j["status"] == "matched" and (await db.get_payment(d))["status"] == "confirmed", "وب‌هوک فرم: تأیید")
    e2 = await db.create_payment(31, None, "card", 600000)
    r = await cl.post("/sms/hook", json={"body": "واریز 6,000,000+", "from": "Saman", "time": "201"}, headers={"X-Secret": sec})
    ok((await r.json())["status"] == "matched", "وب‌هوک JSON + هدر")
    r = await cl.get("/sms/hook")
    ok(r.status in (405, 404), "GET پذیرفته نمی‌شود")
    r = await cl.get("/sms", allow_redirects=False)
    ok(r.status in (302, 303), "صفحه‌ی مدیریت بدون ورود محافظت‌شده")
    cfg = await sms.app_config()
    import json
    cj = json.loads(cfg)
    ok(cj["method"] == "POST" and any(x["key"] == "secret" and x["value"] == sec for x in cj["formDataParameters"]), "JSON اپ شامل کلید")
    await cl.close()
    await shop.set_setting("card_number", "6037997000000000"); await shop.set_setting("sms_on", "1")
    # منوی ربات
    try:
        dp.include_router(handlers_admin.router)
    except RuntimeError:
        pass
    object.__setattr__(shop.cfg, "public_url", "https://bot.example.com")
    k = len(sess.calls)
    await feed(dp, bot, callback_query=cbq(1, "adm:sms"))
    ok(any("تأیید خودکار پیامکی" in (getattr(m, "text", "") or "") for n, m in sess.calls[k:]), "منوی ربات باز شد")
    k = len(sess.calls)
    await feed(dp, bot, callback_query=cbq(1, "adm:sms:qr"))
    ok(any(n == "SendPhoto" for n, m in sess.calls[k:]) and any("bot.example.com/sms/hook" in (getattr(m, "text", "") or "") for n, m in sess.calls[k:]), "لینک و QR فرستاده شد")
    await feed(dp, bot, callback_query=cbq(1, "adm:sms:un"))
    await feed(dp, bot, callback_query=cbq(1, "adm:sms:clr2"))
    ok(sum((await db.sms_counts()).values()) == 0, "حذف همه پیامک‌ها")
    old = sec
    await feed(dp, bot, callback_query=cbq(1, "adm:sms:rk"))
    ok((await sms.secret()) != old, "کلید جدید ساخته شد")
    newsec = await sms.secret()
    ok(any(newsec in (getattr(m, "text", "") or "") for n, m in sess.calls[-4:]), "تنظیم جدید با کلید جدید فرستاده می‌شود")
    ok(await sms.check_secret(await sms.secret()) and not await sms.check_secret(old), "کلید قدیمی رد، جدید قبول")
    # متن پرداخت کارت
    pid, text, _ = await shop.create_payment("card", 31, 100000)
    ok("دقیقاً" in text, "متن کارت‌به‌کارت با پیامک روشن: مبلغ دقیق")
    # ---- مبلغ یکتا
    amts = []
    for u in range(40, 46):
        await new_user(db, u)
        pid, text, kb = await shop.create_payment("card", u, 50000)
        p = await db.get_payment(pid)
        amts.append(p["pay_amount"])
        ok(p["amount"] == 50000 and 50001 <= p["pay_amount"] <= 50999, "مبلغ یکتا در بازه: " + str(p["pay_amount"]))
        ok(f"<code>{p['pay_amount']}</code>" in text and f"\n<code>{p['pay_amount']}</code>" not in text and kb and any(b.copy_text and b.copy_text.text == str(p["pay_amount"]) for r in kb.inline_keyboard for b in r), "مبلغ قابل کپی")
    ok(len(set(amts)) == len(amts), "مبلغ‌ها یکتا")
    # پیامک با مبلغ یکتا فقط همان پرداخت را تأیید می‌کند
    tgt = await db.get_payment(pid)
    r = await sms.process("Saman", f"واریز {tgt['pay_amount'] * 10:,}+", "900")
    ok(r["status"] == "matched" and (await db.get_payment(pid))["status"] == "confirmed" and r["payment"] == pid, "پیامک مبلغ یکتا: همان پرداخت تأیید شد")
    others = [(await db.get_payment(i))["status"] for i in range(pid - 5, pid)]
    ok("confirmed" not in others, "بقیه‌ی پرداخت‌های ۵۰ هزاری دست‌نخورده")
    r = await sms.process("Saman", "واریز 500,000+", "901")
    ok(r["status"] == "unmatched", "مبلغ گرد با حالت یکتا مچ نمی‌شود")
    ok((await db.get_user(tgt["user_id"]))["balance"] == 50000, "اعتبار دقیقاً طبق مبلغ اصلی")
    await shop.set_setting("sms_unique", "0")
    pid, text, kb = await shop.create_payment("card", 31, 100000)
    ok((await db.get_payment(pid))["pay_amount"] == 0 and kb is None, "خاموش: مبلغ گرد")
    await shop.set_setting("sms_on", "0")
    pid, text, _ = await shop.create_payment("card", 31, 100000)
    ok("دقیقاً" not in text, "متن عادی با پیامک خاموش")
    await db.close() if hasattr(db, "close") else None


asyncio.run(run(tempfile.mkdtemp()))
os._exit(0)
