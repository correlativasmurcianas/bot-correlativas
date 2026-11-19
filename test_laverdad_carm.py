from camoufox.sync_api import Camoufox

def test_laverdad(page):
    print("\n================ 1. LA VERDAD HEMEROTECA ================")
    page.goto("https://hemeroteca.laverdad.es/buscador", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    # Aceptar cookies Didomi si aparece
    try:
        btn_cookies = page.locator("#didomi-notice-agree-button")
        if btn_cookies.is_visible(timeout=4000):
            btn_cookies.click()
            page.wait_for_timeout(1500)
            print("✓ Cookies Didomi aceptadas")
    except Exception:
        pass

    # Listar solo inputs/botones VISIBLES
    visibles = page.evaluate("""() => {
        const res = [];
        document.querySelectorAll('input, button, select, form').forEach(el => {
            const st = window.getComputedStyle(el);
            const r = el.getBoundingClientRect();
            if (st.display !== 'none' && st.visibility !== 'hidden' && (r.width > 0 || el.tagName === 'FORM')) {
                res.push({
                    tag: el.tagName, type: el.type || '', id: el.id || '',
                    name: el.name || '', cls: (el.className || '').toString().slice(0, 40),
                    placeholder: el.placeholder || '',
                    text: (el.innerText || el.value || '').trim().slice(0, 50),
                    action: el.action || ''
                });
            }
        });
        return res.slice(0, 30);
    }""")
    print("Elementos visibles en /buscador:")
    for v in visibles:
        print("  ", v)

    # Probar búsqueda en el primer input visible del buscador (no el del menú oculto)
    try:
        inp = page.locator("main input[type='text']:visible, form[action*='hemeroteca'] input[type='text']:visible, input:visible").first
        inp.fill("Salzillo")
        inp.press("Enter")
        page.wait_for_timeout(5000)
        print(f"URL tras buscar 'Salzillo': {page.url}")
        res_links = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href]'))
                .map(a => ({ text: a.innerText.trim().slice(0, 70), href: a.getAttribute('href') }))
                .filter(a => a.href && (a.href.includes('hemeroteca') || a.href.includes('.html') || a.href.includes('pdf') || a.href.includes('subedition')))
                .slice(0, 20);
        }""")
        print("Resultados encontrados:")
        for rl in res_links:
            print("  ", rl)

        # Abrir el primer resultado de página de hemeroteca si existe
        pagina_obj = next((r["href"] for r in res_links if ".html" in r["href"] and "hemeroteca" in r["href"] or "subedition" in r["href"]), None)
        if pagina_obj:
            url_pg = pagina_obj if pagina_obj.startswith("http") else ("https://hemeroteca.laverdad.es" + pagina_obj)
            print(f"Abriendo ejemplo de página: {url_pg}")
            page.goto(url_pg, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(4000)
            descargas = page.evaluate("""() => {
                return Array.from(document.querySelectorAll('a[href], button, iframe, embed, img'))
                    .map(el => ({
                        tag: el.tagName,
                        text: (el.innerText || el.alt || '').trim().slice(0, 50),
                        href: el.getAttribute('href') || el.getAttribute('src') || '',
                        cls: (el.className || '').toString().slice(0, 40)
                    }))
                    .filter(x => x.href.includes('pdf') || x.text.toLowerCase().includes('pdf') || x.text.toLowerCase().includes('descarg') || x.href.includes('hemeroteca'))
                    .slice(0, 20);
            }""")
            print("Elementos PDF/descarga en la página de hemeroteca:")
            for d in descargas:
                print("  ", d)
    except Exception as e:
        print("Error buscando en La Verdad:", e)

def test_carm(page):
    print("\n================ 2. ARCHIVO GENERAL CARM ================")
    page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)
    try:
        page.locator("#filtro_radio2").check()  # Documentos digitalizados
        page.locator("#textfield").fill("Salzillo")
        page.locator("button:has-text('BUSCAR')").click()
        page.wait_for_timeout(6000)
        print(f"URL tras buscar 'Salzillo' en CARM: {page.url}")
        res_links = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href], img[src]'))
                .map(el => ({
                    tag: el.tagName,
                    text: (el.innerText || el.alt || '').trim().slice(0, 70),
                    url: el.getAttribute('href') || el.getAttribute('src') || ''
                }))
                .filter(x => x.url.includes('arg.') || x.url.includes('imagenes') || x.url.includes('pdf') || x.url.includes('ver') || x.url.includes('ficha'))
                .slice(0, 25);
        }""")
        print("Enlaces / imágenes en resultados CARM:")
        for r in res_links:
            print("  ", r)
        print("Extracto resultados:", page.inner_text("body")[:500].replace("\n", " "))
    except Exception as e:
        print("Error buscando en CARM:", e)

def main():
    with Camoufox(headless=True) as browser:
        page = browser.new_page()
        test_laverdad(page)
        test_carm(page)

if __name__ == "__main__":
    main()
