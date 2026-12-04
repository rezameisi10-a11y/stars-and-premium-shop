"""دسته‌بندی پلن‌ها (VPN و نمایندگی): توابع خالص مشترک بین ربات و مینی‌اپ.
دسته‌ی غیرفعال/حذف‌شده یا خالی نمایش داده نمی‌شود؛ پلن‌های بی‌دسته (یا در دسته‌ی غیرفعال) زیر «سایر» می‌روند."""


def cat_of(p: dict, ids: set) -> int:
    c = p.get("cat_id") or 0
    return c if c in ids else 0


def split(cats: list, plans: list):
    """(دسته‌های قابل‌نمایش با شمارنده‌ی «count»، تعداد پلن‌های بی‌دسته)"""
    ids = {c["id"] for c in cats}
    cnt: dict = {}
    for p in plans:
        k = cat_of(p, ids)
        cnt[k] = cnt.get(k, 0) + 1
    return [dict(c, count=cnt[c["id"]]) for c in cats if cnt.get(c["id"])], cnt.get(0, 0)


def plans_in(cats: list, plans: list, cid: int) -> list:
    ids = {c["id"] for c in cats}
    return [p for p in plans if cat_of(p, ids) == cid]
