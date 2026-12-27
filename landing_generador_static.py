"""Pilar 6B: Generador estático SEO y RGPD para GitHub Pages (0€/mes).

Genera en `docs/`:
- `index.html`: catálogo oficial de Libros 1 y 2, facsímiles PDF/A, formulario ARCHIVO
  con consentimiento RGPD, mecenazgo Ko-fi/Stripe, paleta real de las 15 cofradías,
  Schema.org JSON-LD, propagación UTM y cabeceras meta seguras.
- `manifest.webmanifest`: base instalable PWA (móvil/tablet Android en Fase 8).
- `mapa_salzillo_xviii.html`: copia automática si existe en la raíz del repo.
- `sitemap.xml`, `robots.txt` y `.nojekyll`.

Compatible con Python 3.12+, Astral ty 1.0, ruff y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
from pathlib import Path

from ecosistema_contratos import (
    PALETA_COFRADIAS_MURCIA,
    escribir_json_atomico,
    hash_estable,
    url_publica_segura,
    utc_now_iso,
)
from monetizacion_funnel import CATALOGO_PRODUCTOS, resolver_url_producto


def _url_segura_o_ancla(url: str, fallback: str = "#catalogo") -> str:
    limpia = url.strip()
    if limpia.startswith("#"):
        return limpia
    if limpia.startswith("https://") and url_publica_segura(limpia, verificar_dns=False):
        return limpia
    return fallback


def _construir_json_ld_libros(base_url: str) -> str:
    url_limpia = base_url.rstrip("/") or "https://correlativasmurcianas.github.io"
    entidades: list[dict[str, object]] = [
        {
            "@context": "https://schema.org",
            "@type": "Book",
            "name": "Libro de la Historia de la Semana Santa de Murcia",
            "author": {"@type": "Organization", "name": "Las Correlativas Murcianas"},
            "inLanguage": "es",
            "bookFormat": "https://schema.org/Paperback",
            "url": f"{url_limpia}/#libro1_cronica_fisico",
            "description": (
                "Crónica documental en fuente cerrada sobre las cofradías y procesiones "
                "de Murcia capital (ss. XVII-XX)."
            ),
        },
        {
            "@context": "https://schema.org",
            "@type": "Book",
            "name": "Francisco Salzillo: Biografía y Catálogo Razonado Documental",
            "author": {"@type": "Organization", "name": "Las Correlativas Murcianas"},
            "inLanguage": "es",
            "bookFormat": "https://schema.org/Paperback",
            "url": f"{url_limpia}/#libro2_salzillo_fisico",
            "description": (
                "Biografía documental basada en protocolos notariales del s. XVIII, "
                "vida posterior de sus esculturas y cartografía histórica de Murcia."
            ),
        },
    ]
    return json.dumps(entidades, ensure_ascii=False).replace("</", "<\\/")


def _render_tarjetas_productos(landing_base_url: str) -> str:
    tarjetas: list[str] = []
    etiqueta_tipo: dict[str, str] = {
        "lead_magnet": "Descarga gratuita",
        "preventa_fisica": "Preventa edición impresa",
        "facsimil_digital": "Edición digital PDF/A",
        "mecenazgo": "Mecenazgo cultural",
    }
    texto_boton: dict[str, str] = {
        "lead_magnet": "Solicitar muestra gratis",
        "preventa_fisica": "Reservar ejemplar físico",
        "facsimil_digital": "Descargar edición PDF/A",
        "mecenazgo": "Apoyar digitalización",
    }

    for prod in CATALOGO_PRODUCTOS:
        url_btn = resolver_url_producto(
            prod.producto_id,
            landing_base_url=landing_base_url,
            plataforma="landing",
            utm_campaign="catalogo_web",
        )
        href = html.escape(_url_segura_o_ancla(url_btn, f"#{prod.producto_id}"), quote=True)
        precio_txt = "Gratis" if prod.precio_eur <= 0 else f"{prod.precio_eur:.2f} €".replace(".", ",")
        if prod.tipo == "mecenazgo":
            precio_txt = f"Desde {precio_txt}"
        badge = html.escape(etiqueta_tipo.get(prod.tipo, "Archivo"))
        btn_lbl = html.escape(texto_boton.get(prod.tipo, "Acceder"))
        tarjetas.append(
            f'<article class="card" id="{html.escape(prod.producto_id, quote=True)}">'
            f'<div class="badge">{badge}</div>'
            f'<h3>{html.escape(prod.nombre)}</h3>'
            f'<p class="desc">{html.escape(prod.descripcion)}</p>'
            f'<div class="card-foot">'
            f'<span class="price">{html.escape(precio_txt)}</span>'
            f'<a class="btn utm-prop" href="{href}" rel="noopener noreferrer">{btn_lbl}</a>'
            f"</div></article>"
        )
    return "\n".join(tarjetas)


def _render_cinta_cofradias() -> str:
    items: list[str] = []
    for key, pal in PALETA_COFRADIAS_MURCIA.items():
        if key == "otros":
            continue
        items.append(
            f'<div class="cof-pill">'
            f'<span class="swatch" style="background:{html.escape(pal.tunica_hex, quote=True)};'
            f'border-color:{html.escape(pal.acento_hex, quote=True)}"></span>'
            f'<div><strong>{html.escape(pal.nombre)}</strong>'
            f'<small>{html.escape(pal.dia_salida)} · {html.escape(pal.sede)}</small></div>'
            f"</div>"
        )
    return "\n".join(items)


def generar_landing_html(
    *,
    landing_base_url: str = "",
    form_endpoint: str = "",
    tiene_mapa_salzillo: bool = False,
) -> str:
    """Genera HTML5 editorial completo con OpenGraph, JSON-LD, RGPD y propagación UTM."""
    base_url_clean = landing_base_url.strip().rstrip("/") or "https://correlativasmurcianas.github.io"
    endpoint_ok = (
        form_endpoint.strip()
        if form_endpoint.strip().startswith("https://") and url_publica_segura(form_endpoint, verificar_dns=False)
        else ""
    )
    json_ld = _construir_json_ld_libros(base_url_clean)
    tarjetas_html = _render_tarjetas_productos(landing_base_url)
    cofradias_html = _render_cinta_cofradias()

    bloque_mapa = (
        '<section class="panel-mapa" id="mapa-salzillo">'
        "<h2>Cartografía Histórica Interactiva de Francisco Salzillo (s. XVIII)</h2>"
        "<p>Explora las casas, talleres, morerales, acequias históricas y contratos "
        "notariales georreferenciados sobre el parcelario de Murcia.</p>"
        '<a class="btn btn-sec" href="mapa_salzillo_xviii.html">Abrir Mapa Histórico s. XVIII ↗</a>'
        "</section>"
        if tiene_mapa_salzillo
        else ""
    )

    if endpoint_ok:
        form_html = (
            f'<form id="form-archivo" action="{html.escape(endpoint_ok, quote=True)}" method="POST" class="archivo-form">'
            '<label for="email">Tu correo electrónico</label>'
            '<input id="email" name="email" type="email" required placeholder="tu@correo.es" autocomplete="email">'
            '<input type="hidden" name="utm_source" id="f_utm_source" value="landing">'
            '<input type="hidden" name="utm_medium" id="f_utm_medium" value="organico">'
            '<input type="hidden" name="utm_campaign" id="f_utm_campaign" value="archivo">'
            '<label class="rgpd-check">'
            '<input type="checkbox" name="consentimiento_rgpd" value="1" required>'
            "Acepto recibir la muestra gratuita y avisos de las ediciones de Las Correlativas Murcianas (puedes darte de baja en cualquier momento)."
            "</label>"
            '<button type="submit" class="btn">Recibir Dossier ARCHIVO gratis</button>'
            "</form>"
        )
    else:
        correo_fb = os.environ.get("LIBRO_EMAIL_RESPUESTA", "contacto@lascorrelativasmurcianas.es").strip()
        mailto = f"mailto:{html.escape(correo_fb, quote=True)}?subject=Solicitud%20Dossier%20ARCHIVO"
        form_html = (
            '<div class="archivo-form">'
            "<p>Solicita el envío gratuito de la muestra documental y aviso de tirada impresa:</p>"
            f'<a class="btn" href="{mailto}">Solicitar Dossier ARCHIVO por correo</a>'
            "</div>"
        )

    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="X-Content-Type-Options" content="nosniff">
<meta name="theme-color" content="#6A1B1A">
<link rel="manifest" href="manifest.webmanifest">
<title>Las Correlativas Murcianas · Archivo, Libros y Catálogo de Salzillo</title>
<meta name="description" content="Divulgación documental en fuente cerrada de la Semana Santa de Murcia y los protocolos notariales de Francisco Salzillo (ss. XVII-XX).">
<meta property="og:type" content="website">
<meta property="og:title" content="Las Correlativas Murcianas · Libros y Archivo Documental">
<meta property="og:description" content="Crónica histórica de la Semana Santa de Murcia y Catálogo Razonado Documental de Francisco Salzillo.">
<meta property="og:url" content="{html.escape(base_url_clean, quote=True)}/">
<link rel="canonical" href="{html.escape(base_url_clean, quote=True)}/">
<script type="application/ld+json">{json_ld}</script>
<style>
:root{{--bg:#FAF7F2;--box:#F1EBE0;--ink:#1A1817;--muted:#5C4F47;--acc:#6A1B1A;--oro:#9A7B3E;--rule:#D8CCB8}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font-family:Georgia,'Times New Roman',serif;line-height:1.65}}
header{{background:linear-gradient(135deg,#421111,#6A1B1A);color:#FAF7F2;padding:44px 20px;text-align:center;border-bottom:4px solid var(--oro)}}
header .kicker{{letter-spacing:2px;font-size:.82rem;text-transform:uppercase;color:#E6C987;font-family:system-ui,sans-serif;font-weight:700}}
header h1{{margin:10px auto 12px;max-width:780px;font-size:clamp(1.7rem,3.4vw,2.55rem);line-height:1.2}}
header p{{margin:0 auto;max-width:680px;font-size:1.05rem;opacity:.94}}
.nav-cta{{margin-top:22px;display:flex;gap:12px;justify-content:center;flex-wrap:wrap}}
main{{max-width:1040px;margin:0 auto;padding:28px 18px 64px}}
h2{{color:var(--acc);font-size:1.5rem;border-bottom:2px solid var(--oro);padding-bottom:6px;margin-top:40px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px;margin-top:18px}}
.card{{background:#fff;border:1px solid var(--rule);border-top:4px solid var(--acc);border-radius:6px;padding:18px;display:flex;flex-direction:column;justify-content:space-between}}
.badge{{display:inline-block;font-family:system-ui,sans-serif;font-size:.74rem;font-weight:700;text-transform:uppercase;letter-spacing:.7px;color:var(--acc);background:var(--box);padding:3px 9px;border-radius:999px;margin-bottom:8px;align-self:flex-start}}
.card h3{{margin:6px 0 8px;font-size:1.12rem;line-height:1.3}}
.card .desc{{margin:0 0 16px;color:var(--muted);font-size:.95rem}}
.card-foot{{display:flex;align-items:center;justify-content:space-between;gap:10px;border-top:1px solid var(--rule);padding-top:12px}}
.price{{font-size:1.15rem;font-weight:700;color:var(--acc)}}
.btn{{display:inline-block;background:var(--acc);color:#FAF7F2;text-decoration:none;padding:10px 16px;border-radius:5px;font-family:system-ui,sans-serif;font-size:.92rem;font-weight:600;border:none;cursor:pointer}}
.btn:hover{{background:#531413}}
.btn-sec{{background:#2c1e16;border:1px solid var(--oro)}}
.panel-archivo{{background:var(--box);border:1px solid var(--rule);border-left:5px solid var(--acc);border-radius:6px;padding:22px;margin-top:26px}}
.archivo-form{{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:12px}}
.archivo-form label{{font-family:system-ui,sans-serif;font-size:.88rem;font-weight:600;width:100%}}
.archivo-form label.rgpd-check{{display:flex;gap:8px;align-items:flex-start;font-weight:400;font-size:.82rem;color:var(--muted);margin:4px 0}}
.archivo-form input[type="email"]{{flex:1;min-width:220px;padding:11px 12px;border:1px solid #9c8c78;border-radius:5px;font-size:1rem}}
.panel-mapa{{background:#fff;border:1px solid var(--rule);border-radius:6px;padding:22px;margin-top:28px}}
.cof-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px;margin-top:16px}}
.cof-pill{{display:flex;gap:10px;align-items:center;background:#fff;border:1px solid var(--rule);border-radius:6px;padding:9px 11px;font-family:system-ui,sans-serif;font-size:.84rem}}
.cof-pill strong{{display:block;color:var(--ink)}}
.cof-pill small{{color:var(--muted);font-size:.76rem}}
.swatch{{width:20px;height:20px;border-radius:50%;border:2px solid var(--oro);flex-shrink:0}}
footer{{background:#221814;color:#e7ded1;text-align:center;padding:24px 16px;font-size:.88rem;font-family:system-ui,sans-serif}}
</style>
</head>
<body>
<header>
  <div class="kicker">Archivo Documental · @lascorrelativasmurcianas</div>
  <h1>Historia viva de la Semana Santa de Murcia y protocolos de Francisco Salzillo</h1>
  <p>Investigación en fuente cerrada sobre prensa histórica, actas capitulares y protocolos notariales (ss. XVII–XX). Sin invención ni clichés.</p>
  <div class="nav-cta">
    <a class="btn" href="#archivo-gratis">Descargar Dossier ARCHIVO gratis</a>
    <a class="btn btn-sec" href="#catalogo">Ver Libros y Facsímiles</a>
  </div>
</header>
<main>
  <section class="panel-archivo" id="archivo-gratis">
    <h2>¿Vienes por el comentario «ARCHIVO»?</h2>
    <p>Recibe gratis nuestra selección de recortes históricos verificados y apúntate a la lista prioritaria para la tirada impresa de los tomos.</p>
    {form_html}
  </section>

  <section id="catalogo">
    <h2>Ediciones Impresas, Facsímiles Digitales y Mecenazgo</h2>
    <div class="grid">
      {tarjetas_html}
    </div>
  </section>

  {bloque_mapa}

  <section id="cofradias">
    <h2>Las 15 Cofradías de Murcia Capital en Nuestro Archivo</h2>
    <div class="cof-grid">
      {cofradias_html}
    </div>
  </section>
</main>
<footer>
  <p>© Las Correlativas Murcianas · Edición documental en fuente cerrada · Murcia, España</p>
</footer>
<script>
(function(){{
  var p = new URLSearchParams(window.location.search);
  var src = p.get('utm_source') || '';
  var med = p.get('utm_medium') || '';
  var cmp = p.get('utm_campaign') || '';
  if (src) {{
    var elS = document.getElementById('f_utm_source');
    var elM = document.getElementById('f_utm_medium');
    var elC = document.getElementById('f_utm_campaign');
    if (elS) elS.value = src;
    if (elM && med) elM.value = med;
    if (elC && cmp) elC.value = cmp;
    document.querySelectorAll('a.utm-prop').forEach(function(a){{
      var h = a.getAttribute('href') || '';
      if (h.indexOf('https://') === 0) {{
        var sep = h.indexOf('?') >= 0 ? '&' : '?';
        a.setAttribute('href', h + sep + 'utm_source=' + encodeURIComponent(src) + '&utm_campaign=' + encodeURIComponent(cmp || 'web'));
      }}
    }});
  }}
}})();
</script>
</body>
</html>
"""


def _escribir_atomico_texto(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(contenido, encoding="utf-8")
    tmp.replace(ruta)


def construir_sitio_statico_pages(
    salida_dir: Path = Path("docs"),
    *,
    landing_base_url: str = "",
    form_endpoint: str = "",
    mapa_salzillo_origen: Path = Path("mapa_salzillo_xviii.html"),
    manifiesto_path: Path | None = None,
) -> dict[str, object]:
    """Genera sitio estático completo + base PWA para GitHub Pages (`docs/`)."""
    salida_dir.mkdir(parents=True, exist_ok=True)
    tiene_mapa = False
    if mapa_salzillo_origen.is_file():
        shutil.copy2(mapa_salzillo_origen, salida_dir / "mapa_salzillo_xviii.html")
        tiene_mapa = True

    html_doc = generar_landing_html(
        landing_base_url=landing_base_url,
        form_endpoint=form_endpoint,
        tiene_mapa_salzillo=tiene_mapa,
    )
    _escribir_atomico_texto(salida_dir / "index.html", html_doc)
    _escribir_atomico_texto(salida_dir / ".nojekyll", "")

    manifest = {
        "name": "Las Correlativas Murcianas",
        "short_name": "Correlativas",
        "start_url": "./",
        "display": "standalone",
        "background_color": "#FAF7F2",
        "theme_color": "#6A1B1A",
        "lang": "es-ES",
        "description": "Archivo documental de la Semana Santa de Murcia y Francisco Salzillo.",
    }
    _escribir_atomico_texto(
        salida_dir / "manifest.webmanifest",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )

    base = landing_base_url.strip().rstrip("/") or "https://correlativasmurcianas.github.io"
    urls_sitemap = [f"{base}/"]
    if tiene_mapa:
        urls_sitemap.append(f"{base}/mapa_salzillo_xviii.html")
    sitemap_entries = "".join(f"<url><loc>{html.escape(u)}</loc></url>" for u in urls_sitemap)
    _escribir_atomico_texto(
        salida_dir / "sitemap.xml",
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sitemap_entries}</urlset>\n',
    )
    _escribir_atomico_texto(
        salida_dir / "robots.txt",
        f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n",
    )

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "salida_dir": str(salida_dir),
        "tiene_mapa_salzillo": tiene_mapa,
        "sha256_index": hash_estable(html_doc, 16),
        "archivos": sorted(p.name for p in salida_dir.iterdir() if p.is_file()),
    }
    if manifiesto_path is not None:
        escribir_json_atomico(manifiesto_path, resumen)
    return resumen


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generador web estática gratuita para GitHub Pages (Pilar 6B)."
    )
    parser.add_argument("--salida-dir", type=Path, default=Path("docs"))
    parser.add_argument("--base-url", type=str, default=os.environ.get("LANDING_BASE_URL", ""))
    parser.add_argument("--form-endpoint", type=str, default=os.environ.get("ARCHIVO_FORM_ENDPOINT", ""))
    parser.add_argument("--mapa-origen", type=Path, default=Path("mapa_salzillo_xviii.html"))
    parser.add_argument("--manifiesto", type=Path, default=Path("estado/landing_manifest.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    res = construir_sitio_statico_pages(
        salida_dir=Path(args.salida_dir),
        landing_base_url=str(args.base_url),
        form_endpoint=str(args.form_endpoint),
        mapa_salzillo_origen=Path(args.mapa_origen),
        manifiesto_path=Path(args.manifiesto),
    )
    print(json.dumps({"ok": True, "archivos": res["archivos"], "mapa": res["tiene_mapa_salzillo"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
