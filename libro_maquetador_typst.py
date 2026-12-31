"""Maquetador editorial Typst 17×24 cm (Libro 1 — Semana Santa de Murcia).

Características de imprenta profesional:
- Fuente única de verdad legal vía `libro_derechos.clasificar_derechos_entrada`.
- Salida PDF/A-2a + PDF/UA-1 (con fallback loggeado a PDF/A-2b y estándar).
- Pre-flight real post-compilación: umbral 300 DPI en edición final, detección de
  páginas en blanco y SHA-256 determinista.
- Hemerografía dedupada por ejemplar/signatura con paginación múltiple.
- Cruce opcional sin tokens con `videoteca_indice` (`estado/ecosistema.db`).
- 0 tokens IA consumidos. Cero `Any` (Astral ty 1.0).

Compatible con Python 3.12+, ruff y tests_sistema.py.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pymupdf
from PIL import Image, ImageOps

import libro_agentes as la
import libro_derechos as ld
import libro_maquetador_pdf as lmp_fb
from ecosistema_contratos import url_publica_segura


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

ANCHO_MM = 170
ALTO_MM = 240
TIMESTAMP_REPRODUCIBLE_UTC = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

LIBRO_AUTOR = os.environ.get("LIBRO_AUTOR", "Las Correlativas Murcianas").strip()
LIBRO_ISBN = os.environ.get("LIBRO_ISBN", "").strip()
LIBRO_DEPOSITO_LEGAL = os.environ.get("LIBRO_DEPOSITO_LEGAL", "").strip()
LIBRO_IMPRENTA = os.environ.get("LIBRO_IMPRENTA", "").strip()

_ARCHIVO_PUBLICO_URL_RE = re.compile(
    r"(archivogeneral\.carm\.es|regmurcia\.com|carmesi|ayto-murcia\.es|murcia\.es/archivomunicipal)",
    re.I,
)


def _pulir_ortotipografia_es(texto: str) -> str:
    s = str(texto or "")
    if not s:
        return ""
    s = s.replace("...", "…")
    s = re.sub(r"[ \t]+([,.;:!?])", r"\1", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(
        r"\b(s\.|siglo)\s+([ivxl]{1,6})\b",
        lambda m: f"{m.group(1)} {m.group(2).upper()}",
        s,
        flags=re.I,
    )
    return s.strip()


def _limpiar_cita_display(c: str) -> str:
    s = re.sub(r"\s+", " ", str(c or "")).strip()
    s = re.sub(r"^[«»\"'\s]+|[«»\"\"'\s]+$", "", s).strip()
    if s.count("«") != s.count("»"):
        s = s.replace("«", "'").replace("»", "'")
    return _pulir_ortotipografia_es(s)


def _epoca_de_anio(anio_raw: object) -> str:
    try:
        a = int(str(anio_raw or 0))
    except ValueError:
        a = 0
    if a <= 0:
        return "Documentos sin fecha precisa"
    if a < 1800:
        return "Orígenes y Barroco (ss. XVI–XVIII)"
    if a < 1900:
        return "El siglo XIX"
    if a < 1939:
        return "Principios del siglo XX (1900–1938)"
    if a < 1976:
        return "Posguerra y siglo XX (1939–1975)"
    return "Transición y época contemporánea (1976–actualidad)"


def _clasificar_derechos_uso(ent: dict[str, object]) -> str:
    return ld.clasificar_derechos_entrada(ent)


def _canonizar_url_drive(url: str) -> str:
    u = str(url or "").strip()
    fid = la.extraer_drive_id(u)
    if fid and "drive.google.com" in u:
        return f"https://drive.google.com/file/d/{fid}/view"
    return u


def _cargar_mapa_videoteca_ref(db_path: Path = Path("estado/ecosistema.db")) -> dict[tuple[str, int], tuple[str, str]]:
    """Lee enlaces públicos de `videoteca_indice` para referenciar grabaciones históricas."""
    if not db_path.is_file():
        return {}
    out: dict[tuple[str, int], tuple[str, str]] = {}
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            rows = conn.execute(
                """
                SELECT cofradia_key, anio, fuente, url_ficha
                FROM videoteca_indice
                WHERE es_murcia_capital = 1 AND anio > 1890 AND anio < 2030 AND url_ficha LIKE 'https://%'
                ORDER BY score_suceso DESC
                """
            ).fetchall()
            for r in rows:
                ck = str(r[0] or "").strip()
                anio = int(r[1] or 0)
                fuente = str(r[2] or "").strip()
                url_f = str(r[3] or "").strip()
                if ck and anio > 1890 and url_publica_segura(url_f, verificar_dns=False):
                    out.setdefault((ck, anio), (fuente, url_f))
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    return out


def _guardar_qr_svg(url: str, path_svg: str, solo_bn: bool = True, bg_hex: str = "#ffffff") -> bool:
    u = _canonizar_url_drive(url)
    if not u.startswith("http") or not url_publica_segura(u, verificar_dns=False):
        return False
    dark = "#111111" if solo_bn else "#1a1817"
    segno_mod = _mod_opcional("segno")
    make_qr = getattr(segno_mod, "make_qr", None) if segno_mod is not None else None
    if callable(make_qr):
        try:
            qr = make_qr(u, error="m")
            save_fn = getattr(qr, "save", None)
            if callable(save_fn):
                save_fn(path_svg, kind="svg", scale=4, border=1, dark=dark, light=bg_hex)
                return True
        except Exception as e:
            print(f"   [libro_maquetador_typst L166] {type(e).__name__}: {str(e)[:60]}")
    mat = lmp_fb._generar_qr_matriz(u)
    if not mat:
        return False
    n = len(mat)
    vb = n + 2
    rects = [f'<rect width="{vb}" height="{vb}" fill="{bg_hex}"/>']
    for r in range(n):
        for c in range(n):
            if mat[r][c]:
                rects.append(f'<rect x="{c + 1}" y="{r + 1}" width="1" height="1" fill="{dark}"/>')
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" '
        f'shape-rendering="crispEdges">{"".join(rects)}</svg>'
    )
    Path(path_svg).write_text(svg, encoding="utf-8")
    return True


def _guardar_imagen_normalizada(
    img_bytes: bytes, out_path: str, solo_bn: bool = True
) -> tuple[bool, float, int, int]:
    if not img_bytes:
        return False, 1.0, 0, 0
    try:
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            w, h = im.size
            if w < 30 or h < 30:
                return False, 1.0, 0, 0
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                fondo = Image.new("RGB", rgba.size, (255, 255, 255))
                fondo.paste(rgba, mask=rgba.split()[3])
                rgba.close()
                rgb = fondo
            else:
                rgb = im.convert("RGB")
            out_im = rgb.convert("L") if solo_bn else rgb
            if out_im is not rgb:
                rgb.close()
            try:
                out_im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                ow, oh = out_im.size
                out_im.save(out_path, format="JPEG", quality=92, optimize=True)
                return True, ow / max(1.0, float(oh)), ow, oh
            finally:
                out_im.close()
    except Exception:
        return False, 1.0, 0, 0


def _normalizar_foto_item(item: object) -> tuple[bytes, str]:
    if isinstance(item, dict):
        raw_b = item.get("bytes")
        return (bytes(raw_b) if isinstance(raw_b, (bytes, bytearray)) else b""), str(item.get("pie") or "").strip()
    return (bytes(item) if isinstance(item, (bytes, bytearray)) else b""), ""


def _generar_grafico_decadas_svg(entradas: list[dict[str, object]], out_svg: str, solo_bn: bool = True) -> bool:
    conteo: dict[int, int] = {}
    for e in entradas:
        try:
            a = int(str(e.get("anio") or 0))
        except ValueError:
            a = 0
        if 1500 <= a <= 2030:
            dec = (a // 10) * 10
            conteo[dec] = conteo.get(dec, 0) + 1
    if len(conteo) < 2:
        return False

    decs = sorted(conteo.keys())
    max_v = max(conteo.values())
    w, h = 680, 230
    fg = "#222222" if solo_bn else "#6a1b1a"
    bd = "#777777" if solo_bn else "#9a7b3e"
    bg = "#f6f6f6" if solo_bn else "#f1ebe0"
    ink = "#222222"
    mut = "#555555"

    x0, y_base, plot_w, plot_h = 34, 186, w - 68, 130
    step = plot_w / len(decs)
    bw = max(10, min(38, int(step * 0.68)))

    partes: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="Liberation Serif, DejaVu Serif, serif">',
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" fill="{bg}" stroke="{bd}" stroke-width="1"/>',
        f'<text x="20" y="24" font-size="11.5" font-weight="bold" fill="{fg}" letter-spacing="0.8">DISTRIBUCIÓN DOCUMENTAL POR DÉCADA</text>',
        f'<line x1="{x0}" y1="{y_base}" x2="{x0 + plot_w}" y2="{y_base}" stroke="{mut}" stroke-width="1"/>',
    ]
    for i, d in enumerate(decs):
        val = conteo[d]
        bh = max(4, int((val / max_v) * plot_h))
        bx = int(x0 + i * step + (step - bw) / 2)
        by = y_base - bh
        partes.append(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" fill="{fg}" stroke="{bd}" stroke-width="0.8"/>')
        partes.append(f'<text x="{bx + bw / 2:.1f}" y="{by - 4}" text-anchor="middle" font-size="8.5" font-weight="bold" fill="{ink}">{val}</text>')
        partes.append(f'<text x="{bx + bw / 2:.1f}" y="{y_base + 14}" text-anchor="middle" font-size="8.0" fill="{mut}">{d}s</text>')
    partes.append("</svg>")

    Path(out_svg).write_text("".join(partes), encoding="utf-8")
    return True


def _preambulo_typst(tema_bn: bool, perfil: str, titulo_obra: str, es_tomo: bool) -> str:
    bg_hex = "#ffffff" if (tema_bn or perfil == "final") else "#faf7f2"
    accent_hex = "#1a1a1a" if tema_bn else "#6a1b1a"
    oro_hex = "#5a5a5a" if tema_bn else "#9a7b3e"
    box_hex = "#f4f4f4" if tema_bn else "#f1ebe0"
    muted_hex = "#4f4f4f" if tema_bn else "#5c4f47"
    rule_hex = "#b8b8b8" if tema_bn else "#c8bca8"
    ink_hex = "#141414"
    tit_esc = json.dumps(titulo_obra, ensure_ascii=False)
    pie_obra = json.dumps("Historia de la Semana Santa de Murcia" if es_tomo else titulo_obra, ensure_ascii=False)
    autor_esc = json.dumps(LIBRO_AUTOR, ensure_ascii=False)

    return f"""
#let C_BG = rgb("{bg_hex}")
#let C_ACCENT = rgb("{accent_hex}")
#let C_ORO = rgb("{oro_hex}")
#let C_BOX = rgb("{box_hex}")
#let C_MUTED = rgb("{muted_hex}")
#let C_RULE = rgb("{rule_hex}")
#let C_INK = rgb("{ink_hex}")
#let TIT_OBRA = {pie_obra}
#let DATA = json("datos.json")
#let ST_HF = state("mostrar_hf", false)
#let ST_CAP = state("cap_actual", "")

#set document(title: {tit_esc}, author: {autor_esc}, keywords: ("Murcia", "Semana Santa", "Archivo", "Hemeroteca"))
#set text(font: ("Liberation Serif", "Libertinus Serif", "DejaVu Serif"), size: 9.2pt, lang: "es", region: "ES", hyphenate: true, fill: C_INK)
#set par(justify: true, leading: 0.63em, spacing: 0.72em)
#show heading: set block(sticky: true)

#set page(
  width: {ANCHO_MM}mm,
  height: {ALTO_MM}mm,
  binding: left,
  fill: C_BG,
  margin: (inside: 20mm, outside: 14mm, top: 19mm, bottom: 18mm),
  header: context {{
    if ST_HF.get() {{
      let pn = counter(page).get().first()
      let cap = ST_CAP.get()
      set text(size: 7.0pt, fill: C_MUTED, tracking: 0.4pt)
      if calc.odd(pn) {{
        grid(columns: (1fr, auto), align(left, upper(cap)), align(right, str(pn)))
      }} else {{
        grid(columns: (auto, 1fr), align(left, str(pn)), align(right, upper(TIT_OBRA)))
      }}
      v(-4pt)
      line(length: 100%, stroke: 0.4pt + C_RULE)
    }}
  }},
  footer: context {{
    if ST_HF.get() {{
      set text(size: 6.9pt, fill: C_MUTED)
      align(center, [Las Correlativas Murcianas])
    }}
  }},
)

#let separador_editorial() = {{
  v(7pt)
  align(center, text(size: 8.5pt, fill: C_ORO)[— #sym.lozenge —])
  v(7pt)
}}

#let render_epoca(ep) = {{
  block(breakable: false, sticky: true, above: 8pt, below: 8pt, width: 100%)[
    #line(length: 100%, stroke: 0.35pt + C_RULE)
    #v(2pt)
    #align(center, text(size: 7.6pt, weight: "bold", fill: C_ORO, tracking: 1.3pt)[#upper(ep)])
    #v(2pt)
    #line(length: 100%, stroke: 0.35pt + C_RULE)
  ]
}}

#let render_fuente_qr(e) = {{
  v(4pt)
  line(length: 100%, stroke: 0.45pt + C_RULE)
  v(3pt)
  let tiene_qr = e.qr_file != ""
  let txt_par = if e.paralelas != "" {{ " · Paralela: " + e.paralelas }} else {{ "" }}
  let info = [
    #set text(size: 7.1pt, fill: C_MUTED)
    #set par(justify: false, leading: 0.46em)
    *Fuente:* #e.periodico · *Fecha:* #e.fecha_doc #txt_par \\
    *Signatura:* #e.archivo #if e.ubicacion != "" [ · #e.ubicacion]
    #if e.url != "" [ \\ #link(e.url)[#text(fill: C_ACCENT, weight: "bold")[Consultar original en el Archivo Digital ↗]] #if tiene_qr [ (o escanear QR)] ]
    #if e.vid_ref != "" [ \\ *Videoteca:* #link(e.vid_url)[#text(fill: C_ORO, weight: "bold")[#e.vid_ref ↗]] ]
  ]
  if tiene_qr {{
    grid(
      columns: (1fr, 16mm),
      column-gutter: 4mm,
      align: (left + horizon, right + horizon),
      info,
      if e.url != "" {{
        link(e.url, image(e.qr_file, width: 15.5mm, alt: "Código QR al documento original"))
      }} else {{
        image(e.qr_file, width: 15.5mm, alt: "Código QR al documento original")
      }},
    )
  }} else {{
    info
  }}
}}

#let render_hito(e) = {{
  if e.epoca_nueva != "" {{
    render_epoca(e.epoca_nueva)
  }}
  block(breakable: false, sticky: true, below: 5pt)[
    #text(size: 6.8pt, weight: "bold", fill: C_ORO, tracking: 0.7pt)[HITO #e.num_cap · #upper(e.fecha_kicker)]
    #v(2pt)
    #par(justify: false, leading: 0.42em)[
      #text(size: 12.8pt, weight: "bold", fill: C_ACCENT)[#e.titulo]
    ]
    #v(3pt)
    #line(length: 18mm, stroke: 1.25pt + C_ACCENT)
  ]

  if e.recorte_file != "" and e.es_apaisado {{
    block(breakable: false, width: 100%, above: 3pt, below: 7pt)[
      #rect(width: 100%, inset: 1.5pt, stroke: 0.45pt + C_RULE, fill: C_BG)[
        #align(center, image(e.recorte_file, width: 100%, height: 64mm, fit: "contain", alt: e.pie_recorte))
      ]
      #v(2pt)
      #align(center, text(size: 6.8pt, style: "italic", fill: C_MUTED)[#e.pie_recorte])
    ]
    for p_txt in e.parrafos {{
      p_txt
    }}
  }} else if e.recorte_file != "" {{
    let p_ini = if e.parrafos.len() > 0 {{ e.parrafos.slice(0, 1) }} else {{ () }}
    let p_rest = if e.parrafos.len() > 1 {{ e.parrafos.slice(1) }} else {{ () }}
    grid(
      columns: (1fr, 58mm),
      column-gutter: 5mm,
      align: (left + top, right + top),
      [
        #for p_txt in p_ini {{ p_txt }}
      ],
      block(breakable: false)[
        #rect(width: 100%, inset: 1.5pt, stroke: 0.45pt + C_RULE, fill: C_BG)[
          #align(center, image(e.recorte_file, width: 100%, height: 74mm, fit: "contain", alt: e.pie_recorte))
        ]
        #v(2pt)
        #align(center, text(size: 6.7pt, style: "italic", fill: C_MUTED)[#e.pie_recorte])
      ],
    )
    for p_txt in p_rest {{
      p_txt
    }}
  }} else {{
    for p_txt in e.parrafos {{
      p_txt
    }}
  }}

  if e.citas.len() > 0 {{
    v(4pt)
    block(
      breakable: false,
      width: 100%,
      inset: (left: 8pt, right: 8pt, y: 6pt),
      fill: C_BOX,
      stroke: (left: 2.2pt + C_ACCENT),
    )[
      #set text(size: 8.5pt, style: "italic", fill: C_INK)
      #set par(justify: true, leading: 0.55em, spacing: 0.52em)
      #for q in e.citas [«#q» #linebreak()]
    ]
  }}

  if e.fotos.len() > 0 {{
    v(5pt)
    let n_col = if e.fotos.len() == 1 {{ 1 }} else if e.fotos.len() == 2 {{ 2 }} else {{ 3 }}
    grid(
      columns: (1fr,) * n_col,
      column-gutter: 4mm,
      row-gutter: 4mm,
      ..e.fotos.map(f => block(breakable: false)[
        #rect(width: 100%, inset: 1.5pt, stroke: 0.4pt + C_RULE, fill: C_BG)[
          #align(center, image(f.file, width: 100%, height: if n_col == 1 {{ 56mm }} else {{ 38mm }}, fit: "contain", alt: if f.pie != "" {{ f.pie }} else {{ "Fotografía histórica" }}))
        ]
        #if f.pie != "" [
          #v(1.5pt)
          #align(center, text(size: 6.6pt, style: "italic", fill: C_MUTED)[#f.pie])
        ]
      ]),
    )
  }}

  block(breakable: false, above: 3pt, below: 8pt)[#render_fuente_qr(e)]
}}

#let render_portada(kicker, titulo, subtitulo, lineas_meta) = {{
  ST_HF.update(false)
  align(center + horizon)[
    #rect(width: 100%, height: 100%, stroke: 1.2pt + C_ACCENT, inset: 6mm)[
      #rect(width: 100%, height: 100%, stroke: 0.4pt + C_ORO, inset: 8mm)[
        #v(1fr)
        #text(size: 8.4pt, weight: "bold", fill: C_ORO, tracking: 1.8pt)[#upper(kicker)]
        #v(6mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(10mm)
        #par(justify: false, leading: 0.35em)[
          #text(size: 19.5pt, weight: "bold", fill: C_ACCENT)[#upper(titulo)]
        ]
        #v(6mm)
        #text(size: 10.4pt, style: "italic", fill: C_MUTED)[#subtitulo]
        #v(10mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(14mm)
        #block(width: 88%, fill: C_BOX, inset: 10pt, stroke: 0.4pt + C_RULE)[
          #set text(size: 8.3pt, fill: C_INK)
          #set par(justify: false, leading: 0.65em)
          #align(left)[
            #for lm in lineas_meta [• #lm \\ ]
          ]
        ]
        #v(1fr)
      ]
    ]
  ]
  pagebreak()
}}

#let render_creditos_colofon() = {{
  ST_HF.update(false)
  v(1fr)
  block(width: 100%, inset: (x: 4mm, y: 6mm), stroke: (top: 0.5pt + C_RULE))[
    #set text(size: 7.7pt, fill: C_MUTED)
    #set par(justify: false, leading: 0.58em, spacing: 0.5em)
    #text(size: 8.6pt, weight: "bold", fill: C_ACCENT)[#DATA.titulo_obra] \\
    © #DATA.anio_ed, #DATA.creditos.autor. Todos los derechos reservados sobre los textos originales, selección editorial y maquetación. \\
    *Edición:* #DATA.creditos.fecha_ed · *Formato:* {ANCHO_MM} × {ALTO_MM} mm · *Tipografía:* Liberation Serif \\
    #if DATA.creditos.isbn != "" [*ISBN:* #DATA.creditos.isbn · ] *Depósito Legal:* #DATA.creditos.deposito_legal \\
    #if DATA.creditos.imprenta != "" [*Impresión:* #DATA.creditos.imprenta \\ ]
    #v(3pt)
    *Nota metodológica y de fuentes:* Esta obra se ha redactado en régimen de fuente cerrada a partir de prensa histórica, actas capitulares y protocolos notariales citados en cada entrada. Los textos reproducidos entre comillas latinas responden al derecho de cita con fines de investigación y divulgación histórica (art. 32 TRLPI). Las reproducciones gráficas corresponden exclusivamente a documentos de dominio público, fondos propios/cedidos o con autorización expresa del archivo o titular correspondiente.
  ]
  pagebreak()
}}

#let render_prologo(cap_nombre, parrafos) = {{
  if parrafos.len() > 0 {{
    ST_HF.update(true)
    ST_CAP.update("Estudio preliminar")
    text(size: 7.3pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[ESTUDIO PRELIMINAR]
    v(2pt)
    par(justify: false)[#text(size: 13.8pt, weight: "bold", fill: C_ACCENT)[#cap_nombre]]
    v(3pt)
    line(length: 20mm, stroke: 1.2pt + C_ACCENT)
    v(6pt)
    for pr in parrafos {{ pr }}
    pagebreak()
  }}
}}

#let render_linea_tiempo(cap_nombre, items) = {{
  ST_HF.update(true)
  ST_CAP.update(cap_nombre)
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[LÍNEA DE TIEMPO CRONOLÓGICA]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[#cap_nombre]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(6pt)
  table(
    columns: (13mm, 1fr),
    stroke: (x, y) => if x == 1 {{ (left: 1.2pt + C_ORO) }} else {{ none }},
    inset: (x: 5pt, y: 4pt),
    align: (right + top, left + top),
    ..items.map(e => (
      text(size: 8.1pt, weight: "bold", fill: C_ACCENT)[#e.anio_txt],
      [
        #text(size: 8.1pt, weight: "bold", fill: C_INK)[#e.titulo]
        #linebreak()
        #text(size: 6.9pt, style: "italic", fill: C_MUTED)[#e.fecha_doc · #e.periodico]
      ],
    )).flatten()
  )
  pagebreak()
}}
"""


def _preparar_payload_capitulo(
    ck: str,
    cnom: str,
    activas: list[dict[str, object]],
    recorte_bytes_map: dict[str, bytes] | None,
    fotos_por_entrada: dict[str, list[object]] | None,
    work_dir: str,
    solo_bn: bool,
    bg_hex: str,
    prefijo_archivo: str,
    perfil: str,
    prologo: str,
    qa_stats: dict[str, object],
    videoteca_mapa: dict[tuple[str, int], tuple[str, str]] | None = None,
) -> dict[str, object]:
    entradas_json: list[dict[str, object]] = []
    epoca_prev = ""
    dpi_umbral = 300 if perfil == "final" else 180
    dpi_bajos_raw = qa_stats.get("dpi_bajos")
    dpi_bajos = dpi_bajos_raw if isinstance(dpi_bajos_raw, list) else []
    der_raw = qa_stats.get("derechos_resumen")
    resumen_der: dict[str, int] = der_raw if isinstance(der_raw, dict) else {}

    for idx, ent in enumerate(activas, start=1):
        eid = str(ent["id_entrada"])
        lbl = f"h-{prefijo_archivo}-{idx}"
        derechos = _clasificar_derechos_uso(ent)
        resumen_der[derechos] = int(resumen_der.get(derechos, 0)) + 1

        permitir_media_final = derechos in ld.ESTADOS_DERECHOS_GRAFICOS_OK
        incluir_recorte = (perfil != "final") or permitir_media_final

        rec_file = ""
        es_apaisado = False
        pie_recorte = f"Facsímil de {ent.get('periodico') or 'Hemeroteca'} ({ent.get('fecha_doc') or '-'})"
        rec_b = (recorte_bytes_map or {}).get(eid, b"")
        if rec_b and incluir_recorte:
            fn = f"rec_{prefijo_archivo}_{idx}.jpg"
            ok_img, ratio, px_w, _ = _guardar_imagen_normalizada(rec_b, os.path.join(work_dir, fn), solo_bn=solo_bn)
            if ok_img:
                rec_file = fn
                es_apaisado = ratio >= 1.12
                ancho_fis_mm = 134.0 if es_apaisado else 56.0
                dpi_ef = int(round(px_w / (ancho_fis_mm / 25.4)))
                if dpi_ef < dpi_umbral:
                    dpi_bajos.append(f"{ent.get('archivo')} ({dpi_ef} DPI < {dpi_umbral})")
        elif rec_b and not incluir_recorte:
            prev_om = qa_stats.get("sin_permiso_omitidos")
            qa_stats["sin_permiso_omitidos"] = (int(prev_om) if isinstance(prev_om, (int, float)) else 0) + 1

        url_raw = str(ent.get("original_drive_url") or "").strip()
        url_canon = _canonizar_url_drive(url_raw)
        url_publica_ok = bool(url_canon.startswith("http")) and (
            perfil != "final"
            or permitir_media_final
            or bool(_ARCHIVO_PUBLICO_URL_RE.search(url_canon))
        )
        qr_file = ""
        url_mostrar = url_canon if url_publica_ok else ""
        if url_mostrar:
            qfn = f"qr_{prefijo_archivo}_{idx}.svg"
            if _guardar_qr_svg(url_mostrar, os.path.join(work_dir, qfn), solo_bn=solo_bn, bg_hex=bg_hex):
                qr_file = qfn

        fotos_json: list[dict[str, str]] = []
        if incluir_recorte:
            for fi, f_item in enumerate(((fotos_por_entrada or {}).get(eid, []) or [])[:6]):
                fb, pie_f = _normalizar_foto_item(f_item)
                if not fb:
                    continue
                ffn = f"fot_{prefijo_archivo}_{idx}_{fi}.jpg"
                ok_f, _, fpx_w, _ = _guardar_imagen_normalizada(fb, os.path.join(work_dir, ffn), solo_bn=solo_bn)
                if ok_f:
                    fdpi = int(round(fpx_w / (44.0 / 25.4)))
                    if fdpi < dpi_umbral:
                        dpi_bajos.append(f"foto:{pie_f or ffn} ({fdpi} DPI)")
                    fotos_json.append({"file": ffn, "pie": _pulir_ortotipografia_es(pie_f)})

        parrafos = [_pulir_ortotipografia_es(p) for p in str(ent.get("texto_libro") or "").split("\n") if p.strip()]
        citas_clean: list[str] = []
        raw_cits = ent.get("citas_literales")
        for c in (raw_cits[:3] if isinstance(raw_cits, list) else []):
            cs = _limpiar_cita_display(str(c))
            if cs and la._es_cita_completa(cs):
                citas_clean.append(cs)

        raw_par = ent.get("fuentes_paralelas")
        paralelas = raw_par if isinstance(raw_par, list) else []
        par_txt = ", ".join(
            f"{fp.get('periodico', '-')} ({fp.get('fecha_doc', '-')})"
            for fp in paralelas[:2]
            if isinstance(fp, dict)
        )

        # Cruce opcional con Videoteca Histórica (solo enlace público verificado).
        vid_ref, vid_url = "", ""
        if videoteca_mapa:
            try:
                anio_e = int(str(ent.get("anio") or 0))
            except ValueError:
                anio_e = 0
            for delta in (0, -1, 1):
                hit_v = videoteca_mapa.get((ck, anio_e + delta))
                if hit_v is not None:
                    vid_ref = f"{hit_v[0]} ({anio_e + delta})"
                    vid_url = hit_v[1]
                    break

        epoca_act = _epoca_de_anio(ent.get("anio"))
        epoca_nueva = epoca_act if epoca_act != epoca_prev else ""
        epoca_prev = epoca_act

        entradas_json.append(
            {
                "id": eid,
                "lbl": lbl,
                "num_cap": idx,
                "epoca_nueva": epoca_nueva,
                "anio_txt": str(ent.get("anio") or "s/f"),
                "fecha_doc": str(ent.get("fecha_doc") or "-"),
                "fecha_kicker": str(ent.get("fecha_doc") or ent.get("anio") or "Archivo"),
                "titulo": _pulir_ortotipografia_es(str(ent.get("titulo_pagina") or cnom).strip()),
                "parrafos": parrafos,
                "citas": citas_clean,
                "recorte_file": rec_file,
                "es_apaisado": es_apaisado,
                "pie_recorte": _pulir_ortotipografia_es(pie_recorte),
                "qr_file": qr_file,
                "fotos": fotos_json,
                "periodico": str(ent.get("periodico") or "-"),
                "archivo": str(ent.get("archivo") or "-"),
                "ubicacion": str(ent.get("ubicacion_plana") or "").strip(),
                "paralelas": par_txt,
                "url": url_mostrar,
                "vid_ref": vid_ref,
                "vid_url": vid_url,
                "datos_clave": ent.get("datos_clave") or {},
            }
        )

    anios = [int(str(e["anio"])) for e in activas if str(e.get("anio") or "").isdigit() and int(str(e["anio"])) > 0]
    prologo_pars = [_pulir_ortotipografia_es(p) for p in str(prologo or "").split("\n") if p.strip()]
    return {
        "key": ck,
        "nombre": cnom,
        "lbl_cap": f"cap-{prefijo_archivo}",
        "rango": f"{min(anios)} – {max(anios)}" if anios else "Archivo Histórico",
        "prologo": prologo_pars,
        "entradas": entradas_json,
    }


def _deduplicar_fuentes_hemeroteca(capitulos_json: list[dict[str, object]]) -> list[dict[str, object]]:
    """Agrupa fuentes repetidas del mismo periódico/fecha/archivo manteniendo todas sus páginas."""
    mapa: dict[tuple[str, str, str], dict[str, object]] = {}
    orden: list[tuple[str, str, str]] = []
    for cap in capitulos_json:
        entradas_raw = cap.get("entradas")
        if not isinstance(entradas_raw, list):
            continue
        for e in entradas_raw:
            if not isinstance(e, dict):
                continue
            per = str(e.get("periodico") or "-").strip()
            fec = str(e.get("fecha_doc") or "-").strip()
            arch = str(e.get("archivo") or "-").strip()
            anio = str(e.get("anio_txt") or "s/f").strip()
            lbl = str(e.get("lbl") or "")
            clave = (per.lower(), fec.lower(), arch.lower())
            if clave not in mapa:
                mapa[clave] = {"anio": anio, "per": per, "fec": fec, "arch": arch, "lbls": [lbl] if lbl else []}
                orden.append(clave)
            else:
                lbls_l = mapa[clave]["lbls"]
                if isinstance(lbls_l, list) and lbl and lbl not in lbls_l:
                    lbls_l.append(lbl)
    return sorted(
        [mapa[k] for k in orden],
        key=lambda x: (str(x["anio"]), la.limpiar_texto(str(x["per"])), la.limpiar_texto(str(x["arch"]))),
    )


def _construir_indice_y_glosario_data(
    capitulos_json: list[dict[str, object]],
    entradas_raw: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    def add_ref(m: dict[str, list[str]], k: object, lbl: str) -> None:
        ks = str(k or "").strip()
        if len(ks) >= 2:
            m.setdefault(ks, [])
            if lbl not in m[ks]:
                m[ks].append(lbl)

    esc: dict[str, list[str]] = {}
    tem: dict[str, list[str]] = {}
    per: dict[str, list[str]] = {}
    for cap in capitulos_json:
        entradas_c = cap.get("entradas")
        if not isinstance(entradas_c, list):
            continue
        for e in entradas_c:
            if not isinstance(e, dict):
                continue
            dk = e.get("datos_clave") or {}
            lbl = str(e.get("lbl") or "")
            if isinstance(dk, dict) and lbl:
                for x in (dk.get("escultores_obras") or []):
                    add_ref(esc, x, lbl)
                for x in (dk.get("templos_calles") or []):
                    add_ref(tem, x, lbl)
                for x in (dk.get("personajes") or []):
                    add_ref(per, x, lbl)

    def to_list(m: dict[str, list[str]]) -> list[dict[str, object]]:
        return [{"nombre": k, "lbls": m[k][:8]} for k in sorted(m.keys(), key=la.limpiar_texto)]

    secciones = [
        {"titulo": "Escultores, Imagineros y Obras", "items": to_list(esc)},
        {"titulo": "Templos, Capillas y Calles de Murcia", "items": to_list(tem)},
        {"titulo": "Personajes Documentados", "items": to_list(per)},
    ]
    secciones = [s for s in secciones if s["items"]]

    corpus = la.limpiar_texto(" ".join(str(e.get("texto_libro") or "") for e in entradas_raw))
    glos = [{"termino": t, "def": d} for k, t, d in la.GLOSARIO_MURCIANO if la.limpiar_texto(k) in corpus]
    return secciones, glos


def _bloque_apendice_typst(incluye_fuentes: bool = True) -> str:
    bloque_fuentes = ""
    if incluye_fuentes:
        bloque_fuentes = """
  if DATA.fuentes.len() > 0 {
    text(size: 8.0pt, weight: "bold", fill: C_ORO, tracking: 0.6pt)[HEMEROGRAFÍA Y FUENTES CONSULTADAS]
    v(3pt)
    set par(justify: false, leading: 0.42em, spacing: 0.28em)
    set text(size: 7.0pt, fill: C_MUTED)
    for f in DATA.fuentes [
      • [#f.anio] *#f.per* (#f.fec) — #f.arch (pág. #context {
        let ps = ()
        for lb in f.lbls {
          let locs = query(label(lb))
          if locs.len() > 0 {
            let pn = str(counter(page).at(locs.first().location()).first())
            if pn not in ps { ps.push(pn) }
          }
        }
        if ps.len() > 0 { ps.join(", ") } else { "–" }
      }) \\
    ]
  }
"""
    return (
        """
#if DATA.indices.len() > 0 or DATA.fuentes.len() > 0 {
  pagebreak()
  ST_CAP.update("Apéndice Archivístico")
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE ARCHIVÍSTICO]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Índice Onomástico, Lugares y Fuentes]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(6pt)
  for sec in DATA.indices {
    text(size: 8.0pt, weight: "bold", fill: C_ORO, tracking: 0.6pt)[#upper(sec.titulo)]
    v(3pt)
    columns(2, gutter: 6mm)[
      #set par(justify: false, leading: 0.45em, spacing: 0.35em)
      #set text(size: 7.4pt, fill: C_INK)
      #for it in sec.items [
        #it.nombre (#context {
          let ps = ()
          for lb in it.lbls {
            let locs = query(label(lb))
            if locs.len() > 0 {
              let pn = str(counter(page).at(locs.first().location()).first())
              if pn not in ps { ps.push(pn) }
            }
          }
          ps.join(", ")
        }) \\
      ]
    ]
    v(6pt)
  }
"""
        + bloque_fuentes
        + """
}

#if DATA.glosario.len() >= 2 {
  pagebreak()
  ST_CAP.update("Glosario Nazareno")
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[LÉXICO PROPIO DE MURCIA CAPITAL]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Glosario de Términos Nazarenos]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(7pt)
  for g in DATA.glosario {
    block(breakable: false, below: 6pt)[
      #text(size: 9.0pt, weight: "bold", fill: C_ACCENT)[#g.termino.] #text(size: 8.6pt, fill: C_INK)[#g.def]
    ]
  }
}
"""
    )


def _creditos_payload() -> dict[str, str]:
    return {
        "autor": LIBRO_AUTOR,
        "isbn": LIBRO_ISBN,
        "deposito_legal": LIBRO_DEPOSITO_LEGAL or "En trámite (Región de Murcia)",
        "imprenta": LIBRO_IMPRENTA,
        "fecha_ed": datetime.now(TZ_ES).strftime("%d/%m/%Y"),
    }


def _sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as fh:
        for bloque in iter(lambda: fh.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def _finalizar_qa(
    entradas: list[dict[str, object]],
    out_pdf_path: str,
    qa_stats: dict[str, object],
    estandar_usado: str,
) -> dict[str, object]:
    alertas_lex: list[str] = []
    for e in entradas:
        h = la.auditar_lexico_prohibido(str(e.get("texto_libro") or ""))
        if h:
            alertas_lex.append(f"{e.get('id_entrada')}: {','.join(h)}")
    total_pags = 0
    paginas_en_blanco: list[int] = []
    sha_pdf = ""
    destino = Path(out_pdf_path)
    if destino.is_file():
        sha_pdf = _sha256_archivo(destino)
        try:
            d = pymupdf.open(out_pdf_path)
            total_pags = int(d.page_count)
            for p_idx in range(total_pags):
                pg = d[p_idx]
                txt_len = len((pg.get_text("text") or "").strip())
                imgs_len = len(pg.get_images())
                if txt_len == 0 and imgs_len == 0:
                    paginas_en_blanco.append(p_idx + 1)
            d.close()
        except Exception as exc:
            print(f"   ⚠️ Pre-flight PyMuPDF falló en {out_pdf_path}: {exc}")

    dpi_raw = qa_stats.get("dpi_bajos")
    n_dpi_bajos = len(dpi_raw) if isinstance(dpi_raw, list) else 0
    qa_stats["entradas_renderizadas"] = len(entradas)
    qa_stats["paginas_totales"] = total_pags
    qa_stats["paginas_en_blanco"] = paginas_en_blanco
    qa_stats["lexico_alertas"] = alertas_lex
    qa_stats["pdf_standard_usado"] = estandar_usado
    qa_stats["sha256_pdf"] = sha_pdf
    qa_stats["preflight_ok"] = bool(total_pags > 0 and not paginas_en_blanco and n_dpi_bajos == 0)
    qa_stats["recomendacion_tomos"] = (
        "Dividir en varios tomos (supera 380 págs.)" if total_pags > 380 else "1 volumen óptimo"
    )
    return qa_stats


def _invocar_typst_compile(
    typst_mod: object,
    typ_path: str,
    tmp_pdf: str,
    root_dir: str,
    pdf_standards: list[str] | str | None,
) -> None:
    compile_fn = getattr(typst_mod, "compile", None)
    if not callable(compile_fn):
        raise RuntimeError("Módulo typst sin función compile().")
    kwargs: dict[str, object] = {"output": tmp_pdf, "root": root_dir}
    if pdf_standards is not None:
        kwargs["pdf_standards"] = pdf_standards
    try:
        compile_fn(typ_path, timestamp=TIMESTAMP_REPRODUCIBLE_UTC, **kwargs)
    except TypeError:
        compile_fn(typ_path, **kwargs)


def _compilar_typst_seguro(
    work_dir: str,
    typ_code: str,
    payload: dict[str, object],
    out_pdf_path: str,
    usar_pdfa: bool = False,
) -> tuple[bool, str]:
    typst_mod = _mod_opcional("typst")
    if typst_mod is None:
        return False, "typst_no_instalado"

    json_path = os.path.join(work_dir, "datos.json")
    typ_path = os.path.join(work_dir, "libro.typ")
    tmp_pdf = os.path.join(work_dir, "salida_tmp.pdf")
    Path(json_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    Path(typ_path).write_text(typ_code, encoding="utf-8")

    intentos: list[tuple[str, list[str] | str | None]] = (
        [
            ("a-2a+ua-1", ["a-2a", "ua-1"]),
            ("a-2b", "a-2b"),
            ("standard", None),
        ]
        if usar_pdfa
        else [("standard", None)]
    )

    for etiqueta, stds in intentos:
        try:
            _invocar_typst_compile(typst_mod, typ_path, tmp_pdf, work_dir, stds)
            if os.path.exists(tmp_pdf) and os.path.getsize(tmp_pdf) > 1000:
                destino = Path(out_pdf_path)
                destino.parent.mkdir(parents=True, exist_ok=True)
                tmp_final = destino.with_suffix(destino.suffix + ".tmp")
                tmp_final.write_bytes(Path(tmp_pdf).read_bytes())
                tmp_final.replace(destino)
                return True, etiqueta
        except Exception as exc:
            print(f"   ⚠️ Typst intento [{etiqueta}] falló: {str(exc)[:180]}")
    return False, "typst_error"


def compilar_pdf_capitulo(
    cofradia_key: str,
    cofradia_nombre: str,
    paginas: list[dict[str, object]],
    fotos_por_entrada: dict[str, list[object]] | None,
    out_pdf_path: str,
    recorte_bytes_map: dict[str, bytes] | None = None,
    perfil: str = "borrador",
    solo_bn: bool = True,
    prologo: str = "",
) -> dict[str, object]:
    if _mod_opcional("typst") is None:
        qa_fb = lmp_fb.compilar_pdf_capitulo(
            cofradia_key,
            cofradia_nombre,
            paginas,
            fotos_por_entrada,
            out_pdf_path,
            recorte_bytes_map=recorte_bytes_map,
            perfil=perfil,
            solo_bn=solo_bn,
        )
        qa_fb["pdf_standard_usado"] = "pymupdf_fallback"
        return dict(qa_fb)

    qa_stats: dict[str, object] = {
        "continuaciones": 0,
        "dpi_bajos": [],
        "sin_permiso_omitidos": 0,
        "derechos_resumen": {},
    }
    activas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    if perfil == "final":
        solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
        if solo_ap:
            activas = solo_ap
    activas.sort(key=la.clave_orden_cronologico)
    if not activas:
        raise ValueError(f"Sin entradas activas para compilar el capítulo '{cofradia_nombre}'.")

    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    vid_mapa = _cargar_mapa_videoteca_ref()

    with tempfile.TemporaryDirectory() as work_dir:
        cap_j = _preparar_payload_capitulo(
            cofradia_key,
            cofradia_nombre,
            activas,
            recorte_bytes_map,
            fotos_por_entrada,
            work_dir,
            solo_bn=solo_bn,
            bg_hex=bg_hex,
            prefijo_archivo="c0",
            perfil=perfil,
            prologo=prologo,
            qa_stats=qa_stats,
            videoteca_mapa=vid_mapa,
        )
        indices, glos = _construir_indice_y_glosario_data([cap_j], activas)
        fuentes = _deduplicar_fuentes_hemeroteca([cap_j])
        payload: dict[str, object] = {
            "titulo_obra": cofradia_nombre,
            "rango": cap_j["rango"],
            "anio_ed": datetime.now(TZ_ES).year,
            "creditos": _creditos_payload(),
            "capitulos": [cap_j],
            "indices": indices,
            "fuentes": fuentes,
            "glosario": glos,
        }

        hitos_markup: list[str] = []
        entradas_c = cap_j["entradas"]
        if isinstance(entradas_c, list):
            for idx, e in enumerate(entradas_c):
                if not isinstance(e, dict):
                    continue
                if idx > 0 and not e.get("epoca_nueva"):
                    hitos_markup.append("#separador_editorial()")
                hitos_markup.append(f"#metadata(0) <{e['lbl']}>")
                hitos_markup.append(f"#render_hito(DATA.capitulos.at(0).entradas.at({idx}))")

        nom_json = json.dumps(cofradia_nombre, ensure_ascii=False)
        hitos_str = "\n".join(hitos_markup)
        apendice_str = _bloque_apendice_typst(incluye_fuentes=True)

        typ_code = (
            _preambulo_typst(solo_bn, perfil, cofradia_nombre, es_tomo=False)
            + f"""
#render_portada(
  "Las Correlativas Murcianas",
  {nom_json},
  "Historia Documental · " + DATA.rango,
  (
    "Hitos cronológicos documentados: " + str(DATA.capitulos.at(0).entradas.len()),
    "Investigación en fuente cerrada: prensa histórica, actas y protocolos.",
    "Formato editorial {ANCHO_MM} × {ALTO_MM} mm · Edición: " + DATA.creditos.fecha_ed,
  ),
)

#render_creditos_colofon()

#ST_HF.update(true)
#ST_CAP.update("Índice Cronológico")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[ÍNDICE CRONOLÓGICO]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[#DATA.titulo_obra]]
#v(3pt)
#line(length: 22mm, stroke: 1.3pt + C_ACCENT)
#v(6pt)
#table(
  columns: (11mm, 1fr, 10mm),
  stroke: (x, y) => (bottom: 0.3pt + C_RULE),
  inset: (x: 3pt, y: 4pt),
  align: (left + top, left + top, right + top),
  ..DATA.capitulos.at(0).entradas.map(e => (
    text(size: 7.6pt, weight: "bold", fill: C_ACCENT)[#e.anio_txt],
    [#text(size: 7.7pt, fill: C_INK)[#e.titulo] #h(4pt) #text(size: 6.9pt, style: "italic", fill: C_MUTED)[(#e.periodico)]],
    text(size: 7.7pt, weight: "bold", fill: C_ACCENT)[#context {{
      let locs = query(label(e.lbl))
      if locs.len() > 0 {{ str(counter(page).at(locs.first().location()).first()) }} else {{ "–" }}
    }}],
  )).flatten()
)
#pagebreak()

#render_prologo(DATA.titulo_obra, DATA.capitulos.at(0).prologo)
#render_linea_tiempo(DATA.titulo_obra, DATA.capitulos.at(0).entradas)

#ST_HF.update(true)
#ST_CAP.update(DATA.titulo_obra)
{hitos_str}

{apendice_str}
"""
        )
        ok, estandar = _compilar_typst_seguro(
            work_dir, typ_code, payload, out_pdf_path, usar_pdfa=(perfil == "final")
        )
        if not ok:
            qa_fb = lmp_fb.compilar_pdf_capitulo(
                cofradia_key,
                cofradia_nombre,
                paginas,
                fotos_por_entrada,
                out_pdf_path,
                recorte_bytes_map=recorte_bytes_map,
                perfil=perfil,
                solo_bn=solo_bn,
            )
            qa_fb["pdf_standard_usado"] = "pymupdf_fallback"
            return dict(qa_fb)
    return _finalizar_qa(activas, out_pdf_path, qa_stats, estandar)


def compilar_tomo_global(
    capitulos_ordenados: list[tuple[str, str, list[dict[str, object]]]],
    fotos_por_entrada: dict[str, list[object]] | None,
    out_pdf_path: str,
    recorte_bytes_map: dict[str, bytes] | None = None,
    perfil: str = "borrador",
    solo_bn: bool = True,
    prologos_por_cof: dict[str, str] | None = None,
) -> dict[str, object]:
    if _mod_opcional("typst") is None:
        qa_fb = lmp_fb.compilar_tomo_global(
            capitulos_ordenados,
            fotos_por_entrada,
            out_pdf_path,
            recorte_bytes_map=recorte_bytes_map,
            perfil=perfil,
            solo_bn=solo_bn,
        )
        qa_fb["pdf_standard_usado"] = "pymupdf_fallback"
        return dict(qa_fb)

    qa_stats: dict[str, object] = {
        "continuaciones": 0,
        "dpi_bajos": [],
        "sin_permiso_omitidos": 0,
        "derechos_resumen": {},
    }
    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    caps_json: list[dict[str, object]] = []
    todas_activas: list[dict[str, object]] = []
    vid_mapa = _cargar_mapa_videoteca_ref()

    with tempfile.TemporaryDirectory() as work_dir:
        for ci, (ck, cnom, pags) in enumerate(capitulos_ordenados):
            activas = [e for e in pags if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
            if perfil == "final":
                solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
                if solo_ap:
                    activas = solo_ap
            activas.sort(key=la.clave_orden_cronologico)
            if not activas:
                continue
            todas_activas.extend(activas)
            prol = (prologos_por_cof or {}).get(ck, "")
            caps_json.append(
                _preparar_payload_capitulo(
                    ck,
                    cnom,
                    activas,
                    recorte_bytes_map,
                    fotos_por_entrada,
                    work_dir,
                    solo_bn=solo_bn,
                    bg_hex=bg_hex,
                    prefijo_archivo=f"c{ci}",
                    perfil=perfil,
                    prologo=prol,
                    qa_stats=qa_stats,
                    videoteca_mapa=vid_mapa,
                )
            )

        if not caps_json:
            raise ValueError("Sin capítulos activos para compilar el tomo global.")

        tiene_graf = _generar_grafico_decadas_svg(
            todas_activas, os.path.join(work_dir, "decadas.svg"), solo_bn=solo_bn
        )
        indices, glos = _construir_indice_y_glosario_data(caps_json, todas_activas)
        fuentes = _deduplicar_fuentes_hemeroteca(caps_json)
        payload: dict[str, object] = {
            "titulo_obra": "Libro de la Historia de la Semana Santa de Murcia",
            "anio_ed": datetime.now(TZ_ES).year,
            "creditos": _creditos_payload(),
            "capitulos": caps_json,
            "indices": indices,
            "fuentes": fuentes,
            "glosario": glos,
        }

        cuerpo_caps: list[str] = []
        for ci, cap in enumerate(caps_json):
            hitos_m: list[str] = []
            entradas_c = cap["entradas"]
            if isinstance(entradas_c, list):
                for hi, e in enumerate(entradas_c):
                    if not isinstance(e, dict):
                        continue
                    if hi > 0 and not e.get("epoca_nueva"):
                        hitos_m.append("#separador_editorial()")
                    hitos_m.append(f"#metadata(0) <{e['lbl']}>")
                    hitos_m.append(f"#render_hito(DATA.capitulos.at({ci}).entradas.at({hi}))")
            nom_c_j = json.dumps(cap["nombre"], ensure_ascii=False)
            sub_c_j = json.dumps(f"{len(entradas_c) if isinstance(entradas_c, list) else 0} hitos documentales · {cap['rango']}", ensure_ascii=False)
            hitos_str = "\n".join(hitos_m)
            cuerpo_caps.append(
                f"#pagebreak()\n#metadata(0) <{cap['lbl_cap']}>\n"
                f"#render_portada(\"Capítulo {ci + 1}\", {nom_c_j}, {sub_c_j}, (\"Orden cronológico ascendente.\", \"Archivo @lascorrelativasmurcianas\",))\n"
                f"#render_prologo(DATA.capitulos.at({ci}).nombre, DATA.capitulos.at({ci}).prologo)\n"
                f"#render_linea_tiempo(DATA.capitulos.at({ci}).nombre, DATA.capitulos.at({ci}).entradas)\n"
                f"#ST_HF.update(true)\n#ST_CAP.update(DATA.capitulos.at({ci}).nombre)\n"
                f"{hitos_str}\n"
            )

        bloque_graf = ""
        if tiene_graf:
            bloque_graf = """
#pagebreak()
#ST_CAP.update("Panorama Archivístico")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[PANORAMA ARCHIVÍSTICO]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Evolución Temporal de las Fuentes]]
#v(3pt)
#line(length: 22mm, stroke: 1.3pt + C_ACCENT)
#v(8pt)
#image("decadas.svg", width: 100%, alt: "Gráfico de distribución cronológica de fuentes por década")
#v(6pt)
#text(size: 9.0pt, fill: C_INK)[Este gráfico refleja la distribución cronológica de los documentos verificados de la hemeroteca que integran este tomo, desde los legajos más antiguos hasta las crónicas contemporáneas.]
"""
        cuerpo_caps_str = "\n".join(cuerpo_caps)
        apendice_str = _bloque_apendice_typst(incluye_fuentes=True)

        typ_code = (
            _preambulo_typst(solo_bn, perfil, "Libro de la Historia de la Semana Santa de Murcia", es_tomo=True)
            + f"""
#render_portada(
  "Las Correlativas Murcianas · Obra Histórica",
  "Libro de la Historia de la Semana Santa de Murcia",
  "Edición Documental de Hemeroteca y Archivos",
  (
    "Capítulos monográficos: " + str(DATA.capitulos.len()),
    "Total de hitos verificados: {len(todas_activas)}",
    "Formato editorial {ANCHO_MM} × {ALTO_MM} mm · Edición: " + DATA.creditos.fecha_ed,
  ),
)

#render_creditos_colofon()

#ST_HF.update(true)
#ST_CAP.update("Sumario General")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[SUMARIO POR COFRADÍAS]
#v(2pt)
#par(justify: false)[#text(size: 15pt, weight: "bold", fill: C_ACCENT)[Índice General de Capítulos]]
#v(3pt)
#line(length: 22mm, stroke: 1.3pt + C_ACCENT)
#v(8pt)
#table(
  columns: (8mm, 1fr, 20mm, 12mm),
  stroke: (x, y) => (bottom: 0.35pt + C_RULE),
  inset: (x: 3pt, y: 6pt),
  align: (right + top, left + top, right + top, right + top),
  ..DATA.capitulos.enumerate().map(((i, cap)) => (
    text(size: 8.6pt, weight: "bold", fill: C_ORO)[#(i + 1).],
    text(size: 9.0pt, weight: "bold", fill: C_INK)[#cap.nombre],
    text(size: 7.8pt, style: "italic", fill: C_MUTED)[#cap.entradas.len() hitos],
    text(size: 8.6pt, weight: "bold", fill: C_ACCENT)[#context {{
      let locs = query(label(cap.lbl_cap))
      if locs.len() > 0 {{ str(counter(page).at(locs.first().location()).first()) }} else {{ "–" }}
    }}],
  )).flatten()
)

{bloque_graf}

{cuerpo_caps_str}

{apendice_str}
"""
        )
        ok, estandar = _compilar_typst_seguro(
            work_dir, typ_code, payload, out_pdf_path, usar_pdfa=(perfil == "final")
        )
        if not ok:
            qa_fb = lmp_fb.compilar_tomo_global(
                capitulos_ordenados,
                fotos_por_entrada,
                out_pdf_path,
                recorte_bytes_map=recorte_bytes_map,
                perfil=perfil,
                solo_bn=solo_bn,
            )
            qa_fb["pdf_standard_usado"] = "pymupdf_fallback"
            return dict(qa_fb)
    return _finalizar_qa(todas_activas, out_pdf_path, qa_stats, estandar)


def exportar_html_navegable(paginas: list[dict[str, object]], out_html_path: str) -> str:
    return str(lmp_fb.exportar_html_navegable(paginas, out_html_path))
