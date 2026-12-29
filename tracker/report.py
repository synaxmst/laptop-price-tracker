"""python -m tracker.report [--month 2026-12 | --now] [--send]

A monthly graph of each day's lowest price. It reads data/daily.csv, which every check updates."""
import argparse
import csv
import html
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import alerts, pages, specs

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))
FIELDS = ["date", "store", "laptop", "price", "url"]
MAIN, BACKUP = 6, 2      # graphs for laptops on the full budget, and for weaker GPUs with a lower one


def key(row: dict) -> str:
    return pages.Result(row["store"], "", row["url"], "ok").key


def read_daily(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [{**row, "price": int(row["price"])} for row in csv.DictReader(f)]


def save_daily(path: Path, results: list, day: str) -> None:
    """Keep one row per laptop per day: the lowest price any check read that day."""
    rows = {(r["date"], key(r)): r for r in read_daily(path)}
    for r in results:
        if r.status == "ok" and r.price:
            old = rows.get((day, r.key))
            if not old or r.price < old["price"]:
                rows[day, r.key] = {"date": day, "store": r.store, "laptop": r.title, "price": r.price, "url": r.url}
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, FIELDS)
        out.writeheader()
        out.writerows(rows.values())


def short_name(title: str) -> str:
    if "|" not in title:
        return re.split(r"\s+\d+GB RAM", title)[0]
    found, shop = (part.strip() for part in title.split("|", 1))
    gpu, cpu = found.split(", ")[:2]
    model = re.split(r"\b(?:intel|amd|gaming|wqxga|oled|latest|inch|laptop|i\d|\d{4})\b", shop.lower())[0].split()
    return f"{' '.join(w.upper() if w in ('hp', 'asus', 'rog', 'tuf') or re.match(r'\d', w) else w.title() for w in model)} {cpu} {gpu}".strip()


def pick(rows: list[dict], month: str, cfg: dict) -> list[dict]:
    """The cheapest laptops of the month that still fit the rules, one entry each with its daily prices."""
    found = {}
    for row in sorted((r for r in rows if r["date"].startswith(month)), key=lambda r: r["date"]):
        if not specs.problems(row["laptop"], cfg["rules"]):
            laptop = found.setdefault(key(row), {"days": {}})
            laptop["days"][date.fromisoformat(row["date"])] = row["price"]
            laptop.update(store=row["store"], url=row["url"], name=short_name(row["laptop"]),
                          budget=alerts.limits(row["laptop"], cfg)[1])
    ranked = sorted(found.values(), key=lambda x: min(x["days"].values()))
    main = [x for x in ranked if x["budget"] == cfg["near_price"]][:MAIN]
    return main + [x for x in ranked if x["budget"] != cfg["near_price"]][:BACKUP]


def day_name(d: date) -> str:
    return f"{d.day} {d:%b}"


def facts(x: dict) -> dict:
    low = min(x["days"].values())
    last = max(x["days"])
    return {"low": low, "low_day": min(d for d, p in x["days"].items() if p == low), "last": x["days"][last],
            "last_day": last, "change": x["days"][last] - x["days"][min(x["days"])]}


def change_text(n: int) -> str:
    return "no change" if not n else f"{'down' if n < 0 else 'up'} {alerts.rupees(abs(n))}"


def panel(x: dict, first: date, last: date, low: int, high: int) -> str:
    w, h, left, right, top, bottom = 560, 190, 52, 24, 12, 26
    span = max((last - first).days, 1)

    def px(d):
        return left + (d - first).days / span * (w - left - right)

    def py(p):
        return top + (high - p) / (high - low) * (h - top - bottom)

    svg = []
    step = 20000 if high - low <= 120000 else 50000
    for tick in range(low, high + 1, step):
        svg.append(f'<line x1="{left}" x2="{w - right}" y1="{py(tick):.1f}" y2="{py(tick):.1f}" class="grid"/>'
                   f'<text x="{left - 8}" y="{py(tick) + 4:.1f}" text-anchor="end">₹{tick / 100000:.1f}L</text>')
    for i in sorted({round(span * n / 4) for n in range(5)}):
        d = first + timedelta(days=i)
        if d <= last:
            svg.append(f'<text x="{px(d):.1f}" y="{h - 6}" text-anchor="middle">{day_name(d)}</text>')
    y = py(x["budget"])
    label_y = y - 5 if all(abs(py(p) - y + 10) > 9 for p in x["days"].values()) else y + 14
    svg.append(f'<line x1="{left}" x2="{w - right}" y1="{y:.1f}" y2="{y:.1f}" class="budget"/>'
               f'<text x="{w - right}" y="{label_y:.1f}" text-anchor="end">Your limit {alerts.rupees(x["budget"])}</text>')
    runs, previous = [], None
    for d in sorted(x["days"]):              # a day without a price leaves a gap in the line
        if previous is None or (d - previous).days > 1:
            runs.append([])
        runs[-1].append(d)
        previous = d
    for run in runs:
        points = " ".join(f"{px(d):.1f},{py(x['days'][d]):.1f}" for d in run)
        svg.append(f'<polyline points="{points}" class="line"/>')
    dots = x["days"] if span <= 10 else {run[0] for run in runs if len(run) == 1} | {facts(x)["low_day"], max(x["days"])}
    svg += [f'<circle cx="{px(d):.1f}" cy="{py(x["days"][d]):.1f}" r="4.5" class="dot"/>' for d in sorted(dots)]
    f = facts(x)
    note = (f"lowest {alerts.rupees(f['low'])} on {day_name(f['low_day'])}" if len(set(x["days"].values())) > 1
            else "same price every day it was seen")
    return (f'<section><h2>{html.escape(x["name"])}</h2><p><b>{alerts.rupees(f["last"])}</b> on {day_name(f["last_day"])}, '
            f'{html.escape(x["store"])} · {note}</p>'
            f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">{"".join(svg)}</svg></section>')


def page_html(laptops: list[dict], month: str) -> str:
    days = [d for x in laptops for d in x["days"]]
    values = [p for x in laptops for p in [*x["days"].values(), x["budget"]]]
    low, high = min(values) // 20000 * 20000, -(-max(values) // 20000) * 20000
    if high - low > 120000:
        low, high = low // 50000 * 50000, -(-high // 50000) * 50000
    if low == high:
        high += 20000
    panels = "".join(panel(x, min(days), max(days), low, high) for x in laptops)
    return f"""<!doctype html><meta charset="utf-8"><style>
body {{ margin: 0; padding: 28px; width: 1160px; background: #fff; color: #191919; font: 14px "Liberation Sans", Arial, "DejaVu Sans", sans-serif }}
h1 {{ font-size: 24px; margin: 0 0 6px }} h2 {{ font-size: 15px; margin: 0 0 3px }} p {{ margin: 0; color: #666 }} b {{ color: #191919 }}
main {{ display: grid; grid-template-columns: 560px 560px; gap: 26px 40px; margin-top: 24px }} svg {{ display: block; margin-top: 6px }}
text {{ font-size: 12px; fill: #666; stroke: #fff; stroke-width: 4; paint-order: stroke }} .grid {{ stroke: #e6e6e6 }} .budget {{ stroke: #666; stroke-width: 1.5; stroke-dasharray: 6 4 }}
.line {{ fill: none; stroke: #257de0; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round }} .dot {{ fill: #257de0; stroke: #fff; stroke-width: 2 }}
</style><h1>Laptop prices, {date.fromisoformat(month + '-01'):%B %Y}</h1>
<p>Lowest price seen each day, {day_name(min(days))} to {day_name(max(days))}. Card offers are not included. A gap means no price was read that day.</p>
<main>{panels}</main>"""


def draw(laptops: list[dict], month: str, path: Path) -> None:
    from playwright.sync_api import sync_playwright
    path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1216, "height": 800}, device_scale_factor=2)
        page.set_content(page_html(laptops, month))
        page.screenshot(path=str(path), full_page=True)
        browser.close()


def compose(laptops: list[dict], month: str, image: str) -> tuple[str, str]:
    title = f"{date.fromisoformat(month + '-01'):%B %Y}"
    best = laptops[0]                        # the cheapest on the full budget, or the cheapest backup if there is none
    f = facts(best)
    gap = f["low"] - best["budget"]
    rows = "\n".join(f"| [{x['name'].replace('|', '/')}]({x['url']}) | {x['store']} | {alerts.rupees(g['low'])} on {day_name(g['low_day'])} | "
                     f"{alerts.rupees(g['last'])} | {change_text(g['change'])} |" for x in laptops for g in [facts(x)])
    return (f"Price report: {title}",
            f"Cheapest main pick in {title}: **{best['name']}** at **{alerts.rupees(f['low'])}** on {day_name(f['low_day'])} "
            f"({best['store']}), {'within your limit' if gap <= 0 else alerts.rupees(gap) + ' over your limit'}.\n\n"
            f"![Price graph for {title}]({image})\n\n"
            f"| Laptop | Store | Lowest | Latest | Over the month |\n|---|---|---|---|---|\n{rows}\n\n"
            "Card, exchange and student offers are not included.")


def main() -> int:
    from .__main__ import load_config
    ap = argparse.ArgumentParser(prog="python -m tracker.report")
    ap.add_argument("--month", default="", help="e.g. 2026-12; the default is last month, once")
    ap.add_argument("--now", action="store_true", help="this month so far")
    ap.add_argument("--send", action="store_true", help="email the finished report")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    month = args.month or f"{datetime.now(IST).date().replace(day=1) - timedelta(days=1):%Y-%m}"
    name = month
    if args.now:                             # its own file name, so the full report still comes next month
        month = f"{datetime.now(IST):%Y-%m}"
        name = f"{month}-so-far"
    path = ROOT / "data" / "reports" / f"{name}.png"
    if not args.month and not args.now and not args.send and path.exists():
        return 0                             # last month's report is already done
    laptops = pick(read_daily(ROOT / "data" / "daily.csv"), month, load_config())
    if not laptops:
        print(f"No prices saved for {month}.")
        return 0
    if args.send:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        subject, text = compose(laptops, month, f"https://raw.githubusercontent.com/{repo}/main/data/reports/{name}.png")
        alerts.send(subject + (" so far" if args.now else ""), text)
        print(f"Sent the {month} report.")
        return 0
    draw(laptops, month, path)
    print(f"Saved {path}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("new=yes\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
