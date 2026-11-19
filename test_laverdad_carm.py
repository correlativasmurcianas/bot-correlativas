import time
from camoufox.sync_api import Camoufox

def inspeccionar_pagina(page, nombre, url):
    print(f"\n================ {nombre} ================")
    print(f"Abriendo: {url}")
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)
        status = resp.status if resp else "sin respuesta"
        print(f"HTTP: {status} | URL final: {page.url}")
        print(f"Título: {page.title()}")

        # Listar inputs y botones visibles para ver los selectores reales
        elementos = page.evaluate("""() => {
            const res = [];
            document.querySelectorAll('input, button, select, form').forEach(el => {
                res.push({
                    tag: el.tagName,
                    type: el.type || '',
                    id: el.id || '',
                    name: el.name || '',
                    placeholder: el.placeholder || '',
                    text: (el.innerText || el.value || '').trim().slice(0, 60),
                    action: el.action || ''
                });
            });
            return res.slice(0, 25);
        }""")
        print("Formularios / inputs detectados:")
        for el in elementos:
            print("  ", el)

        # Mostrar algunos enlaces de muestra
        links = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href]'))
                .map(a => ({ text: a.innerText.trim().slice(0, 50), href: a.getAttribute('href') }))
                .filter(a => a.href && !a.href.startsWith('#'))
                .slice(0, 20);
        }""")
        print("Primeros enlaces:")
        for lk in links:
            print("  ", lk)

        txt = page.inner_text("body")[:400].replace("\n", " ")
        print(f"Extracto texto: {txt}")
    except Exception as e:
        print(f"ERROR en {nombre}: {type(e).__name__}: {e}")

def main():
    with Camoufox(headless=True) as browser:
        page = browser.new_page()

        # 1) Probar La Verdad Hemeroteca (buscador)
        inspeccionar_pagina(page, "LA VERDAD BUSCADOR", "https://hemeroteca.laverdad.es/buscador")

        # Intentar buscar "Salzillo" en La Verdad si hay input de texto
        try:
            inp = page.locator("input[type='text'], input[type='search']").first
            if inp.count() > 0:
                inp.fill("Salzillo")
                inp.press("Enter")
                page.wait_for_timeout(5000)
                print(f"\n[TRAS BUSCAR 'Salzillo' EN LA VERDAD] URL: {page.url}")
                enlaces_res = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('a[href]'))
                        .map(a => ({ text: a.innerText.trim().slice(0, 60), href: a.getAttribute('href') }))
                        .filter(a => a.href && (a.href.includes('.html') || a.href.includes('pdf') || a.href.includes('subedition')))
                        .slice(0, 20);
                }""")
                for r in enlaces_res:
                    print("  RES:", r)
        except Exception as e:
            print("  No se pudo lanzar búsqueda automática en La Verdad:", e)

        # 2) Probar Archivo General de la Región de Murcia (CARM)
        inspeccionar_pagina(page, "CARM ARCHIVO GENERAL", "https://archivogeneral.carm.es/archivoGeneral/arg.inicio")
        inspeccionar_pagina(page, "CARM BUSQUEDA AVANZADA", "https://archivogeneral.carm.es/archivoGeneral/arg.busqueda_avanzada")

if __name__ == "__main__":
    main()
