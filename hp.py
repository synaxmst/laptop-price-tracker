import re
from playwright.sync_api import sync_playwright
from tracker import pages
from tracker.__main__ import load_config
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(locale="en-IN",timezone_id="Asia/Kolkata",viewport={"width":1366,"height":900})
    for it in [i for i in load_config()["products"] if i["store"]=="Amazon"]:
        g=c.new_page(); r=pages.read_product(g,it,90000); print("NEW",it["model"],r.status,r.price,r.note[:200])
        t=pages.body_text(g); m=re.search(r"₹1,54,990",t); print("NEAR",repr(t[max(0,m.start()-500):m.start()+300]) if m else None)
