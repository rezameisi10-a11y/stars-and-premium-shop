"""دسته‌بندی پلن‌ها در پنل وب: کارت مدیریت دسته‌ها (در صفحه‌ی پلن‌های VPN و پلن‌های نمایندگی) + مسیرهای افزودن/ویرایش/حذف."""
from i18n import N_, _
from service import Shop
from ui import esc as e
from webkit import T, badge, inp, pform, post, redirect, sel, to_int

STYLES = [("", N_("پیش‌فرض")), ("primary", N_("آبی")), ("success", N_("سبز")), ("danger", N_("قرمز"))]
PAGES = {"vpn": "/vpn/plans", "agent": "/vpn/agent-plans"}


async def cats_card(request, shop: Shop, kind: str) -> str:
    cats = await shop.db.list_cats(kind)
    cnt = await shop.db.cat_plan_counts(kind)
    plans = await (shop.db.list_agent_plans() if kind == "agent" else shop.db.list_vpn_plans())
    rows = ""
    for c in cats:
        checks = "".join(
            f"<label class='mini'><input type='checkbox' name='pid' value='{p['id']}'{' checked' if p.get('cat_id') == c['id'] else ''}> {e(p['title'])} · {e(p['panel_name'])}"
            + (f" <span class='hint'>({T('در دسته‌ی دیگر')})</span>" if p.get("cat_id") and p.get("cat_id") != c["id"] else "") + "</label><br>" for p in plans)
        edit = pform(request, f"/vpn/cats/{c['id']}/edit",
                     f"<label class='mini'>{T('نام')}{inp('title', c['title'], '', 'm', required=True)}</label> "
                     f"<label class='mini'>{T('رنگ دکمه')}{sel('style', [(v, T(l)) for v, l in STYLES], c['style'])}</label> "
                     f"<label class='mini'>{T('ترتیب')}{inp('pos', c['pos'], '', 's', 'number')}</label> "
                     f"<button class='b sm pri'>{T('ذخیره')}</button>", cls="")
        pick = pform(request, f"/vpn/cats/{c['id']}/plans", checks + f"<button class='b sm pri'>{T('ذخیره‌ی پلن‌های این دسته')}</button>") if plans else ""
        acts = (pform(request, f"/vpn/cats/{c['id']}/toggle", f"<button class='b sm'>{T('غیرفعال') if c['active'] else T('فعال')}</button>")
                + pform(request, f"/vpn/cats/{c['id']}/delete", f"<button class='b sm err'>{T('حذف')}</button>", confirm=_("دسته حذف شود؟ پلن‌ها حذف نمی‌شوند؛ بدون دسته می‌شوند.")))
        rows += (f"<tr><td><b>{e(c['title'])}</b></td><td>{badge(T(dict(STYLES).get(c['style'], '')), '')}</td><td>{cnt.get(c['id'], 0)}</td>"
                 f"<td>{badge(_('فعال'), 'ok') if c['active'] else badge(_('غیرفعال'), '')}</td>"
                 f"<td><details><summary>{T('ویرایش')}</summary>{edit}</details><details><summary>{T('انتخاب پلن‌ها')}</summary>{pick}</details></td><td>{acts}</td></tr>")
    table = (f"<table><tr><th>{T('دسته')}</th><th>{T('رنگ')}</th><th>{T('تعداد پلن')}</th><th>{T('وضعیت')}</th><th>{T('ویرایش')}</th><th>{T('عملیات')}</th></tr>{rows}</table>"
             if rows else f"<p class='hint'>{T('هنوز دسته‌ای ساخته نشده؛ پلن‌ها بدون دسته نمایش داده می‌شوند.')}</p>")
    add = pform(request, "/vpn/cats/add",
                f"<input type='hidden' name='kind' value='{kind}'>"
                f"<label class='mini'>{T('نام دسته')}{inp('title', '', '', 'm', required=True)}</label> "
                f"<label class='mini'>{T('رنگ دکمه')}{sel('style', [(v, T(l)) for v, l in STYLES])}</label> "
                f"<button class='b pri'>➕ {T('افزودن دسته')}</button>", cls="")
    return (f"<div class='card'><h2>📁 {T('دسته‌بندی پلن‌ها')}</h2>"
            f"<p class='hint'>{T('کاربر اول دسته‌ها را می‌بیند و با انتخاب هر دسته، پلن‌های همان دسته را. پلن‌های بدون دسته زیر «سایر پلن‌ها» می‌روند. اگر دسته‌ای نسازید همه‌چیز مثل قبل است.')}</p>"
            f"{table}<h3>{T('افزودن دسته')}</h3>{add}</div>")


def _kind(d) -> str:
    return "agent" if d.get("kind") == "agent" else "vpn"


@post("/vpn/cats/add", "vpn")
async def cat_add(request):
    shop: Shop = request.app["shop"]
    d = await request.post()
    kind = _kind(d)
    title = str(d.get("title", "")).strip()
    if not title:
        raise redirect(PAGES[kind], err=_("نام دسته را وارد کنید."))
    await shop.db.add_cat(kind, title, str(d.get("style", "")))
    raise redirect(PAGES[kind], ok=_("دسته ساخته شد."))


async def _cat(request):
    shop: Shop = request.app["shop"]
    c = await shop.db.get_cat(to_int(request.match_info["cid"]))
    if not c:
        raise redirect("/vpn/plans", err=_("دسته پیدا نشد."))
    return shop, c


@post("/vpn/cats/{cid}/edit", "vpn")
async def cat_edit(request):
    shop, c = await _cat(request)
    d = await request.post()
    title = str(d.get("title", "")).strip()
    if not title:
        raise redirect(PAGES[c["kind"]], err=_("نام دسته را وارد کنید."))
    await shop.db.update_cat(c["id"], title=title, style=str(d.get("style", "")), pos=to_int(d.get("pos"), c["pos"]) or c["pos"])
    raise redirect(PAGES[c["kind"]], ok=_("ذخیره شد."))


@post("/vpn/cats/{cid}/toggle", "vpn")
async def cat_toggle(request):
    shop, c = await _cat(request)
    await shop.db.update_cat(c["id"], active=0 if c["active"] else 1)
    raise redirect(PAGES[c["kind"]], ok=_("انجام شد."))


@post("/vpn/cats/{cid}/delete", "vpn")
async def cat_delete(request):
    shop, c = await _cat(request)
    await shop.db.delete_cat(c["id"])
    raise redirect(PAGES[c["kind"]], ok=_("دسته حذف شد."))


@post("/vpn/cats/{cid}/plans", "vpn")
async def cat_plans(request):
    """پلن‌های تیک‌خورده وارد این دسته می‌شوند؛ پلن‌هایی که قبلاً اینجا بودند و تیک ندارند بدون دسته می‌شوند."""
    shop, c = await _cat(request)
    d = await request.post()
    chosen = {to_int(x) for x in d.getall("pid", [])}
    for p in await (shop.db.list_agent_plans() if c["kind"] == "agent" else shop.db.list_vpn_plans()):
        if p["id"] in chosen:
            await shop.db.set_plan_cat(c["kind"], p["id"], c["id"])
        elif p.get("cat_id") == c["id"]:
            await shop.db.set_plan_cat(c["kind"], p["id"], 0)
    raise redirect(PAGES[c["kind"]], ok=_("پلن‌های دسته ذخیره شد."))
