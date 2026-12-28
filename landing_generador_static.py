"""Pilar 6B + Fase 8: Generador estático SEO, RGPD, PWA Android y Modo Salón TV 4K.

Genera en `docs/` (0€/mes en GitHub Pages):
- `index.html`: Dossier gratuito ARCHIVO con RGPD, mecenazgo Ko-fi/Stripe activo hoy,
  patrocinios/colaboraciones locales de Murcia, enlace al canal de YouTube (si está
  configurado `YOUTUBE_CHANNEL_URL`), lista de espera futura de Libros 1 y 2, paleta
  real de las 15 cofradías, Schema.org JSON-LD, UTM y registro de `sw.js`.
- `tv.html`: Modo Salón 16:9 para Google TV 4K (TCL C855) con navegación completa
  por mando D-pad y presentación a pantalla completa de las 15 cofradías.
- `manifest.webmanifest`, `sw.js`, `icon-192.png`, `icon-512.png`,
  `icon-maskable.png`, `tv-banner.png`, `icon.svg`.
- `mapa_salzillo_xviii.html`: copia automática si existe en la raíz del repo.
- `sitemap.xml`, `robots.txt` y `.nojekyll`.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import struct
import zlib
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


def _url_youtube_activa() -> str:
    raw = os.environ.get("YOUTUBE_CHANNEL_URL", "").strip()
    if raw.startswith("https://") and url_publica_segura(raw, verificar_dns=False):
        return raw
    return ""


def _hex_a_rgba(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return (106, 27, 26, 255)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def _png_chunk(tipo: bytes, datos: bytes) -> bytes:
    crc = zlib.crc32(tipo + datos) & 0xFFFFFFFF
    return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", crc)


def _generar_png_emblema(
    ancho: int,
    alto: int,
    *,
    maskable: bool = False,
) -> bytes:
    """Genera un PNG RGBA válido y determinista con el emblema editorial (stdlib pura)."""
    fondo = _hex_a_rgba("#6A1B1A")
    fondo_borde = _hex_a_rgba("#3D0F0F")
    oro = _hex_a_rgba("#D4B062")
    crema = _hex_a_rgba("#FAF7F2")

    margen_ext = int(min(ancho, alto) * (0.20 if maskable else 0.08))
    margen_int = margen_ext + max(2, int(min(ancho, alto) * 0.035))
    grosor_ext = max(2, int(min(ancho, alto) * 0.024))
    grosor_int = max(1, int(min(ancho, alto) * 0.010))

    cx = ancho / 2.0
    cy = alto / 2.0
    radio_rombo = min(ancho, alto) * (0.19 if maskable else 0.25)
    radio_centro = radio_rombo * 0.42
    barra_w = max(2.0, min(ancho, alto) * 0.018)
    barra_h = radio_rombo * 1.48

    filas_raw = bytearray()
    for y in range(alto):
        filas_raw.append(0)  # filtro PNG None
        dy = abs(y - cy)
        en_borde_vig = y < max(2, alto // 18) or y >= alto - max(2, alto // 18)
        for x in range(ancho):
            dx = abs(x - cx)
            if en_borde_vig or x < max(2, ancho // 18) or x >= ancho - max(2, ancho // 18):
                px = fondo_borde
            else:
                px = fondo

            # Marco exterior dorado
            en_x_ext = margen_ext <= x < ancho - margen_ext
            en_y_ext = margen_ext <= y < alto - margen_ext
            if en_x_ext and en_y_ext:
                if (
                    x < margen_ext + grosor_ext
                    or x >= ancho - margen_ext - grosor_ext
                    or y < margen_ext + grosor_ext
                    or y >= alto - margen_ext - grosor_ext
                ):
                    px = oro

            # Marco interior fino crema
            en_x_int = margen_int <= x < ancho - margen_int
            en_y_int = margen_int <= y < alto - margen_int
            if en_x_int and en_y_int:
                if (
                    x < margen_int + grosor_int
                    or x >= ancho - margen_int - grosor_int
                    or y < margen_int + grosor_int
                    or y >= alto - margen_int - grosor_int
                ):
                    px = crema

            # Cruz editorial fina + rombo central dorado
            en_cruz = (dx <= barra_w and dy <= barra_h) or (dy <= barra_w and dx <= barra_h)
            dist_manhattan = dx + dy
            if en_cruz:
                px = oro
            if dist_manhattan <= radio_rombo:
                px = oro
            if dist_manhattan <= radio_centro:
                px = fondo

            filas_raw.extend(px)

    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(filas_raw), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _generar_svg_icono() -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
        "<title>Las Correlativas Murcianas</title>"
        '<rect width="512" height="512" fill="#6A1B1A"/>'
        '<rect x="38" y="38" width="436" height="436" fill="none" stroke="#D4B062" stroke-width="14"/>'
        '<rect x="60" y="60" width="392" height="392" fill="none" stroke="#FAF7F2" stroke-width="5"/>'
        '<line x1="256" y1="118" x2="256" y2="394" stroke="#D4B062" stroke-width="14"/>'
        '<line x1="118" y1="256" x2="394" y2="256" stroke="#D4B062" stroke-width="14"/>'
        '<polygon points="256,160 352,256 256,352 160,256" fill="#D4B062"/>'
        '<polygon points="256,210 302,256 256,302 210,256" fill="#6A1B1A"/>'
        "</svg>\n"
    )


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
                "Crónica documental en fuente cerrada (en preparación editorial) sobre las "
                "cofradías y procesiones de Murcia capital (ss. XVII-XX)."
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
                "Biografía documental (en preparación editorial) basada en protocolos notariales "
                "del s. XVIII, vida posterior de sus esculturas y cartografía histórica de Murcia."
            ),
        },
    ]
    return json.dumps(entidades, ensure_ascii=False).replace("</", "<\\/")


def _render_tarjetas_productos(landing_base_url: str) -> str:
    tarjetas: list[str] = []
    etiqueta_tipo: dict[str, str] = {
        "lead_magnet": "Descarga gratuita · Activo",
        "mecenazgo": "Mecenazgo cultural · Activo",
        "patrocinio": "Colaboración local Murcia",
        "preventa_fisica": "En preparación · Lista de espera",
        "facsimil_digital": "Edición futura PDF/A",
    }
    texto_boton: dict[str, str] = {
        "lead_magnet": "Solicitar muestra gratis",
        "mecenazgo": "Apoyar digitalización",
        "patrocinio": "Proponer colaboración",
        "preventa_fisica": "Apuntarme a la lista",
        "facsimil_digital": "Avisarme al publicar",
    }

    for prod in CATALOGO_PRODUCTOS:
        url_btn = resolver_url_producto(
            prod.producto_id,
            landing_base_url=landing_base_url,
            plataforma="landing",
            utm_campaign="catalogo_web",
        )
        href = html.escape(_url_segura_o_ancla(url_btn, f"#{prod.producto_id}"), quote=True)
        if prod.tipo == "patrocinio":
            precio_txt = "A medida"
        elif prod.precio_eur <= 0:
            precio_txt = "Gratis"
        elif prod.tipo in ("preventa_fisica", "facsimil_digital"):
            precio_txt = f"Est. {prod.precio_eur:.2f} €".replace(".", ",")
        elif prod.tipo == "mecenazgo":
            precio_txt = f"Desde {prod.precio_eur:.2f} €".replace(".", ",")
        else:
            precio_txt = f"{prod.precio_eur:.2f} €".replace(".", ",")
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
    """Genera HTML5 editorial completo con OpenGraph, JSON-LD, RGPD, UTM y PWA."""
    base_url_clean = landing_base_url.strip().rstrip("/") or "https://correlativasmurcianas.github.io"
    endpoint_ok = (
        form_endpoint.strip()
        if form_endpoint.strip().startswith("https://")
        and url_publica_segura(form_endpoint, verificar_dns=False)
        else ""
    )
    yt_url = _url_youtube_activa()
    btn_yt = (
        f'<a class="btn btn-sec" href="{html.escape(yt_url, quote=True)}" rel="noopener noreferrer">Documentales en YouTube ↗</a>'
        if yt_url
        else ""
    )
    pie_yt = (
        f' · <a href="{html.escape(yt_url, quote=True)}" rel="noopener noreferrer" style="color:#E6C987">YouTube</a>'
        if yt_url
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
        correo_raw = os.environ.get("LIBRO_EMAIL_RESPUESTA", "contacto@lascorrelativasmurcianas.es")
        correo_fb = correo_raw.replace("\r", "").replace("\n", "").strip()
        mailto = f"mailto:{html.escape(correo_fb, quote=True)}?subject=Solicitud%20Dossier%20ARCHIVO"
        form_html = (
            '<div class="archivo-form">'
            "<p>Solicita el envío gratuito de la muestra documental, colaboraciones o aviso de futuras ediciones:</p>"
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
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" type="image/svg+xml" href="icon.svg">
<link rel="icon" type="image/png" sizes="192x192" href="icon-192.png">
<link rel="apple-touch-icon" href="icon-192.png">
<title>Las Correlativas Murcianas · Archivo, Mecenazgo y Documentales</title>
<meta name="description" content="Divulgación documental en fuente cerrada de la Semana Santa de Murcia y los protocolos notariales de Francisco Salzillo (ss. XVII-XX).">
<meta property="og:type" content="website">
<meta property="og:title" content="Las Correlativas Murcianas · Archivo Documental y Mecenazgo">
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
    {btn_yt}
    <a class="btn btn-sec" href="#catalogo">Mecenazgo y Futuras Ediciones</a>
    <a class="btn btn-sec" href="tv.html">Modo Salón TV 4K</a>
  </div>
</header>
<main>
  <section class="panel-archivo" id="archivo-gratis">
    <h2>¿Vienes por el comentario «ARCHIVO»?</h2>
    <p>Recibe gratis nuestra selección de recortes históricos verificados, apoya el rescate de documentos y apúntate a la lista prioritaria de los libros en preparación.</p>
    {form_html}
  </section>

  <section id="catalogo">
    <h2>Mecenazgo, Patrocinios y Futuras Ediciones</h2>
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
  <p>© Las Correlativas Murcianas · Edición documental en fuente cerrada · Murcia, España{pie_yt}</p>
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
  if ('serviceWorker' in navigator) {{
    window.addEventListener('load', function(){{
      navigator.serviceWorker.register('sw.js').catch(function(){{}});
    }});
  }}
}})();
</script>
</body>
</html>
"""


def generar_tv_salon_html(*, tiene_mapa_salzillo: bool = False) -> str:
    """Genera Modo Salón 16:9 para Google TV 4K (TCL C855) con mando D-pad."""
    cofradias_data: list[dict[str, str]] = [
        {
            "nombre": pal.nombre,
            "dia": pal.dia_salida,
            "sede": pal.sede,
            "tunica": pal.tunica_hex,
            "acento": pal.acento_hex,
            "fondo": pal.fondo_oscuro_hex,
            "texto": pal.texto_sobre_tunica,
        }
        for key, pal in PALETA_COFRADIAS_MURCIA.items()
        if key != "otros"
    ]
    cofradias_json = json.dumps(cofradias_data, ensure_ascii=False).replace("</", "<\\/")

    card_mapa = (
        '<button type="button" class="tv-card" data-row="0" data-col="2" data-href="mapa_salzillo_xviii.html">'
        '<span class="tv-kicker">Cartografía s. XVIII</span>'
        "<strong>Mapa Histórico de Salzillo</strong>"
        "<small>Casas, morerales, acequias y protocolos en Murcia</small>"
        "</button>"
        if tiene_mapa_salzillo
        else (
            '<button type="button" class="tv-card" data-row="0" data-col="2" data-href="index.html#catalogo">'
            '<span class="tv-kicker">Mecenazgo y Archivo</span>'
            "<strong>Archivo y Futuras Ediciones</strong>"
            "<small>Apoya la digitalización y lista de espera Libros 1 y 2</small>"
            "</button>"
        )
    )

    botones_cof: list[str] = []
    for idx, cof in enumerate(cofradias_data):
        row = 1 + (idx // 5)
        col = idx % 5
        botones_cof.append(
            f'<button type="button" class="tv-cof" data-row="{row}" data-col="{col}" data-cof-idx="{idx}" '
            f'style="--tun:{html.escape(cof["tunica"], quote=True)};--acc:{html.escape(cof["acento"], quote=True)};--bgc:{html.escape(cof["fondo"], quote=True)}">'
            f'<span class="tv-swatch"></span>'
            f'<span class="tv-cof-nom">{html.escape(cof["nombre"])}</span>'
            f'<span class="tv-cof-meta">{html.escape(cof["dia"])} · {html.escape(cof["sede"])}</span>'
            "</button>"
        )
    cofradias_grid_html = "\n".join(botones_cof)

    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="X-Content-Type-Options" content="nosniff">
<meta name="theme-color" content="#120E0D">
<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" type="image/svg+xml" href="icon.svg">
<title>Modo Salón TV 4K — Las Correlativas Murcianas</title>
<style>
:root{{--bg:#0E0B0A;--panel:#191412;--border:#3E332B;--ink:#F6F0E6;--muted:#C7B9A6;--crimson:#6A1B1A;--gold:#D4B062}}
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0;width:100%;min-height:100vh;background:radial-gradient(circle at 20% 0%,#2D1211 0%,var(--bg) 52%);color:var(--ink);font-family:Georgia,'Times New Roman',serif;overflow-x:hidden}}
.tv-shell{{padding:clamp(24px,4vh,52px) clamp(30px,4.5vw,72px);max-width:1920px;margin:0 auto}}
.tv-head{{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;border-bottom:2px solid var(--gold);padding-bottom:18px;margin-bottom:28px}}
.tv-kicker-top{{font-family:system-ui,sans-serif;font-size:clamp(13px,1vw,18px);letter-spacing:2.4px;text-transform:uppercase;color:var(--gold);font-weight:800}}
.tv-head h1{{margin:6px 0 0;font-size:clamp(26px,2.7vw,50px);line-height:1.12;color:var(--ink)}}
.tv-hint{{font-family:system-ui,sans-serif;font-size:clamp(13px,1vw,18px);color:var(--muted);text-align:right;white-space:nowrap}}
.tv-row-main{{display:grid;grid-template-columns:repeat(3,1fr);gap:clamp(16px,1.8vw,30px);margin-bottom:32px}}
.tv-card{{appearance:none;text-align:left;background:linear-gradient(155deg,#251716,var(--panel));border:2px solid var(--border);border-radius:14px;padding:clamp(18px,2vw,34px);color:var(--ink);cursor:pointer;display:flex;flex-direction:column;gap:8px;transition:transform .16s ease,border-color .16s ease,box-shadow .16s ease}}
.tv-card .tv-kicker{{font-family:system-ui,sans-serif;font-size:clamp(12px,0.9vw,16px);text-transform:uppercase;letter-spacing:1.4px;color:var(--gold);font-weight:700}}
.tv-card strong{{font-size:clamp(19px,1.65vw,32px);line-height:1.2}}
.tv-card small{{font-family:system-ui,sans-serif;font-size:clamp(13px,1vw,18px);color:var(--muted)}}
.tv-sec-title{{margin:0 0 14px;font-family:system-ui,sans-serif;font-size:clamp(14px,1.1vw,20px);letter-spacing:1.6px;text-transform:uppercase;color:var(--gold);font-weight:800}}
.tv-grid-cof{{display:grid;grid-template-columns:repeat(5,1fr);gap:clamp(12px,1.2vw,20px)}}
.tv-cof{{appearance:none;text-align:left;background:var(--bgc);border:2px solid rgba(212,176,98,.32);border-radius:12px;padding:clamp(14px,1.2vw,22px);color:var(--ink);cursor:pointer;display:flex;flex-direction:column;gap:7px;transition:transform .16s ease,border-color .16s ease,box-shadow .16s ease}}
.tv-swatch{{width:clamp(28px,2.2vw,42px);height:clamp(10px,0.7vw,14px);border-radius:999px;background:var(--tun);border:2px solid var(--acc);display:block}}
.tv-cof-nom{{font-size:clamp(15px,1.1vw,21px);font-weight:700;line-height:1.22}}
.tv-cof-meta{{font-family:system-ui,sans-serif;font-size:clamp(11px,0.85vw,15px);color:#DED3C4}}
.tv-card:focus,.tv-cof:focus,.tv-card.focused,.tv-cof.focused{{outline:4px solid var(--gold);outline-offset:3px;border-color:var(--gold);transform:scale(1.035);box-shadow:0 0 0 10px rgba(212,176,98,.20);z-index:2}}
.tv-overlay{{position:fixed;inset:0;display:none;align-items:center;justify-content:center;padding:clamp(36px,6vh,80px);z-index:100;background:#0E0B0A;transition:background .35s ease}}
.tv-overlay.open{{display:flex}}
.tv-slide{{width:100%;max-width:1460px;border:3px solid var(--gold);border-radius:20px;padding:clamp(34px,5vw,76px);background:rgba(12,9,8,.84);text-align:center}}
.tv-slide-bar{{width:min(460px,65%);height:14px;margin:0 auto 28px;border-radius:999px;border:2px solid var(--gold)}}
.tv-slide-dia{{font-family:system-ui,sans-serif;font-size:clamp(16px,1.4vw,26px);letter-spacing:2.4px;text-transform:uppercase;color:var(--gold);font-weight:800}}
.tv-slide-tit{{margin:14px 0 12px;font-size:clamp(36px,4.4vw,84px);line-height:1.08;color:var(--ink)}}
.tv-slide-sede{{font-family:system-ui,sans-serif;font-size:clamp(20px,1.9vw,34px);color:#EAE1D3;margin-bottom:26px}}
.tv-slide-foot{{font-family:system-ui,sans-serif;font-size:clamp(14px,1.1vw,20px);color:var(--muted)}}
@media (prefers-reduced-motion:reduce){{.tv-card,.tv-cof,.tv-overlay{{transition:none}}}}
@media (max-width:960px){{.tv-row-main{{grid-template-columns:1fr}}.tv-grid-cof{{grid-template-columns:repeat(2,1fr)}}.tv-head{{flex-direction:column;align-items:flex-start}}.tv-hint{{text-align:left;white-space:normal}}}}
</style>
</head>
<body>
<div class="tv-shell">
  <header class="tv-head">
    <div>
      <div class="tv-kicker-top">@lascorrelativasmurcianas · Google TV 4K</div>
      <h1>Archivo de Semana Santa de Murcia y Salzillo</h1>
    </div>
    <div class="tv-hint">Mando: ↑↓←→ mover · OK abrir/pausar · Atrás salir</div>
  </header>

  <section class="tv-row-main" aria-label="Accesos principales">
    <button type="button" class="tv-card" data-row="0" data-col="0" data-action="slideshow">
      <span class="tv-kicker">Presentación 4K</span>
      <strong>Iniciar Pase de las 15 Cofradías</strong>
      <small>Rotación automática con paleta oficial, día y sede</small>
    </button>
    <button type="button" class="tv-card" data-row="0" data-col="1" data-href="index.html">
      <span class="tv-kicker">Web Editorial</span>
      <strong>Archivo y Formulario ARCHIVO</strong>
      <small>Volver al archivo gratuito y mecenazgo</small>
    </button>
    {card_mapa}
  </section>

  <h2 class="tv-sec-title">Las 15 Cofradías de Murcia Capital</h2>
  <section class="tv-grid-cof" aria-label="Cofradías de Murcia capital">
    {cofradias_grid_html}
  </section>
</div>

<div class="tv-overlay" id="tvOverlay" role="dialog" aria-modal="true" aria-label="Presentación de cofradía">
  <div class="tv-slide" id="tvSlideCard">
    <div class="tv-slide-bar" id="tvSlideBar"></div>
    <div class="tv-slide-dia" id="tvSlideDia"></div>
    <h2 class="tv-slide-tit" id="tvSlideTit"></h2>
    <div class="tv-slide-sede" id="tvSlideSede"></div>
    <div class="tv-slide-foot" id="tvSlideFoot">←→ cambiar · OK pausar/reanudar · Atrás cerrar</div>
  </div>
</div>

<script>
(function(){{
  var COFS = {cofradias_json};
  var items = Array.prototype.slice.call(document.querySelectorAll('[data-row][data-col]'));
  var curRow = 0;
  var curCol = 0;
  var overlay = document.getElementById('tvOverlay');
  var slideIdx = 0;
  var autoTimer = null;
  var pausado = false;

  function porFila(r) {{
    return items.filter(function(el){{ return Number(el.getAttribute('data-row')) === r; }});
  }}

  function maxFila() {{
    return items.reduce(function(m, el){{ return Math.max(m, Number(el.getAttribute('data-row'))); }}, 0);
  }}

  function enfocar(r, c) {{
    var fila = porFila(r);
    if (!fila.length) return;
    var cOk = Math.max(0, Math.min(c, fila.length - 1));
    curRow = r;
    curCol = cOk;
    items.forEach(function(el){{ el.classList.remove('focused'); }});
    fila[cOk].classList.add('focused');
    fila[cOk].focus({{preventScroll:false}});
  }}

  function pintarSlide() {{
    var c = COFS[slideIdx];
    if (!c) return;
    overlay.style.background = c.fondo;
    document.getElementById('tvSlideCard').style.borderColor = c.acento;
    var bar = document.getElementById('tvSlideBar');
    bar.style.background = c.tunica;
    bar.style.borderColor = c.acento;
    document.getElementById('tvSlideDia').textContent = c.dia;
    document.getElementById('tvSlideDia').style.color = c.acento;
    document.getElementById('tvSlideTit').textContent = c.nombre;
    document.getElementById('tvSlideSede').textContent = 'Sede canónica: ' + c.sede + ' · Murcia capital';
    document.getElementById('tvSlideFoot').textContent =
      (pausado ? '⏸ Pausado · ' : '▶ Automático · ') +
      (slideIdx + 1) + ' / ' + COFS.length + '  |  ←→ cambiar · OK pausar · Atrás salir';
  }}

  function arrancarAuto() {{
    if (autoTimer) clearInterval(autoTimer);
    if (!pausado) {{
      autoTimer = setInterval(function(){{
        slideIdx = (slideIdx + 1) % COFS.length;
        pintarSlide();
      }}, 7000);
    }}
  }}

  function abrirSlide(idx) {{
    slideIdx = Math.max(0, Math.min(idx, COFS.length - 1));
    pausado = false;
    overlay.classList.add('open');
    pintarSlide();
    arrancarAuto();
  }}

  function cerrarSlide() {{
    if (autoTimer) {{ clearInterval(autoTimer); autoTimer = null; }}
    overlay.classList.remove('open');
    enfocar(curRow, curCol);
  }}

  function activar(el) {{
    var action = el.getAttribute('data-action');
    var cofIdx = el.getAttribute('data-cof-idx');
    var href = el.getAttribute('data-href');
    if (action === 'slideshow') {{
      abrirSlide(0);
    }} else if (cofIdx !== null) {{
      abrirSlide(Number(cofIdx));
    }} else if (href) {{
      window.location.href = href;
    }}
  }}

  items.forEach(function(el){{
    el.addEventListener('click', function(){{ activar(el); }});
    el.addEventListener('focus', function(){{
      curRow = Number(el.getAttribute('data-row'));
      curCol = Number(el.getAttribute('data-col'));
      items.forEach(function(x){{ x.classList.remove('focused'); }});
      el.classList.add('focused');
    }});
  }});

  document.addEventListener('keydown', function(ev){{
    var key = ev.key;
    if (overlay.classList.contains('open')) {{
      if (key === 'ArrowRight') {{
        ev.preventDefault();
        slideIdx = (slideIdx + 1) % COFS.length;
        pintarSlide();
      }} else if (key === 'ArrowLeft') {{
        ev.preventDefault();
        slideIdx = (slideIdx - 1 + COFS.length) % COFS.length;
        pintarSlide();
      }} else if (key === 'Enter' || key === ' ' || key === 'MediaPlayPause') {{
        ev.preventDefault();
        pausado = !pausado;
        if (pausado && autoTimer) {{ clearInterval(autoTimer); autoTimer = null; }}
        else arrancarAuto();
        pintarSlide();
      }} else if (key === 'Escape' || key === 'Backspace' || key === 'BrowserBack') {{
        ev.preventDefault();
        cerrarSlide();
      }}
      return;
    }}

    if (key === 'ArrowRight') {{
      ev.preventDefault();
      enfocar(curRow, curCol + 1);
    }} else if (key === 'ArrowLeft') {{
      ev.preventDefault();
      enfocar(curRow, curCol - 1);
    }} else if (key === 'ArrowDown') {{
      ev.preventDefault();
      var nextR = Math.min(maxFila(), curRow + 1);
      enfocar(nextR, curCol);
    }} else if (key === 'ArrowUp') {{
      ev.preventDefault();
      var prevR = Math.max(0, curRow - 1);
      enfocar(prevR, curCol);
    }} else if (key === 'Enter' || key === ' ') {{
      ev.preventDefault();
      var filaAct = porFila(curRow);
      if (filaAct[curCol]) activar(filaAct[curCol]);
    }} else if (key === 'Escape' || key === 'Backspace') {{
      ev.preventDefault();
      enfocar(0, 0);
    }}
  }});

  if ('serviceWorker' in navigator) {{
    window.addEventListener('load', function(){{
      navigator.serviceWorker.register('sw.js').catch(function(){{}});
    }});
  }}
  enfocar(0, 0);
}})();
</script>
</body>
</html>
"""


def generar_service_worker_js(cache_version: str, assets: list[str]) -> str:
    """Genera `sw.js` offline-first estricto (solo GET same-origin)."""
    lista_json = json.dumps(assets, ensure_ascii=False)
    return f"""/* Service Worker PWA — @lascorrelativasmurcianas (Fase 8) */
const CACHE_NAME = 'correlativas-pwa-{cache_version}';
const CORE_ASSETS = {lista_json};

self.addEventListener('install', (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS)).then(() => self.skipWaiting())
  );
}});

self.addEventListener('activate', (event) => {{
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
}});

self.addEventListener('fetch', (event) => {{
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {{
    event.respondWith(
      fetch(req)
        .then((res) => {{
          if (res.ok) {{
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
          }}
          return res;
        }})
        .catch(() => caches.match(req).then((cached) => cached || caches.match('./index.html')))
    );
    return;
  }}

  event.respondWith(
    caches.match(req).then((cached) => {{
      if (cached) return cached;
      return fetch(req).then((res) => {{
        if (res.ok && res.type === 'basic') {{
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
        }}
        return res;
      }});
    }})
  );
}});
"""


def _escribir_atomico_texto(ruta: Path, contenido: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(contenido, encoding="utf-8")
    tmp.replace(ruta)


def _escribir_atomico_bytes(ruta: Path, contenido: bytes) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_bytes(contenido)
    tmp.replace(ruta)


def construir_sitio_statico_pages(
    salida_dir: Path = Path("docs"),
    *,
    landing_base_url: str = "",
    form_endpoint: str = "",
    mapa_salzillo_origen: Path = Path("mapa_salzillo_xviii.html"),
    manifiesto_path: Path | None = None,
) -> dict[str, object]:
    """Genera sitio estático completo + PWA Android + Modo Salón TV 4K (`docs/`)."""
    salida_dir.mkdir(parents=True, exist_ok=True)
    tiene_mapa = False
    if mapa_salzillo_origen.is_file():
        shutil.copy2(mapa_salzillo_origen, salida_dir / "mapa_salzillo_xviii.html")
        tiene_mapa = True

    # Iconos PNG + SVG deterministas (válidos para Android TWA/APK y Google TV banner)
    _escribir_atomico_bytes(salida_dir / "icon-192.png", _generar_png_emblema(192, 192, maskable=False))
    _escribir_atomico_bytes(salida_dir / "icon-512.png", _generar_png_emblema(512, 512, maskable=False))
    _escribir_atomico_bytes(salida_dir / "icon-maskable.png", _generar_png_emblema(512, 512, maskable=True))
    _escribir_atomico_bytes(salida_dir / "tv-banner.png", _generar_png_emblema(320, 180, maskable=False))
    _escribir_atomico_texto(salida_dir / "icon.svg", _generar_svg_icono())

    html_doc = generar_landing_html(
        landing_base_url=landing_base_url,
        form_endpoint=form_endpoint,
        tiene_mapa_salzillo=tiene_mapa,
    )
    tv_doc = generar_tv_salon_html(tiene_mapa_salzillo=tiene_mapa)
    _escribir_atomico_texto(salida_dir / "index.html", html_doc)
    _escribir_atomico_texto(salida_dir / "tv.html", tv_doc)
    _escribir_atomico_texto(salida_dir / ".nojekyll", "")

    manifest: dict[str, object] = {
        "id": "./",
        "name": "Las Correlativas Murcianas",
        "short_name": "Correlativas",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#FAF7F2",
        "theme_color": "#6A1B1A",
        "lang": "es-ES",
        "categories": ["books", "education", "culture"],
        "description": "Archivo documental de la Semana Santa de Murcia y Francisco Salzillo.",
        "icons": [
            {"src": "icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "icon-maskable.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Dossier ARCHIVO", "short_name": "ARCHIVO", "url": "./#archivo-gratis"},
            {"name": "Modo Salón TV 4K", "short_name": "Salón TV", "url": "./tv.html"},
            *(
                [{"name": "Mapa Salzillo s. XVIII", "short_name": "Mapa", "url": "./mapa_salzillo_xviii.html"}]
                if tiene_mapa
                else []
            ),
        ],
    }
    _escribir_atomico_texto(
        salida_dir / "manifest.webmanifest",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )

    assets_sw = [
        "./",
        "./index.html",
        "./tv.html",
        "./manifest.webmanifest",
        "./icon.svg",
        "./icon-192.png",
        "./icon-512.png",
        "./icon-maskable.png",
        "./tv-banner.png",
    ]
    if tiene_mapa:
        assets_sw.append("./mapa_salzillo_xviii.html")

    cache_ver = hash_estable(html_doc + tv_doc + json.dumps(manifest, sort_keys=True), 12)
    _escribir_atomico_texto(
        salida_dir / "sw.js",
        generar_service_worker_js(cache_ver, assets_sw),
    )

    base = landing_base_url.strip().rstrip("/") or "https://correlativasmurcianas.github.io"
    urls_sitemap = [f"{base}/", f"{base}/tv.html"]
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
        "tiene_tv_html": True,
        "tiene_sw": True,
        "pwa_icons": ["icon.svg", "icon-192.png", "icon-512.png", "icon-maskable.png", "tv-banner.png"],
        "cache_version": cache_ver,
        "sha256_index": hash_estable(html_doc, 16),
        "archivos": sorted(p.name for p in salida_dir.iterdir() if p.is_file()),
    }
    if manifiesto_path is not None:
        escribir_json_atomico(manifiesto_path, resumen)
    return resumen


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generador web estática + PWA Android + TV 4K para GitHub Pages (Pilar 6B / Fase 8)."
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
    print(json.dumps({"ok": True, "archivos": res["archivos"], "mapa": res["tiene_mapa_salzillo"], "tv": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())