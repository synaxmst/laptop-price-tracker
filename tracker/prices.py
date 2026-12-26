"""Find the real selling price in page text, ignoring MRP, EMI, savings and card offers."""
import re

AMOUNT = re.compile(r"(?:₹|Rs\.?|INR)\s*(\d[\d,]{3,})(?:\.\d{1,2})?", re.I)
MRP_BEFORE = re.compile(r"\b(m\.?\s*r\.?\s*p\.?|list price)[^₹\d]{0,18}\Z", re.I)   # may be on the line above
SAVE_BEFORE = re.compile(r"\bsav(e|ings?)\s*:?\s*\Z", re.I)                  # "SAVE" can be on the line above
SPECIAL_BEFORE = re.compile(r"special price\s*(m\.?\s*r\.?\s*p\.?\s*)?\Z", re.I)   # ASUS store: "Special Price M.R.P ₹..."
NOT_BEFORE = re.compile(
    r"\b(buy\s+(?:at|for)|was|save|savings?|up\s?to|cashback|discount|emi|bonus|extra|flat|from|exchange|minimum|above)"
    r"[^₹\n\d]{0,18}\Z", re.I)
NOT_AFTER = re.compile(
    r"^\s*(/\s*mo|per month|/\s*month|p\.?m\.?\b|x\s*\d|off\b|with\b|cashback|discount|by using|for \d+ months)", re.I)
UNAVAILABLE = re.compile(r"currently unavailable|out of stock|sold out|notify me|coming soon", re.I)
BLOCKED = re.compile(
    r"captcha|are you a (human|robot)|robot check|access denied|unusual traffic|"
    r"click the button below to continue shopping|enter the characters you see|verify you are human", re.I)


def selling_price(text: str, floor: int) -> int | None:
    """First plausible price in the text. Shops show the selling price before the MRP."""
    for m in AMOUNT.finditer(text):
        value = int(m[1].replace(",", ""))
        if value < floor or value > 1_000_000:
            continue
        before, after = text[max(0, m.start() - 32):m.start()], text[m.end():m.end() + 24]
        if SPECIAL_BEFORE.search(before):
            return value
        if SAVE_BEFORE.search(before) or MRP_BEFORE.search(before) or NOT_BEFORE.search(before) or NOT_AFTER.search(after):
            continue
        return value
    return None


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def product_id(url: str) -> str:
    """The part of a product link that must survive a redirect."""
    for pattern in (r"/dp/(\w{10})", r"/products/laptops/([\w-]+)", r"store\.asus\.com/([\w-]+)\.html", r"/p/(itm\w+|\d+)", r"/product/.*-(\d{6,})"):
        if m := re.search(pattern, url):
            return m[1]
    return ""
