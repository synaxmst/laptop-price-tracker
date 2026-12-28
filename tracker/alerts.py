"""Decide when to alert, and send it."""
import html
import json
import os
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage

from . import specs

REPEAT_DROP = 1000      # alert again only after a further drop of this much


def rupees(n: int) -> str:
    """Indian grouping: 155990 -> Rs 1,55,990 with the rupee sign."""
    s = str(n)
    head, tail = s[:-3], s[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail])


def limits(title: str, cfg: dict) -> tuple[int, int]:
    """(alert_price, near_price) for this laptop. A weaker GPU can have a lower budget."""
    own = (cfg.get("gpu_prices") or {}).get(specs.parse(title, cfg["rules"]).gpu) or cfg
    return own["alert_price"], own["near_price"]


def level(price: int, title: str, cfg: dict) -> str:
    alert, near = limits(title, cfg)
    return "buy" if price <= alert else "close" if price <= near else ""


def decide(result, state: dict, cfg: dict) -> str:
    """Returns 'buy', 'close' or ''. Prevents repeat emails for the same price."""
    if result.status in ("unavailable", "mismatch"):
        state.pop(result.key, None)          # alert again when it is back in stock
        return ""
    if result.status != "ok" or not result.price:
        return ""
    now = level(result.price, result.title, cfg)
    if not now:
        state.pop(result.key, None)          # price went back up: re-arm
        return ""
    old = state.get(result.key)
    if not old or (now == "buy" and old["level"] == "close") or result.price <= old["price"] - REPEAT_DROP:
        return now
    if now == "close" and old["level"] == "buy":
        state[result.key] = {"level": now, "price": result.price}   # left the budget: mail again if it comes back
    return ""


def compose(hits: list, cfg: dict) -> tuple[str, str, str]:
    hits = sorted(hits, key=lambda h: h[1].price)
    best = hits[0][1]
    word = "BUY ALERT" if any(kind == "buy" for kind, _ in hits) else "Close to budget"
    subject = f"{word}: {rupees(best.price)} at {best.store}"
    lines, rows = [], []
    for kind, r in hits:
        gap = r.price - limits(r.title, cfg)[0]
        about = "within budget" if kind == "buy" else f"{rupees(gap)} over budget, check card, exchange and student offers"
        lines += [f"{rupees(r.price)}  {r.store}  ({about})", r.title, r.url, ""]
        rows.append(f"<p><b>{rupees(r.price)}</b> at {html.escape(r.store)} ({about})<br>{html.escape(r.title)}<br>"
                    f'<a href="{html.escape(r.url, quote=True)}">Open the page</a></p>')
    tip = "Before paying: match the full model number, check it is new and sold by a trusted seller, and add a 3-year warranty."
    return subject, "\n".join(lines + [tip]), "".join(rows) + f"<p>{tip}</p>"


def send(subject: str, text: str, html_body: str | None = None) -> None:
    """On GitHub, open an issue: GitHub then emails the repository owner, so no password is needed.
    Direct email is used only if you choose to set EMAIL_APP_PASSWORD."""
    if os.environ.get("EMAIL_APP_PASSWORD"):
        send_email(subject, text, html_body)
    elif os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY"):
        open_issue(subject, text)
    else:
        raise RuntimeError("nowhere to send alerts: run this on GitHub Actions, or fill in .env")


def open_issue(subject: str, text: str) -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = repo.split("/")[0]
    body = {"title": subject, "body": f"@{owner}\n\n{text}"}      # the mention makes GitHub email you
    request = urllib.request.Request(
        f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repo}/issues",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json", "Content-Type": "application/json",
                 "User-Agent": "laptop-price-tracker"})
    with urllib.request.urlopen(request, timeout=60):
        pass


def send_email(subject: str, text: str, html_body: str | None = None) -> None:
    sender, password = os.environ["EMAIL_FROM"], os.environ["EMAIL_APP_PASSWORD"].replace(" ", "")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, os.environ.get("EMAIL_TO") or sender
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST") or "smtp.gmail.com", 465, timeout=60,
                          context=ssl.create_default_context()) as server:
        server.login(sender, password)
        server.send_message(msg)
