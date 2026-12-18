"""مدیریت دسته‌بندی پلن‌ها داخل ربات (مجوز «vpn»): ساخت دسته، نام، رنگ، ترتیب، انتخاب پلن‌های هر دسته.
سه نوع: «vpn» (خرید VPN)، «agent» (خرید پنل نمایندگی) و «test» (گروه‌بندی پنل‌ها برای اکانت تست رایگان)."""
import json

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from admin_common import TXT, back_row, make_router, view
from service import Shop
from premium_text import split_title
from ui import btn, esc, ikb
from vpn_service import pextra

router = make_router()
KIND_FA = {"vpn": "🛡 خرید VPN", "agent": "🧑‍💼 خرید پنل نمایندگی", "test": "🎁 اکانت تست رایگان (دسته‌بندی پنل‌ها)"}
STYLE_FA = {"": "⚪️ پیش‌فرض", "primary": "🔵 آبی", "success": "🟢 سبز", "danger": "🔴 قرمز"}
STYLE_ORDER = ["", "primary", "success", "danger"]
STYLE_KW = {"primary": "primary", "success": "success", "danger": "danger"}


class VC(StatesGroup):
    title = State()


def _kw(c):
    return {"style": c["style"]} if c["style"] in STYLE_KW else {}


async def _plans(shop: Shop, kind):
    if kind == "test":                                 # در دسته‌ی تست به‌جای پلن، پنل‌ها گروه‌بندی می‌شوند (دسته‌ی هر پنل داخل extra.test_cat)
        return [{"id": p["id"], "title": p["name"] + ("" if shop.vpn.test_on(p) else " 💤"), "panel_name": "", "cat_id": int(pextra(p).get("test_cat") or 0)}
                for p in await shop.db.list_vpn_panels()]
    return await (shop.db.list_agent_plans() if kind == "agent" else shop.db.list_vpn_plans())


async def _cat_counts(shop: Shop, kind):
    if kind == "test":
        out = {}
        for p in await _plans(shop, "test"):
            out[p["cat_id"]] = out.get(p["cat_id"], 0) + 1
        return out
    return await shop.db.cat_plan_counts(kind)


async def _set_cat(shop: Shop, kind, pid, cid):
    if kind == "test":
        p = await shop.db.get_vpn_panel(pid)
        ex = pextra(p)
        if cid:
            ex["test_cat"] = cid
        else:
            ex.pop("test_cat", None)
        await shop.db.update_vpn_panel(pid, extra=json.dumps(ex, ensure_ascii=False))
    else:
        await shop.db.set_plan_cat(kind, pid, cid)


@router.callback_query(F.data == "adm:vc")
async def cb_home(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await view(cb, "📁 <b>دسته‌بندی پلن‌ها</b>\nپلن‌ها را در دسته‌ها بچینید؛ کاربر اول دسته‌ها را می‌بیند و با انتخاب هر دسته، پلن‌های همان دسته را. "
                   "پلن‌های بدون دسته زیر «📦 سایر پلن‌ها» می‌روند. اگر هیچ دسته‌ای نسازید، همه‌چیز مثل قبل است.",
               ikb([[btn(KIND_FA["vpn"], "adm:vc:l:vpn", role="admin")], [btn(KIND_FA["agent"], "adm:vc:l:agent", role="admin")], [btn(KIND_FA["test"], "adm:vc:l:test", role="admin")], back_row("adm:vpn")]))
    await cb.answer()


async def _list(cb, shop: Shop, kind):
    cats = await shop.db.list_cats(kind)
    cnt = await _cat_counts(shop, kind)
    text = f"📁 <b>دسته‌بندی — {KIND_FA[kind]}</b>\n\n" + ("\n".join(f"📁 {esc(c['title'])}" + ("" if c["active"] else " (غیرفعال)") for c in cats) or "هنوز دسته‌ای ساخته نشده.")
    rows = []
    for c in cats:
        rows.append([btn(f"📁 {c['title']}", f"adm:vc:d:{c['id']}", role="action", **_kw(c)), btn(f"{cnt.get(c['id'], 0)} " + ("پنل" if kind == "test" else "محصول"), f"adm:vc:pl:{c['id']}", role="admin"),
                     btn("👇", f"adm:vc:mv:{c['id']}:1", role="admin"), btn("☝️", f"adm:vc:mv:{c['id']}:-1", role="admin")])
    rows.append([btn("➕ افزودن دسته‌بندی", f"adm:vc:new:{kind}", role="confirm")])
    rows.append(back_row("adm:vc"))
    await view(cb, text, ikb(rows))


@router.callback_query(F.data.regexp(r"^adm:vc:l:(vpn|agent|test)$"))
async def cb_list(cb: CallbackQuery, shop: Shop, state: FSMContext):
    await state.clear()
    await _list(cb, shop, cb.data.split(":")[3])
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:mv:\d+:-?1$"))
async def cb_move(cb: CallbackQuery, shop: Shop):
    _, _, _, cid, step = cb.data.split(":")
    c = await shop.db.get_cat(int(cid))
    if not c:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    await shop.db.move_cat(int(cid), int(step))
    await _list(cb, shop, c["kind"])
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:new:(vpn|agent|test)$"))
async def cb_new(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[3]
    await state.set_state(VC.title)
    await state.update_data(kind=kind, cid=0)
    await cb.message.answer("نام دسته‌بندی را بفرستید (مثلاً «یک ماهه»). اگر ایموجی پریمیوم بگذارید، آیکون جلوی دکمه می‌شود. برای انصراف /start:")
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:rn:\d+$"))
async def cb_rename(cb: CallbackQuery, shop: Shop, state: FSMContext):
    cid = int(cb.data.split(":")[3])
    c = await shop.db.get_cat(cid)
    if not c:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    await state.set_state(VC.title)
    await state.update_data(kind=c["kind"], cid=cid)
    await cb.message.answer(f"نام جدید دسته‌ی «{esc(c['title'])}» را بفرستید (ایموجی پریمیوم هم می‌توانید بگذارید؛ آیکون دکمه می‌شود). برای انصراف /start:")
    await cb.answer()


@router.message(VC.title, TXT)
async def got_title(m: Message, shop: Shop, state: FSMContext):
    d = await state.get_data()
    title, eid = split_title(m.text, m.entities)          # ایموجی پریمیوم نام ← آیکون جلوی دکمه‌ی دسته
    if not title or len(title) > 40:
        await m.answer("❌ نام باید بین ۱ تا ۴۰ حرف باشد.")
        return
    await state.clear()
    if d.get("cid"):
        await shop.db.update_cat(d["cid"], title=title, **({"emoji": eid} if eid else {}))
        cid = d["cid"]
    else:
        cid = await shop.db.add_cat(d["kind"], title, emoji=eid)
    await shop.db.log(f"tg:{m.from_user.id}", "vpn_cat_save", f"#{cid}")
    await m.answer("✅ ذخیره شد." + (" 🌟 ایموجی پریمیوم آیکون دکمه‌ی دسته شد." if eid else "") + " حالا پلن‌های این دسته را انتخاب کنید.", reply_markup=ikb([[btn("📦 انتخاب پلن‌ها", f"adm:vc:pl:{cid}", role="confirm")], back_row(f"adm:vc:l:{d['kind']}")]))


async def _detail(cb, shop: Shop, cid):
    c = await shop.db.get_cat(cid)
    if not c:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    n = (await _cat_counts(shop, c["kind"])).get(cid, 0)
    count_label = "تعداد پنل" if c["kind"] == "test" else "تعداد پلن"
    text = (f"📁 <b>{esc(c['title'])}</b>{' 🌟' if c.get('emoji') else ''} — {KIND_FA[c['kind']]}\nرنگ دکمه: {STYLE_FA[c['style']]}\nوضعیت: {'✅ فعال' if c['active'] else '⛔ غیرفعال'}\n{count_label}: {n}")
    rows = [[btn("✏️ تغییر نام", f"adm:vc:rn:{cid}", role="admin"), btn("🎨 رنگ: " + STYLE_FA[c["style"]], f"adm:vc:cl:{cid}", role="admin")],
            [btn("🖧 انتخاب پنل‌ها" if c["kind"] == "test" else "📦 انتخاب پلن‌ها", f"adm:vc:pl:{cid}", role="action"), btn("⛔ غیرفعال" if c["active"] else "✅ فعال", f"adm:vc:tg:{cid}", role="admin")],
            [btn("🗑 حذف دسته", f"adm:vc:dl:{cid}", role="reject")] + ([btn("✖️ حذف آیکون پریمیوم", f"adm:vc:ex:{cid}", role="reject")] if c.get("emoji") else []),
            back_row(f"adm:vc:l:{c['kind']}")]
    await view(cb, text, ikb(rows))


@router.callback_query(F.data.regexp(r"^adm:vc:d:\d+$"))
async def cb_detail(cb: CallbackQuery, shop: Shop):
    await _detail(cb, shop, int(cb.data.split(":")[3]))
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:cl:\d+$"))
async def cb_color(cb: CallbackQuery, shop: Shop):
    cid = int(cb.data.split(":")[3])
    c = await shop.db.get_cat(cid)
    if c:
        await shop.db.update_cat(cid, style=STYLE_ORDER[(STYLE_ORDER.index(c["style"]) + 1) % 4 if c["style"] in STYLE_ORDER else 0])
    await _detail(cb, shop, cid)
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:tg:\d+$"))
async def cb_toggle(cb: CallbackQuery, shop: Shop):
    cid = int(cb.data.split(":")[3])
    c = await shop.db.get_cat(cid)
    if c:
        await shop.db.update_cat(cid, active=0 if c["active"] else 1)
    await _detail(cb, shop, cid)
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:dl:\d+$"))
async def cb_del_ask(cb: CallbackQuery):
    cid = cb.data.split(":")[3]
    await view(cb, "🗑 این دسته حذف شود؟ پلن‌های داخلش حذف نمی‌شوند؛ فقط «بدون دسته» می‌شوند.",
               ikb([[btn("✅ بله، حذف کن", f"adm:vc:dl2:{cid}", role="reject"), btn("❌ انصراف", f"adm:vc:d:{cid}", role="back")]]))
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:dl2:\d+$"))
async def cb_del(cb: CallbackQuery, shop: Shop):
    cid = int(cb.data.split(":")[3])
    c = await shop.db.get_cat(cid)
    if c:
        await shop.db.delete_cat(cid)
        await shop.db.log(f"tg:{cb.from_user.id}", "vpn_cat_del", f"#{cid}")
        await _list(cb, shop, c["kind"])
    await cb.answer("حذف شد")


async def _pick(cb, shop: Shop, cid):
    c = await shop.db.get_cat(cid)
    if not c:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    plans = await _plans(shop, c["kind"])
    cats = {x["id"]: x["title"] for x in await shop.db.list_cats(c["kind"])}
    rows = []
    for p in plans[:60]:
        mine = p.get("cat_id") == cid
        other = cats.get(p.get("cat_id") or 0)
        label = ("✅ " if mine else "☑️ ") + (f"{p['title']} · {p['panel_name']}" if p["panel_name"] else p["title"]) + (f" (در «{other}»)" if other and not mine else "")
        rows.append([btn(label[:60], f"adm:vc:pt:{cid}:{p['id']}", role="confirm" if mine else "admin")])
    rows.append(back_row(f"adm:vc:d:{cid}"))
    await view(cb, f"{'🖧' if c['kind'] == 'test' else '📦'} <b>{'پنل‌های' if c['kind'] == 'test' else 'پلن‌های'} دسته‌ی «{esc(c['title'])}»</b>\nروی هر {'پنل' if c['kind'] == 'test' else 'پلن'} بزنید تا داخل این دسته بیاید (✅) یا بیرون برود. پلنی که در دسته‌ی دیگری است با انتخاب اینجا جابه‌جا می‌شود.",
               ikb(rows))


@router.callback_query(F.data.regexp(r"^adm:vc:pl:\d+$"))
async def cb_pick(cb: CallbackQuery, shop: Shop):
    await _pick(cb, shop, int(cb.data.split(":")[3]))
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:pt:\d+:\d+$"))
async def cb_pick_toggle(cb: CallbackQuery, shop: Shop):
    _, _, _, cid, pid = cb.data.split(":")
    cid, pid = int(cid), int(pid)
    c = await shop.db.get_cat(cid)
    if not c:
        await cb.answer("پیدا نشد", show_alert=True)
        return
    if c["kind"] == "test":
        p = await shop.db.get_vpn_panel(pid)
        cur = int(pextra(p).get("test_cat") or 0) if p else 0
    else:
        p = await (shop.db.get_agent_plan(pid) if c["kind"] == "agent" else shop.db.get_vpn_plan(pid))
        cur = (p or {}).get("cat_id")
    if p:
        await _set_cat(shop, c["kind"], pid, 0 if cur == cid else cid)
    await _pick(cb, shop, cid)
    await cb.answer()


@router.callback_query(F.data.regexp(r"^adm:vc:ex:\d+$"))
async def cb_cat_emoji_clear(cb: CallbackQuery, shop: Shop):
    cid = int(cb.data.split(":")[3])
    await shop.db.update_cat(cid, emoji="")
    await _detail(cb, shop, cid)
    await cb.answer("آیکون برداشته شد")
