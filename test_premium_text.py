"""ایموجی پریمیوم داخل متن‌ها (premium_text.py). اجرا: python tests/test_premium_text.py"""
import os, sys
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from premium_text import (bare, check_html, has_premium, kind_of, looks_like_label, norm, placeholders_missing, plain_note, section_of, split_title, strip_tg_emoji, to_html)


def ok(c, n):
    assert c, "FAIL: " + n
    print("  ✓", n)


def ce(off, ln, eid):
    return NS(type="custom_emoji", offset=off, length=ln, custom_emoji_id=eid, url=None)


def ent(t, off, ln, url=None):
    return NS(type=t, offset=off, length=ln, custom_emoji_id=None, url=url)


# بدون entity: متن دست‌نخورده (حتی با تگ تایپ‌شده)
ok(to_html("سلام <b>دنیا</b>", None) == "سلام <b>دنیا</b>", "بدون entity دست‌نخورده")
# ایموجی پریمیوم اول متن
ok(to_html("💳 پرداخت", [ce(0, 2, "5368324170671202286")]) == '<tg-emoji emoji-id="5368324170671202286">💳</tg-emoji> پرداخت', "ایموجی اول متن")
# ایموجی بعد از ایموجی دو‌واحدی (UTF-16): offset باید درست حساب شود
t = "🎁 هدیه 💎 ویژه"
off = len("🎁 هدیه ".encode("utf-16-le")) // 2
ok(to_html(t, [ce(off, 2, "111")]) == '🎁 هدیه <tg-emoji emoji-id="111">💎</tg-emoji> ویژه', "offset یونیکد UTF-16")
# چند ایموجی + بولد تودرتو
t = "🤝 زیرمجموعه‌گیری ✅"
e1 = ce(0, 2, "1"); b = ent("bold", 0, 2 + len(" زیرمجموعه‌گیری")); e2 = ce(len(t.encode("utf-16-le")) // 2 - 1, 1, "2")
out = to_html(t, [e1, b, e2])
ok(out == '<b><tg-emoji emoji-id="1">🤝</tg-emoji> زیرمجموعه‌گیری</b> <tg-emoji emoji-id="2">✅</tg-emoji>', "بولد و ایموجی تودرتو")
ok(check_html(out) == "", "خروجی HTML معتبر")
# لینک
ok(to_html("برو اینجا", [ent("text_link", 4, 5, "https://x.com/?a=1&b=2")]) == 'برو <a href="https://x.com/?a=1&amp;b=2">اینجا</a>', "لینک")
# entity نامعتبر یا شناسه‌ی غیرعددی نادیده گرفته می‌شود
ok(to_html("ab", [ce(5, 2, "1"), ce(0, 1, "abc")]) == "ab", "entity نامعتبر")

# اعتبارسنجی HTML
ok(check_html("<b>سلام</b>") == "", "معتبر")
ok(check_html("<b>سلام") != "", "تگ باز")
ok(check_html("سلام</b>") != "", "تگ بسته‌ی اضافه")
ok(check_html("a < b") != "", "علامت < تنها")
ok(check_html("<script>x</script>") != "", "تگ ناشناخته")
ok(check_html('<tg-emoji emoji-id="1">💳</tg-emoji> x') == "", "tg-emoji معتبر")

# جاهای خالی و تشخیص دکمه
ok(placeholders_missing("مبلغ {amount} و {n}", "مبلغ {amount}") == {"{n}"}, "جای خالی گم‌شده")
ok(placeholders_missing("{a}", "x {a} y") == set(), "جای خالی سالم")
ok(looks_like_label("🤝 زیرمجموعه‌گیری") and not looks_like_label("🤝 <b>زیرمجموعه‌گیری</b>"), "تشخیص برچسب")
ok(not looks_like_label("خط اول\nخط دوم") and not looks_like_label("x" * 60), "پیام چندخطی/بلند برچسب نیست")

# حذف تگ برای دکمه‌ها
s = '<tg-emoji emoji-id="1">💳</tg-emoji> پرداخت'
ok(has_premium(s) and strip_tg_emoji(s) == "💳 پرداخت", "حذف تگ برای دکمه")
ok(strip_tg_emoji("بدون تگ") == "بدون تگ", "بدون تگ")
# جستجوی نرمال‌شده
ok(norm("زیر مجموعه") in norm("🤝 زیرمجموعه\u200cگیری"), "زیر مجموعه ← زیرمجموعه‌گیری")
ok(norm("زبان ها") == norm("زبان\u200cها"), "زبان ها ← زبان‌ها")
ok(norm("پنل های نمایندگی من") in norm("🗂 پنل\u200cهای نمایندگی من"), "پنل‌های نمایندگی من")
ok(norm("كيف پول") == norm("کیف پول"), "ی و ک عربی")
ok(norm("🤝 <b>زیرمجموعه</b>") == norm("🤝 زیرمجموعه"), "تگ HTML نادیده")
# بخش و نوع متن‌ها
import json
srcs = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "locales", "_source.bot.json"), encoding="utf-8"))
title = "🤝 <b>زیرمجموعه\u200cگیری</b>"
ok(kind_of(title) == "msg" and section_of(title) == "handlers_user.py:referral", "عنوان صفحه‌ی زیرمجموعه‌گیری")
mem = [s for s in srcs if section_of(s) == "handlers_user.py:referral"]
ok(len(mem) >= 8 and any("لینک شما" in s for s in mem) and any("{b}" in s for s in mem), "همه‌ی متن‌های همان صفحه")
ok(kind_of("➕ حجم دلخواه") == "btn" and kind_of("🧑\u200d💼 پلن پنل نمایندگی را انتخاب کنید") == "btn", "متن دکمه")
ok(any(kind_of(s) == "alert" for s in srcs), "هشدار callback")
ok(bare("🧑\u200d💼 خرید پنل نمایندگی") == bare("🧑\u200d💼 <b>خرید پنل نمایندگی</b>"), "تطبیق نام دکمه با عنوان صفحه")
# نقشه‌ی بخش‌ها با کد هم‌خوان است
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import extract_sections
cur = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "locales", "_sections.json"), encoding="utf-8"))
ok(cur == extract_sections.build(), "locales/_sections.json با کد هم‌خوان است (python3 tools/extract_sections.py)")
import text_index
ok(text_index.SOURCES == srcs and text_index.SECTIONS == cur, "text_index.py با کد و locales هم‌خوان است")
# عنوان پلن با ایموجی پریمیوم ← آیکون دکمه
ok(split_title("🔥 ۱۰ گیگ یک ماهه", [ce(0, 2, "111")]) == ("۱۰ گیگ یک ماهه", "111"), "ایموجی اول عنوان")
mid = "۱۰ گیگ 🔥 یک ماهه"; off = len("۱۰ گیگ ".encode("utf-16-le")) // 2
ok(split_title(mid, [ce(off, 2, "222")]) == ("۱۰ گیگ یک ماهه", "222"), "ایموجی وسط عنوان (فاصله‌ی دوتایی جمع می‌شود)")
two = "🔥 ۱۰ گیگ 💎"; off2 = len("🔥 ۱۰ گیگ ".encode("utf-16-le")) // 2
ok(split_title(two, [ce(off2, 2, "9"), ce(0, 2, "1")]) == ("۱۰ گیگ 💎", "1"), "فقط اولین ایموجی آیکون می‌شود")
ok(split_title("  ۱۰ گیگ ", None) == ("۱۰ گیگ", ""), "بدون ایموجی پریمیوم")
ok(plain_note('<tg-emoji emoji-id="1">🇺🇸</tg-emoji> مولتی <b>لوکیشن</b>') == "🇺🇸 مولتی لوکیشن", "یادداشت برای مینی‌اپ")
ok(plain_note(None) == "" and plain_note("ساده") == "ساده", "یادداشت خالی/ساده")
print("PREMIUM TEXT DONE")
