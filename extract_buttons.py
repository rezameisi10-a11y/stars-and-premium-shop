"""استخراج فهرست دکمه‌های ربات از کد (AST) → button_catalog.json
هر دکمه با «کلید» شناخته می‌شود: بخش ثابت callback_data (تا اولین بخش متغیر: عدد/حروف بزرگ).
اجرا: python3 tools/extract_buttons.py   (تست‌ها بررسی می‌کنند فایل به‌روز باشد)"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ui import bkey  # noqa: E402

FILES = ["handlers_user.py", "handlers_admin.py", "admin_settings.py", "admin_manage.py", "service.py", "ui.py", "admin_common.py",
         "handlers_vpn.py", "vpn_service.py", "handlers_tickets.py", "handlers_ai.py", "admin_vpn.py", "admin_vpn_agent.py", "admin_vpn_abulk.py", "admin_vpn_cats.py"]


def literal_prefix(node):
    """(متن ثابت یا پیشوند f-string, ثابت‌بودن)"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "t", "_") and node.args \
            and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        return node.args[0].value, "{" not in node.args[0].value and not node.keywords   # متن ترجمه‌شده‌ی ثابت
    if isinstance(node, ast.JoinedStr):
        pre = ""
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                pre += v.value
            else:
                break
        return pre, False
    return "", False


def scan():
    out: dict[str, dict] = {}
    for fn in FILES:
        path = os.path.join(ROOT, fn)
        if not os.path.exists(path):
            continue
        tree = ast.parse(open(path, encoding="utf-8").read())
        consts = {}                              # متغیرهای ثابت متنی مثل noop = "vpn:agnoop" (callback_data گاهی با متغیر داده می‌شود)
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                    and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                consts[n.targets[0].id] = n.value.value
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "btn" and n.args):
                continue
            data = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "data"), None)
            if data is None:
                continue
            if isinstance(data, ast.Name) and data.id in consts:
                data = ast.Constant(value=consts[data.id])
            dpre, dstatic = literal_prefix(data)
            if not dpre:
                continue
            key = bkey(dpre if dstatic else dpre)
            ok_kw = next((k.value.value for k in n.keywords if k.arg == "okey" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)), None)
            if ok_kw:
                key = ok_kw                      # کلید شخصی‌سازیِ جدا (btn(..., okey="..."))
            if not key or len(key) < 2:
                continue
            text, tstatic = literal_prefix(n.args[0])
            e = out.setdefault(key, {"key": key, "text": "", "dyn": False, "scope": "admin" if key.split(":")[0] in ("adm", "oadm", "padm") else "user"})
            if not tstatic:                      # فقط ثابت‌نبودن «متن» مانع تغییر متن است (callback_data پویا مهم نیست)
                e["dyn"] = True
            if tstatic and not e["text"]:
                e["text"] = text
            elif not e["text"] and text:
                e["text"] = text.strip()
    items = sorted(out.values(), key=lambda x: (x["scope"] != "user", x["key"]))
    for it in items:
        it["text"] = re.sub(r"\s+", " ", it["text"]).strip()
    return items


if __name__ == "__main__":
    items = scan()
    with open(os.path.join(ROOT, "button_catalog.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    print(len(items), "buttons;", sum(1 for i in items if not i["dyn"]), "static text")
