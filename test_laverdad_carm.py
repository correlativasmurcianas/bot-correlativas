from camoufox.sync_api import Camoufox

def main():
    with Camoufox(headless=True) as browser:
        context = browser.new_context()
        page = context.new_page()

        # 1) Probar descarga real del PDF de La Verdad y paginación
        print("=== 1. TEST PDF LA VERDAD ===")
        page.goto("https://hemeroteca.laverdad.es/buscador?query=Murcia&edition=MUR", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)
        try:
            btn = page.locator("#didomi-notice-agree-button")
            if btn.is_visible(timeout=2500):
                btn.click()
                page.wait_for_timeout(1000)
        except Exception:
            pass

        pags_busq = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href]'))
                .map(a => ({ t: a.innerText.trim().slice(0, 40), h: a.getAttribute('href'), c: (a.className || '').toString() }))
                .filter(x => x.h && (x.h.includes('page=') || x.h.includes('buscador?') || x.c.includes('pag')))
                .slice(0, 15);
        }""")
        print("Paginación para 'Murcia':", pags_busq)

        url_ej = "https://hemeroteca.laverdad.es/18/09/2026/22/5928592775479cb4ed9c863d0f84760e.html?subedition=MUR"
        page.goto(url_ej, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)

        loc_pdf = page.locator("a.download-paper")
        if loc_pdf.count() > 0:
            pdf_href = loc_pdf.first.get_attribute("href")
            print("Enlace PDF detectado:", pdf_href)
            if pdf_href:
                r_pdf = context.request.get(pdf_href, headers={"Referer": url_ej})
                body = r_pdf.body()
                print(f"Descarga PDF -> HTTP {r_pdf.status} | {len(body)} bytes | Empieza por: {body[:12]}")
        else:
            print("No apareció a.download-paper:", page.inner_text("body")[:300])

        # 2) Ver qué contiene script.js y qué pasa en CARM
        print("\n=== 2. TEST SCRIPT.JS CARM ===")
        errores_js = []
        page.on("pageerror", lambda e: errores_js.append(str(e)))
        page.on("console", lambda m: errores_js.append(m.text) if m.type == "error" else None)

        page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)
        print("Errores JS en CARM:", errores_js[:5])

        r_js = context.request.get("https://archivogeneral.carm.es/js/script.js?id=22222")
        txt_js = r_js.text()
        print("script.js HTTP:", r_js.status, "| len:", len(txt_js))
        idx = txt_js.find("buscar_2019")
        if idx != -1:
            print("Fragmento buscar_2019 en script.js:\n", txt_js[max(0, idx - 30):idx + 800])
        else:
            print("Primeros 400 chars de script.js:\n", txt_js[:400])

if __name__ == "__main__":
    main()
