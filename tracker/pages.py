"""Open shop pages in a real browser and read them. Read-only: no logins, carts or CAPTCHA solving."""
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from protego import Protego

from . import prices, specs


@dataclass
class Result:
    store: str
    title: str
    url: str
    status: str              # ok | unavailable | blocked | robots | error | mismatch | doubtful
    price: int | None = None
    note: str = ""
    listed: int | None = None    # the price in the page's hidden product data, to compare with

    @property
    def key(self) -> str:
        return f"{self.store}|{prices.product_id(self.url) or self.url}"


class Robots:
    """Respect each shop's robots.txt, including wildcard rules."""

    def __init__(self):
        self.cache = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        root = f"{parts.scheme}://{parts.netloc}"
        if root not in self.cache:
            self.cache[root] = self._load(root)
        rules = self.cache[root]
        return rules if isinstance(rules, bool) else rules.can_fetch(url, "laptop-price-tracker")

    @staticmethod
    def _load(root: str):
        req = urllib.request.Request(root + "/robots.txt", headers={"User-Agent": "laptop-price-tracker"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return Protego.parse(r.read(500_000).decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return e.code < 500          # RFC 9309: 4xx means no rules, 5xx means stay away
        except OSError:
            return False


def open_page(page, url: str) -> str:
    """Returns '' when loaded, otherwise the reason it was not."""
    response = page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    code = response.status if response else 0
    if code in (401, 403, 429, 503):
        return f"blocked (HTTP {code})"
    if code >= 400:
        return f"HTTP {code}"
    return ""


def body_text(page) -> str:
    try:
        return page.inner_text("body", timeout=5_000)
    except Exception:
        return ""


def glimpse(text: str) -> str:
    """What the shop said instead of a price, for the log."""
    text = re.sub(r"[ \t]+", " ", text or "")
    hint = re.search(r"[^\n]*(cannot be shipped|can't be shipped|does not ship|buying options|no featured offers)[^\n]*", text, re.I)
    return " ".join((hint[0] if hint else text).split())[:150] or "empty page"


def find_heading(text: str, headings: list[str]) -> int:
    """Where the product's name starts in the page text, or -1. A page can have other headings too, some
    of them hidden (Amazon: "Buying options"), so the longest one that is really on show is used."""
    for h in sorted(headings, key=len, reverse=True):
        if m := re.search(r"\s+".join(re.escape(w) for w in h.split()[:10]), text):
            return m.start()
    return -1


def structured_data(page) -> dict:
    """Name, price and stock from the page's schema.org Product data, if it has any."""
    for raw in page.eval_on_selector_all('script[type="application/ld+json"]', "els => els.map(e => e.textContent)"):
        try:
            stack = [json.loads(raw)]
        except ValueError:
            continue
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if "Product" in str(node.get("@type", "")):
                    offer = node.get("offers") or {}
                    offer = offer[0] if isinstance(offer, list) and offer else offer
                    offer = offer if isinstance(offer, dict) else {}
                    amount = re.sub(r"[^\d.]", "", str(offer.get("price") or offer.get("lowPrice") or ""))
                    listed = int(float(amount)) if re.fullmatch(r"\d+(\.\d+)?", amount) else None
                    return {"name": str(node.get("name", "")), "stock": str(offer.get("availability", "")), "price": listed}
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return {}


# Adverts and "similar laptops" have prices too. Hide each other laptop's card before reading a product page.
HIDE_OTHERS_JS = """wanted => {
  const other = h => /\\/p\\/|\\/product\\/|\\/products\\/laptops\\/|\\/dp\\//.test(h) && !h.includes(wanted);
  const names = b => new Set([...b.querySelectorAll('a[href]')].map(x => x.href.split(/[?#]/)[0]).filter(other));
  for (const a of document.querySelectorAll('a[href]')) {
    if (!other(a.href) || a.querySelector('h1') || a.closest('h1')) continue;
    let box = a;
    for (let up = a.parentElement; up && !up.querySelector('h1') && names(up).size === 1
         && (up.innerText || '').length < 600; up = up.parentElement) box = up;
    if (/₹\\s*\\d/.test(box.innerText || '')) box.style.setProperty('display', 'none', 'important');
  }
}"""


def read_product(page, item: dict, floor: int, wait_s: int = 20) -> Result:
    res = Result(item["store"], item["title"], item["url"], "error")
    if reason := open_page(page, item["url"]):
        res.status, res.note = ("blocked" if "blocked" in reason else "error"), reason
        return res

    text = region = ""
    price, last = None, None
    deadline = time.time() + wait_s
    wanted = prices.product_id(item["url"])
    while time.time() < deadline:            # shops fill the price in with JavaScript
        if wanted:
            page.evaluate(HIDE_OTHERS_JS, wanted)
        text = body_text(page)
        headings = [h.strip() for h in page.locator("h1").all_inner_texts() if h.strip()]
        heading = " ".join(headings)
        start = find_heading(text, headings)
        region = text[start:start + 3000] if start >= 0 else ""
        price = prices.selling_price(region, floor)
        if (price and price == last) or (not price and prices.UNAVAILABLE.search(region)):
            break                            # same price twice in a row: the page has settled
        last = price
        page.wait_for_timeout(1000)

    data = structured_data(page)
    listed = data.get("price")
    if item["store"] == "Flipkart" and listed and listed >= floor and f"{listed}" in re.findall(r"\d+", region.replace(",", "")):
        price = listed                       # Flipkart's own data has the price before exchange and card offers
    names = " ".join([page.title(), heading, data.get("name", "")])
    if len(text) < 3000 and prices.BLOCKED.search(names + " " + text):
        res.status, res.note = "blocked", "the shop asked for a human check"
    elif wanted and wanted not in page.url:
        res.status, res.note = "unavailable", "redirected to another page, usually because it is out of stock"
    elif not region:
        res.note = f"the product did not load: {glimpse(text)} (headings: {glimpse(' / '.join(headings) or 'none')})"
    elif prices.squash(item.get("model", "")) not in prices.squash(names + " " + text):
        res.status, res.note = "mismatch", f"model {item['model']} is not on the page"
    elif prices.UNAVAILABLE.search(region[:1500]) or "outofstock" in data.get("stock", "").lower():
        res.status = "unavailable"           # no price: sold-out pages show other laptops' prices
    elif price:
        res.status, res.price, res.listed = "ok", price, listed
    elif item["store"] == "Amazon" and "see all buying options" in text.lower():
        res.status, res.note = "unavailable", "Amazon has no main seller for it right now"
    else:
        res.note = f"no price found: {glimpse(region)}"
    return res


# For every product link, climb to the smallest box with a price, then on to the edge of that laptop's card:
# HP shows a bank offer in rupees before the specs and the real price.
CARDS_JS = """() => {
  const isProduct = h => /\\/p\\/|\\/product\\/|\\/products\\/laptops\\/|\\/dp\\//.test(h);
  const seen = new Map();
  for (const a of document.querySelectorAll('a[href]')) {
    if (!isProduct(a.href)) continue;
    const href = a.href.split(/[?#]/)[0];
    let box = a;
    for (let i = 0; i < 9 && box && !/₹\\s*\\d/.test(box.innerText || ''); i++) box = box.parentElement;
    if (!box || !/₹\\s*\\d/.test(box.innerText || '')) continue;
    const count = b => new Set([...b.querySelectorAll('a[href]')].map(x => x.href.split(/[?#]/)[0]).filter(isProduct)).size;
    if (box !== a && count(box) > 1) continue;
    for (let up = box.parentElement; up && count(up) <= 1 && (up.innerText || '').length < 2500; up = up.parentElement) box = up;
    if (!seen.has(href)) seen.set(href, box);
  }
  // HP puts specs side by side with nothing between them ("9955HX16 GB RAM1 TB SSD"), so also give the
  // visible pieces of text with spaces between them.
  const spaced = box => {
    const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), out = [];
    for (let n; n = walk.nextNode();) if (n.parentElement.innerText && n.parentElement.checkVisibility()) out.push(n.data.trim());
    return out.filter(Boolean).join(' ');
  };
  return [...seen].map(([href, box]) => ({href, text: box.innerText, spaced: spaced(box)}));
}"""


def read_listing(page, item: dict, rules: dict, floor: int) -> tuple[list[Result], str]:
    """Matching laptops on a category page, and an error note ('' when it worked)."""
    if reason := open_page(page, item["url"]):
        return [], reason
    for _ in range(6):                       # load more cards by scrolling
        page.wait_for_timeout(1500)
        page.mouse.wheel(0, 4000)
    cards = page.evaluate(CARDS_JS)
    if not cards:
        text = body_text(page)
        return [], "blocked (human check)" if prices.BLOCKED.search(text) else "no laptops found on the page"
    found = []
    for card in cards:
        path = urlsplit(urljoin(item["url"], card["href"])).path
        slug = max(path.split("/"), key=len)
        title = specs.match_card(card["text"], slug, rules) or specs.match_card(card["spaced"], slug, rules)
        if not title:
            continue
        price = prices.selling_price(card["text"], floor)
        out = prices.UNAVAILABLE.search(card["text"])
        found.append(Result(item["store"], title, urljoin(item["url"], card["href"]),
                            "unavailable" if out else "ok" if price else "error",
                            None if out else price, "found on a category page"))
    if not found:                            # shows in the log whether the cards were read properly
        sample = max(cards, key=lambda c: len(c["spaced"]))["spaced"]
        print(f"{'':11} {'':>11}  {len(cards)} laptop(s) seen, for example: {glimpse(sample)} ({', '.join(specs.problems(sample, rules))})")
    return found, ""


TOTAL = re.compile(r"₹\s*([\d,]{6,})\s*Incl\.?\s*Shipping", re.I)


CTO_CODE = re.compile(r"\b([0-9A-Z]{4}CTO1WWIN\d)\b", re.I)
CTO_URL = "https://www.lenovo.com/in/en/configurator/cto/?bundleId="


def find_lenovo_builds(page, url: str) -> tuple[list[str], str]:
    """Links to every custom build named on a Lenovo category page, and a note when it could not be read."""
    if reason := open_page(page, url):
        return [], reason
    codes = set()
    for _ in range(10):                      # products load while scrolling
        page.wait_for_timeout(1500)
        page.mouse.wheel(0, 3000)
        codes |= {c.upper() for c in CTO_CODE.findall(page.content())}
    return [CTO_URL + c for c in sorted(codes)], ""


def cheapest_fit(names: list[str], rules: dict) -> dict:
    """From the options offered, the cheapest set that fits the rules: {part: (label, name pattern)}."""
    def values(pattern):
        return sorted({int(m[1]) for n in names if (m := re.search(pattern, n, re.I))})

    gpus = [g for g in values(r"RTX\W{0,3}\s*(\d{4})(?!\s*Ti)") if g >= rules["gpu_min"]]
    gpu = next((g for g in gpus if g >= 5060), gpus[0] if gpus else None)     # 5060 is the target, 5050 the backup
    ram = next((r for r in values(r"^(\d+) ?GB (?:LP)?DDR5") if r >= rules["min_ram_gb"]), None)
    ssd = next((d for d in values(r"^(\d+) ?TB SSD") if d * 1000 >= rules["min_ssd_gb"]), None)
    return {"GPU": (f"RTX {gpu}", rf"RTX\W{{0,3}}\s*{gpu}(?!\s*Ti)") if gpu else None,
            "RAM": (f"{ram}GB RAM", rf"^{ram} ?GB (?:LP)?DDR5") if ram else None,
            "SSD": (f"{ssd}TB SSD", rf"^{ssd} ?TB SSD") if ssd else None}


def read_lenovo_cto(page, item: dict, floor: int, rules: dict) -> Result:
    """Pick the cheapest parts that fit the rules in Lenovo's configurator and read the total. Never adds to cart."""
    res = Result(item["store"], item["title"], item["url"], "error")
    if reason := open_page(page, item["url"]):
        res.status, res.note = ("blocked" if "blocked" in reason else "error"), reason
        return res

    def names():
        """The label of every option on the page, and the ones now selected."""
        found = re.findall(r'radio "((?:[^"\\]|\\.)*)"([^\n]*)', page.locator("body").aria_snapshot())
        return [n for n, _ in found], [n for n, state in found if "[checked]" in state]

    def option(name):
        return page.get_by_role("radio", name=re.compile(name, re.I)).first

    def checked(name):
        box = option(name)
        return box.count() > 0 and (box.get_attribute("aria-checked") == "true" or box.is_checked())

    def click(target):
        """A cookie or offer banner can cover the page, so fall back to clicking the element directly."""
        try:
            target.click(timeout=5_000)
        except PlaywrightTimeout:
            target.dispatch_event("click", timeout=5_000)
        page.wait_for_timeout(2500)

    def accept_change(gpu=None):
        """Lenovo swaps parts that no longer fit together. Accept only if the wanted GPU stays."""
        dialog = page.get_by_role("dialog").filter(has_text=re.compile("want to proceed", re.I))
        if dialog.count() and dialog.first.is_visible():
            swap = re.search(r"Replaced With[^\n]*RTX[^\n]*", dialog.first.inner_text())
            if gpu and swap and not re.search(gpu, swap[0], re.I):
                return
            click(dialog.first.get_by_role("button", name="Yes", exact=True))

    def cpu():
        """The selected processor, or the only one the page names. Returns (name, fits the rules)."""
        for text in names()[1]:
            if (found := specs.parse_cpu(specs.clean(text), rules))[0]:
                return found
        return specs.parse_cpu(specs.clean(body_text(page)), rules)

    def total():
        m = TOTAL.search(body_text(page))
        return int(m[1].replace(",", "")) if m else None

    page.get_by_role("radio").first.wait_for(timeout=45_000)
    page.wait_for_timeout(4000)
    accept_change()
    if not cpu()[1]:                         # the default processor does not fit: try another one on offer
        better = next((n for n in names()[0] if specs.parse_cpu(specs.clean(n), rules)[1]), None)
        if better:
            click(page.get_by_role("radio", name=better, exact=True).first)
            accept_change()
    chip, chip_ok = cpu()
    if not chip_ok:
        res.status, res.note = "unavailable", f"no processor that fits your rules (it has {chip or 'an unknown one'})"
        return res

    parts = cheapest_fit(names()[0], rules)
    if missing := [part for part, choice in parts.items() if not choice]:
        res.status, res.note = "unavailable", f"no {', '.join(missing)} that fits your rules"
        return res
    gpu = parts["GPU"][1]
    res.title = f"{parts['GPU'][0]}, {chip}, {parts['RAM'][0]}, {parts['SSD'][0]} | {item['title']}"[:200]
    for _, name in parts.values():
        accept_change(gpu)                   # this question can also appear late
        if not checked(name):
            click(option(name))
            accept_change(gpu)

    last = None
    for _ in range(20):                      # the total updates a few seconds after each click
        page.wait_for_timeout(1500)
        now = total() if "One moment please" not in body_text(page) else None
        if now and now == last:
            break
        last = now
    if not all(checked(name) for _, name in parts.values()) or not cpu()[1]:
        res.note = "could not select the exact configuration"
    elif last and last >= floor:
        res.status, res.price = "ok", last
    else:
        res.note = "no total found"
    return res
