import re
from playwright.sync_api import sync_playwright
from tracker import pages
from tracker.__main__ import load_config
cfg=load_config(); items=[i for i in cfg["products"] if i["store"]=="Flipkart" and re.search("itm0eff8c6ef94a7|itm07fa55fee8239",i["url"])]
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(locale="en-IN",timezone_id="Asia/Kolkata",viewport={"width":1366,"height":900})
    for it in items:
        g=c.new_page(); pages.open_page(g,it["url"]); g.wait_for_timeout(4000)
        t=pages.body_text(g); h=g.locator("h1").all_inner_texts(); s=pages.find_heading(t,h)
        print("##",it["title"],"| h1:",h,"| old:",pages.prices.selling_price(t[s:s+3000],90000)); print("TEXT",repr(t[max(0,s-300):s+1500]))
        print("DATA",pages.structured_data(g)); print("CARDS",repr(g.evaluate("""()=>[...document.querySelectorAll('a[href*="/p/"]')].slice(0,5).map(a=>[a.href.slice(24,70),a.innerText.slice(0,60)])""")))
        r=pages.read_product(g,it,90000); print("NEW",r.status,r.price,r.listed,r.note)
