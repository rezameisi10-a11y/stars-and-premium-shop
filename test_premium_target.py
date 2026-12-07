"""گیرنده‌ی پریمیوم: انتخاب‌گر باید یوزرنیم را بگیرد؛ با Marketapp بدون یوزرنیم سفارش ساخته نشود. اجرا: timeout 60 python tests/test_premium_target.py"""
import asyncio, os, sys, tempfile
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Chat, Message, User, UsersShared, SharedUser
import test_all as T
import handlers_user


def ok(c, n):
    assert c, "FAIL: " + n
    T.ok(n)


def shared(uid, to, username):
    su = SharedUser(user_id=to, username=username) if username else SharedUser(user_id=to)
    return Message(message_id=7, date=datetime.now(), chat=Chat(id=uid, type="private"),
                   from_user=User(id=uid, is_bot=False, first_name="T", username=f"u{uid}"),
                   users_shared=UsersShared(request_id=1, users=[su]))


async def run(tmp):
    db, bot, sess, shop = await T.build(tmp)
    dp = Dispatcher(storage=MemoryStorage(), shop=shop)
    g = T.GateMiddleware()
    dp.message.outer_middleware(g)
    dp.callback_query.outer_middleware(g)
    handlers_user.router._parent_router = None
    dp.include_router(handlers_user.router)
    await T.new_user(db, 50, "buyer", "buyer")
    prem = [p for p in await db.list_products("premium") if p["qty"] == 6][0]

    async def last_order():
        rows = await db.all("SELECT * FROM orders WHERE user_id=50 ORDER BY id DESC LIMIT 1")
        return rows[0] if rows else None

    async def start():
        await T.feed(dp, bot, callback_query=T.cbq(50, f"buy:{prem['id']}"))

    await shop.set_setting("deliver_premium_mode", "marketapp")
    await start()
    await T.feed(dp, bot, message=shared(50, 777, None))
    ok(await last_order() is None, "Marketapp: گیرنده بدون یوزرنیم ← سفارش ساخته نمی‌شود")
    await T.feed(dp, bot, message=T.msg(50, "@bob_x1"))
    o = await last_order()
    ok(o and o["target_username"] == "bob_x1", "یوزرنیم تایپ‌شده برای پریمیوم پذیرفته می‌شود")
    await start()
    await T.feed(dp, bot, message=shared(50, 778, "alice_9"))
    o = await last_order()
    ok(o["target_id"] == 778 and o["target_username"] == "alice_9", "انتخاب‌گر: یوزرنیم ذخیره می‌شود")
    n0 = o["id"]
    await start()
    await T.feed(dp, bot, message=T.msg(50, "🙋 برای خودم"))
    o = await last_order()
    ok(o["id"] > n0 and o["target_username"] == "u50", "برای خودم: یوزرنیم ثبت می‌شود")
    await shop.set_setting("deliver_premium_mode", "provider")
    n0 = o["id"]
    await start()
    await T.feed(dp, bot, message=shared(50, 779, None))
    o = await last_order()
    ok(o["id"] > n0 and o["target_id"] == 779, "غیر Marketapp: آیدی عددی کافی است")
    print("PREMIUM TARGET DONE")


async def main():
    try:
        with tempfile.TemporaryDirectory() as tmp:
            await run(tmp)
    except BaseException:
        import traceback; traceback.print_exc(); os._exit(1)
    os._exit(0)

asyncio.run(main())
