"""python -m tracker [--dry-run] [--test-alert] [--only TEXT] [--show]"""
import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

from . import alerts, pages, report, specs

ROOT = Path(__file__).resolve().parent.parent
IST = timezone(timedelta(hours=5, minutes=30))


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                name, value = line.split("=", 1)
                os.environ.setdefault(name.strip(), value.strip())


def load_config() -> dict:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    for item in cfg.get("products") or []:
        if bad := specs.problems(item["title"], cfg["rules"]):
            sys.exit(f"config.yaml: {item['store']} {item['model']} breaks your rules: {', '.join(bad)}")
    return cfg


def confirm(page, r: pages.Result, cfg: dict, robots) -> pages.Result:
    """Before alerting on a category-page find, read the laptop's own page for the real price and stock."""
    if r.status != "ok" or not alerts.level(r.price, r.title, cfg) or not robots.allowed(r.url):
        return r
    own = pages.read_product(page, {"store": r.store, "title": r.title, "url": r.url}, cfg["min_price"])
    return own if own.status in ("ok", "unavailable") else r


def add_lenovo_builds(context, cfg: dict, robots) -> list[dict]:
    """The custom builds in config.yaml, plus any new ones named on Lenovo's own category pages."""
    builds = list(cfg.get("lenovo_cto") or [])
    for url in cfg.get("lenovo_pages") or []:
        known, page = {b["url"].lower() for b in builds}, context.new_page()
        try:
            links, note = pages.find_lenovo_builds(page, url) if robots.allowed(url) else ([], "robots.txt does not allow it")
        except Exception as e:
            links, note = [], str(e).splitlines()[0][:160]
        finally:
            page.close()
        new = [u for u in links if u.lower() not in known]
        builds += [{"store": "Lenovo CTO", "title": f"Lenovo Legion {u.rsplit('=', 1)[1]}", "url": u} for u in new]
        print(f"{'scanned':11} {'-':>11}  {'Lenovo CTO':17} {len(links)} custom build(s), {len(new)} new, on {url}  {note}")
    return builds[:12]                       # keeps the whole run well inside its time limit


def collect(cfg: dict, only: str, show: bool) -> list[pages.Result]:
    robots, results = pages.Robots(), []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not show)
        context = browser.new_context(locale="en-IN", timezone_id="Asia/Kolkata",
                                      viewport={"width": 1366, "height": 900})
        jobs = [("product", i) for i in cfg.get("products") or []] + \
               [("cto", i) for i in add_lenovo_builds(context, cfg, robots)] + \
               [("listing", i) for i in cfg.get("listings") or []]
        for kind, item in jobs:
            if only and only.lower() not in f"{item['store']} {item.get('title', '')} {item.get('model', '')}".lower():
                continue
            title = item.get("title", "Category page")
            page = context.new_page()
            try:
                if not robots.allowed(item["url"]):
                    batch = [pages.Result(item["store"], title, item["url"], "robots", note="robots.txt does not allow it")]
                elif kind == "product":
                    batch = [pages.read_product(page, item, cfg["min_price"])]
                elif kind == "cto":
                    batch = [pages.read_lenovo_cto(page, item, cfg["min_price"], cfg["rules"])]
                else:
                    batch, note = pages.read_listing(page, item, cfg["rules"], cfg["min_price"])
                    if note:
                        batch = [pages.Result(item["store"], title, item["url"],
                                              "blocked" if "blocked" in note else "error", note=note)]
                    else:
                        print(f"{'scanned':11} {'-':>11}  {item['store']:17} {len(batch)} matching laptop(s) on {item['url']}")
                    batch = [confirm(page, r, cfg, robots) for r in batch]
            except Exception as e:           # one broken shop must not stop the others
                batch = [pages.Result(item["store"], title, item["url"], "error", note=str(e).splitlines()[0][:160])]
            finally:
                page.close()
            for r in batch:
                price = alerts.rupees(r.price) if r.price else "-"
                print(f"{r.status:11} {price:>11}  {r.store:17} {r.title[:60]}  {r.note}", flush=True)
            results += batch
        browser.close()
    unique = {}
    for r in results:                        # exact products win over category-page copies
        unique.setdefault(r.key, r)
    return list(unique.values())


def usual_prices() -> dict:
    """The highest of the last 10 prices saved for each laptop link."""
    path, past = ROOT / "data" / "prices.csv", {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["status"] == "ok" and row["price"]:
                    past.setdefault(pages.Result(row["store"], "", row["url"], "ok").key, []).append(int(row["price"]))
    return {key: max(found[-10:]) for key, found in past.items()}


def doubt(results: list, usual: dict, cfg: dict) -> None:
    """Hold back a price that would send a mail but looks misread: the page's own product data disagrees,
    or it fell by more than a quarter and nothing on the page backs it up."""
    for r in results:
        if r.status != "ok" or not alerts.level(r.price, r.title, cfg):
            continue
        agrees = r.listed and abs(r.listed - r.price) <= r.price * 0.03
        fell = usual.get(r.key) and r.price < usual[r.key] * 0.75
        if (r.listed and r.listed >= cfg["min_price"] and not agrees) or (fell and not agrees):
            r.note = (f"read {alerts.rupees(r.price)}, not trusted: usual price {alerts.rupees(usual[r.key]) if r.key in usual else 'unknown'}, "
                      f"page data {alerts.rupees(r.listed) if r.listed else 'none'}")
            r.status, r.price = "doubtful", None
            print(f"{'doubtful':11} {'-':>11}  {r.store:17} {r.title[:60]}  {r.note}", flush=True)


def record(results: list, state: dict, now: str) -> None:
    """Append to the price history only when something changed, and rewrite the summary table."""
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    seen, path = state.setdefault("last_seen", {}), data / "prices.csv"
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        if new_file:
            out.writerow(["time_ist", "store", "laptop", "price", "status", "url"])
        for r in results:
            if r.status in ("ok", "unavailable") and seen.get(r.key) != [r.price, r.status]:
                out.writerow([now, r.store, r.title, r.price or "", r.status, r.url])
                seen[r.key] = [r.price, r.status]
    report.save_daily(data / "daily.csv", results, now[:10])
    rows = sorted(results, key=lambda r: (r.status != "ok", r.price or 10**9))
    table = "\n".join(f"| {alerts.rupees(r.price) if r.price else '-'} | {r.store} | "
                      f"[{r.title.replace('|', '/')}]({r.url}) | {r.status} |" for r in rows)
    (data / "latest.md").write_text(
        f"# Latest prices\n\nChecked {now} IST\n\n| Price | Store | Laptop | Status |\n|---|---|---|---|\n{table}\n",
        encoding="utf-8")


def broken_checks(results: list, state: dict, limit: int) -> list:
    """Checks that have just failed `limit` runs in a row, so silence is never mistaken for 'no deals'."""
    fails, newly = state.setdefault("failures", {}), []
    for r in results:
        if r.status in ("blocked", "robots", "error", "mismatch", "doubtful"):
            fails[r.key] = fails.get(r.key, 0) + 1
            if fails[r.key] == limit:
                newly.append(r)
        else:
            fails.pop(r.key, None)
    return newly


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m tracker")
    ap.add_argument("--dry-run", action="store_true", help="check prices but send and save nothing")
    ap.add_argument("--test-alert", action="store_true", help="send one test alert and stop")
    ap.add_argument("--only", default="", help="check only items containing this text, e.g. Croma")
    ap.add_argument("--show", action="store_true", help="show the browser window")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    cfg = load_config()
    if args.test_alert:
        alerts.send("Laptop tracker test", "It works. Price alerts will reach you like this.")
        print("Test alert sent.")
        return 0

    results = collect(cfg, args.only, args.show)
    doubt(results, usual_prices(), cfg)
    state_path = ROOT / "data" / "state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    sent = state.setdefault("alerted", {})
    hits = [(kind, r) for r in results if (kind := alerts.decide(r, sent, cfg))]
    if args.dry_run:
        print(f"Dry run: {len(hits)} alert(s) would be sent.")
        return 0

    failed = False
    if hits:
        try:
            alerts.send(*alerts.compose(hits, cfg))
            for kind, r in hits:             # saved only after sending, so a failed alert is retried
                sent[r.key] = {"level": kind, "price": r.price}
            print(f"Sent {len(hits)} alert(s).")
        except Exception as e:
            failed = True
            print(f"ALERT FAILED: {type(e).__name__}: {e}", file=sys.stderr)
    broken = broken_checks(results, state, cfg["failure_warning_after"])
    if broken:
        try:
            alerts.send("Laptop tracker: some shops are not being checked",
                        "These have failed for about a day, so you will not get alerts for them:\n\n" +
                        "\n\n".join(f"{r.store}: {r.title}\n{r.note}\n{r.url}" for r in broken))
        except Exception as e:
            failed = True
            for r in broken:
                state["failures"][r.key] -= 1
            print(f"ALERT FAILED: {type(e).__name__}: {e}", file=sys.stderr)

    record(results, state, datetime.now(IST).strftime("%Y-%m-%d %H:%M"))
    state_path.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
