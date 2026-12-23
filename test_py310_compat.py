"""سازگاری با Python 3.10/3.11 (نصب‌کننده 3.10+ را می‌پذیرد، ولی ممکن است با 3.12 تست شود): f-string با نقل‌قول هم‌نوعِ تودرتو،
بک‌اسلش یا کامنت داخل عبارت f-string فقط در 3.12 معتبرند. اجرا: python test_py310_compat.py  (کنار فایل‌ها یا داخل tests/)"""
import ast, glob, io, os, sys, tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE if os.path.exists(os.path.join(HERE, "vpn_service.py")) else os.path.dirname(HERE)
os.chdir(ROOT)
bad = []
for f in sorted(glob.glob("*.py") + glob.glob("tools/*.py") + glob.glob("tests/*.py")):
    src = open(f, encoding="utf-8").read()
    try:
        ast.parse(src, feature_version=(3, 10))
    except SyntaxError as e:
        bad.append((f, e.lineno, "syntax: " + str(e.msg)))
    if sys.version_info < (3, 12):
        continue
    stack = []
    for t in tokenize.generate_tokens(io.StringIO(src).readline):
        T = tokenize.tok_name[t.type]
        if T == "FSTRING_START":
            q = t.string[-3:] if t.string.endswith(('"""', "'''")) else t.string[-1]
            if stack and stack[-1]["in_field"] and stack[-1]["q"][0] == q[0]:
                bad.append((f, t.start[0], "f-string تودرتو با نقل‌قول هم‌نوع"))
            stack.append({"q": q, "in_field": False, "depth": 0})
        elif T == "FSTRING_END":
            stack.pop()
        elif stack:
            top = stack[-1]
            if T == "OP" and t.string == "{":
                top["depth"] += 1
                top["in_field"] = True
            elif T == "OP" and t.string == "}":
                top["depth"] -= 1
                if top["depth"] <= 0:
                    top["in_field"] = False
            elif top["in_field"]:
                if T == "STRING":
                    if t.string.lstrip("rbfuRBFU")[0] == top["q"][0]:
                        bad.append((f, t.start[0], "رشته‌ی هم‌نوع داخل f-string"))
                    if "\\" in t.string:
                        bad.append((f, t.start[0], "بک‌اسلش داخل عبارت f-string"))
                elif T == "COMMENT":
                    bad.append((f, t.start[0], "کامنت داخل f-string"))
assert not bad, "\n".join(map(str, sorted(set(bad))))
print("  ✓ هیچ سینتکس مخصوص Python 3.12 در کد نیست")
print("PY310 COMPAT DONE")
