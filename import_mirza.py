"""ورود (مهاجرت) از بکاپ ربات «میرزا پرو» به این ربات.

ورودی: فایل دامپ MySQL ‏(.sql، یا داخل .zip/.gz). خروجی: کاربران (موجودی، دعوت‌کننده، مسدودی)، پنل‌ها، پلن‌ها، سرویس‌های کاربران
(روی همان پنل و همان نام‌کاربری)، کدهای تخفیف. ظاهر ربات، متن‌ها و منوها وارد نمی‌شوند؛ همه‌چیز ظاهری همان ربات خودتان می‌ماند.

نام ستون‌ها بین نسخه‌های میرزا کمی فرق دارد؛ همه‌ی خواندن‌ها با نام‌های جایگزین (alias) و بدون حساسیت به حروف است.
ورود تکرارپذیر است (idempotent): اجرای دوباره چیز تکراری نمی‌سازد و موجودی را دوباره اضافه نمی‌کند.
"""
import gzip
import io
import json
import re
import time
import zipfile

GB = 1024 ** 3
MAX_BYTES = 300 * 1024 * 1024

# نوع پنل میرزا → نوع پنل این ربات (بقیه: «فروش دستی» تا سرویس‌ها از دست نروند)
PANEL_MAP = {"marzban": "marzban", "pasarguard": "pasarguard", "marzneshin": "marzneshin", "hiddify": "hiddify",
             "x-ui_single": "xui", "alireza_single": "xui", "alireza": "xui", "xui": "xui", "3x-ui": "xui", "sanaei": "xui"}
SKIP_STATUS = {"unpaid", "removebyuser", "removeduser", "removed", "deleted", "removetime", "unsuccessful", "cancel", "canceled", "removedbyadmin", "removebyadmin", "removedbyuser", "removebyuser"}
STATUS_MAP = {"active": "active", "end_of_time": "expired", "end_of_volume": "limited", "sendedwarn": "active", "send_on_hold": "on_hold",
              "on_hold": "on_hold", "disabled": "disabled", "disabledn": "disabled", "limited": "limited", "expired": "expired", "disable": "disabled"}


class MirzaError(ValueError):
    pass


# ------------------------------------------------------------------ خواندن دامپ SQL
def read_upload(raw: bytes) -> str:
    """بایت‌های فایل بارگذاری‌شده (sql / zip / gz) → متن SQL."""
    if len(raw) > MAX_BYTES:
        raise MirzaError("فایل خیلی بزرگ است (حداکثر ۳۰۰ مگابایت).")
    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = [n for n in z.namelist() if n.lower().endswith(".sql")] or [n for n in z.namelist() if not n.endswith("/")]
                if not names:
                    raise MirzaError("داخل zip فایل SQL پیدا نشد.")
                raw = z.read(max(names, key=lambda n: z.getinfo(n).file_size))
        except zipfile.BadZipFile as ex:
            raise MirzaError("فایل zip خراب است.") from ex
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError as ex:
            raise MirzaError("فایل gz خراب است.") from ex
    if raw[:16] == b"SQLite format 3\x00":
        raise MirzaError("این فایل دیتابیس SQLite است (بکاپ همین ربات یا ربات دیگر)، نه دامپ MySQL میرزا.")
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise MirzaError("کدگذاری فایل قابل خواندن نیست.")


_ESC = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "b": "\b", "Z": "\x1a"}


def _values(s: str, i: int):
    """از ایندکس i (بعد از VALUES) ردیف‌ها را می‌خواند؛ خروجی: (rows, ایندکس بعد از ';')."""
    rows, n = [], len(s)
    while i < n:
        while i < n and s[i] in " \t\r\n,":
            i += 1
        if i >= n or s[i] == ";":
            return rows, i + 1
        if s[i] != "(":
            # ناشناخته: تا ';' رد شو
            j = s.find(";", i)
            return rows, (n if j < 0 else j + 1)
        i += 1
        row = []
        while True:
            while i < n and s[i] in " \t\r\n":
                i += 1
            c = s[i]
            if c == "'":
                i += 1
                buf = []
                while True:
                    j = i
                    while s[j] not in "'\\":
                        j += 1
                    buf.append(s[i:j])
                    if s[j] == "\\":
                        buf.append(_ESC.get(s[j + 1], s[j + 1]))
                        i = j + 2
                    elif s[j + 1:j + 2] == "'":
                        buf.append("'")
                        i = j + 2
                    else:
                        i = j + 1
                        break
                row.append("".join(buf))
            else:
                j = i
                while s[j] not in ",)":
                    j += 1
                tok = s[i:j].strip()
                i = j
                if tok.upper() == "NULL":
                    row.append(None)
                else:
                    row.append(tok)
            while i < n and s[i] in " \t\r\n":
                i += 1
            if s[i] == ",":
                i += 1
                continue
            if s[i] == ")":
                i += 1
                break
            raise MirzaError("ساختار INSERT قابل خواندن نیست.")
        rows.append(row)
    return rows, i


_CREATE = re.compile(r"CREATE TABLE (?:IF NOT EXISTS )?`?([^`\s(]+)`?\s*\(", re.I)


def _split_top(body: str) -> list:
    """جداسازی با ویرگولِ سطح اول (بیرون از پرانتز و کوتیشن)."""
    out, depth, q, cur = [], 0, None, []
    for c in body:
        if q:
            cur.append(c)
            if c == q:
                q = None
            continue
        if c in "'\"`":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "," and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(c)
    out.append("".join(cur))
    return out


def _balanced(text: str, i: int) -> str:
    """متن داخل پرانتزِ باز در ایندکس i-1 تا پرانتز بسته‌ی متناظر."""
    depth, j, n, q = 1, i, len(text), None
    while j < n and depth:
        c = text[j]
        if q:
            if c == "\\":
                j += 1
            elif c == q:
                q = None
        elif c in "'\"`":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        j += 1
    return text[i:j - 1]


_INSERT = re.compile(r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?([^`\s(]+)`?\s*(\([^)]*\))?\s*VALUES\s*", re.I)


def parse_sql(text: str) -> dict:
    """→ {جدول(lowercase): {"name": نام اصلی, "cols": [...], "rows": [dict]}}"""
    tabs: dict = {}
    for m in _CREATE.finditer(text):
        cols = []
        for line in _split_top(_balanced(text, m.end())):
            line = line.strip()
            mm = re.match(r"`([^`]+)`\s+\w+", line)
            if mm:
                cols.append(mm.group(1))
        tabs[m.group(1).lower()] = {"name": m.group(1), "cols": cols, "rows": []}
    pos = 0
    while True:
        m = _INSERT.search(text, pos)
        if not m:
            break
        name = m.group(1)
        t = tabs.setdefault(name.lower(), {"name": name, "cols": [], "rows": []})
        cols = re.findall(r"`([^`]+)`", m.group(2) or "") or t["cols"]
        rows, pos = _values(text, m.end())
        for r in rows:
            if cols and len(cols) == len(r):
                t["rows"].append(dict(zip(cols, r)))
            elif cols:
                t["rows"].append(dict(zip(cols, list(r) + [None] * (len(cols) - len(r)))))
    return tabs


# ------------------------------------------------------------------ کمک‌ها
class R:
    """ردیف با خواندن بدون حساسیت به حروف و نام‌های جایگزین."""

    def __init__(self, d):
        self.d = {k.lower(): v for k, v in d.items()}

    def g(self, *names, default=None):
        for n in names:
            v = self.d.get(n.lower())
            if v is not None and v != "":
                return v
        return default

    def s(self, *names, default=""):
        v = self.g(*names)
        return default if v is None else str(v).strip()

    def i(self, *names, default=0):
        v = self.g(*names)
        try:
            return int(float(str(v).replace(",", "").strip()))
        except (TypeError, ValueError):
            return default


def table(tabs, *names):
    out = []
    for n in names:                       # همه‌ی نام‌های جایگزین (مثلاً Discount و DiscountSell) با هم
        if n.lower() in tabs:
            out += [R(r) for r in tabs[n.lower()]["rows"]]
    return out


def _ts(v, default=0):
    try:
        x = int(float(str(v)))
    except (TypeError, ValueError):
        return default
    return x // 1000 if x > 10 ** 11 else x


def _uname(v):
    v = (v or "").strip().lstrip("@")
    return None if v.lower() in ("", "none", "null", "-", "0") else v


# ------------------------------------------------------------------ ساخت طرح (پیش‌نمایش)
def build_plan(tabs: dict) -> dict:
    """داده‌ی میرزا را به رکوردهای این ربات تبدیل می‌کند (بدون نوشتن). خروجی شامل شمارش و هشدارها برای پیش‌نمایش."""
    warn: list = []
    users, uid_seen = [], set()
    for r in table(tabs, "user", "users"):
        uid = r.i("id", "chat_id", "user_id", default=0)
        if uid <= 0 or uid in uid_seen:
            continue
        uid_seen.add(uid)
        ref = r.i("affiliates", "referrer", "invited_by", default=0)
        stt = r.s("User_Status", "status").lower()
        agent = r.s("agent")
        users.append({"id": uid, "username": _uname(r.s("username")), "balance": max(0, r.i("Balance", "balance", "wallet")),
                      "created_at": _ts(r.g("register", "created_at", "join_date"), 0), "ref": ref if ref and ref != uid else 0,
                      "banned": 1 if stt in ("block", "blocked", "ban", "banned") else 0, "ban_reason": r.s("description_blocking")[:200],
                      "note": "میرزا" + (f" · نماینده({agent})" if agent and agent not in ("f", "0") else "")})
    for u in users:                      # دعوت‌کننده‌ای که در بکاپ نیست نادیده گرفته می‌شود
        if u["ref"] and u["ref"] not in uid_seen:
            u["ref"] = 0

    panels, pnames = [], {}
    for r in table(tabs, "marzban_panel", "panels", "panel"):
        name = r.s("name_panel", "name", "namepanel")
        if not name:
            continue
        mt = r.s("type", "panel_type", default="marzban").lower()
        typ = PANEL_MAP.get(mt)
        url = r.s("url_panel", "url").rstrip("/")
        extra_note = f"از میرزا · نوع {mt}"
        if typ is None:
            typ = "manual"
            warn.append(f"پنل «{name}» از نوع «{mt}» است و درایور ندارد؛ به‌صورت «فروش دستی» ثبت می‌شود (سرویس‌هایش وارد می‌شوند ولی مصرف/تمدید خودکار ندارند).")
        sub = r.s("linksubx", "sub_url")
        p = {"name": name, "type": typ, "url": url, "username": r.s("username_panel", "username"), "password": r.s("password_panel", "password"),
             "token": r.s("secret_code", "token") if typ == "hiddify" else "", "sub_url": sub if (typ == "xui" and sub.startswith("http")) else "",
             "inbound_ids": r.s("inboundid", "inbound_id") if typ == "xui" else "",
             "enabled": 0 if r.s("status").lower() in ("unactive", "inactive", "disable", "disabled", "0") else 1,
             "capacity": r.i("limit_panel", default=0), "note": extra_note}
        if typ == "hiddify" and not p["token"]:
            p["token"] = p["password"]
        if name in pnames:
            continue
        pnames[name] = len(panels)
        panels.append(p)

    def ensure_panel(loc):
        """نام لوکیشنی که پنلش در بکاپ نیست (پنل حذف‌شده/قدیمی) → پنل «دستی» غیرفعال تا سرویس‌ها به پنل اشتباه نروند."""
        if loc and loc not in pnames and loc not in ("/all", "all"):
            pnames[loc] = len(panels)
            panels.append({"name": loc, "type": "manual", "url": "", "username": "", "password": "", "token": "", "sub_url": "", "inbound_ids": "", "enabled": 0,
                           "capacity": 0, "note": "از میرزا · پنل این لوکیشن در بکاپ نبود؛ آدرس و دسترسی را بعداً وارد کنید"})
            placeholders.append(loc)
    placeholders: list = []
    for r in table(tabs, "product", "products"):
        ensure_panel(r.s("Location", "location"))
    for r in table(tabs, "invoice", "invoices"):
        if r.s("username", "service_username") and r.s("Status", "status", default="active").lower() not in SKIP_STATUS:
            ensure_panel(r.s("Service_location", "location", "panel"))
    if placeholders:
        warn.append(f"{len(placeholders)} لوکیشن در بکاپ پنل نداشت ({'، '.join(placeholders[:4])}{'…' if len(placeholders) > 4 else ''}). برای هرکدام یک پنل «دستی» غیرفعال ساخته می‌شود تا سرویس‌ها و پلن‌هایشان حفظ شود؛ بعداً آدرس/رمز پنل واقعی را در «VPN ← پنل‌ها» وارد کنید.")

    plans, plan_seen = [], set()
    for r in table(tabs, "product", "products"):
        title = r.s("name_product", "name", "title")
        if not title:
            continue
        loc = r.s("Location", "location", default="/all")
        locs = list(pnames) if loc in ("/all", "all", "") else [loc]
        ag = r.s("agent", default="f").lower()
        for L in locs:
            if L not in pnames:
                continue
            key = (title, L, r.i("Service_time", "days"), r.s("Volume_constraint", "volume"), ag)
            if key in plan_seen:
                continue
            plan_seen.add(key)
            try:
                gb = float(r.s("Volume_constraint", "volume", default="0") or 0)
            except ValueError:
                gb = 0.0
            plans.append({"title": title + ("" if ag in ("f", "") else f" ({ag})"), "panel": L, "days": r.i("Service_time", "days"), "gb": gb,
                          "price": r.i("price_product", "price"), "active": 1 if ag in ("f", "") else 0, "note": "از میرزا" + ("" if ag in ("f", "") else f" · قیمت نماینده {ag}")})

    services, skipped, noui = [], 0, 0
    first_panel = next(iter(pnames), None)
    for r in table(tabs, "invoice", "invoices"):
        uid = r.i("id_user", "user_id", "chat_id", default=0)
        name = r.s("username", "service_username")
        st = r.s("Status", "status", default="active").lower()
        if uid <= 0 or not name or st in SKIP_STATUS:
            skipped += 1
            continue
        loc = r.s("Service_location", "location", "panel")
        pn = loc if loc in pnames else first_panel
        if pn is None:
            noui += 1
            continue
        days = r.i("Service_time", "days")
        sell = _ts(r.g("time_sell", "created_at"), 0)
        try:
            gb = float(r.s("Volume", "volume", default="0") or 0)
        except ValueError:
            gb = 0.0
        services.append({"user": uid, "panel": pn, "name": name, "status": STATUS_MAP.get(st, "active"), "title": r.s("name_product", "title"),
                         "days": days, "gb": gb, "sell": sell, "expires_at": (sell + days * 86400) if (sell and days) else 0,
                         "mirza_id": r.s("id_invoice", "id"), "mirza_status": st})
        if uid not in uid_seen:                       # صاحب سرویس در جدول کاربران نیست
            users.append({"id": uid, "username": None, "balance": 0, "created_at": sell, "ref": 0, "banned": 0, "ban_reason": "", "note": "میرزا (از روی سفارش)"})
            uid_seen.add(uid)
    if noui:
        warn.append(f"{noui} سرویس بدون پنل قابل نسبت‌دادن بودند و وارد نمی‌شوند.")
    if services and not panels:
        warn.append("جدول پنل‌ها در بکاپ پیدا نشد؛ سرویس‌ها وارد نمی‌شوند.")

    discounts, dseen = [], set()
    for r in table(tabs, "Discount", "DiscountSell", "discounts"):
        code = r.s("codeDiscount", "code", "code_discount", "name")
        if not code or code.upper() in dseen:
            continue
        dseen.add(code.upper())
        val = r.i("price", "percent", "value")
        typ = r.s("type", "kind").lower()
        fixed = val if (typ in ("fixed", "price", "amount") or val > 100) else 0
        discounts.append({"code": code.upper()[:40], "percent": 0 if fixed else min(100, val), "fixed": fixed,
                          "max_uses": r.i("limitDiscount", "limit", "limituse", "max_uses"), "used": r.i("usedDiscount", "used", "usedlimit"),
                          "per_user": 1})
    found = {t["name"]: len(t["rows"]) for t in tabs.values() if t["rows"]}
    if not users and not services:
        raise MirzaError("جدول کاربران/سفارش‌های میرزا در این فایل پیدا نشد. فایل باید دامپ MySQL ربات میرزا (شامل جدول‌های user و invoice) باشد.")
    return {"users": users, "panels": panels, "plans": plans, "services": services, "discounts": discounts,
            "skipped_services": skipped, "warnings": warn, "tables": found,
            "balance_total": sum(u["balance"] for u in users)}


def summary(plan: dict) -> dict:
    return {"users": len(plan["users"]), "balance_total": plan["balance_total"], "panels": len(plan["panels"]), "plans": len(plan["plans"]),
            "services": len(plan["services"]), "skipped_services": plan["skipped_services"], "discounts": len(plan["discounts"]),
            "banned": sum(1 for u in plan["users"] if u["banned"]), "referrals": sum(1 for u in plan["users"] if u["ref"])}


# ------------------------------------------------------------------ اعمال روی دیتابیس
async def apply(shop, plan: dict, opts: dict | None = None, progress=None) -> dict:
    """طرح را روی دیتابیس می‌نویسد. opts: users/panels/plans/services/discounts (پیش‌فرض همه) و sync."""
    o = {"users": True, "panels": True, "plans": True, "services": True, "discounts": True}
    o.update(opts or {})
    db = shop.db
    now = int(time.time())
    res = {"users_new": 0, "users_existing": 0, "balances": 0, "panels_new": 0, "panels_existing": 0, "plans_new": 0, "plans_existing": 0,
           "services_new": 0, "services_existing": 0, "discounts_new": 0, "errors": []}
    try:                                                   # بکاپ ایمنی قبل از نوشتن
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(str(getattr(db, "path", "") or "shop.db"))) or ".", f"pre-mirza-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}.db")
        await db.run(f"VACUUM INTO '{path}'")
        res["safety"] = path
    except Exception as ex:  # noqa: BLE001
        res["errors"].append(f"بکاپ ایمنی ساخته نشد: {str(ex)[:100]}")

    async with db.bulk():
        await _apply_all(shop, plan, o, res, now, progress)
    res["new_service_ids"] = res.pop("_svc")
    return res


async def _apply_all(shop, plan, o, res, now, progress):
    db = shop.db
    if o["users"]:
        for u in plan["users"]:
            ex = await db.one("SELECT id FROM users WHERE id=?", (u["id"],))
            if ex:
                res["users_existing"] += 1
            else:
                await db.run("INSERT OR IGNORE INTO users(id,username,first_name,balance,banned,referrer_id,created_at,last_seen,note,ban_reason) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (u["id"], u["username"], u["username"] or "", 0, u["banned"], u["ref"] or None, u["created_at"] or now, None, u["note"], u["ban_reason"] or None))
                if u["ref"]:
                    await db.run("INSERT OR IGNORE INTO referrals(referred_id,referrer_id,status,created_at,activated_at,note) VALUES(?,?,?,?,?,?)",
                                 (u["id"], u["ref"], "active", u["created_at"] or now, now, "میرزا"))
                res["users_new"] += 1
            if u["balance"] > 0 and await db.add_balance(u["id"], u["balance"], "ورود از میرزا", f"mirza:bal:{u['id']}"):
                res["balances"] += u["balance"]
        if progress:
            await progress("users")

    pid = {}
    for p in plan["panels"]:
        if not (o["panels"] or o["plans"] or o["services"]):
            break
        ex = await db.one("SELECT id FROM vpn_panels WHERE name=? AND url=?", (p["name"], p["url"]))
        if ex:
            pid[p["name"]] = ex["id"]
            res["panels_existing"] += 1
        elif o["panels"]:
            pid[p["name"]] = await db.add_vpn_panel(**{k: v for k, v in p.items()})
            res["panels_new"] += 1
    plid = {}
    if o["plans"]:
        for pl in plan["plans"]:
            panel_id = pid.get(pl["panel"])
            if not panel_id:
                continue
            ex = await db.one("SELECT id FROM vpn_plans WHERE panel_id=? AND title=? AND days=? AND gb=?", (panel_id, pl["title"], pl["days"], pl["gb"]))
            if ex:
                plid[(pl["title"], pl["panel"])] = ex["id"]
                res["plans_existing"] += 1
            else:
                plid[(pl["title"], pl["panel"])] = await db.add_vpn_plan(title=pl["title"], panel_id=panel_id, days=pl["days"], gb=pl["gb"], price=pl["price"],
                                                                         active=pl["active"], note=pl["note"])
                res["plans_new"] += 1
    new_svc = []
    if o["services"]:
        for sv in plan["services"]:
            panel_id = pid.get(sv["panel"])
            if not panel_id:
                continue
            ex = await db.one("SELECT id FROM vpn_services WHERE panel_id=? AND name=?", (panel_id, sv["name"]))
            if ex:
                res["services_existing"] += 1
                continue
            try:
                sid = await _add_service(db, sv, panel_id, plid, now)
            except Exception as ex:  # noqa: BLE001
                if len(res["errors"]) < 8:
                    res["errors"].append(f"سرویس {sv['name']}: {str(ex)[:80]}")
                continue
            new_svc.append(sid)
            res["services_new"] += 1
    if o["discounts"]:
        for d in plan["discounts"]:
            if await db.one("SELECT code FROM discounts WHERE code=?", (d["code"],)):
                continue
            await db.run("INSERT INTO discounts(code,percent,fixed,max_uses,used,created_at,per_user,note) VALUES(?,?,?,?,?,?,?,?)",
                         (d["code"], d["percent"], d["fixed"], d["max_uses"], d["used"], now, d["per_user"], "از میرزا"))
            res["discounts_new"] += 1
    res["_svc"] = new_svc


async def _add_service(db, sv, panel_id, plid, now):
    if not await db.one("SELECT id FROM users WHERE id=?", (sv["user"],)):
        await db.run("INSERT OR IGNORE INTO users(id,username,first_name,created_at,note) VALUES(?,?,?,?,?)", (sv["user"], None, "", sv["sell"] or now, "میرزا (از روی سفارش)"))
    sid = await db.add_vpn_service(user_id=sv["user"], panel_id=panel_id, plan_id=plid.get((sv["title"], sv["panel"])), name=sv["name"], status=sv["status"],
                                   expires_at=sv["expires_at"], total_bytes=int(sv["gb"] * GB), used_bytes=0, title=sv["title"],
                                   meta={"mirza_invoice": sv["mirza_id"], "mirza_status": sv["mirza_status"]}, note="وارد‌شده از میرزا")
    if sv["sell"]:
        await db.run("UPDATE vpn_services SET created_at=? WHERE id=?", (sv["sell"], sid))
    return sid


async def sync_new(shop, ids: list, limit=6) -> dict:
    """بعد از ورود: مصرف/تاریخ واقعی هر سرویس را از پنل می‌خواند (فقط پنل‌های دارای درایور)."""
    import asyncio
    sem, ok, bad = asyncio.Semaphore(limit), 0, 0

    async def one(sid):
        nonlocal ok, bad
        async with sem:
            svc = await shop.db.get_vpn_service(sid)
            try:
                await asyncio.wait_for(shop.vpn.sync(svc, force=True), 25)
                ok += 1
            except Exception:  # noqa: BLE001
                bad += 1
    await asyncio.gather(*(one(i) for i in ids))
    return {"synced": ok, "failed": bad}
