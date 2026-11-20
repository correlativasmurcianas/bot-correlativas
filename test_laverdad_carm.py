from camoufox.sync_api import Camoufox

def main():
    with Camoufox(headless=True) as browser:
        context = browser.new_context()
        page = context.new_page()

        # 1) Ver paginación / filtros en La Verdad
        print("=== 1. LA VERDAD PAGINACIÓN / BOTONES ===")
        page.goto("https://hemeroteca.laverdad.es/buscador?query=Murcia&edition=MUR", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(4000)
        try:
            btn = page.locator("#didomi-notice-agree-button")
            if btn.is_visible(timeout=2500):
                btn.click()
                page.wait_for_timeout(1000)
        except Exception:
            pass

        info_lv = page.evaluate(r"""() => {
            const pagBtns = Array.from(document.querySelectorAll('button, a'))
                .map(el => ({
                    tag: el.tagName,
                    t: (el.innerText || '').trim().slice(0, 40),
                    h: el.getAttribute('href') || '',
                    c: (el.className || '').toString().slice(0, 40)
                }))
                .filter(x => x.c.includes('pag') || x.t === '>' || x.t === '2' || x.t.toLowerCase().includes('siguiente') || x.t.toLowerCase().includes('ver más'))
                .slice(0, 15);
            const totalRes = document.body.innerText.match(/(\d[\d\.]*\s+resultados|Mostrando[^\n]+)/i);
            return { pagBtns, totalRes: totalRes ? totalRes[0] : '' };
        }""")
        print("Total/resumen LV:", info_lv["totalRes"])
        print("Botones paginación LV:", info_lv["pagBtns"])

        # Probar ?page=2 en La Verdad
        page.goto("https://hemeroteca.laverdad.es/buscador?query=Murcia&edition=MUR&page=2", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)
        pags2 = page.evaluate(r"""() => {
            return Array.from(document.querySelectorAll('a[href]'))
                .map(a => a.getAttribute('href'))
                .filter(h => h && /^\/?\d{2}\/\d{2}\/\d{4}\//.test(h))
                .slice(0, 4);
        }""")
        print("Muestra página 2 (?page=2):", pags2)

        # 2) Leer script.js y scripts de CARM en latin-1
        print("\n=== 2. CARM SCRIPTS EN LATIN-1 ===")
        page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(3000)

        scripts_src = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('script')).map(s => ({
                src: s.getAttribute('src') || '',
                inline: s.src ? '' : s.innerText.slice(0, 200)
            }));
        }""")
        print("Scripts en arg.inicio:", [s["src"] or ("INLINE: " + s["inline"][:80]) for s in scripts_src])

        for s in scripts_src:
            if s["src"] and ("carm" in s["src"] or s["src"].startswith("/") or s["src"].startswith(".")):
                u = s["src"] if s["src"].startswith("http") else ("https://archivogeneral.carm.es" + ("" if s["src"].startswith("/") else "/archivoGeneral/") + s["src"].lstrip("./"))
                r_s = context.request.get(u)
                txt = r_s.body().decode("latin-1", errors="replace")
                if "buscar_2019" in txt:
                    idx = txt.find("buscar_2019")
                    print(f"ENCONTRADO buscar_2019 en {u}:\n{txt[max(0, idx-30):idx+1400]}")

if __name__ == "__main__":
    main()
