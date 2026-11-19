from camoufox.sync_api import Camoufox

def test_laverdad(page):
    print("\n================ 1. LA VERDAD HEMEROTECA ================")
    apis = []
    def on_resp(r):
        u = r.url
        if "laverdad" in u and not any(u.endswith(ext) for ext in (".js", ".css", ".png", ".jpg", ".svg", ".woff2")):
            apis.append((r.status, r.headers.get("content-type", ""), u))

    page.on("response", on_resp)
    page.goto("https://hemeroteca.laverdad.es/buscador", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(2500)
    try:
        btn = page.locator("#didomi-notice-agree-button")
        if btn.is_visible(timeout=3000):
            btn.click()
            page.wait_for_timeout(1000)
    except Exception:
        pass

    page.locator("form.v-frm--1 input[name='query']").fill("Salzillo")
    page.locator("form.v-frm--1 button[type='submit']").click()
    page.wait_for_timeout(6000)

    print("URL tras buscar:", page.url)
    print("Peticiones detectadas:", apis[-10:])

    # Solo enlaces dentro de <main> o fuera del header/footer
    res_main = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('main a[href], article a[href], .v-rs a[href], a[href*="subedition"], a[href*="/hemeroteca/"]').forEach(a => {
            out.push({ text: a.innerText.trim().slice(0, 80), href: a.getAttribute('href'), cls: (a.className || '').toString() });
        });
        return out.slice(0, 30);
    }""")
    print(f"Enlaces en zona resultados ({len(res_main)}):")
    for r in res_main:
        print("  ", r)

    txt_main = page.evaluate("""() => {
        const m = document.querySelector('main') || document.body;
        return m.innerText.replace(/\\s+/g, ' ').trim().slice(0, 800);
    }""")
    print("Texto en <main>:", txt_main)

    # Si hay un enlace de edición/página de hemeroteca, abrirlo para ver el botón de PDF
    cand = next((r["href"] for r in res_main if any(k in (r["href"] or "") for k in (".html", "subedition", "/20", "/19"))), None)
    if cand:
        url_pg = cand if cand.startswith("http") else ("https://hemeroteca.laverdad.es" + cand)
        print("Abriendo resultado:", url_pg)
        page.goto(url_pg, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)
        btns = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href], button'))
                .map(el => ({
                    tag: el.tagName,
                    text: (el.innerText || '').trim().slice(0, 60),
                    href: el.getAttribute('href') || '',
                    cls: (el.className || '').toString().slice(0, 50)
                }))
                .filter(x => x.text || x.href.includes('pdf') || x.cls.includes('pdf') || x.cls.includes('down'))
                .slice(0, 35);
        }""")
        for b in btns:
            print("  BTN/LINK:", b)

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
    print("Texto completo CARM (desde char 450):", body_txt[450:1800])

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
        test_laverdad(page)
        test_carm(page)

if __name__ == "__main__":
    main()
