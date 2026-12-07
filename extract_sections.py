#!/usr/bin/env python3
"""نقشه‌ی «بخش» و «نوع» هر متن ربات برای ویرایش متن‌ها: locales/_sections.json
  بخش = فایل + تابعی که متن در آن به‌کار رفته (متن‌های یک صفحه معمولاً در یک تابع‌اند)
  خط = شماره‌ی خط کد (برای چینش متن‌های یک صفحه به ترتیب نمایش)
  نوع = btn (متن دکمه) | alert (هشدار کوچک callback) | msg (متن پیام؛ ایموجی پریمیوم فقط روی این نوع کار می‌کند)
استفاده:  python3 tools/extract_sections.py   (بعد از افزودن متن‌های جدید به ربات دوباره اجرا شود)
"""
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_strings as xs

ROOT = xs.ROOT
BTN_CALLS = {"btn", "InlineKeyboardButton", "KeyboardButton"}
ALERT_RECV = ("cb", "call", "query", "callback")


def build():
    bot, _web, _p, _m = xs.collect()
    trees, parents, funcs = {}, {}, {}
    for s, loc in bot.items():
        fn, ln = loc.rsplit(":", 1)
        ln = int(ln)
        if fn not in trees:
            t = xs.parse(fn)
            trees[fn] = t
            parents[fn] = {c: p for p in ast.walk(t) for c in ast.iter_child_nodes(p)}
            top = [n for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and isinstance(parents[fn].get(n), (ast.Module, ast.ClassDef))]
            funcs[fn] = top
        sec = f"{fn}:<module>"
        for f in funcs[fn]:
            if f.lineno <= ln <= (f.end_lineno or f.lineno):
                sec = f"{fn}:{f.name}"
                break
        kind = "msg"
        for node in ast.walk(trees[fn]):
            if isinstance(node, ast.Call) and node.lineno == ln and xs.callname(node) in ({"N_", "NW_"} | set(xs.BOT_CALLS)):
                p = parents[fn].get(node)
                while p is not None and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
                    if isinstance(p, ast.Call):
                        nm = xs.callname(p)
                        if nm in BTN_CALLS:
                            kind = "btn"
                            break
                        if nm == "answer" and isinstance(p.func, ast.Attribute) and isinstance(p.func.value, ast.Name) \
                                and p.func.value.id.startswith(ALERT_RECV):
                            kind = "alert"
                            break
                    p = parents[fn].get(p)
                break
        if sec.endswith(":<module>") and "\n" not in s and "<" not in s and len(s.strip()) <= 40:
            kind = "btn"                         # ثابت‌های کوتاه سطح ماژول (N_): برچسب/نام، نه متن پیام
        bot[s] = [sec, kind, ln]
    return bot


def main():
    data = build()
    out = os.path.join(ROOT, "locales", "_sections.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0)
    import collections
    print(len(data), "متن،", len({v[0] for v in data.values()}), "بخش،", dict(collections.Counter(v[1] for v in data.values())))


if __name__ == "__main__":
    main()
