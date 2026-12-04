"""تست دسته‌بندی پلن‌های VPN و نمایندگی (ربات، ادمین، مینی‌اپ، وب).
اجرا: timeout 120 python tests/test_vpn_cats.py"""
import asyncio, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_vpn import make, all_buttons, texts
from test_all import cbq, feed, new_user, msg, ok as _ok
import plancats


def ok(c, n):
    assert c, "FAIL: " + n
    _ok(n)


def codes(sess):
    return [c for _t, c in all_buttons(sess)]


async def run(tmp):
    db, bot, sess, shop, dp = await make(tmp)
    import admin_vpn_cats
    admin_vpn_cats.router._parent_router = None
    dp.include_router(admin_vpn_cats.router)
    await shop.set_setting("vpn_enabled", "1")
    await new_user(db, 5)
    await db.upsert_user(1, "admin", "Admin")
    pid = await db.add_vpn_panel(name="DE", type="manual", url="", username="", password="")
    pl = [await db.add_vpn_plan(title=f"P{i}", panel_id=pid, days=30, gb=10, price=1000 * (i + 1)) for i in range(6)]

    # ---- بدون دسته: رفتار قبلی
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn"))
    c = codes(sess)
    ok(all(f"vpn:p:{p}" in c for p in pl) and not any(x.startswith("vpn:ct:") for x in c), "بدون دسته: همه‌ی پلن‌ها مستقیم")

    # ---- DB
    a = await db.add_cat("vpn", "یک ماهه")
    b = await db.add_cat("vpn", "سه ماهه")
    ag = await db.add_cat("agent", "نمایندگی A")
    ok([x["id"] for x in await db.list_cats("vpn")] == [a, b] and len(await db.list_cats("agent")) == 1, "CRUD: لیست به تفکیک نوع")
    await db.move_cat(b, -1)
    ok([x["id"] for x in await db.list_cats("vpn")] == [b, a], "جابه‌جایی ترتیب")
    await db.move_cat(b, 1)
    for p in pl[:3]:
        await db.set_plan_cat("vpn", p, a)
    for p in pl[3:]:
        await db.set_plan_cat("vpn", p, b)
    ok((await db.cat_plan_counts("vpn")) == {a: 3, b: 3}, "شمارش پلن هر دسته")
    await db.update_cat(a, style="success")

    # ---- plancats خالص
    plans = await db.list_vpn_plans() if hasattr(db, "list_vpn_plans") else []
    cats = await db.list_cats("vpn", active_only=True)
    vis, other = plancats.split(cats, [{"id": 1, "cat_id": a}, {"id": 2, "cat_id": 0}, {"id": 3, "cat_id": 999}])
    ok([v["id"] for v in vis] == [a] and other == 2, "split: دسته‌ی خالی پنهان، پلن بی‌دسته/حذف‌شده «سایر»")

    # ---- ربات کاربر
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn"))
    c = codes(sess)
    ok(f"vpn:ct:{a}" in c and f"vpn:ct:{b}" in c and not any(f"vpn:p:{p}" in c for p in pl), "خرید VPN: فقط دو دسته")
    ok("vpn:ct:0" not in c, "بدون پلن بی‌دسته دکمه‌ی سایر نیست")
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, f"vpn:ct:{a}"))
    c = codes(sess)
    ok(all(f"vpn:p:{p}" in c for p in pl[:3]) and not any(f"vpn:p:{p}" in c for p in pl[3:]) and "vpn" in c, "دسته‌ی اول: فقط پلن‌های خودش + بازگشت")
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, f"vpn:ct:{b}"))
    c = codes(sess)
    ok(all(f"vpn:p:{p}" in c for p in pl[3:]) and not any(f"vpn:p:{p}" in c for p in pl[:3]), "دسته‌ی دوم")
    # پلن بی‌دسته
    extra = await db.add_vpn_plan(title="X", panel_id=pid, days=7, gb=1, price=500)
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn"))
    ok("vpn:ct:0" in codes(sess), "پلن بی‌دسته ← دکمه‌ی سایر")
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn:ct:0"))
    c = codes(sess)
    ok(f"vpn:p:{extra}" in c and f"vpn:p:{pl[0]}" not in c, "سایر: فقط بی‌دسته‌ها")
    # دسته‌ی غیرفعال
    await db.update_cat(b, active=0)
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn:ct:0"))
    c = codes(sess)
    ok(f"vpn:p:{pl[3]}" in c and f"vpn:p:{extra}" in c, "دسته‌ی غیرفعال: پلن‌هایش زیر سایر")
    await db.update_cat(b, active=1)

    # ---- نمایندگی
    ap = [await db.add_agent_plan(title=f"A{i}", panel_id=pid, days=30, traffic_gb=100, max_users=5, price=1000) for i in range(2)]
    await db.set_plan_cat("agent", ap[0], ag)
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, "vpn:agh"))
    c = codes(sess)
    ok(f"vpn:agct:{ag}" in c, "نمایندگی: دکمه‌ی دسته")
    sess.calls.clear()
    await feed(dp, bot, callback_query=cbq(5, f"vpn:agct:{ag}"))
    c = codes(sess)
    ok(any(str(ap[0]) in (x or "") for x in c) and not any((x or "").endswith(f":{ap[1]}") for x in c), "نمایندگی: فقط پلن‌های دسته")

    # ---- ادمین
    for d in ("adm:vc", "adm:vc:l:vpn", "adm:vc:l:agent", f"adm:vc:d:{a}", f"adm:vc:pl:{a}"):
        sess.calls.clear()
        await feed(dp, bot, callback_query=cbq(1, d))
        ok(bool(sess.calls), "ادمین " + d)
    await feed(dp, bot, callback_query=cbq(1, "adm:vc:new:vpn"))
    await feed(dp, bot, message=msg(1, "شش ماهه"))
    cats = await db.list_cats("vpn")
    ok(cats[-1]["title"] == "شش ماهه", "ادمین: ساخت دسته با FSM")
    cid = cats[-1]["id"]
    seq = []
    for _ in range(4):
        await feed(dp, bot, callback_query=cbq(1, f"adm:vc:cl:{cid}"))
        seq.append((await db.get_cat(cid))["style"])
    ok(seq == ["primary", "success", "danger", ""], f"چرخه‌ی رنگ {seq}")
    await feed(dp, bot, callback_query=cbq(1, f"adm:vc:pt:{cid}:{extra}"))
    ok((await db.cat_plan_counts("vpn")).get(cid) == 1, "ادمین: افزودن پلن به دسته")
    await feed(dp, bot, callback_query=cbq(1, f"adm:vc:pt:{cid}:{extra}"))
    ok((await db.cat_plan_counts("vpn")).get(cid, 0) == 0, "ادمین: برداشتن پلن از دسته (toggle)")
    await feed(dp, bot, callback_query=cbq(1, f"adm:vc:tg:{cid}"))
    ok((await db.get_cat(cid))["active"] == 0, "ادمین: غیرفعال")
    await feed(dp, bot, callback_query=cbq(1, f"adm:vc:pt:{a}:{extra}"))
    await feed(dp, bot, callback_query=cbq(1, f"adm:vc:dl2:{a}"))
    ok(await db.get_cat(a) is None, "حذف دسته")
    pls = {p["id"]: p for p in await db.list_vpn_plans()} if hasattr(db, "list_vpn_plans") else {}
    if pls:
        ok(all(pls[p]["cat_id"] == 0 for p in pl[:3] + [extra]), "پس از حذف، پلن‌ها بی‌دسته")
    a = await db.add_cat("vpn", "یک ماهه"); [await db.set_plan_cat("vpn", p, a) for p in pl[:3]]

    # ---- مینی‌اپ
    import miniapp as ma
    ctx = ma.Ctx(shop, {"id": 5, "first_name": "u"}, "fa")
    r = await ma.a_vpn_plans(ctx, {})
    ok(any(x["id"] == a for x in r["cats"]) and all("cat_id" in p for p in r["plans"]), "مینی‌اپ: cats و cat_id پلن")
    r = await ma.a_agent_plans(ctx, {})
    ok(any(x["id"] == ag for x in r["cats"]), "مینی‌اپ نمایندگی: cats")

    # ---- وب
    from aiohttp.test_utils import TestClient, TestServer
    from web import create_web_app
    async with TestClient(TestServer(create_web_app(shop))) as cl:
        r = await cl.post("/login", data={"u": "admin", "p": "pw123"}, allow_redirects=False)
        csrf = ""
        for pth in ("/vpn/plans", "/vpn/agent-plans"):
            r = await cl.get(pth); body = await r.text()
            csrf = body.split("name='_csrf' value='")[1].split("'")[0]
            ok(r.status == 200 and "/vpn/cats/add" in body, "وب کارت دسته‌ها " + pth)
        r = await cl.post("/vpn/cats/add", data={"_csrf": csrf, "kind": "vpn", "title": "وب", "style": "danger"}, allow_redirects=False)
        wc = [x for x in await db.list_cats("vpn") if x["title"] == "وب"]
        ok(r.status in (302, 303) and wc and wc[0]["style"] == "danger", "وب: افزودن دسته")
        w = wc[0]["id"]
        await cl.post(f"/vpn/cats/{w}/edit", data={"_csrf": csrf, "title": "وب۲", "style": "success", "pos": "1"}, allow_redirects=False)
        ok((await db.get_cat(w))["title"] == "وب۲" and (await db.get_cat(w))["style"] == "success", "وب: ویرایش")
        await cl.post(f"/vpn/cats/{w}/plans", data={"_csrf": csrf, "pid": [str(extra)]}, allow_redirects=False)
        ok((await db.cat_plan_counts("vpn")).get(w) == 1, "وب: انتخاب پلن‌ها")
        await cl.post(f"/vpn/cats/{w}/toggle", data={"_csrf": csrf}, allow_redirects=False)
        ok((await db.get_cat(w))["active"] == 0, "وب: toggle")
        await cl.post(f"/vpn/cats/{w}/delete", data={"_csrf": csrf}, allow_redirects=False)
        ok(await db.get_cat(w) is None, "وب: حذف")
    print("VPN CATS TESTS DONE")


async def main():
    try:
        with tempfile.TemporaryDirectory() as tmp:
            await run(tmp)
    except BaseException:
        import traceback; traceback.print_exc(); os._exit(1)
    os._exit(0)

asyncio.run(main())
