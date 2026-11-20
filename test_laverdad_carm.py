from camoufox.sync_api import Camoufox

def test_laverdad_pagina(page):
    print("\n================ 1. LA VERDAD - PÁGINA REAL Y PAGINACIÓN ================")
    apis = []
    page.on("response", lambda r: apis.append((r.status, r.headers.get("content-type", ""), r.url)) if ("pdf" in r.url.lower() or "pdf" in (r.headers.get("content-type", "").lower()) or "hemeroteca.laverdad" in r.url) and not any(r.url.endswith(e) for e in (".js", ".css", ".woff2")) else None)

    page.goto("https://hemeroteca.laverdad.es/buscador?query=Salzillo&edition=MUR", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(4000)
    try:
        btn = page.locator("#didomi-notice-agree-button")
        if btn.is_visible(timeout=3000):
            btn.click()
            page.wait_for_timeout(1000)
    except Exception:
        pass

    # Ver enlaces de paginación y enlaces reales de páginas de Murcia
    datos_busq = page.evaluate("""() => {
        const paginas = [];
        const paginacion = [];
        document.querySelectorAll('a[href]').forEach(a => {
            const h = a.getAttribute('href') || '';
            const t = a.innerText.trim().slice(0, 60);
            if (/^\\/?\\d{2}\\/\\d{2}\\/\\d{4}\\//.test(h)) {
                paginas.push({ text: t, href: h });
            } else if (h.includes('buscador') || h.includes('page=') || h.includes('pagina=') || (a.className || '').includes('pag')) {
                paginacion.push({ text: t, href: h, cls: (a.className || '').toString() });
            }
        });
        return { paginas: paginas.slice(0, 8), paginacion: paginacion.slice(0, 10) };
    }""")
    print("Paginación detectada:", datos_busq["paginacion"])
    print("Páginas reales detectadas:", datos_busq["paginas"][:4])

    if datos_busq["paginas"]:
        href = datos_busq["paginas"][0]["href"]
        url_pg = href if href.startswith("http") else ("https://hemeroteca.laverdad.es" + ("" if href.startswith("/") else "/") + href)
        print("Abriendo página real:", url_pg)
        apis.clear()
        page.goto(url_pg, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(5000)

        elems = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href], button, img[src], iframe, embed, object'))
                .map(el => ({
                    tag: el.tagName,
                    text: (el.innerText || el.title || el.alt || '').trim().slice(0, 60),
                    href: el.getAttribute('href') || el.getAttribute('src') || el.getAttribute('data') || '',
                    cls: (el.className || '').toString().slice(0, 40)
                }))
                .filter(x => x.href.includes('pdf') || x.href.includes('jpg') || x.href.includes('png') || x.href.includes('webp') || x.text.toLowerCase().includes('pdf') || x.text.toLowerCase().includes('descarg') || x.cls.includes('pdf') || x.cls.includes('page') || x.cls.includes('hemero'))
                .slice(0, 30);
        }""")
        print("Elementos PDF / imagen / descarga en página real:")
        for el in elems:
            print("  ", el)
        print("Respuestas red página real:", apis[-15:])

def test_carm_js(page):
    print("\n================ 2. CARM - INSPECCIÓN DE buscar_2019() ================")
    page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(3000)

    info_js = page.evaluate("""() => {
        return {
            buscar_2019: typeof buscar_2019 === 'function' ? buscar_2019.toString() : 'NO EXISTE',
            form_action: document.formulario ? document.formulario.action : 'NO FORM',
            ses_val: document.getElementById('ses') ? document.getElementById('ses').value : 'NO SES'
        };
    }""")
    print("form_action:", info_js["form_action"], "| ses:", info_js["ses_val"])
    print("Código de buscar_2019():\n", info_js["buscar_2019"])

    # Probar ejecutar búsqueda y capturar errores de consola/alert
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    page.locator("#filtro_radio2").check()
    page.locator("#textfield").fill("Salzillo")
    page.evaluate("() => { if (typeof buscar_2019 === 'function') buscar_2019(); }")
    page.wait_for_timeout(6000)
    print("Dialogs/alertas CARM:", dialogs)
    print("URL tras llamar buscar_2019():", page.url)
    print("Extracto nuevo body:", page.inner_text("body").replace("\n", " ")[450:1500])

def main():
    with Camoufox(headless=True) as browser:
        page = browser.new_page()
        try:
            test_laverdad_pagina(page)
        except Exception as e:
            print("ERROR La Verdad:", e)
        try:
            test_carm_js(page)
        except Exception as e:
            print("ERROR CARM:", e)

if __name__ == "__main__":
    main()
