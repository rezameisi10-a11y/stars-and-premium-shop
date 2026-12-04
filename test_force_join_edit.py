"""ویرایش کانال عضویت اجباری از ربات (متن دکمه، لینک دعوت، ایموجی). اجرا: timeout 60 python tests/test_force_join_edit.py"""
import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_vpn import make
from test_all import cbq, feed, msg, ok as _ok
import admin_settings


def ok(c, n):
    assert c, "FAIL: " + n
    _ok(n)


async def run(tmp):
    db, bot, sess, shop, dp = await make(tmp)
    admin_settings.router._parent_router = None
    dp.include_router(admin_settings.router)
    await db.upsert_user(1, "admin", "Admin")
    good, err = await shop.set_force_list([{"c": "@paneelvpn", "t": "", "s": "", "l": "", "e": ""}], "t")
    ok(good, "کانال اولیه")
    await feed(dp, bot, callback_query=cbq(1, "adm:fjc:0"))
    await feed(dp, bot, callback_query=cbq(1, "adm:fje:0:t"))
    await feed(dp, bot, message=msg(1, "کانال اطلاع رسانی"))
    ok(shop.force_list()[0]["t"] == "کانال اطلاع رسانی", "متن دکمه")
    await feed(dp, bot, callback_query=cbq(1, "adm:fje:0:l"))
    await feed(dp, bot, message=msg(1, "https://t.me/paneelvpn"))
    ok(shop.force_list()[0]["l"] == "https://t.me/paneelvpn", "لینک دعوت")
    await feed(dp, bot, callback_query=cbq(1, "adm:fje:0:e"))
    await feed(dp, bot, message=msg(1, "abc"))
    ok(shop.force_list()[0]["e"] == "", "ایموجی غیرعددی رد می‌شود")
    await feed(dp, bot, message=msg(1, "5368324170671202286"))
    ok(shop.force_list()[0]["e"] == "5368324170671202286", "ایموجی عددی")
    await feed(dp, bot, callback_query=cbq(1, "adm:fje:0:l"))
    await feed(dp, bot, message=msg(1, "-"))
    ok(shop.force_list()[0]["l"] == "", "خالی کردن با «-»")
    await feed(dp, bot, callback_query=cbq(1, "adm:fjs:0"))
    ok(shop.force_list()[0]["s"] == "primary", "رنگ")
    print("FJ EDIT DONE")


async def main():
    try:
        with tempfile.TemporaryDirectory() as tmp:
            await run(tmp)
    except BaseException:
        import traceback; traceback.print_exc(); os._exit(1)
    os._exit(0)

asyncio.run(main())
