from camoufox.sync_api import Camoufox

def main():
    with Camoufox(headless=True) as browser:
        context = browser.new_context()
        page = context.new_page()

        r_js = context.request.get("https://archivogeneral.carm.es/js/script.js?id=22222")
        txt_js = r_js.body().decode("latin-1", errors="replace")
        idx = txt_js.find("function buscar_2019()")
        print("SECOND HALF OF buscar_2019():\n", txt_js[idx + 950:idx + 3800])

if __name__ == "__main__":
    main()
