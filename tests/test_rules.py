import pytest

from tracker import alerts, prices, specs
from tracker.__main__ import broken_checks, load_config
from tracker.pages import Result

CFG = load_config()
RULES = CFG["rules"]

GOOD = [
    "Asus TUF F16 FX608JMR-RV049WS Gaming Laptop (Intel Core i7 14650HX/16 GB/1 TB SSD/8 GB-NVIDIA GeForce RTX 5060 Laptop GPU/Windows 11 Home), 40.64 cm - 16 inch",
    "Asus TUF F16 FX608JMI-TU251WS Gaming Laptop (Intel Core i7 14650HX/16 GB/1 TB/RTX5060/Windows 11 Home)",
    "ASUS TUF F16 Intel Core i7 14th Generation Gaming Laptop (16GB, 1TB SSD, Windows 11 Home, 8GB Graphics, 16 inch 165 Hz, NVIDIA GeForce RTX 5060)",
    "Lenovo Legion 5 2025 AMD Ryzen 7 260 | NVIDIA RTX 5060 8GB (16GB RAM/1TB SSD/WUXGA IPS/165Hz)",
    "Lenovo Legion 5 2025 AMD Ryzen 7 Octa Core 260 - (16 GB/1 TB SSD/Windows 11 Home/8 GB Graphics/NVIDIA GeForce RTX 5060/165 Hz)",
    "HP Omen, Intel Core Ultra 7 255H, 8GB RTX 5060 (24GB DDR5, 1TB SSD) 165Hz, 2k WUXGA",
    "Lenovo Legion Pro 5 2025, Intel Core Ultra 7 255HX, RTX 5060-8GB, 32GB RAM, 1TB SSD, WQXGA OLED",
    "HP Omen, AMD Ryzen 9 8940HX, 8GB RTX 5060, 24GB DDR5(Upgradeable) 1TB SSD, 165Hz",
    "HP OMEN Intel Core i7 14th Gen 14650HX - (24 GB/1 TB SSD/Windows 11 Home/8 GB Graphics/NVIDIA GeForce RTX 5060) 16-am0239TX",
    "HP OMEN 16, Intel Ultra 7 255H(Beats Intel i7-14700), NVIDIA RTX 5060, 64GB DDR5 RAM, 1TB SSD",
    "Laptop AMD Ryzen AI 7 350 RTX 5060 16GB 1TB SSD",
]
BAD = [
    ("Lenovo LOQ 2025 AMD Ryzen 7 250| NVIDIA RTX 5060 8GB (24GB RAM/1TB SSD/144Hz)", "CPU"),
    ("Laptop AMD Ryzen 7 170 RTX 5060 16GB RAM 1TB SSD", "CPU"),
    ("Lenovo Legion 5 2025 Intel Core i7-13650HX | NVIDIA RTX 5060 8GB (16GB RAM/1TB SSD)", "CPU"),
    ("ASUS Gaming V16 Intel Core 7 240H RTX 5060 16GB RAM 1TB SSD", "CPU"),
    ("Laptop Intel Core Ultra 7 155H RTX 5060 16GB RAM 1TB SSD", "CPU"),
    ("Laptop Intel Core Ultra 5 235H RTX 5060 16GB RAM 1TB SSD", "CPU"),
    ("HP Omen 16, Intel Core Ultra 7 255H, 8GB RTX 5050, 24GB DDR5 1TB SSD", "GPU"),
    ("Laptop Ryzen 7 260 RTX 5060 Ti 16GB RAM 1TB SSD", "GPU"),
    ("Asus TUF FX610JM (Intel Core i7 14650HX/16 GB/512 GB SSD/8 GB-NVIDIA GeForce RTX 5060)", "SSD"),
    ("Laptop i7-14650HX RTX 5060 16GB RAM 512GB SSD with 1TB External HDD", "SSD"),
    ("Laptop i7-14650HX RTX 5060 8GB, 8GB RAM, 1TB SSD", "RAM"),
    ("(Refurbished) ASUS TUF F16 i7 14650HX RTX 5060-8GB/16GB/1TB", "not new"),
]


@pytest.mark.parametrize("title", GOOD)
def test_accepts(title):
    assert specs.problems(title, RULES) == []


@pytest.mark.parametrize("title,why", BAD)
def test_rejects(title, why):
    found = specs.problems(title, RULES)
    assert len(found) == 1 and found[0].startswith(why), found


@pytest.mark.parametrize("text,price", [
    ("₹155,990.00 (Incl. all Taxes)\nOR\n₹4,501/mo*\nMRP: ₹173,990.00\n(Save ₹18,000, 10.35% off)", 155990),
    ("₹2,24,990.00\n22% OFF\nMRP\n₹2,87,990.00", 224990),
    ("MRP\n₹2,87,990.00\n₹2,24,990.00", 224990),
    ("↓10%\n2,06,390\n₹1,86,490\n₹1,69,250 with No Cost EMI offer", 186490),
    ("₹1,69,250 with No Cost EMI offer\n₹1,86,490", 186490),
    ("-30% ₹\n1,49,999\nM.R.P.: ₹1,73,990", 149999),
    ("14% OFF\n₹1,50,000", 150000),
    ("Rs. 1,49,990", 149990),
    ("Buy at ₹1,60,980\n₹1,79,990\n₹2,06,390", 179990),
    ("Exchange up to ₹1,20,000 off", None),
    ("EMI from ₹4,501", None),
])
def test_selling_price(text, price):
    assert prices.selling_price(text, 90000) == price


def test_product_id():
    assert prices.product_id("https://www.croma.com/x-/p/316160") == "316160"
    assert prices.product_id("https://www.flipkart.com/x/p/itm07fa55fee8239") == "itm07fa55fee8239"
    assert prices.product_id("https://www.amazon.in/x/dp/B0FY33Z1YB") == "B0FY33Z1YB"
    assert prices.product_id("https://www.reliancedigital.in/product/a-mbp1vw-9263265") == "9263265"
    assert all(prices.product_id(i["url"]) for i in CFG["products"])


def test_rupees():
    assert [alerts.rupees(n) for n in (999, 1500, 155990, 1234567)] == ["₹999", "₹1,500", "₹1,55,990", "₹12,34,567"]


def test_alert_story():
    """One email per real change: close, no repeat, buy, further drop, back up, back down."""
    state = {}

    def step(price, status="ok"):
        r = Result("Croma", "x", "https://c.com/p/1", status, price)
        kind = alerts.decide(r, state, CFG)
        if kind:
            state[r.key] = {"level": kind, "price": price}
        return kind

    assert step(173990) == ""
    assert step(155990) == "close"
    assert step(155990) == ""
    assert step(150000) == "buy"
    assert step(149500) == ""
    assert step(148900) == "buy"
    assert step(None, "blocked") == ""
    assert step(148900) == ""
    assert step(165000) == ""
    assert step(149990) == "buy"
    assert step(149990, "unavailable") == ""
    assert step(149990) == "buy"


def test_email_text():
    subject, text, body = alerts.compose([("close", Result("Croma", "TUF <F16>", "https://c.com/p/1", "ok", 155990))], CFG)
    assert subject == "Close to budget: ₹1,55,990 at Croma"
    assert "₹5,990 over budget" in text and "&lt;F16&gt;" in body


def test_warns_once_when_a_shop_keeps_failing():
    state, bad = {}, [Result("Amazon", "x", "https://a.in/dp/B0FY33Z1YB", "blocked")]
    assert [len(broken_checks(bad, state, 3)) for _ in range(5)] == [0, 0, 1, 0, 0]
    broken_checks([Result("Amazon", "x", "https://a.in/dp/B0FY33Z1YB", "ok", 1)], state, 3)
    assert state["failures"] == {}


def test_alert_goes_out_as_a_github_issue_without_a_password(monkeypatch):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    got = {}

    class Api(BaseHTTPRequestHandler):
        def do_POST(self):
            got.update(path=self.path, auth=self.headers["Authorization"],
                       body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(201)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.handle_request, daemon=True).start()
    monkeypatch.delenv("EMAIL_APP_PASSWORD", raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/laptop-price-tracker")
    monkeypatch.setenv("GITHUB_API_URL", f"http://127.0.0.1:{server.server_port}")
    alerts.send("BUY ALERT: ₹1,49,990 at Croma", "link")
    assert got["path"] == "/repos/someone/laptop-price-tracker/issues" and got["auth"] == "Bearer t"
    assert got["body"] == {"title": "BUY ALERT: ₹1,49,990 at Croma", "body": "@someone\n\nlink"}
