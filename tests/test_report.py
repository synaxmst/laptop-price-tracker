from datetime import date

from tracker import report
from tracker.__main__ import load_config
from tracker.pages import Result

CFG = load_config()
OMEN = "HP HyperX Omen 15 i7-14650HX RTX 5060 24GB RAM 1TB SSD"
NITRO = "RTX 5050, Core i5-14450HX, 16GB RAM, 1TB SSD | acer nitro 5 intel core i5 14th gen 14450hx"


def result(price, status="ok", title=OMEN, url="https://www.flipkart.com/x/p/itm1"):
    return Result("Flipkart", title, url, status, price)


def test_daily_keeps_the_lowest_price_of_each_day(tmp_path):
    path = tmp_path / "daily.csv"
    for price, status, day in [(180000, "ok", "2027-01-05"), (170000, "ok", "2027-01-05"), (175000, "ok", "2027-01-05"),
                               (90000, "doubtful", "2027-01-05"), (None, "unavailable", "2027-01-06"), (165000, "ok", "2027-01-07")]:
        report.save_daily(path, [result(price, status)], day)
    assert [(r["date"], r["price"]) for r in report.read_daily(path)] == [("2027-01-05", 170000), ("2027-01-07", 165000)]


def test_pick_uses_one_month_the_rules_and_the_right_budget(tmp_path):
    path = tmp_path / "daily.csv"
    report.save_daily(path, [result(150000)], "2026-12-31")
    report.save_daily(path, [result(180000), result(130000, title=OMEN.replace("Omen", "Victus"), url="https://www.flipkart.com/x/p/itm2"),
                             result(157806, title=NITRO, url="https://www.flipkart.com/x/p/itm3")], "2027-01-01")
    found = report.pick(report.read_daily(path), "2027-01", CFG)
    assert [(x["name"], x["budget"]) for x in found] == [("HP HyperX Omen 15 i7-14650HX RTX 5060", 160000),
                                                        ("Acer Nitro 5 Core i5-14450HX RTX 5050", 145000)]
    assert found[0]["days"] == {date(2027, 1, 1): 180000}


def laptop(days):
    return {"days": days, "store": "Flipkart", "url": "https://x", "name": "Omen", "budget": 160000}


def test_mail_shows_the_lowest_price_and_the_graph():
    subject, text = report.compose([laptop({date(2027, 1, 1): 180000, date(2027, 1, 20): 158000, date(2027, 1, 31): 175000})],
                                   "2027-01", "https://image")
    assert subject == "Price report: January 2027"
    assert "₹1,58,000** on 20 Jan" in text and "within your limit" in text and "down ₹5,000" in text and "(https://image)" in text


def test_a_missing_day_breaks_the_line():
    page = report.page_html([laptop({date(2027, 1, 1): 180000, date(2027, 1, 2): 180000, date(2027, 1, 4): 170000})], "2027-01")
    assert page.count("<polyline") == 2


def test_graph_of_a_single_day_and_a_full_month(tmp_path):
    full = laptop({date(2027, 1, d): 185000 - 1000 * (d % 7) for d in range(1, 32) if d not in (12, 13)})
    report.draw([full, laptop({date(2027, 1, 1): 180000})], "2027-01", tmp_path / "r" / "a.png")
    report.draw([laptop({date(2027, 1, 1): 160000})], "2027-01", tmp_path / "r" / "b.png")
    assert (tmp_path / "r" / "a.png").stat().st_size > 10000


def test_a_graph_so_far_does_not_replace_the_monthly_report(tmp_path, monkeypatch):
    sent, today = [], report.datetime.now(report.IST).strftime("%Y-%m-%d")
    monkeypatch.setattr(report, "ROOT", tmp_path)
    monkeypatch.setattr(report.alerts, "send", lambda subject, text: sent.append((subject, text)))
    (tmp_path / "data").mkdir()
    report.save_daily(tmp_path / "data" / "daily.csv", [result(180000)], today)
    for extra in ([], ["--send"]):
        monkeypatch.setattr("sys.argv", ["report", "--now", *extra])
        assert report.main() == 0
    assert [p.name for p in (tmp_path / "data" / "reports").iterdir()] == [f"{today[:7]}-so-far.png"]
    assert sent[0][0].endswith("so far") and f"{today[:7]}-so-far.png" in sent[0][1]
