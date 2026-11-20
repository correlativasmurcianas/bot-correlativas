import re
from curl_cffi import requests as cffi_requests

def main():
    s = cffi_requests.Session(impersonate="chrome")

    print("=== 1. TEST DIRECTO LA VERDAD (curl_cffi) ===")
    r1 = s.get("https://hemeroteca.laverdad.es/buscador?query=Salzillo&edition=MUR&page=1", timeout=15)
    print("Buscador LV HTTP:", r1.status_code, "| bytes:", len(r1.text))
    urls_mur = re.findall(r'href=["\'](/\d{2}/\d{2}/\d{4}/\d+/[^"\']+subedition=MUR)["\']', r1.text)
    print("Páginas MUR encontradas:", urls_mur[:3])
    if urls_mur:
        u_pg = "https://hemeroteca.laverdad.es" + urls_mur[0]
        r_pg = s.get(u_pg, timeout=15)
        m_pdf = re.search(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', r_pg.text)
        print("Página LV HTTP:", r_pg.status_code, "| PDF:", m_pdf.group(1) if m_pdf else "NO ENCONTRADO")
        if m_pdf:
            r_pdf = s.get(m_pdf.group(1), headers={"Referer": u_pg}, timeout=20)
            print("Descarga PDF:", r_pdf.status_code, "| bytes:", len(r_pdf.content), "| header:", r_pdf.content[:10])

    print("\n=== 2. TEST DIRECTO CARM (curl_cffi) ===")
    r2 = s.get(
        "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
        params={"campo_busqueda": "Salzillo", "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "10"},
        timeout=15,
    )
    print("Buscador CARM HTTP:", r2.status_code, "| bytes:", len(r2.text))
    imgs = re.findall(r'https://archivoconsulta\.carm\.es/[^"\'\s<>]+\.jpg', r2.text, re.I)
    print("Imágenes encontradas CARM:", len(imgs), imgs[:3])
    if imgs:
        r_img = s.get(imgs[0], timeout=15)
        print("Descarga JPG CARM:", r_img.status_code, "| bytes:", len(r_img.content), "| header:", r_img.content[:8])

if __name__ == "__main__":
    main()
