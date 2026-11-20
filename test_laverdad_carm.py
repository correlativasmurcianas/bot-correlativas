from camoufox.sync_api import Camoufox

def test_laverdad(page):
    print("\n================ 1. LA VERDAD HEMEROTECA ================")
    apis = []
    def on_resp(r):
        u = r.url
        if "laverdad" in u and not any(u.endswith(ext) for ext in (".js", ".css", ".png", ".jpg", ".svg", ".woff2", ".gif")):
            apis.append((r.status, r.headers.get("content-type", ""), u))

    page.on("response", on_resp)
    page.goto("https://hemeroteca.laverdad.es/buscador?query=Salzillo&edition=MUR", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(5000)
    try:
        btn = page.locator("#didomi-notice-agree-button")
        if btn.is_visible(timeout=3000):
            btn.click()
            page.wait_for_timeout(2000)
    except Exception:
        pass

    print("URL actual:", page.url)
    print("Peticiones detectadas:", apis[-12:])

    txt_main = page.evaluate("""() => {
        const clone = document.body.cloneNode(true);
        clone.querySelectorAll('header, footer, nav').forEach(e => e.remove());
        return clone.innerText.replace(/\\s+/g, ' ').trim().slice(0, 1400);
    }""")
    print("Texto resultados (sin header/footer):", txt_main)

    res_main = page.evaluate("""() => {
        const clone = document.body.cloneNode(true);
        clone.querySelectorAll('header, footer, nav').forEach(e => e.remove());
        const out = [];
        clone.querySelectorAll('a[href]').forEach(a => {
            const href = a.getAttribute('href') || '';
            if (href && !href.startsWith('#') && !href.startsWith('javascript')) {
                out.push({ text: a.innerText.trim().slice(0, 80), href: href, cls: (a.className || '').toString().slice(0, 40) });
            }
        });
        return out.slice(0, 30);
    }""")
    print(f"Enlaces en zona resultados ({len(res_main)}):")
    for r in res_main:
        print("  ", r)

    cand = next((r["href"] for r in res_main if any(k in (r["href"] or "") for k in ("subedition", "/20", "/19", "pdf", ".html"))), None)
    if cand:
        url_pg = cand if cand.startswith("http") else ("https://hemeroteca.laverdad.es" + ("" if cand.startswith("/") else "/") + cand)
        print("Abriendo resultado:", url_pg)
        page.goto(url_pg, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)
        btns = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href], button, iframe, embed'))
                .map(el => ({
                    tag: el.tagName,
                    text: (el.innerText || '').trim().slice(0, 60),
                    href: el.getAttribute('href') || el.getAttribute('src') || '',
                    cls: (el.className || '').toString().slice(0, 40)
                }))
                .filter(x => x.href.includes('pdf') || x.text.toLowerCase().includes('pdf') || x.text.toLowerCase().includes('descarg') || x.tag === 'IFRAME' || x.tag === 'EMBED')
                .slice(0, 25);
        }""")
        print("Botones/PDF en la página:")
        for b in btns:
            print("  ", b)

def test_carm(page):
    print("\n================ 2. ARCHIVO GENERAL CARM ================")
    apis = []
    page.on("response", lambda r: apis.append((r.status, r.url)) if "carm.es" in r.url and not any(r.url.endswith(e) for e in (".js", ".css", ".png", ".jpg", ".gif")) else None)

    page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    btn_html = page.locator("button:has-text('BUSCAR')").first.evaluate("el => el.outerHTML")
    print("HTML botón BUSCAR:", btn_html)

    page.locator("#filtro_radio2").check()
    page.locator("#textfield").fill("Salzillo")
    page.locator("button:has-text('BUSCAR')").first.click()
    page.wait_for_timeout(7000)

    print("URL tras BUSCAR en CARM:", page.url)
    print("Peticiones CARM:", apis[-10:])
    body_txt = page.inner_text("body").replace("\n", " ")
    print("Texto completo CARM (desde char 450):", body_txt[450:2000])

    enlaces_carm = page.evaluate("""() => {
        return Array.from(document.querySelectorAll('a[href], img[src]'))
            .map(el => ({
                tag: el.tagName,
                text: (el.innerText || el.alt || '').trim().slice(0, 60),
                href: el.getAttribute('href') || el.getAttribute('src') || '',
                onclick: el.getAttribute('onclick') || ''
            }))
            .filter(x => x.onclick || x.href.includes('detalle') || x.href.includes('ficha') || x.href.includes('doc') || x.href.includes('imagenes') || x.href.includes('ver'))
            .slice(0, 30);
    }""")
    print(f"Enlaces útiles CARM ({len(enlaces_carm)}):")
    for e in enlaces_carm:
        print("  ", e)

def main():
    with Camoufox(headless=True) as browser:
        page = browser.new_page()
        try:
            test_laverdad(page)
        except Exception as e:
            print("ERROR test_laverdad:", e)
        try:
            test_carm(page)
        except Exception as e:
            print("ERROR test_carm:", e)

if __name__ == "__main__":
    main()
