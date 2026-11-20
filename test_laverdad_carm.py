from camoufox.sync_api import Camoufox

def main():
    with Camoufox(headless=True) as browser:
        context = browser.new_context()
        page = context.new_page()

        page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)

        r_js = context.request.get("https://archivogeneral.carm.es/js/script.js?id=22222")
        txt_js = r_js.body().decode("latin-1", errors="replace")
        print("script.js HTTP:", r_js.status, "| len:", len(txt_js))
        idx = txt_js.find("buscar_2019")
        if idx != -1:
            print("buscar_2019():\n", txt_js[max(0, idx - 20):idx + 1200])
        else:
            print("Inicio script.js:\n", txt_js[:500])

        page.locator("#filtro_radio2").check()
        page.locator("#textfield").fill("Salzillo")
        page.evaluate("""() => {
            const f = document.getElementById('formulario');
            if (f) { f.action = './arg.buscar_2019'; f.submit(); }
        }""")
        page.wait_for_timeout(8000)

        print("URL tras enviar formulario CARM:", page.url)
        txt = page.evaluate("""() => {
            const c = document.body.cloneNode(true);
            c.querySelectorAll('header, footer, nav').forEach(e => e.remove());
            return c.innerText.replace(/\\s+/g, ' ').trim().slice(0, 1400);
        }""")
        print("Texto resultados CARM:", txt)

        links = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href], img[src]'))
                .map(el => ({
                    tag: el.tagName,
                    t: (el.innerText || el.alt || '').trim().slice(0, 60),
                    h: el.getAttribute('href') || el.getAttribute('src') || '',
                    on: el.getAttribute('onclick') || ''
                }))
                .filter(x => (x.h.includes('arg.') || x.h.includes('imagenes') || x.on) && !x.h.includes('contenido') && !x.h.includes('servicio'))
                .slice(0, 25);
        }""")
        print("Enlaces encontrados CARM:")
        for l in links:
            print("  ", l)

if __name__ == "__main__":
    main()
