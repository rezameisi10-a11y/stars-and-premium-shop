"""تعریف مشترک تنظیمات قابل ویرایش (برای پنل وب و پنل داخل ربات).

هر گروه: (gid, عنوان, مجوز لازم, [(key, label, type, help)])
type: text | number | bool | textarea | secret | url | json | select:a|b|c
"""
import json
import re

from i18n import N_, NW_

GROUPS = [
    ("ai", N_("پشتیبان هوشمند (AI)"), "settings", [
        ("ai_enabled", N_("روشن کردن پشتیبان هوشمند"), "bool", N_("بعد از وارد کردن کلید API، دکمه‌ی «🤖 پشتیبان هوشمند» در منوی کاربران ظاهر می‌شود")),
        ("ai_provider", N_("نوع سرویس هوش مصنوعی"), "select:openai|anthropic|gemini", N_("openai = هر سرویس سازگار با OpenAI (OpenAI، OpenRouter، Groq، DeepSeek و ...) · gemini = Google Gemini (کلید AI Studio، آدرس را خالی بگذارید) · anthropic = Claude")),
        ("ai_api_key", N_("کلید API"), "secret", N_("از پنل سرویس‌دهنده بگیرید؛ در پرامپت و لاگ نمی‌آید")),
        ("ai_base_url", N_("آدرس API (اختیاری)"), "url", N_("خالی = آدرس پیش‌فرض سرویس. مثال OpenRouter: https://openrouter.ai/api/v1")),
        ("ai_model", N_("نام مدل (اختیاری)"), "text", N_("خالی = مدل ارزان پیش‌فرض (gpt-4o-mini یا claude-haiku-5-5)")),
        ("ai_business", N_("اطلاعات کسب‌وکار شما برای هوش مصنوعی"), "textarea", N_("هرچه می‌خواهید هوش مصنوعی بداند: معرفی، قوانین، زمان پاسخ، گارانتی، آموزش اتصال، سؤال‌های پرتکرار ...")),
        ("ai_rules", N_("دستورهای اضافه (لحن و محدودیت‌ها)"), "textarea", N_("مثال: همیشه محترمانه و صمیمی؛ هرگز قول تخفیف نده")),
        ("ai_vision", N_("تحلیل عکس مشکل (اسکرین‌شات)"), "bool", N_("کاربر می‌تواند عکس خطا را بفرستد و هوش مصنوعی آن را تحلیل می‌کند. نیاز به مدل دارای قابلیت دیدن عکس (gpt-4o-mini، Gemini، Claude و ...)؛ هزینه‌ی توکن بیشتر")),
        ("ai_daily_user", N_("سقف پرسش روزانه‌ی هر کاربر"), "number", N_("۰ = بدون سقف؛ برای مهار هزینه")),
        ("ai_daily_total", N_("سقف پرسش روزانه‌ی کل ربات"), "number", N_("۰ = بدون سقف")),
        ("ai_max_tokens", N_("حداکثر طول پاسخ (توکن)"), "number", N_("پیش‌فرض ۶۰۰")),
    ]),
    ("general", N_("عمومی"), "settings", [
        ("shop_name", N_("نام فروشگاه"), "text", ""),
        ("support_username", N_("یوزرنیم پشتیبانی (بدون @)"), "text", ""),
        ("tickets_on", N_("تیکت پشتیبانی داخل ربات"), "bool", N_("کاربر از بخش پشتیبانی تیکت می‌سازد و شما از «تیکت‌ها» در پنل مدیریت جواب می‌دهید")),
        ("tickets_max_open", N_("حداکثر تیکت بازِ هر کاربر"), "number", N_("مثال: ۳")),
        ("maintenance", N_("حالت تعمیر (ربات برای کاربران بسته می‌شود)"), "bool", N_("ادمین‌ها همچنان دسترسی دارند")),
        ("force_join", N_("عضویت اجباری در کانال"), "bool", N_("ربات باید ادمین کانال باشد")),
        ("admin_notify_orders", N_("اعلان هر سفارش پرداخت‌شده به ادمین‌ها"), "bool", ""),
        ("audit_notify", N_("اعلان اقدام‌های ادمین (تأیید/رد رسید، تغییر موجودی، مسدودی) به سایر ادمین‌ها"), "bool", ""),
        ("default_lang", N_("زبان پیش‌فرض ربات"), "text", N_("کد زبان، مثلاً fa یا en (از بخش «زبان‌ها» می‌توانید زبان جدید اضافه کنید)")),
        ("web_default_lang", N_("زبان پیش‌فرض پنل وب"), "text", N_("کد زبان، مثلاً fa یا en")),
        ("lang_prompt", N_("نمایش انتخاب زبان به کاربر جدید"), "bool", ""),
        ("premium_emoji_enabled", N_("فعال بودن ایموجی پریمیوم روی دکمه‌ها"), "bool",
         N_("فقط وقتی کار می‌کند که مالک ربات تلگرام پریمیوم داشته باشد")),
    ]),
    ("referral", N_("زیرمجموعه‌گیری و ضدتقلب"), "settings", [
        ("referral_text", N_("متن بالای صفحه‌ی زیرمجموعه‌گیری"), "textarea", N_("عنوان + توضیح + جایزه. خالی = متن پیش‌فرض. جای‌خالی‌ها: {pct} درصد پورسانت، {bonus} جایزه‌ی ثابت (تومان). HTML ساده و ایموجی پریمیوم مجاز است")),
        ("referral_t_count", N_("گزینه ۱ — متن تعداد دعوت‌شده‌ها"), "textarea", N_("خالی = «👥 تعداد دعوت‌شده‌ها: {n}». {n} = عدد. ایموجی پریمیوم مجاز است")),
        ("referral_t_active", N_("گزینه ۲ — متن تأییدشده"), "textarea", N_("خالی = «✅ تأییدشده: {n}». {n} = عدد. ایموجی پریمیوم مجاز است")),
        ("referral_t_earned", N_("گزینه ۳ — متن مجموع پورسانت"), "textarea", N_("خالی = «💰 مجموع پورسانت: {n} تومان». {n} = مبلغ. ایموجی پریمیوم مجاز است")),
        ("referral_t_link", N_("گزینه ۴ — متن لینک شما"), "textarea", N_("خالی = «🔗 لینک شما:». بالای لینک می‌آید؛ خود لینک خودکار است. ایموجی پریمیوم مجاز است")),
        ("referral_percent", N_("درصد پورسانت از سفارش زیرمجموعه (٪)"), "number", N_("از مبلغ هر سفارش تحویل‌شده؛ ۰ = غیرفعال")),
        ("referral_join_bonus", N_("جایزه‌ی ثابت هر زیرمجموعه‌ی تأییدشده (تومان)"), "number", N_("بعد از تأیید عضویت در کانال و گذشت مدت نگهداری؛ ۰ = غیرفعال")),
        ("referral_require_join", N_("شرط عضویت در کانال برای فعال‌شدن جایزه"), "bool",
         N_("نیاز به روشن بودن «عضویت اجباری» و ادمین بودن ربات در کانال")),
        ("referral_recheck_join", N_("بررسی دوباره‌ی عضویت هنگام واریز هر جایزه"), "bool",
         N_("اگر زیرمجموعه کانال را ترک کرده باشد جایزه داده نمی‌شود")),
        ("referral_hold_hours", N_("مدت نگهداری جایزه قبل از واریز (ساعت)"), "number", N_("۰ = فوری. مثلاً ۲۴ برای جلوگیری از تقلب")),
        ("referral_min_order", N_("حداقل مبلغ سفارش برای پورسانت (تومان)"), "number", ""),
        ("referral_max_per_day", N_("حداکثر زیرمجموعه‌ی جدید در روز برای هر معرف"), "number", N_("۰ = نامحدود")),
        ("ref_cfg_on", N_("جایزه‌ی کانفیگ برای زیرمجموعه‌گیری (روشن/خاموش)"), "bool", N_("خاموش = هیچ کانفیگ هدیه‌ای داده نمی‌شود")),
        ("ref_cfg_every", N_("جایزه‌ی کانفیگ: به ازای هر چند زیرمجموعه‌ی تأییدشده؟"), "number", N_("۰ = غیرفعال. مثلاً ۵ یعنی با هر ۵ دعوت یک کانفیگ هدیه")),
        ("ref_cfg_plan", N_("جایزه‌ی کانفیگ: شماره‌ی پلن (فقط برای تعیین پنل ساخت)"), "number", N_("شماره‌ی پلن را از بخش محصولات VPN ببینید؛ سرویس روی پنل همین پلن ساخته می‌شود")),
        ("ref_cfg_gb", N_("جایزه‌ی کانفیگ: حجم (گیگابایت)"), "number", N_("۰ = نامحدود")),
        ("ref_cfg_days", N_("جایزه‌ی کانفیگ: مدت (روز)"), "number", N_("۰ = بدون انقضا")),
    ]),
    ("rates", N_("نرخ لحظه‌ای تون و دلار (API)"), "pricing", [
        ("rate_auto", N_("بروزرسانی خودکار نرخ‌ها از API"), "bool", N_("اگر خاموش باشد از نرخ‌های دستی استفاده می‌شود")),
        ("rate_interval_sec", N_("فاصله‌ی بروزرسانی (ثانیه)"), "number", N_("حداقل ۳۰")),
        ("rate_max_age_min", N_("حداکثر عمر مجاز نرخ (دقیقه)"), "number", N_("اگر API بیشتر از این خراب بماند به ادمین هشدار داده می‌شود و نرخ دستی جایگزین می‌شود")),
        ("usd_api_url", N_("آدرس API قیمت دلار/تتر"), "url", N_("مثال: آدرس هر سرویسی که قیمت را به‌صورت JSON می‌دهد")),
        ("usd_api_path", N_("مسیر مقدار در JSON (دلار)"), "text", N_("مثال: data.price یا result.0.last یا [0].price یا برای لیست‌ها [symbol=USDT_IRT].price")),
        ("usd_api_method", N_("متد درخواست API دلار"), "select:GET|POST", ""),
        ("usd_api_body", N_("بدنه‌ی درخواست POST دلار (JSON)"), "json", N_('مثال نوبیتکس: {"srcCurrency":"usdt","dstCurrency":"rls"}')),
        ("usd_api_headers", N_("هدرهای API دلار (JSON)"), "json", N_('مثال: {"Authorization":"Bearer KEY"}')),
        ("usd_api_unit", N_("واحد قیمت دلار در API"), "select:auto|toman|rial", N_("خودکار = ربات از آدرس و بزرگی عدد تشخیص می‌دهد (پیشنهادی)")),
        ("usd_spread_percent", N_("درصد اضافه/کم روی نرخ دلار (٪)"), "number", N_("برای شبیه‌سازی کارمزد خرید؛ می‌تواند ۰ باشد")),
        ("usdt_toman", N_("نرخ دستی/پشتیبان هر دلار-تتر (تومان)"), "number", N_("وقتی API در دسترس نیست یا خاموش است استفاده می‌شود")),
        ("ton_api_url", N_("آدرس API قیمت تون"), "url", ""),
        ("ton_api_path", N_("مسیر مقدار در JSON (تون)"), "text", N_("مثال: price یا data.TON.quote.USD.price")),
        ("ton_api_method", N_("متد درخواست API تون"), "select:GET|POST", ""),
        ("ton_api_body", N_("بدنه‌ی درخواست POST تون (JSON)"), "json", ""),
        ("ton_api_headers", N_("هدرهای API تون (JSON)"), "json", ""),
        ("ton_api_unit", N_("واحد قیمت تون در API"), "select:auto|toman|rial|usd", N_("خودکار = تشخیص از آدرس و بزرگی عدد (پیشنهادی). اگر دلار باشد با نرخ دلار بالا به تومان تبدیل می‌شود")),
        ("ton_spread_percent", N_("درصد اضافه/کم روی نرخ تون (٪)"), "number", ""),
        ("ton_toman", N_("نرخ دستی/پشتیبان هر تون (تومان)"), "number", ""),
    ]),
    ("pricing", N_("قیمت‌گذاری و سود"), "pricing", [
        ("price_mode_stars", N_("روش محاسبه‌ی قیمت تمام‌شده‌ی استارز"), "select:manual|usd|ton_fixed|ton_api|marketapp",
         N_("manual = تومان هر ستاره · usd = دلار هر ستاره × نرخ دلار · ton_fixed = تون هر ستاره × نرخ تون · ton_api = قیمت از API دلخواه (فراگمنت/تلگرام) · marketapp = قیمت زنده از Marketapp (گروه «Marketapp»)")),
        ("star_buy_rate", N_("قیمت تمام‌شده هر ستاره (تومان) — حالت manual"), "number", ""),
        ("star_usd_price", N_("قیمت هر ستاره به دلار — حالت usd"), "number", N_("مثلاً 0.015")),
        ("star_ton_price", N_("قیمت هر ستاره به تون — حالت ton_fixed"), "number", N_("مثلاً 0.005")),
        ("frag_stars_url", N_("آدرس API قیمت استارز به تون (فراگمنت/تلگرام)"), "url", N_("می‌توانید {qty} را برای تعداد ستاره بگذارید")),
        ("frag_stars_method", N_("متد درخواست (استارز)"), "select:GET|POST", ""),
        ("frag_stars_headers", N_("هدرها (JSON)"), "json", ""),
        ("frag_stars_body", N_("بدنه‌ی درخواست POST (JSON، می‌تواند {qty} داشته باشد)"), "json", ""),
        ("frag_stars_path", N_("مسیر مقدار در JSON پاسخ"), "text", ""),
        ("frag_stars_unit", N_("واحد مقدار پاسخ"), "select:ton|nano|usd|toman", N_("nano = نانوتون (۱۰⁹ نانو = ۱ تون)")),
        ("price_mode_premium", N_("روش محاسبه‌ی قیمت تمام‌شده‌ی پریمیوم"), "select:stars|usd|ton_fixed|ton_api|marketapp",
         N_("stars = معادل ستاره‌ی پریمیوم (۱۰۰۰/۱۵۰۰/۲۵۰۰) × قیمت ستاره · بقیه مثل استارز")),
        ("premium_usd_3", N_("پریمیوم ۳ ماهه به دلار"), "number", ""),
        ("premium_usd_6", N_("پریمیوم ۶ ماهه به دلار"), "number", ""),
        ("premium_usd_12", N_("پریمیوم ۱۲ ماهه به دلار"), "number", ""),
        ("premium_ton_3", N_("پریمیوم ۳ ماهه به تون"), "number", ""),
        ("premium_ton_6", N_("پریمیوم ۶ ماهه به تون"), "number", ""),
        ("premium_ton_12", N_("پریمیوم ۱۲ ماهه به تون"), "number", ""),
        ("frag_premium_url", N_("آدرس API قیمت پریمیوم به تون (فراگمنت/تلگرام)"), "url", N_("می‌توانید {months} را برای تعداد ماه بگذارید")),
        ("frag_premium_method", N_("متد درخواست (پریمیوم)"), "select:GET|POST", ""),
        ("frag_premium_headers", N_("هدرها (JSON)"), "json", ""),
        ("frag_premium_body", N_("بدنه‌ی درخواست POST (JSON، می‌تواند {months} داشته باشد)"), "json", ""),
        ("frag_premium_path", N_("مسیر مقدار در JSON پاسخ"), "text", ""),
        ("frag_premium_unit", N_("واحد مقدار پاسخ"), "select:ton|nano|usd|toman", ""),
        ("price_cache_sec", N_("مدت نگهداری قیمت‌های API (ثانیه)"), "number", N_("حداقل ۳۰")),
        ("margin_percent", N_("درصد سود پایه (٪) — مخفی از کاربر"), "number", N_("کاربر فقط قیمت نهایی را می‌بیند")),
        ("margin_stars", N_("درصد سود مخصوص استارز (٪)"), "text", N_("خالی = همان سود پایه")),
        ("margin_premium", N_("درصد سود مخصوص پریمیوم (٪)"), "text", N_("خالی = همان سود پایه")),
        ("margin_gift", N_("درصد سود مخصوص گیفت (٪)"), "text", N_("خالی = همان سود پایه")),
        ("fee_fixed", N_("کارمزد ثابت هر سفارش (تومان)"), "number", N_("به قیمت نهایی اضافه می‌شود؛ مخفی از کاربر")),
        ("round_step", N_("گرد کردن قیمت نهایی به بالا تا مضرب (تومان)"), "number", N_("مثلاً ۱۰۰۰ یا ۵۰۰ یا ۱۰۰۰۰")),
        ("min_price", N_("حداقل قیمت هر محصول (تومان)"), "number", ""),
        ("price_unit", N_("واحد نمایش قیمت به کاربر"), "select:toman|rial|both", N_("rial = ۱۰ برابر تومان · both = هر دو")),
        ("show_usdt_price", N_("نمایش معادل تتر (USDT) کنار قیمت"), "bool", N_("با نرخ دلار/تتر فعلی؛ اگر نرخ در دسترس نباشد نمایش داده نمی‌شود")),
        ("show_ton_price", N_("نمایش معادل تون (TON) کنار قیمت"), "bool", N_("با نرخ تون فعلی")),
        ("pay_step", N_("مرحله‌ی «پرداخت» جدا در خرید"), "bool", N_("روشن: بعد از انتخاب گیرنده، خلاصه‌ی سفارش با کیف پول / کد تخفیف / دکمه‌ی «پرداخت» (کارت، درگاه، تون، تتر) نشان داده می‌شود · خاموش: همه‌ی روش‌ها یک‌جا")),
        ("min_topup", N_("حداقل شارژ کیف پول (تومان)"), "number", ""),
        ("max_topup", N_("حداکثر شارژ کیف پول (تومان)"), "number", ""),
    ]),
    ("delivery", N_("تحویل خودکار (استارز/پریمیوم)"), "pricing", [
        ("deliver_stars_mode", N_("روش تحویل استارز"), "select:manual|api|marketapp",
         N_("manual = صف دستی ادمین · api = ارسال خودکار از طریق API سرویس‌دهنده · marketapp = خرید خودکار از Fragment با Marketapp و کیف پول TON (گروه «Marketapp») — Bot API تلگرام امکان ارسال استارز ندارد")),
        ("deliver_premium_mode", N_("روش تحویل پریمیوم"), "select:bot|api|manual|marketapp",
         N_("bot = از موجودی ستاره ربات (Bot API) · api = سرویس‌دهنده · manual = دستی · marketapp = خرید از Fragment با Marketapp")),
        ("deliver_gift_mode", N_("روش ارسال گیفت"), "select:auto|manual",
         N_("auto = ارسال خودکار با موجودی ستاره ربات · manual = سفارش وارد صف می‌شود و ادمین دستی می‌فرستد (یا از کارت سفارش «ارسال خودکار با ستاره ربات» را می‌زند)")),
        ("prov_stars_url", N_("آدرس API ارسال استارز"), "url", N_("متغیرها: {username} {user_id} {qty} {order_id}")),
        ("prov_stars_method", N_("متد (ارسال استارز)"), "select:POST|GET", ""),
        ("prov_stars_headers", N_("هدرها (JSON)"), "json", N_('مثال: {"X-API-Key":"KEY"}')),
        ("prov_stars_body", N_("بدنه‌ی درخواست (JSON)"), "json", N_('مثال: {"username":"{username}","amount":{qty},"ref":"{order_id}"}')),
        ("prov_stars_okpath", N_("مسیر وضعیت موفقیت در پاسخ"), "text", N_("خالی = فقط کد HTTP ۲xx کافی است")),
        ("prov_stars_okvalue", N_("مقدار موفقیت"), "text", N_("مثلاً true یا ok یا success؛ خالی = هر مقدار غیرخالی/true")),
        ("prov_premium_url", N_("آدرس API ارسال پریمیوم"), "url", N_("متغیرها: {username} {user_id} {months} {order_id}")),
        ("prov_premium_method", N_("متد (ارسال پریمیوم)"), "select:POST|GET", ""),
        ("prov_premium_headers", N_("هدرها (JSON)"), "json", ""),
        ("prov_premium_body", N_("بدنه‌ی درخواست (JSON)"), "json", ""),
        ("prov_premium_okpath", N_("مسیر وضعیت موفقیت در پاسخ"), "text", ""),
        ("prov_premium_okvalue", N_("مقدار موفقیت"), "text", ""),
        ("prov_timeout", N_("مهلت پاسخ API (ثانیه)"), "number", ""),
        ("prov_balance_url", N_("آدرس API موجودی حساب سرویس‌دهنده (اختیاری)"), "url", ""),
        ("prov_balance_headers", N_("هدرهای API موجودی (JSON)"), "json", ""),
        ("prov_balance_path", N_("مسیر مقدار موجودی در JSON"), "text", ""),
        ("prov_balance_low", N_("هشدار موجودی کم سرویس‌دهنده (کمتر از)"), "number", N_("۰ = غیرفعال")),
        ("star_alert_threshold", N_("هشدار کمبود موجودی ستاره ربات (کمتر از)"), "number", N_("۰ = غیرفعال")),
        ("deliver_max_attempts", N_("امنیت تحویل: حداکثر تلاش ناموفق خودکار برای هر سفارش"), "number", N_("پس از آن فقط ادمین می‌تواند دستی دوباره بزند. پیشنهاد: ۲")),
        ("deliver_user_day_max", N_("امنیت تحویل: سقف تحویل خودکار هر کاربر در ۲۴ ساعت"), "number", N_("بیشتر از آن سفارش برای بررسی دستی نگه داشته می‌شود · ۰ = بدون سقف · پیشنهاد: ۵")),
        ("deliver_max_stars", N_("امنیت تحویل: سقف استارز در یک سفارشِ خودکار"), "number", N_("سفارش بزرگ‌تر برای تأیید دستی نگه داشته می‌شود · ۰ = بدون سقف")),
        ("deliver_day_max_stars", N_("امنیت تحویل: سقف کل استارز خودکار در ۲۴ ساعت"), "number", N_("۰ = بدون سقف")),
        ("deliver_dup_min", N_("امنیت تحویل: ضد سفارش تکراری (دقیقه)"), "number", N_("اگر همان گیرنده با همان نوع و تعداد در این بازه تحویل گرفته باشد، سفارش جدید دستی بررسی می‌شود · ۰ = غیرفعال · پیشنهاد: ۱۰")),
        ("deliver_breaker_n", N_("امنیت تحویل: توقف خودکار پس از چند شکست/نامشخص پشت‌سرهم"), "number", N_("۰ = غیرفعال · پیشنهاد: ۳")),
        ("deliver_pause_min", N_("امنیت تحویل: مدت توقف (دقیقه)"), "number", N_("در توقف، سفارش‌ها به صف دستی می‌روند؛ ادمین با دکمه‌ی «از سرگیری» زودتر ادامه می‌دهد")),
    ]),
    ("marketapp", N_("Marketapp (قیمت و خرید خودکار از Fragment)"), "pricing", [
        ("mapp_token", N_("توکن API مارکت‌اپ (Authorization)"), "secret", N_("بدون پیشوند Bearer؛ از ربات/سایت Marketapp می‌گیرید")),
        ("mapp_base_url", N_("آدرس پایه‌ی API"), "url", N_("پیش‌فرض https://api.marketapp.org")),
        ("mapp_currency", N_("ارز پرداخت خرید"), "select:GRAM|TON|USDT", N_("مثل مستندات: GRAM؛ برای USDT تراکنش باید از همان کیف پولی فرستاده شود که توکن با آن ساخته شده")),
        ("mapp_price_field", N_("فیلد قیمت برای محاسبه‌ی هزینه"), "select:usd|ton", N_("usd = دلار × نرخ دلار · ton = تون × نرخ تون (نرخ‌ها از گروه «نرخ لحظه‌ای»)")),
        ("mapp_check_recipient", N_("بررسی وجود گیرنده قبل از خرید"), "bool", N_("از endpoint recipient استفاده می‌کند؛ پیشنهاد: روشن")),
        ("mapp_wallet_version", N_("نسخه‌ی کیف پول TON"), "select:v5r1|v4r2", N_("Tonkeeper جدید = v5r1؛ آدرس مشتق‌شده را در «تست کیف پول» با آدرس کیف پولتان تطبیق دهید")),
        ("mapp_wallet_mnemonic", N_("عبارت بازیابی ۲۴ کلمه‌ای کیف پول داغ"), "secret", N_("فقط یک کیف پول جدا با موجودی کم؛ کلمات با فاصله. در دیتابیس/بکاپ ذخیره می‌شود — بکاپ‌ها را خصوصی نگه دارید")),
        ("mapp_wallet_address", N_("آدرس کیف پول (اختیاری، برای تطبیق ایمن)"), "text", N_("اگر پر شود و با آدرس مشتق‌شده نخواند، هیچ تراکنشی امضا نمی‌شود")),
        ("mapp_toncenter_url", N_("آدرس API توِن‌سنتر"), "url", N_("پیش‌فرض https://toncenter.com؛ کلید از گروه «درگاه‌ها» (toncenter_key)")),
        ("mapp_max_ton", N_("سقف ایمنی مبلغ هر تراکنش (TON)"), "number", N_("تراکنش بزرگ‌تر امضا نمی‌شود؛ ۰ = بدون سقف (پیشنهاد نمی‌شود)")),
    ]),
    ("gateways", N_("درگاه‌ها و روش‌های پرداخت"), "settings", [
        ("pm_wallet", N_("پرداخت با کیف پول"), "bool", ""),
        ("pm_card", N_("کارت به کارت"), "bool", ""),
        ("pm_zarinpal", N_("درگاه بانکی (زرین‌پال)"), "bool", N_("نیاز به مرچنت‌کد و آدرس عمومی (دامنه)")),
        ("pm_ton", N_("پرداخت با TON"), "bool", ""),
        ("pm_usdt", N_("پرداخت با USDT (TRC20)"), "bool", ""),
        ("pm_stars", N_("پرداخت با استارز تلگرام (خرید همه‌ی محصولات و شارژ کیف پول؛ مبلغ تومان با نرخ ستاره تبدیل می‌شود)"), "bool", ""),
        ("card_number", N_("شماره کارت"), "text", ""),
        ("card_owner", N_("نام صاحب کارت"), "text", ""),
        ("card_note", N_("توضیح اضافه زیر شماره کارت"), "textarea", ""),
        ("rc_auto_on", N_("تأیید خودکار رسید کارت‌به‌کارت (بازبینی بعداً)"), "bool", N_("رسید که رسید، سرویس بلافاصله تحویل می‌شود و رسید در «بازبینی رسیدها» می‌ماند؛ جعلی = قطع سرویس · ریسک مالی دارد، سقف‌های زیر را تنظیم کنید")),
        ("rc_auto_max", N_("تأیید خودکار: سقف مبلغ هر رسید (تومان)"), "number", N_("رسید بالاتر از این مبلغ دستی بررسی می‌شود؛ ۰ = بدون سقف (پیشنهاد نمی‌شود)")),
        ("rc_auto_min_orders", N_("تأیید خودکار: حداقل خرید موفق قبلی کاربر"), "number", N_("۰ = همه‌ی کاربران؛ ۱ = فقط کسی که قبلاً خرید کرده")),
        ("rc_auto_open_max", N_("تأیید خودکار: حداکثر رسید بازبینی‌نشده‌ی هر کاربر"), "number", N_("وقتی کاربر به این تعداد رسید بازبینی‌نشده رسید، رسید بعدی‌اش دستی می‌شود")),
        ("rc_auto_wallet", N_("تأیید خودکار: شامل شارژ کیف پول هم بشود"), "bool", N_("اگر رسید جعلی باشد و کاربر موجودی را خرج کرده باشد، فقط باقی‌مانده کسر می‌شود")),
        ("rc_fake_text", N_("متن پیام به کاربرِ رسید جعلی"), "textarea", N_("خالی = متن پیش‌فرض ربات (به زبان کاربر). {pid} = کد پرداخت؛ HTML ساده مجاز است")),
        ("rc_warn_text", N_("متن «هشدار جدی» به کاربر"), "textarea", N_("خالی = متن پیش‌فرض؛ با دکمه‌ی ⚠️ بعد از زدن «جعلی» ارسال می‌شود")),
        ("rc_auto_ban", N_("رسید جعلی: کاربر مسدود شود"), "bool", ""),
        ("card_protect", N_("جلوگیری از اسکرین‌شات و فوروارد پیام شماره کارت"), "bool", N_("پیام شماره کارت با «محتوای محافظت‌شده» ارسال می‌شود")),
        ("zarinpal_merchant", N_("مرچنت‌کد زرین‌پال"), "secret", ""),
        ("ton_wallet", N_("آدرس کیف پول TON"), "text", N_("کاربر باید کد پرداخت را در Comment بنویسد")),
        ("toncenter_key", N_("کلید API توِن‌سنتر (اختیاری)"), "secret", ""),
        ("usdt_wallet", N_("آدرس کیف پول USDT شبکه TRC20 (ترون)"), "text", ""),
        ("trongrid_key", N_("کلید API ترون‌گرید (اختیاری)"), "secret", ""),
        ("pay_timeout_min", N_("مهلت پرداخت (دقیقه)"), "number", N_("حداقل ۵")),
    ]),
    ("sms", N_("تأیید خودکار پیامکی (کارت‌به‌کارت)"), "settings", [
        ("sms_on", N_("روشن کردن تأیید خودکار با پیامک بانک"), "bool", N_("اپ فورواردر پیامک روی گوشی‌ای که پیامک بانک می‌آید نصب می‌شود و هر پیامک را به ربات می‌فرستد؛ پرداخت کارت‌به‌کارتِ هم‌مبلغ خودکار تأیید می‌شود. لینک و QR: پنل وب ← تأیید پیامکی")),
        ("sms_unique", N_("مبلغ یکتا برای هر پرداخت کارتی (چند تومان اضافه)"), "bool", N_("برای هر پرداخت مبلغ منحصربه‌فرد ساخته می‌شود (مثلاً ۵۰٬۰۰۰ ← ۵۰٬۲۳۴) تا پیامک بانک دقیقاً به همان پرداخت وصل شود. مبلغ اضافه به سود فروشگاه می‌ماند و اعتبار/سفارش طبق مبلغ اصلی ثبت می‌شود."))        ,
        ("sms_unique_max", N_("حداکثر مبلغ اضافه‌ی یکتا (تومان)"), "number", N_("پیش‌فرض ۹۹۹؛ بین ۱۰ تا ۹۹۹۹")),
        ("sms_senders", N_("شماره/نام فرستنده‌ی مجاز پیامک بانک"), "text", N_("چند مورد را با کاما جدا کنید (مثل 3000xxxx, Saman)؛ خالی = هر فرستنده‌ای (امنیت کمتر)")),
        ("sms_unit", N_("واحد مبلغ در پیامک بانک"), "select:rial|toman", N_("بانک‌های ایرانی معمولاً ریال می‌نویسند؛ اگر کنار عدد «تومان» یا «ریال» باشد خودش تشخیص داده می‌شود")),
        ("sms_window_min", N_("پرداخت تا چند دقیقه‌ی پیش از پیامک ساخته شده باشد"), "number", N_("پیش‌فرض ۱۲۰؛ حداقل ۵")),
        ("sms_max", N_("سقف مبلغ تأیید خودکار پیامکی (تومان)"), "number", N_("۰ = بدون سقف؛ مبلغ بالاتر دستی تأیید می‌شود")),
        ("sms_notify_unmatched", N_("اطلاع به ادمین وقتی پیامک واریز با هیچ پرداختی نخواند"), "bool", ""),
    ]),
    ("group", N_("گروه گزارش‌ها (تاپیک‌ها، گزارش شبانه، بکاپ)"), "settings", [
        ("grp_enabled", N_("فعال بودن ارسال به گروه"), "bool", N_("ابتدا ربات را به گروه اضافه و ادمین کنید، سپس داخل گروه /connect بفرستید")),
        ("grp_chat_id", N_("آیدی عددی گروه"), "text", N_("با /connect داخل گروه خودکار پر می‌شود؛ معمولاً با -100 شروع می‌شود")),
        ("grp_ev_receipts", N_("ارسال رسیدهای کارت‌به‌کارت"), "bool", N_("تاپیک «رسیدها»؛ ادمین‌ها همان‌جا تأیید/رد می‌کنند")),
        ("grp_ev_sales", N_("ارسال خریدها، تحویل سفارش و شارژ کیف پول"), "bool", N_("تاپیک «فروش»")),
        ("grp_ev_users", N_("ارسال کاربران جدید"), "bool", N_("تاپیک «کاربران جدید»")),
        ("grp_ev_alerts", N_("ارسال هشدارها و خطاها"), "bool", N_("تحویل ناموفق، موجودی کم ستاره/سرویس‌دهنده و ...")),
        ("grp_report_on", N_("گزارش شبانه"), "bool", N_("فروش، سود خالص، کاربران جدید و ... در تاپیک «گزارش شبانه»")),
        ("grp_report_time", N_("ساعت ارسال گزارش شبانه (وقت تهران)"), "text", N_("مثال: 23:55")),
        ("grp_backup_hours", N_("ارسال بکاپ هر چند ساعت یک‌بار (۰ = خاموش)"), "number", N_("فایل بکاپ در تاپیک «بکاپ» فرستاده می‌شود؛ گروه باید خصوصی باشد")),
        ("grp_backup_env", N_("همراه بکاپ فایل .env (توکن‌ها) هم ارسال شود"), "bool", N_("پیشنهاد نمی‌شود؛ توکن‌ها در اختیار اعضای گروه قرار می‌گیرد")),
    ]),
    ("miniapp", N_("مینی‌اپ تلگرام"), "settings", [
        ("miniapp_enabled", N_("فعال بودن مینی‌اپ"), "bool", N_("نیاز به آدرس عمومی HTTPS (همان PUBLIC_URL/دامنه‌ی پنل). همه‌ی کارهای کاربر در ربات داخل مینی‌اپ هم هست و ادمین‌ها با یک دکمه وارد پنل کامل مدیریت می‌شوند")),
        ("miniapp_ai_on", N_("پشتیبان هوشمند داخل مینی‌اپ"), "bool", N_("روشن: صفحه‌ی پشتیبانی مینی‌اپ دکمه‌ی چت با پشتیبان هوشمند دارد (فقط وقتی «پشتیبان هوشمند» ربات هم روشن و کلید API وارد شده باشد)")),
        ("miniapp_menu_button", N_("دکمه‌ی مینی‌اپ کنار کادر پیام (Menu Button)"), "bool", N_("به‌جای دکمه‌ی پیش‌فرض منوی ربات، دکمه‌ی باز کردن مینی‌اپ نشان داده می‌شود")),
        ("miniapp_title", N_("متن دکمه‌ی مینی‌اپ"), "text", N_("مثال: 🛍 فروشگاه")),
        ("miniapp_skin", N_("ظاهر پیش‌فرض مینی‌اپ"), "select:a|b|c|d|e|f|g|h|i|j|k|l|m|n|o|p|q", N_("ظاهر مینی‌اپ برای همه‌ی کاربران. ظاهرهای نئون شب، مینیمال روشن، زرین لوکس، آب‌نباتی شاد و همه‌ی ظاهرهای متحرک حالت روز/شب ثابت دارند")),
        ("miniapp_skin_pick", N_("اجازه‌ی تغییر ظاهر و حالت شب/روز به کاربر"), "bool", N_("خاموش (پیش‌فرض): کاربر نمی‌تواند ظاهر یا حالت شب/روز را عوض کند و همه همان ظاهر انتخابی شما را می‌بینند. روشن: دکمه‌ی 🎨 و ☀️/🌙 نمایش داده می‌شود")),
        ("miniapp_mode", N_("حالت شب/روز مینی‌اپ"), "select:auto|dark|light", N_("auto طبق تلگرام کاربر · dark همیشه شب · light همیشه روز (فقط برای ظاهرهایی که هر دو حالت دارند)")),
    ]),
    ("vpn", N_("فروش VPN"), "vpn", [
        ("vpn_enabled", N_("فعال بودن فروش VPN"), "bool", N_("پنل‌ها و پلن‌ها را از «🛡 فروش VPN» در ربات یا وب‌پنل بسازید")),
        ("vpn_name_mode", N_("نحوه‌ی انتخاب نام کاربری سرویس"), "select:random|id|ask", N_("random: تصادفی · id: از روی آیدی کاربر · ask: از کاربر بپرسد")),
        ("vpn_prefix", N_("پیشوند نام کاربری سرویس‌ها"), "text", N_("حروف کوچک انگلیسی، عدد و _ ؛ مثال: vpn")),
        ("vpn_stack", N_("جمع شدن مدت باقی‌مانده هنگام تمدید"), "bool", N_("روشن: روزهای مانده به مدت جدید اضافه می‌شود")),
        ("vpn_allow_addon", N_("خرید حجم/زمان اضافه توسط کاربر"), "bool", ""),
        ("vpn_allow_revoke", N_("اجازه‌ی تعویض لینک اشتراک توسط کاربر"), "bool", ""),
        ("vpn_allow_transfer", N_("انتقال سرویس به کاربر دیگر توسط کاربر (روشن/خاموش)"), "bool", N_("برای هر پنل جداگانه هم می‌شود از تنظیمات همان پنل خاموش کرد")),
        ("vpn_transfer_max", N_("سقف دفعات انتقال هر سرویس (۰ = بی‌نهایت)"), "number", ""),
        ("vpn_agent_transfer", N_("انتقال پنل نمایندگی به کاربر دیگر توسط کاربر (روشن/خاموش)"), "bool", ""),
        ("vpn_agent_transfer_max", N_("سقف دفعات انتقال هر پنل نمایندگی (۰ = بی‌نهایت)"), "number", ""),
        ("vpn_allow_move", N_("تغییر لوکیشن توسط کاربر (انتقال با حجم و زمان باقی‌مانده)"), "bool", N_("پنل‌های مقصد را از «تنظیمات ← تغییر لوکیشن» انتخاب کنید")),
        ("vpn_remind_days", N_("یادآوری پایان زمان (روز مانده)"), "number", N_("۰ = خاموش")),
        ("vpn_remind_usage", N_("یادآوری پایان حجم (درصد مصرف)"), "number", N_("مثال: ۹۰ ؛ ۰ = خاموش")),
        ("vpn_autorenew_on", N_("امکان «تمدید خودکار» برای کاربران"), "bool", N_("کاربر برای هر سرویس خودش روشن می‌کند؛ پیش‌فرض هر سرویس خاموش است")),
        ("vpn_autorenew_days", N_("تمدید خودکار چند روز مانده به پایان انجام شود"), "number", N_("مثال: ۱")),
        ("vpn_winback_on", N_("پیشنهاد تخفیف بعد از انقضا (بازگشت مشتری)"), "bool", N_("برای سرویسی که تمدید نشده یک کد تخفیف شخصی و یک‌بارمصرف می‌فرستد")),
        ("vpn_winback_percent", N_("درصد تخفیف پیشنهادی بازگشت"), "number", N_("مثال: ۱۰")),
        ("vpn_winback_after", N_("ارسال پیشنهاد چند روز بعد از انقضا"), "number", N_("مثال: ۲")),
        ("vpn_winback_valid", N_("اعتبار کد تخفیف پیشنهادی (روز)"), "number", N_("مثال: ۳")),
        ("vpn_health_on", N_("پایش سلامت پنل‌ها و هشدار به ادمین"), "bool", N_("قطع شدن پنل، برگشتن و بالا رفتن CPU/RAM/دیسک/ظرفیت را اعلام می‌کند")),
        ("vpn_health_min", N_("فاصله‌ی بررسی سلامت پنل‌ها (دقیقه)"), "number", N_("مثال: ۵")),
        ("vpn_health_fails", N_("بعد از چند بررسی ناموفق پشت‌سرهم، پنل «قطع» حساب شود"), "number", N_("مثال: ۲")),
        ("vpn_health_autoclose", N_("بستن خودکار فروش پنل قطع"), "bool", N_("تا برگشتن پنل، پلن‌های آن نمایش داده نمی‌شود و خرید ممکن نیست")),
        ("vpn_health_cpu", N_("هشدار CPU بالاتر از (درصد)"), "number", N_("۰ = خاموش")),
        ("vpn_health_mem", N_("هشدار RAM بالاتر از (درصد)"), "number", N_("۰ = خاموش")),
        ("vpn_health_disk", N_("هشدار دیسک بالاتر از (درصد)"), "number", N_("۰ = خاموش")),
        ("vpn_health_cap", N_("هشدار ظرفیت کاربران پنل بالاتر از (درصد)"), "number", N_("۰ = خاموش؛ ظرفیت در تنظیم هر پنل")),
        ("vpn_autodelete_days", N_("حذف خودکار سرویس منقضی بعد از (روز)"), "number", N_("۰ = حذف نشود")),
        ("vpn_sync_min", N_("همگام‌سازی مصرف با پنل‌ها (دقیقه)"), "number", ""),
        ("vpn_notify_admin", N_("اعلان خرید/تمدید VPN به ادمین‌ها"), "bool", ""),
        ("vpn_help_text", N_("متن راهنمای اتصال (زیر کانفیگ نشان داده می‌شود)"), "textarea", N_("مثلاً لینک دانلود برنامه‌ها")),
        ("vpn_user_cgb_on", N_("حجم اضافه‌ی دلخواه برای کاربران خرید VPN"), "bool", N_("کاربر هر مقدار گیگابایت (در بازه‌ی زیر) را خودش وارد می‌کند و بسته‌های افزودنی ثابت هم سر جایشان می‌مانند")),
        ("vpn_user_cgb_price", N_("قیمت هر گیگابایت حجم اضافه — کاربران (تومان)"), "number", N_("باید بیشتر از ۰ باشد")),
        ("vpn_user_cgb_min", N_("حداقل حجم اضافه — کاربران (گیگابایت)"), "number", N_("مثال: ۱")),
        ("vpn_user_cgb_max", N_("حداکثر حجم اضافه — کاربران (گیگابایت)"), "number", N_("مثال: ۱۰۰۰")),
        ("vpn_user_cd_on", N_("زمان اضافه‌ی دلخواه برای کاربران خرید VPN"), "bool", N_("کاربر هر تعداد روز (در بازه‌ی زیر) را خودش وارد می‌کند و بسته‌های افزودنی ثابت هم سر جایشان می‌مانند")),
        ("vpn_user_cd_price", N_("قیمت هر روز زمان اضافه — کاربران (تومان)"), "number", N_("باید بیشتر از ۰ باشد")),
        ("vpn_user_cd_min", N_("حداقل زمان اضافه — کاربران (روز)"), "number", N_("مثال: ۱")),
        ("vpn_user_cd_max", N_("حداکثر زمان اضافه — کاربران (روز)"), "number", N_("مثال: ۳۶۵")),
        ("vpn_agent_enabled", N_("فروش پنل نمایندگی"), "bool", N_("با خرید، ادمین خودکار در پنل ساخته می‌شود")),
        ("vpn_agent_cv_on", N_("خرید پنل نمایندگی با حجم دلخواه"), "bool", N_("خریدار حجم پنل را (در بازه‌ی زیر) خودش وارد می‌کند؛ مدت و سقف کاربر از «پلن الگو» می‌آید")),
        ("vpn_agent_cv_price", N_("قیمت هر گیگابایت — پنل نمایندگی دلخواه (تومان)"), "number", N_("باید بیشتر از ۰ باشد")),
        ("vpn_agent_cv_min", N_("حداقل حجم — پنل نمایندگی دلخواه (گیگابایت)"), "number", N_("مثال: ۱۰۰")),
        ("vpn_agent_cv_max", N_("حداکثر حجم — پنل نمایندگی دلخواه (گیگابایت)"), "number", N_("مثال: ۵۰۰۰")),
        ("vpn_agent_cv_days", N_("مدت — پنل نمایندگی دلخواه (روز)"), "number", N_("۰ = بدون انقضا؛ مثال: ۳۰")),
        ("vpn_agent_cv_users", N_("سقف تعداد کاربر — پنل نمایندگی دلخواه"), "number", N_("۰ = نامحدود؛ مثال: ۱۰۰")),
        ("vpn_agent_cv_cost", N_("هزینه‌ی تمام‌شده‌ی هر گیگابایت — پنل نمایندگی دلخواه (تومان)"), "number", N_("اختیاری؛ فقط برای محاسبه‌ی سود در گزارش‌ها. ۰ = نامشخص")),
        ("vpn_agent_cv_add_on", N_("حجم اضافه برای پنل‌های حجم دلخواه"), "bool", N_("روشن: مشتری که با حجم دلخواه پنل خریده، می‌تواند بعداً حجم اضافه بخرد (قیمت زیر؛ نه قیمت افزودنی‌های پلن)")),
        ("vpn_agent_cv_add_price", N_("قیمت هر گیگابایت حجم اضافه — پنل‌های حجم دلخواه (تومان)"), "number", N_("باید بیشتر از ۰ باشد")),
        ("vpn_agent_cv_add_min", N_("حداقل حجم اضافه — پنل‌های حجم دلخواه (گیگابایت)"), "number", N_("مثال: ۱۰")),
        ("vpn_agent_cv_add_max", N_("حداکثر حجم اضافه — پنل‌های حجم دلخواه (گیگابایت)"), "number", N_("مثال: ۱۰۰۰")),
        ("vpn_agent_name_mode", N_("نام کاربری ادمین نماینده"), "select:random|digits|userid|ask", N_("random: agent_a08b1b · digits: آیدی عددی تصادفی (agent_8769369828) · userid: آیدی عددی تلگرام خریدار (مثلاً 5447505893) · ask: از خریدار بپرسد (انگلیسی، حداقل ۴ حرف)")),
        ("vpn_agent_prefix_mode", N_("نوع پیشوند نام کاربری نماینده‌ها"), "select:text|digits|ask", N_("text: پیشوند ثابت (تنظیم زیر) · digits: پیشوند عددی تصادفی (مثلاً 48213_a08b1b) · ask: خریدار پیشوند را انگلیسی و حداقل ۴ حرف می‌فرستد (بخش تصادفی بعدش اضافه می‌شود)؛ اثر ندارد وقتی «نام کاربری ادمین نماینده» روی ask باشد")),
        ("vpn_agent_prefix", N_("پیشوند نام کاربری نماینده‌ها"), "text", N_("فقط حروف کوچک انگلیسی، عدد و _ ؛ مثال: agent")),
        ("vpn_agent_remind_days", N_("یادآوری پایان زمان نماینده (روز مانده)"), "number", N_("۰ = خاموش")),
        ("vpn_agent_autodelete_days", N_("حذف خودکار نماینده‌ی منقضی بعد از (روز)"), "number", N_("۰ = حذف نشود")),
        ("vpn_agent_help_text", N_("متن راهنمای نماینده (زیر اطلاعات ورود نشان داده می‌شود)"), "textarea", N_("مثلاً آموزش استفاده از پنل")),
    ]),
    ("texts", N_("متن‌های ربات"), "settings", [
        ("welcome_text", N_("پیام خوش‌آمدگویی"), "textarea", N_("HTML ساده مجاز است: <b> <i> <code>؛ ایموجی پریمیوم هم پشتیبانی می‌شود")),
        ("rules_text", N_("متن قوانین"), "textarea", ""),
        ("support_text", N_("متن بخش پشتیبانی"), "textarea", ""),
        ("maintenance_text", N_("پیام حالت تعمیر"), "textarea", ""),
        ("join_text", N_("پیام عضویت اجباری"), "textarea", ""),
        ("success_text", N_("جمله پایانی پیام تحویل سفارش"), "text", ""),
    ]),
]

GROUP_IDS = {g[0]: g for g in GROUPS}
FIELDS = {k: (label, typ, hlp) for _, _, _, fields in GROUPS for k, label, typ, hlp in fields}
GROUP_OF = {k: gid for gid, _, _, fields in GROUPS for k, *_ in fields}
# تنظیم قدیمی تک‌کانال (از پنل جدید «کانال‌های عضویت اجباری» مدیریت می‌شود؛ هنوز معتبر است تا نصب‌های قبلی کار کنند)
FIELDS["force_channel"] = (N_("کانال عضویت اجباری"), "text", N_("مثال: @mychannel"))
GROUP_OF["force_channel"] = "general"
EDITABLE_KEYS = set(FIELDS)
TEXT_KEYS = {"welcome_text", "rules_text", "support_text", "maintenance_text", "join_text", "success_text", "referral_text", "referral_t_count", "referral_t_active", "referral_t_earned", "referral_t_link"}

DEFAULTS = {
    "sms_on": "0", "sms_unique": "1", "sms_unique_max": "999", "sms_secret": "", "sms_senders": "", "sms_unit": "rial", "sms_window_min": "120", "sms_max": "0", "sms_notify_unmatched": "1",
    "btn_ovr": "", "force_channels": "", "referral_text": "", "referral_t_count": "", "referral_t_active": "", "referral_t_earned": "", "referral_t_link": "",
    "miniapp_ui": "", "miniapp_layout": "", "miniapp_enabled": "1", "miniapp_ai_on": "1", "miniapp_menu_button": "1", "miniapp_title": "🛍 فروشگاه", "miniapp_skin": "a", "miniapp_skin_pick": "0", "miniapp_mode": "auto",
    "vpn_enabled": "1", "vpn_name_mode": "random", "vpn_prefix": "vpn", "vpn_test_enabled": "0", "vpn_test_days": "1",
    "vpn_test_gb": "0.5", "vpn_test_panel": "0", "vpn_stack": "1", "vpn_allow_addon": "1", "deliver_max_attempts": "2", "deliver_user_day_max": "5", "deliver_max_stars": "0", "deliver_day_max_stars": "0", "deliver_dup_min": "10", "deliver_breaker_n": "3", "deliver_pause_min": "30", "vpn_allow_revoke": "1", "vpn_allow_transfer": "1", "vpn_transfer_max": "1", "vpn_agent_transfer": "1", "vpn_agent_transfer_max": "1", "vpn_allow_move": "0", "vpn_agent_move": "0", "vpn_agent_move_max": "1", "rc_auto_on": "0", "rc_auto_max": "300000", "rc_auto_min_orders": "0", "rc_auto_open_max": "1", "rc_auto_wallet": "0", "rc_auto_ban": "0", "rc_fake_text": "", "rc_warn_text": "", "tickets_on": "1", "tickets_max_open": "3",
    "vpn_remind_days": "3", "vpn_remind_usage": "90", "vpn_health_on": "1", "vpn_health_min": "5", "vpn_health_fails": "2", "vpn_health_autoclose": "0", "vpn_health_cpu": "90", "vpn_health_mem": "90", "vpn_health_disk": "90", "vpn_health_cap": "90", "vpn_down": "", "vpn_autorenew_on": "1", "vpn_autorenew_days": "1", "vpn_winback_on": "0", "vpn_winback_percent": "10", "vpn_winback_after": "2", "vpn_winback_valid": "3", "vpn_autodelete_days": "0", "vpn_sync_min": "10", "vpn_notify_admin": "1",
    "vpn_help_text": "", "vpn_agent_enabled": "1", "vpn_agent_cv_on": "0", "vpn_agent_cv_panel": "0", "vpn_agent_cv_role": "", "vpn_agent_cv_price": "0", "vpn_agent_cv_min": "10", "vpn_agent_cv_max": "1000", "vpn_agent_cv_days": "30", "vpn_agent_cv_users": "100", "vpn_agent_cv_cost": "0", "vpn_agent_cv_add_on": "0", "vpn_agent_cv_add_price": "0", "vpn_agent_cv_add_min": "10", "vpn_agent_cv_add_max": "1000", "vpn_agent_name_mode": "random", "vpn_agent_prefix": "agent", "vpn_agent_prefix_mode": "text", "vpn_agent_remind_days": "3",
    "vpn_agent_autodelete_days": "0", "vpn_agent_help_text": "",
    "vpn_user_cgb_on": "0", "vpn_user_cgb_price": "0", "vpn_user_cgb_min": "1", "vpn_user_cgb_max": "1000",
    "vpn_user_cd_on": "0", "vpn_user_cd_price": "0", "vpn_user_cd_min": "1", "vpn_user_cd_max": "365",
    "ai_enabled": "0", "ai_provider": "openai", "ai_api_key": "", "ai_base_url": "", "ai_model": "", "ai_business": "", "ai_rules": "",
    "ai_vision": "1", "ai_daily_user": "20", "ai_daily_total": "500", "ai_max_tokens": "600",
    "grp_enabled": "0", "grp_chat_id": "", "grp_topics": "", "grp_ev_receipts": "1", "grp_ev_sales": "1", "grp_ev_users": "1",
    "grp_ev_alerts": "1", "grp_report_on": "1", "grp_report_time": "23:55", "grp_backup_hours": "24", "grp_backup_env": "0",
    "grp_last_report": "", "grp_last_backup": "0",
    "default_lang": "fa", "web_default_lang": "fa", "lang_prompt": "1", "premium_emoji_enabled": "1",
    "referral_join_bonus": "0", "referral_require_join": "1", "referral_recheck_join": "1",
    "referral_hold_hours": "0", "referral_min_order": "0", "referral_max_per_day": "0",
    "rate_auto": "0", "rate_interval_sec": "120", "rate_max_age_min": "30",
    "usd_api_url": "", "usd_api_path": "", "usd_api_headers": "", "usd_api_unit": "auto", "usd_spread_percent": "0",
    "ton_api_url": "", "ton_api_path": "", "ton_api_headers": "", "ton_api_unit": "auto", "ton_spread_percent": "0",
    "price_mode_stars": "manual", "star_usd_price": "0.015", "star_ton_price": "0",
    "frag_stars_url": "", "frag_stars_method": "GET", "frag_stars_headers": "", "frag_stars_body": "",
    "frag_stars_path": "", "frag_stars_unit": "ton",
    "price_mode_premium": "stars", "premium_usd_3": "0", "premium_usd_6": "0", "premium_usd_12": "0",
    "premium_ton_3": "0", "premium_ton_6": "0", "premium_ton_12": "0",
    "frag_premium_url": "", "frag_premium_method": "GET", "frag_premium_headers": "", "frag_premium_body": "",
    "frag_premium_path": "", "frag_premium_unit": "ton", "price_cache_sec": "120",
    "margin_stars": "", "margin_premium": "", "margin_gift": "", "fee_fixed": "0", "round_step": "1000", "min_price": "1000",
    "pay_step": "1", "deliver_gift_mode": "auto", "deliver_stars_mode": "manual", "deliver_premium_mode": "bot",
    "prov_stars_url": "", "prov_stars_method": "POST", "prov_stars_headers": "", "prov_stars_body": "",
    "prov_stars_okpath": "", "prov_stars_okvalue": "",
    "prov_premium_url": "", "prov_premium_method": "POST", "prov_premium_headers": "", "prov_premium_body": "",
    "prov_premium_okpath": "", "prov_premium_okvalue": "", "prov_timeout": "30",
    "prov_balance_url": "", "prov_balance_headers": "", "prov_balance_path": "", "prov_balance_low": "0",
    "usd_api_method": "GET", "usd_api_body": "", "ton_api_method": "GET", "ton_api_body": "",
    "price_unit": "toman", "show_usdt_price": "1", "show_ton_price": "1",
    "mapp_token": "", "mapp_base_url": "https://api.marketapp.org", "mapp_currency": "GRAM", "mapp_price_field": "usd",
    "mapp_check_recipient": "1", "mapp_wallet_version": "v5r1", "mapp_wallet_mnemonic": "", "mapp_wallet_address": "",
    "mapp_toncenter_url": "https://toncenter.com", "mapp_max_ton": "50",
    "zarinpal_merchant": "", "ton_wallet": "", "toncenter_key": "", "usdt_wallet": "", "trongrid_key": "",
}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
SAMPLE_VARS = {"username": "sample_user", "user_id": "123456789", "qty": "50", "months": "3", "order_id": "1"}
_VAR_RE = re.compile(r"\{(username|user_id|qty|months|order_id)\}")


def render_template(tpl: str, vals: dict) -> str:
    """جایگزینی فقط متغیرهای مجاز ({username} ...)؛ آکولادهای JSON دست‌نخورده می‌مانند."""
    return _VAR_RE.sub(lambda m: str(vals.get(m.group(1), "")), tpl or "")


# نام نمایشی گزینه‌های select (به‌جای حرف/کد خام)
SELECT_LABELS = {
    "miniapp_skin": {"a": N_("فیروزه و زعفران"), "b": N_("نئون شب"), "c": N_("مینیمال روشن"), "d": N_("زرین لوکس"), "e": N_("آب‌نباتی شاد"),
                     "f": N_("اقیانوس"), "g": N_("جنگل"), "h": N_("غروب"), "i": N_("مونوکروم"), "j": N_("یاقوت سرخ"),
                     "k": N_("شفق قطبی (متحرک)"), "l": N_("ستاره‌باران (متحرک)"), "m": N_("موج (متحرک)"), "n": N_("مایع (متحرک)"),
                     "o": N_("شهر سایبری (متحرک)"), "p": N_("شکوفه‌ی بارانی (متحرک)"), "q": N_("مینیمال ساده (شب و روز)"),
                     "r": N_("صبح آفتابی (روشن، متحرک)"), "s": N_("حباب‌های شاد (روشن، متحرک)"), "t": N_("رنگین‌کمان (روشن، متحرک)")},
    "miniapp_mode": {"auto": N_("خودکار (طبق تلگرام کاربر)"), "dark": N_("همیشه شب"), "light": N_("همیشه روز")},
}


def option_label(key: str, opt: str) -> str:
    return SELECT_LABELS.get(key, {}).get(opt, opt)


def select_options(typ: str):
    return typ.split(":", 1)[1].split("|") if typ.startswith("select:") else []


def validate(key: str, value: str):
    """(ok, پیام خطا یا مقدار نرمال‌شده)"""
    if key not in FIELDS:
        return False, NW_("تنظیم نامعتبر است.")
    typ = FIELDS[key][1]
    value = (value or "").strip()
    if typ == "bool":
        return True, "1" if value in ("1", "true", "on", "yes") else "0"
    if typ.startswith("select:"):
        return (True, value) if value in select_options(typ) else (False, NW_("گزینه‌ی نامعتبر است."))
    if typ == "number" or key in ("margin_stars", "margin_premium", "margin_gift"):
        if typ != "number" and value == "":
            return True, ""
        v = value.translate(_DIGITS).replace(",", "").replace("٬", "").replace("٫", ".")
        try:
            f = float(v)
        except ValueError:
            return False, NW_("فقط عدد وارد کنید.")
        if f < 0 or f > 1e12:
            return False, NW_("عدد خارج از محدوده است.")
        if key in ("rate_interval_sec", "price_cache_sec") and f < 30:
            return False, NW_("حداقل ۳۰ ثانیه.")
        if key == "round_step" and f < 1:
            return False, NW_("حداقل ۱.")
        return True, str(int(f)) if f == int(f) else str(f)
    if key == "mapp_wallet_mnemonic" and value:
        words = value.lower().split()
        if len(words) != 24:
            return False, NW_("عبارت بازیابی باید دقیقاً ۲۴ کلمه باشد.")
        try:
            import tonwallet
            if tonwallet.AVAILABLE:
                from pytoniq_core.crypto.keys import mnemonic_is_valid
                if not mnemonic_is_valid(words):
                    return False, NW_("عبارت بازیابی معتبر نیست (یک کلمه اشتباه است).")
        except Exception:  # noqa: BLE001
            pass
        return True, " ".join(words)
    if key == "mapp_wallet_address" and value:
        try:
            import tonwallet
            if tonwallet.AVAILABLE:
                tonwallet.Address(value)
        except Exception:  # noqa: BLE001
            return False, NW_("آدرس TON معتبر نیست.")
    if typ == "url":
        if value and not re.match(r"^https?://", value):
            return False, NW_("آدرس باید با http:// یا https:// شروع شود.")
        return True, value
    if typ == "json":
        if value:
            try:
                json.loads(render_template(value, SAMPLE_VARS) if "{" in value else value)
            except ValueError:
                return False, NW_("JSON معتبر نیست.")
        return True, value
    if key in ("default_lang", "web_default_lang"):
        value = value.lower()
        if not re.fullmatch(r"[a-z]{2,3}(-[a-zA-Z0-9]{2,8})?", value):
            return False, NW_("کد زبان نامعتبر است (مثل fa یا en یا pt-br).")
    if key == "grp_chat_id" and value:
        import groupfeed
        cid = groupfeed.parse_chat_id(value)
        if cid is None:
            return False, NW_("آیدی گروه باید عدد باشد (مثل -1001234567890).")
        return True, str(cid)
    if key == "grp_report_time":
        import groupfeed
        m = groupfeed.HHMM.match(value.translate(_DIGITS))
        if not m:
            return False, NW_("ساعت را به‌صورت HH:MM بنویسید (مثل 23:55).")
        return True, f"{int(m.group(1)):02d}:{m.group(2)}"
    if key == "force_channel" and value:
        value = value if value.startswith("@") else "@" + value.lstrip("@")
    if key == "support_username":
        value = value.lstrip("@")
    if key == "card_number":
        value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if typ in ("text", "secret") and len(value) > 600 and key not in TEXT_KEYS:
        return False, NW_("متن خیلی طولانی است.")
    if len(value) > 3500:
        return False, NW_("متن خیلی طولانی است.")
    return True, value
