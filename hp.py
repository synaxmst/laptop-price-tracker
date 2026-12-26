from playwright.sync_api import sync_playwright
from tracker import pages
js=pages.CARDS_JS.replace("seen.set(href, box.innerText)","seen.set(href, box)").replace("([href, text]) => ({href, text})","([href, b]) => ({href, text: b.innerText, full: b.textContent.replace(/\\s+/g,' '), html: b.outerHTML.length})")
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(locale="en-IN",timezone_id="Asia/Kolkata",viewport={"width":1366,"height":900})
    g=c.new_page(); print(pages.open_page(g,"https://www.hp.com/in-en/shop/laptops-tablets/laptop-gaming.html"))
    for _ in range(6): g.wait_for_timeout(1500); g.mouse.wheel(0,4000)
    for x in g.evaluate(js)[:4]:
        print("####",x["href"],x["html"]); print("INNER",repr(x["text"][:1500])); print("FULL",x["full"][:2500])
    u=[x["href"] for x in g.evaluate(js)][1]; print(pages.open_page(g,u)); g.wait_for_timeout(5000); print("OWN",u,repr(pages.body_text(g)[:4000]))
