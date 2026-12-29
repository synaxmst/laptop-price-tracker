"""Runs the real browser code on small copies of how the shops behaved in December 2026."""
import pytest
from playwright.sync_api import sync_playwright

from tracker import pages
from tracker.__main__ import confirm, load_config

CFG = load_config()
FLOOR = CFG["min_price"]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context()
    ctx.route("**/*", lambda r: r.abort())       # tests never touch the internet
    yield ctx.new_page()
    ctx.close()


def serve(page, url, html, status=200):
    page.route(url, lambda r: r.fulfill(status=status, content_type="text/html; charset=utf-8", body=html))


def product(store):
    return next(i for i in CFG["products"] if i["store"] == store and i["model"].startswith("FX608"))


CROMA = """<title>Buy ASUS TUF F16</title><p>Deals from ₹1,29,999</p>
<h1>ASUS TUF F16 Intel Core i7 14th Generation Gaming Laptop (16GB, 1TB SSD, NVIDIA GeForce RTX 5060)</h1>
<div id=p></div><p>MRP: ₹173,990.00</p><p>(Save ₹18,000, 10.35% off)</p><button>Buy Now</button>
<ul><li>Model Number</li><li>FX608JMR-RV049WS</li></ul>
<script>setTimeout(() => p.innerHTML = '<div>₹155,990.00</div>(Incl. all Taxes)<div>₹4,501/mo*</div>', 1500)</script>"""


def test_price_filled_in_later_by_javascript(page):
    item = product("Croma")
    serve(page, item["url"], CROMA)
    r = pages.read_product(page, item, FLOOR)
    assert (r.status, r.price) == ("ok", 155990)


def test_out_of_stock_redirect_is_not_an_alert(page):
    item = product("Vijay Sales")
    serve(page, "https://www.vijaysales.com/c/laptops",
          "<title>Laptops</title><h1>Laptops</h1><p>Other laptop FX608JMR-RV049WS</p><p>₹99,990</p>")
    serve(page, item["url"], "<script>location.replace('https://www.vijaysales.com/c/laptops')</script>")
    r = pages.read_product(page, item, FLOOR)
    assert r.status == "unavailable" and r.price is None


@pytest.mark.parametrize("html,status,expected", [
    ("<h1>x</h1>", 403, "blocked"),
    ("<title>Robot Check</title><h1>Enter the characters you see below</h1>", 200, "blocked"),
    ("<h1>ASUS TUF</h1><p>₹1,49,990</p><p>FX608JMR-RV049WS</p><p>Out of Stock</p>", 200, "unavailable"),
    ("<h1>ASUS TUF F16 RTX 5050</h1><p>₹1,19,990</p><p>FX608JHR-RV057WS</p>", 200, "mismatch"),
    ("<p>loading</p>", 200, "error"),
])
def test_pages_that_must_not_alert(page, html, status, expected):
    item = product("Croma")
    serve(page, item["url"], html, status)
    assert pages.read_product(page, item, FLOOR, wait_s=3).status == expected


def test_category_page_keeps_only_matching_laptops(page):
    def card(n, title, price):
        return (f"<li><div><a href='/x/p/{n}'><img alt=x></a></div><div><h3><a href='/x/p/{n}?a=1'>{title}</a></h3>"
                f"<span>{price}</span><span>MRP ₹2,21,213</span></div></li>")
    item = next(i for i in CFG["listings"] if i["store"] == "Croma")
    serve(page, item["url"], "<h1>Gaming Laptops</h1><ul>" + "".join([
        card(1, "DELL AW15 AMD Ryzen 7 260 Gaming Laptop (16GB, 512GB SSD, NVIDIA GeForce RTX 5060)", "₹1,74,990"),
        card(2, "HP Omen Intel Core Ultra 7 255H Laptop (24GB, 1TB SSD, NVIDIA GeForce RTX 5060)", "₹1,48,990"),
        card(3, "Lenovo LOQ AMD Ryzen 7 250 Laptop (16GB, 1TB SSD, NVIDIA GeForce RTX 5060)", "₹1,29,990"),
    ]) + "</ul>")
    found, note = pages.read_listing(page, item, CFG["rules"], FLOOR)
    assert note == ""
    assert [(r.price, r.status, r.url) for r in found] == [(148990, "ok", "https://www.croma.com/x/p/2")]


def test_hp_store_cards(page):
    """HP keeps the specs in the card, not in the link, and prints the saving before the price."""
    def card(link, title, cpu, gpu, price, stock):
        return (f"<li><div><a href='/in-en/shop/products/laptops/{link}'>{title}</a><p>Up to ₹5000.00 Instant Bank Discount</p></div><p>{cpu}</p><p>16 GB RAM</p><p>1 TB SSD</p>"
                f"<p>NVIDIA GeForce RTX {gpu} (8 GB)</p><p>Up to ₹10000.00 Instant Bank Discount</p><p>MRP</p><p>₹3,08,266.00</p>"
                f"<p>SAVE</p><p>₹1,08,267.00</p><p>{price}</p><p>{stock}</p></li>")
    item = next(i for i in CFG["listings"] if i["store"] == "HP Store")
    serve(page, item["url"], "<h1>OMEN</h1><ul>" + "".join([
        card("omen-16-am0076tx-acj", "OMEN Gaming Laptop 16-am0076TX", "Intel Core i7-14650HX", 5060, "₹1,99,999.00", "Out of Stock"),
        card("omen-16-am0208tx-acj", "OMEN Gaming Laptop 16-am0208TX", "Intel Core i9-14900HX", 5060, "₹1,49,999.00", "In Stock"),
        card("victus-15-acj", "Victus Gaming Laptop 15", "Intel Core i5-13420H", 5050, "₹1,09,999.00", "In Stock"),
    ]) + "</ul>")
    found, note = pages.read_listing(page, item, CFG["rules"], FLOOR)
    assert note == "" and [(r.status, r.price) for r in found] == [("unavailable", None), ("ok", 149999)]
    assert found[1].title.startswith("RTX 5060, Core i9-14900HX, 16GB RAM, 1TB SSD | omen 16 am0208tx")


def test_hp_store_specs_with_no_space_between_them(page):
    """Copied from the live page, where the specs run together as "9955HX16 GB RAM1 TB SSD"."""
    def card(link, name, cpu, ssd, gpu, price):
        specs_ = "".join(f"<span>{s}</span>" for s in ("Windows 11 Home Single Language", cpu, "16 GB RAM", ssd,
                         '40.6 cm (16"), 2K (1920 x 1200), 165 Hz', f"NVIDIA® GeForce RTX™ {gpu} (8 GB)"))
        return (f"<li><p>Up to ₹10000.00 Instant Bank Discount &</p><a href='/in-en/shop/products/laptops/{link}'>{name}</a><div>{specs_}</div>"
                f"<p>IN STOCK</p><p>MRP</p><p>₹5,03,401.00</p><p>SAVE ₹2,73,402.00</p><p>{price}</p><p>Incl. of all taxes</p></li>")
    item = next(i for i in CFG["listings"] if i["store"] == "HP Store")
    serve(page, item["url"], "<h1>Gaming</h1><ul>" + "".join([
        card("omen-16-ap1096ax", "HyperX OMEN 16 inch Gaming Laptop PC 16-ap1096AX", "AMD Ryzen™ 9 - 9955HX", "1 TB SSD", 5060, "₹2,29,999.00"),
        card("victus-15-fb3096ax", "Victus Gaming Laptop 15-fb3096AX", "AMD Ryzen™ 7 - 260", "512 GB SSD", 5050, "₹1,54,998.99"),
        card("omen-15-xx3999ax", "OMEN Gaming Laptop 15-xx3999AX", "AMD Ryzen™ 7 - 260", "1 TB SSD", 5060, "₹1,48,998.99"),
        card("victus-15-fb3998ax", "Victus Gaming Laptop 15-fb3998AX", "AMD Ryzen™ 7 - 260", "1 TB SSD", 5060, "₹1,28,998.99"),
    ]) + "</ul>")
    found, note = pages.read_listing(page, item, CFG["rules"], FLOOR)
    assert note == "" and [(r.status, r.price) for r in found] == [("ok", 229999), ("ok", 148998)]
    assert found[0].title.startswith("RTX 5060, Ryzen 9 9955HX, 16GB RAM, 1TB SSD")


def test_amazon_page_with_a_second_hidden_heading(page):
    item = next(i for i in CFG["products"] if i["store"] == "Amazon")
    serve(page, item["url"], f"<h1 style='display:none'>Buying options</h1><p>Sponsored ₹99,990</p><h1>Laptop {item['model']},\n  16GB  RAM, 1TB SSD</h1>"
                             "<p>-20% ₹1,49,990 M.R.P.: ₹1,87,000</p><p>In stock</p><button>Add to Cart</button>")
    r = pages.read_product(page, item, FLOOR, wait_s=4)
    assert (r.status, r.price) == ("ok", 149990), r.note


def test_flipkart_offer_price_shown_first(page):
    """The price with every offer taken off must not be used when the page also gives the normal price."""
    item = product("Flipkart")
    data = '<script type="application/ld+json">{"@type":"Product","name":"ASUS TUF","offers":{"price":198000}}</script>'
    serve(page, item["url"], f"<h1>ASUS TUF F16 {item['model']}</h1><p>₹1,19,990</p><p>13%</p><p>₹1,98,000</p><p>Buy at ₹1,82,490</p>{data}")
    r = pages.read_product(page, item, FLOOR, wait_s=4)
    assert (r.status, r.price) == ("ok", 198000)


def test_other_laptops_on_the_page_are_not_read(page):
    """An advert above the real price must not become this laptop's price, even if the real price is missing."""
    item = product("Flipkart")
    advert = ("<div><a href='/acer-aspire/p/itmother1'>Acer Aspire i5</a><p>₹1,04,990</p></div>"
              "<div><a href='/hp-15/p/itmother2'><p>HP 15</p><p>₹1,14,990</p></a></div>")
    data = '<script type="application/ld+json">{"@type":"Product","name":"ASUS TUF","offers":{"price":"198000.00"}}</script>'
    html = f"<div><h1>ASUS TUF F16 {item['model']}</h1></div><div>{advert}</div><div>REAL</div>{data}"
    serve(page, item["url"], html.replace("REAL", "<p>13% ₹1,98,000</p><p>Buy now</p>"))
    r = pages.read_product(page, item, FLOOR, wait_s=4)
    assert (r.status, r.price, r.listed) == ("ok", 198000, 198000)
    serve(page, item["url"], html.replace("REAL", "<p>Buy now</p>"))
    assert pages.read_product(page, item, FLOOR, wait_s=3).status == "error"


def test_amazon_without_a_main_seller(page):
    """Copied from the live Legion page: no price of its own, only "See All Buying Options" and another
    laptop's price further down, which was read as this laptop's price until 26 Dec 2026."""
    item = next(i for i in CFG["products"] if i["store"] == "Amazon")
    serve(page, item["url"], f"<a href='/x'>See All Buying Options</a><h1>Lenovo Legion 5 {item['model']}</h1><p>1 option from ₹3,11,990.00</p>"
                             "<div><a href='/other/dp/B0AAAAAAAA'>Lenovo Legion Gaming Laptop</a><p>-5% ₹1,79,790.00 M.R.P: ₹1,88,890.00</p></div>")
    r = pages.read_product(page, item, FLOOR, wait_s=3)
    assert (r.status, r.price) == ("unavailable", None)


def test_amazon_says_why_there_is_no_price(page):
    item = next(i for i in CFG["products"] if i["store"] == "Amazon")
    serve(page, item["url"], f"<h1>Lenovo Legion 5</h1><p>{item['model']}</p><p>This item cannot be shipped to your location.</p>")
    r = pages.read_product(page, item, FLOOR, wait_s=2)
    assert r.status == "error" and "cannot be shipped" in r.note
    serve(page, item["url"], "<h4>Click the button below to continue shopping</h4><button>Continue shopping</button>")
    assert pages.read_product(page, item, FLOOR, wait_s=2).status == "blocked"


def test_cheap_find_is_checked_on_its_own_page(page):
    """The category page says 1,49,990 for a cut-off title; the laptop's own page has the last word."""
    slug = ("/hp-hyperx-omen-intel-core-i7-14th-gen-14650hx-24-gb-1-tb-ssd-windows-11-home-8-gb-graphics-"
            "nvidia-geforce-rtx-5060-gaming-laptop/p/itm123")
    item = next(i for i in CFG["listings"] if i["store"] == "Flipkart")
    serve(page, item["url"], f"""<h1>HP Gaming Laptops</h1><div><a href="{slug}?pid=1">
        <div>HP HyperX Omen Intel Core i7 14th Gen 14650HX - (24 GB/1 TB SSD/Windows 11 Home/8 GB Graphics/NVIDIA G...</div>
        <ul><li>24 GB DDR5 RAM</li><li>1 TB SSD</li></ul><div>₹1,49,990</div><div>₹2,56,816</div><div>31% off</div>
        <div>Upto ₹64,500 Off on Exchange</div></a></div>""")
    found, note = pages.read_listing(page, item, CFG["rules"], FLOOR)
    assert note == "" and [(r.status, r.price) for r in found] == [("ok", 149990)]
    robots = type("R", (), {"allowed": lambda self, url: True})()
    own = "<h1>HP HyperX Omen</h1><p>₹1,49,990</p>{}"
    serve(page, found[0].url, own.format("<button>Buy now</button>"))
    assert confirm(page, found[0], CFG, robots).status == "ok"
    serve(page, found[0].url, own.format("<button>Notify Me</button>"))
    assert confirm(page, found[0], CFG, robots).status == "unavailable"


LENOVO = """<h1>Build Your Legion 5</h1><div role=radio aria-checked=true>AMD Ryzen™ 7 260 Processor (3.80 GHz up to 5.10 GHz)</div><div id=t>₹1,92,585 Incl. Shipping & all Taxes</div><button id=cart>Add to Cart</button>
<div role=radio aria-checked=true>16 GB DDR5-5600MT/s (SODIMM)</div>
<div role=radio aria-checked=false>32 GB DDR5-5600MT/s (SODIMM)</div>
<div role=radio aria-checked=true id=a>512 GB SSD M.2 2242 PCIe Gen4 TLC</div>
<div role=radio aria-checked=false id=b>1 TB SSD M.2 2242 PCIe Gen4 TLC</div>
<div role=radio aria-checked=true>NVIDIA® GeForce RTX™ 5060 Laptop GPU 8GB GDDR7</div>
<div role=dialog id=d style="position:fixed;inset:0;background:#fff">A few specs are no longer available.
<p>NVIDIA® GeForce RTX™ 5050 (Unavailable)</p><p>Replaced With NVIDIA® GeForce RTX™ 5060 Laptop GPU</p>
<h3>Do you want to proceed?</h3><button>No</button><button onclick="d.remove()">Yes</button></div>
<script>cart.onclick = () => document.title = 'CART';
b.onclick = () => { a.ariaChecked = 'false'; b.ariaChecked = 'true';
  t.insertAdjacentHTML('afterend', '<i id=w>One moment please...</i>');
  setTimeout(() => { t.textContent = '₹2,03,853 Incl. Shipping & all Taxes'; w.remove() }, 4000) }</script>"""


def test_lenovo_waits_for_the_new_total(page):
    item = CFG["lenovo_cto"][0]
    serve(page, item["url"], LENOVO)
    r = pages.read_lenovo_cto(page, item, FLOOR, CFG["rules"])
    assert (r.status, r.price) == ("ok", 203853), r.note
    assert page.title() != "CART"


@pytest.mark.parametrize("layer", [5, 2147483647])     # above the page only, or above Lenovo's question too
def test_lenovo_works_under_a_banner(page, layer):
    item = CFG["lenovo_cto"][0]
    banner = f"<div style='position:fixed;inset:0;z-index:{layer};background:#eee'>We use cookies</div>"
    serve(page, item["url"], LENOVO.replace("position:fixed;inset:0;background", "position:fixed;inset:0;z-index:9;background")
          + banner)
    r = pages.read_lenovo_cto(page, item, FLOOR, CFG["rules"])
    assert (r.status, r.price) == ("ok", 203853), r.note
    assert page.title() != "CART"


def test_sold_out_page_shows_no_price(page):
    item = product("Flipkart")
    serve(page, item["url"], "<h1>ASUS TUF F16</h1><p>FX608JMR-RV049WS</p><p>Currently unavailable</p>"
                             "<p>Similar laptop ₹1,45,199</p>")
    r = pages.read_product(page, item, FLOOR, wait_s=3)
    assert (r.status, r.price) == ("unavailable", None)


def test_lenovo_without_the_gpu(page):
    item = CFG["lenovo_cto"][0]
    serve(page, item["url"], LENOVO.replace("5060", "4050").replace("5050", "4050"))
    r = pages.read_lenovo_cto(page, item, FLOOR, CFG["rules"])
    assert r.status == "unavailable" and "GPU" in r.note


INTEL = """<h1>Build Your Legion Pro 5i</h1><b id=t>₹2,40,000 Incl. Shipping & all Taxes</b>
<div role=radio class=c aria-checked=true>Intel® Core™ i7-13650HX Processor</div>
<div role=radio class=c aria-checked=false>Intel® Core™ Ultra 7 255HX Processor (E-cores up to 4.50 GHz)</div>
<div role=radio class=r aria-checked=true>32 GB DDR5-5600MT/s (SODIMM)</div>
<div role=radio class=r aria-checked=false>24 GB DDR5-5600MT/s (SODIMM)</div>
<div role=radio class=s aria-checked=true>512 GB SSD M.2 2242</div>
<div role=radio class=s aria-checked=false>2 TB SSD M.2 2242</div>
<div role=radio class=s aria-checked=false>1 TB SSD M.2 2242</div>
<div role=radio class=g aria-checked=true>NVIDIA® GeForce RTX™ 5070 Ti Laptop GPU 12GB</div>
<div role=radio class=g aria-checked=false>NVIDIA® GeForce RTX™ 5070 Laptop GPU 8GB</div>
<script>document.querySelectorAll('[role=radio]').forEach(o => o.onclick = () => {
  document.querySelectorAll('.' + o.className).forEach(x => x.ariaChecked = 'false'); o.ariaChecked = 'true';
  t.textContent = '₹2,2' + document.querySelectorAll('[aria-checked=true]').length + ',000 Incl. Shipping & all Taxes' })</script>"""


def test_lenovo_picks_the_cheapest_parts_that_fit(page):
    item = CFG["lenovo_cto"][-1]
    serve(page, item["url"], INTEL)
    r = pages.read_lenovo_cto(page, item, FLOOR, CFG["rules"])
    assert (r.status, r.price) == ("ok", 224000), r.note
    assert r.title.startswith("RTX 5070, Core Ultra 7 255HX, 24GB RAM, 1TB SSD | Lenovo Legion Pro 5i")


def test_lenovo_page_lists_new_builds(page):
    url = CFG["lenovo_pages"][0]
    serve(page, url, "<a href='/in/en/p/laptops/x/83m0cto1wwin2'>a</a><a href='/in/en/p/laptops/x/83zzcto1wwin1'>b</a><p>83LY0105IN</p>")
    links, note = pages.find_lenovo_builds(page, url)
    assert note == "" and [u.rsplit("=", 1)[1] for u in links] == ["83M0CTO1WWIN2", "83ZZCTO1WWIN1"]
