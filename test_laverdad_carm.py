from camoufox.sync_api import Camoufox

def main():
    with Camoufox(headless=True) as browser:
        context = browser.new_context()
        page = context.new_page()

        r_js = context.request.get("https://archivogeneral.carm.es/js/script.js?id=22222")
        txt_js = r_js.body().decode("latin-1", errors="replace")
        idx = txt_js.find("function buscar_2019()")
        print("FIN DE buscar_2019():\n", txt_js[idx + 3650:idx + 4600])

        # Además, probar clic con captura de popup (nueva pestaña)
        page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)
        page.locator("#filtro_radio2").check()
        page.locator("#textfield").fill("Salzillo")

        try:
            with context.expect_page(timeout=12000) as new_page_info:
                page.locator("button:has-text('BUSCAR')").first.click()
            p_res = new_page_info.value
            p_res.wait_for_load_state("domcontentloaded", timeout=20000)
            p_res.wait_for_timeout(4000)
            print("URL POPUP RESULTADOS:", p_res.url)
            print("TEXTO RESULTADOS:", p_res.inner_text("body").replace("\n", " ")[:1200])
            enlaces = p_res.evaluate("""() => {
                return Array.from(document.querySelectorAll('a[href], img[src]'))
                    .map(el => ({ tag: el.tagName, t: (el.innerText || el.alt || '').trim().slice(0, 60), h: el.getAttribute('href') || el.getAttribute('src') || '' }))
                    .filter(x => x.h.includes('arg.') || x.h.includes('imagenes') || x.h.includes('pdf') || x.h.includes('ver'))
                    .slice(0, 25);
            }""")
            for e in enlaces:
                print("  ", e)
        except Exception as e:
            print("Sin popup al pulsar BUSCAR:", e)

if __name__ == "__main__":
    main()
