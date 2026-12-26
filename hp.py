import re
from playwright.sync_api import sync_playwright
from tracker import pages
from tracker.__main__ import load_config
it=next(i for i in load_config()["products"] if "B0FY33Z1YB" in i["url"])
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(locale="en-IN",timezone_id="Asia/Kolkata",viewport={"width":1366,"height":900})
    g=c.new_page(); print("OPEN",pages.open_page(g,it["url"])); g.wait_for_timeout(5000)
    t=pages.body_text(g); h=g.locator("h1").all_inner_texts(); s=pages.find_heading(t,h)
    print("H1",h); print("LEN",len(t),s,"AMOUNTS",[(m.start()-s,m[0],t[max(0,m.start()-40):m.start()]) for m in re.finditer(r"₹\s*\d[\d,]+",t)][:14])
    print("TEXT",repr(t[max(0,s-100):s+2200])); 
    r=pages.read_product(g,it,90000); print("NEW",r.status,r.price,r.note[:200])
